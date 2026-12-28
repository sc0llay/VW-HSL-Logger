(function () {
  var state = {
    connected: false,
    logging: false,
    channels: [],        // [{name, unit, progMin, progMax, warnMin, warnMax}]
    channelByName: {},
    selectedGraph: [],   // ordered list of channel names currently plotted
    traceColorOf: {},    // name -> color
    history: {},         // name -> [{t, v}, ...] rolling buffer, t = ms since log start
    logStartMs: null,
    table: { x: null, y: null, z: null, xBins: [], yBins: [], cells: null },
    pendingRender: false
  };

  var PALETTE = ['#4fa8e0', '#f0a44a', '#22c55e', '#d4b830', '#e5484d', '#d97e1f', '#2178b5'];
  var HISTORY_WINDOW_MS = 20000;
  var HISTORY_MAX_POINTS = 4000;
  var TABLE_BINS = 12;
  var MIN_SAMPLES_PER_CELL = 2;

  function $(id) { return document.getElementById(id); }
  function api() { return window.pywebview && window.pywebview.api; }
  function cssId(name) { return name.replace(/[^a-zA-Z0-9]/g, '_'); }
  // Channel names, units and file names come from user-supplied CSVs
  function esc(text) {
    return String(text).replace(/[&<>"']/g, function (ch) { return '&#' + ch.charCodeAt(0) + ';'; });
  }
  // Knock channels are defined from 0 down to -5, so put the limits in order
  function channelRange(c) {
    var lo = Math.min(c.progMin, c.progMax), hi = Math.max(c.progMin, c.progMax);
    return { lo: lo, hi: hi > lo ? hi : lo + 1 };
  }
  function fmtVal(v) {
    if (typeof v !== 'number' || isNaN(v)) return '--';
    return (Math.round(v * 100) / 100).toString();
  }
  function fmtAxis(v) { return (Math.round(v * 10) / 10).toString(); }

  // ---------------------------------------------------------------- tabs
  document.querySelectorAll('.tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      document.querySelectorAll('.tab').forEach(function (t) { t.classList.remove('active'); });
      tab.classList.add('active');
      var page = tab.getAttribute('data-tab');
      document.querySelectorAll('.page').forEach(function (p) {
        p.classList.toggle('show', p.getAttribute('data-page') === page);
      });
      requestRender();
    });
  });

  // ---------------------------------------------------------------- setup
  $('ifaceSelect').addEventListener('change', function () {
    var v = $('ifaceSelect').value;
    var showPath = v !== 'Simulated';
    $('ifacePathRow').style.display = showPath ? 'block' : 'none';
    $('ifacePathLabel').textContent = v === 'USBISOTP'
      ? 'Serial port (e.g. COM5)'
      : 'J2534 DLL path (blank = default Tactrix path)';
  });

  $('connectBtn').addEventListener('click', function () {
    if (state.connected) { doDisconnect(); } else { doConnect(); }
  });

  function setError(msg) {
    var box = $('setupError');
    if (!msg) { box.classList.remove('show'); box.textContent = ''; return; }
    box.textContent = msg;
    box.classList.add('show');
  }

  function doConnect() {
    setError(null);
    $('connectBtn').disabled = true;
    $('connectBtn').textContent = 'Connecting...';
    var iface = $('ifaceSelect').value;
    var ifacePath = $('ifacePath').value.trim() || null;
    var config = $('configSelect').value;
    api().connect(iface, ifacePath, config).then(function (res) {
      $('connectBtn').disabled = false;
      if (!res.ok) {
        setError(res.error || 'Connection failed');
        $('connectBtn').textContent = 'Connect';
        return;
      }
      onConnected(res.channels, iface, config);
    }).catch(function (err) {
      $('connectBtn').disabled = false;
      $('connectBtn').textContent = 'Connect';
      setError(String(err));
    });
  }

  function doDisconnect() {
    $('connectBtn').disabled = true;
    var stopped = state.logging ? doStopLogging() : Promise.resolve();
    stopped.then(function () { return api().disconnect(); }).catch(function (err) {
      setError(String(err));
    }).then(function () {
      state.connected = false;
      showStopped();
      $('connectBtn').disabled = false;
      $('connDot').classList.remove('on');
      $('connText').textContent = 'Disconnected';
      $('connectBtn').textContent = 'Connect';
      $('startStopBtn').disabled = true;
      $('configPill').textContent = 'No config loaded';
    });
  }

  function onConnected(channels, iface, config) {
    state.connected = true;
    state.iface = iface;
    state.receiving = true;
    state.channels = channels;
    state.channelByName = {};
    state.history = {};
    channels.forEach(function (c) {
      state.channelByName[c.name] = c;
      state.history[c.name] = [];
    });

    $('connDot').classList.add('on');
    $('connText').textContent = iface;
    $('configPill').textContent = config + ' · ' + channels.length + ' ch';
    $('connectBtn').textContent = 'Disconnect';
    $('startStopBtn').disabled = false;

    state.selectedGraph = channels.slice(0, 4).map(function (c) { return c.name; });
    state.traceColorOf = {};
    state.selectedGraph.forEach(function (name, i) {
      state.traceColorOf[name] = PALETTE[i % PALETTE.length];
    });

    buildChannelPicker();
    buildTiles();
    buildAxisSelects();
    requestRender();
  }

  // ---------------------------------------------------------------- logging
  $('startStopBtn').addEventListener('click', function () {
    if (state.logging) doStopLogging(); else doStartLogging();
  });

  function doStartLogging() {
    var fps = parseInt($('fpsInput').value, 10) || 20;
    $('startStopBtn').disabled = true;
    api().start_logging(fps).then(function (res) {
      if (!state.connected) return;  // disconnected while starting
      $('startStopBtn').disabled = false;
      if (!res.ok) { setError(res.error || 'Failed to start logging'); return; }
      state.logging = true;
      state.logStartMs = Date.now();
      Object.keys(state.history).forEach(function (k) { state.history[k] = []; });
      resetTable();
      $('startStopBtn').textContent = 'Stop log';
      $('startStopBtn').classList.add('stop');
      $('startStopBtn').classList.remove('primary');
      $('logStatusPill').style.display = 'inline-flex';
      startStatusPoll();
    }).catch(function (err) { $('startStopBtn').disabled = false; setError(String(err)); });
  }

  function doStopLogging() {
    return api().stop_logging().then(showStopped, function (err) { setError(String(err)); });
  }

  function showReceiving(receiving) {
    if (receiving === state.receiving) return;
    state.receiving = receiving;
    $('connDot').classList.toggle('on', receiving);
    $('connText').textContent = state.iface + (receiving ? '' : ' · no data');
  }

  function showStopped() {
    state.logging = false;
    if (state.connected) showReceiving(true);
    $('startStopBtn').textContent = 'Start log';
    $('startStopBtn').classList.remove('stop');
    $('startStopBtn').classList.add('primary');
    stopStatusPoll();
  }

  var statusTimer = null;
  function startStatusPoll() {
    stopStatusPoll();
    statusTimer = setInterval(function () {
      api().get_status().then(function (s) {
        if (s.error && state.logging) {  // e.g. the disk is full
          doStopLogging();
          setError('Logging stopped: ' + s.error);
          return;
        }
        if (state.logging) showReceiving(s.receiving);
        var mins = Math.floor(s.elapsed / 60);
        var secs = Math.floor(s.elapsed % 60);
        $('logStatusPill').textContent =
          (mins < 10 ? '0' : '') + mins + ':' + (secs < 10 ? '0' : '') + secs + ' · ' + s.rows + ' rows';
      }).catch(function () {});
    }, 1000);
  }
  function stopStatusPoll() {
    if (statusTimer) { clearInterval(statusTimer); statusTimer = null; }
  }

  // ---------------------------------------------------------------- incoming samples
  window.onSamples = function (batch) {
    if (!batch || !batch.length) return;
    batch.forEach(ingestSample);
    requestRender();
  };

  function ingestSample(sample) {
    // Samples arrive in batches, so use the time each one was taken
    var taken = Date.parse(sample.time);
    if (isNaN(taken)) taken = Date.now();
    var now = state.logStartMs ? (taken - state.logStartMs) : 0;
    state.channels.forEach(function (c) {
      var v = sample[c.name];
      if (v === undefined || v === null) return;  // null: not supported by this ECU
      var buf = state.history[c.name];
      buf.push({ t: now, v: v });
      if (buf.length > HISTORY_MAX_POINTS) buf.shift();
      var cutoff = now - HISTORY_WINDOW_MS - 2000;
      while (buf.length && buf[0].t < cutoff) buf.shift();
    });
    ingestTableSample(sample);
  }

  // ---------------------------------------------------------------- render loop
  function requestRender() {
    if (state.pendingRender) return;
    state.pendingRender = true;
    requestAnimationFrame(function () {
      state.pendingRender = false;
      renderActivePage();
    });
  }

  function renderActivePage() {
    var active = document.querySelector('.page.show');
    if (!active) return;
    var page = active.getAttribute('data-page');
    if (page === 'live') { drawGraph(); updateTiles(); }
    else if (page === 'table') { renderTable(); }
  }

  // ---------------------------------------------------------------- channel picker + legend
  function buildChannelPicker() {
    var el = $('channelPicker');
    el.innerHTML = '';
    state.channels.forEach(function (c) {
      var label = document.createElement('label');
      var cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = state.selectedGraph.indexOf(c.name) !== -1;
      cb.addEventListener('change', function () {
        if (cb.checked) {
          if (state.selectedGraph.indexOf(c.name) === -1) {
            state.selectedGraph.push(c.name);
            if (!state.traceColorOf[c.name]) {
              state.traceColorOf[c.name] = PALETTE[state.selectedGraph.length % PALETTE.length];
            }
          }
        } else {
          state.selectedGraph = state.selectedGraph.filter(function (n) { return n !== c.name; });
        }
        buildLegend();
        requestRender();
      });
      label.appendChild(cb);
      label.appendChild(document.createTextNode(c.name));
      el.appendChild(label);
    });
    buildLegend();
  }

  function buildLegend() {
    var el = $('legend');
    el.innerHTML = state.selectedGraph.map(function (name) {
      var c = state.channelByName[name];
      var buf = state.history[name] || [];
      var last = buf.length ? buf[buf.length - 1].v : undefined;
      return '<span class="leg"><span class="sw" style="background:' + state.traceColorOf[name] + '"></span>' +
        esc(name) + ' ' + fmtVal(last) + ' ' + (c ? esc(c.unit) : '') + '</span>';
    }).join('');
  }

  // ---------------------------------------------------------------- graph
  var graphDesignHeight = null;
  function drawGraph() {
    var canvas = $('graph');
    if (graphDesignHeight === null) graphDesignHeight = parseInt(canvas.getAttribute('height'), 10);
    var w = canvas.clientWidth || 600;
    var h = graphDesignHeight;
    canvas.style.height = h + 'px';
    canvas.width = w * 2;
    canvas.height = h * 2;
    var ctx = canvas.getContext('2d');
    ctx.scale(2, 2);
    ctx.clearRect(0, 0, w, h);

    var padL = 8, padR = 8, padT = 10, padB = 8;
    var gw = w - padL - padR, gh = h - padT - padB;

    ctx.strokeStyle = '#232a35';
    ctx.lineWidth = 1;
    for (var gy = 0; gy <= 4; gy++) {
      var y = padT + gh * gy / 4;
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + gw, y); ctx.stroke();
    }

    if (!state.selectedGraph.length) {
      ctx.fillStyle = '#7c8698';
      ctx.font = '11px sans-serif';
      ctx.fillText('Select channels below to plot', padL + 8, padT + gh / 2);
      return;
    }

    var nowT = state.logStartMs ? (Date.now() - state.logStartMs) : 0;
    var minT = nowT - HISTORY_WINDOW_MS;

    state.selectedGraph.forEach(function (name) {
      var c = state.channelByName[name];
      if (!c) return;
      var buf = (state.history[name] || []).filter(function (p) { return p.t >= minT; });
      if (buf.length < 2) return;
      var range = channelRange(c), lo = range.lo, hi = range.hi;

      ctx.beginPath();
      buf.forEach(function (p, i) {
        var x = padL + gw * (p.t - minT) / HISTORY_WINDOW_MS;
        var norm = Math.max(0, Math.min(1, (p.v - lo) / (hi - lo)));
        var y = padT + gh * (1 - norm);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = state.traceColorOf[name] || '#4fa8e0';
      ctx.lineWidth = 1.6;
      ctx.stroke();

      var last = buf[buf.length - 1];
      var lastNorm = Math.max(0, Math.min(1, (last.v - lo) / (hi - lo)));
      var lastY = padT + gh * (1 - lastNorm);
      var lastX = padL + gw * (last.t - minT) / HISTORY_WINDOW_MS;
      ctx.fillStyle = state.traceColorOf[name] || '#4fa8e0';
      ctx.beginPath(); ctx.arc(lastX, lastY, 2.4, 0, Math.PI * 2); ctx.fill();
    });

    buildLegend();
  }

  // ---------------------------------------------------------------- tiles
  function buildTiles() {
    var el = $('tiles');
    el.innerHTML = state.channels.map(function (c) {
      return '<div class="tile" id="tile_' + cssId(c.name) + '">' +
        '<div class="l">' + esc(c.name) + '</div>' +
        '<div class="v">--<span>' + esc(c.unit) + '</span></div>' +
        '</div>';
    }).join('');
  }

  function updateTiles() {
    state.channels.forEach(function (c) {
      var buf = state.history[c.name];
      if (!buf || !buf.length) return;
      var v = buf[buf.length - 1].v;
      var tile = $('tile_' + cssId(c.name));
      if (!tile) return;
      var sev = '';
      if (c.warnMax !== undefined && c.warnMax !== null && v >= c.warnMax) sev = 'warn';
      tile.className = 'tile ' + sev;
      tile.querySelector('.v').innerHTML = fmtVal(v) + '<span>' + esc(c.unit) + '</span>';
    });
  }

  // ---------------------------------------------------------------- table view
  function buildAxisSelects() {
    ['axisX', 'axisY', 'axisZ'].forEach(function (id) {
      $(id).innerHTML = state.channels.map(function (c) {
        return '<option value="' + esc(c.name) + '">' + esc(c.name) + '</option>';
      }).join('');
    });
    if (state.channels.length > 2) {
      $('axisX').value = state.channels[0].name;
      $('axisY').value = state.channels[1].name;
      $('axisZ').value = state.channels[2].name;
    }
    resetTable();
  }

  ['axisX', 'axisY', 'axisZ'].forEach(function (id) {
    $(id).addEventListener('change', function () { resetTable(); requestRender(); });
  });

  function linspace(lo, hi, n) {
    var out = [];
    for (var i = 0; i < n; i++) { out.push(lo + (hi - lo) * i / (n - 1)); }
    return out;
  }

  function nearestIdx(axis, val) {
    var best = 0, bestD = Infinity;
    for (var i = 0; i < axis.length; i++) {
      var d = Math.abs(axis[i] - val);
      if (d < bestD) { bestD = d; best = i; }
    }
    return best;
  }

  function resetTable() {
    var xName = $('axisX').value, yName = $('axisY').value, zName = $('axisZ').value;
    var xc = state.channelByName[xName], yc = state.channelByName[yName];
    if (!xc || !yc) {
      state.table = { x: null, y: null, z: null, xBins: [], yBins: [], cells: null };
      return;
    }
    var xRange = channelRange(xc), yRange = channelRange(yc);
    var xBins = linspace(xRange.lo, xRange.hi, TABLE_BINS);
    var yBins = linspace(yRange.lo, yRange.hi, TABLE_BINS);
    var cells = [];
    for (var i = 0; i < xBins.length; i++) {
      var col = [];
      for (var j = 0; j < yBins.length; j++) { col.push({ sum: 0, count: 0 }); }
      cells.push(col);
    }
    state.table = { x: xName, y: yName, z: zName, xBins: xBins, yBins: yBins, cells: cells };
  }

  function ingestTableSample(sample) {
    var t = state.table;
    if (!t.cells) return;
    var xv = sample[t.x], yv = sample[t.y], zv = sample[t.z];
    if (![xv, yv, zv].every(Number.isFinite)) return;
    var xi = nearestIdx(t.xBins, xv);
    var yi = nearestIdx(t.yBins, yv);
    var cell = t.cells[xi][yi];
    cell.sum += zv;
    cell.count += 1;
  }

  function heatColor(v) {
    var av = Math.abs(v);
    if (av < 0.3) return { bg: '#173404', fg: '#639922' };
    if (av < 1) return { bg: '#412402', fg: '#EF9F27' };
    return { bg: '#501313', fg: '#F09595' };
  }

  function renderTable() {
    var t = state.table;
    var wrap = $('tableWrap');
    if (!t.cells) {
      wrap.innerHTML = '<div class="empty-note">Connect and select X / Y / Z channels to start binning live data.</div>';
      $('tableFillLabel').textContent = '0 / 0 cells filled';
      return;
    }
    var filled = 0, total = t.xBins.length * t.yBins.length;
    var html = '<table class="heat"><tr><th></th>';
    t.xBins.forEach(function (x) { html += '<th>' + fmtAxis(x) + '</th>'; });
    html += '</tr>';
    for (var j = t.yBins.length - 1; j >= 0; j--) {
      html += '<tr><th>' + fmtAxis(t.yBins[j]) + '</th>';
      for (var i = 0; i < t.xBins.length; i++) {
        var cell = t.cells[i][j];
        if (cell.count >= MIN_SAMPLES_PER_CELL) {
          filled++;
          var avg = cell.sum / cell.count;
          var col = heatColor(avg);
          html += '<td style="background:' + col.bg + ';color:' + col.fg + ';">' + fmtVal(avg) + '</td>';
        } else {
          html += '<td></td>';
        }
      }
      html += '</tr>';
    }
    html += '</table>';
    wrap.innerHTML = html;
    $('tableFillLabel').textContent = filled + ' / ' + total + ' cells filled';
  }

  $('clearTableBtn').addEventListener('click', function () { resetTable(); requestRender(); });

  // ---------------------------------------------------------------- init
  function init() {
    api().list_param_configs().then(function (files) {
      $('configSelect').innerHTML = files.map(function (f) {
        return '<option value="' + esc(f) + '">' + esc(f) + '</option>';
      }).join('');
    });
    window.addEventListener('resize', requestRender);
    setInterval(requestRender, 500);
  }

  if (window.pywebview) { init(); } else { window.addEventListener('pywebviewready', init); }
})();

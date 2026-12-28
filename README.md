# VW HSL Logger

A standalone Windows desktop app for live-logging VW/Audi Simos18-family ECU
data over the same ISO-TP/UDS connection [VW_Flash](https://github.com/bri3d/VW_Flash)
uses for flashing, with a MoTeC i2-style UI: live multi-channel graphs, live
value tiles, and a MoTeC-style binned table view with selectable X/Y/Z axes.

Ships as a single portable `.exe` — no installer, minimal dependencies.

## Status: foundation complete, hardware untested

The app runs end-to-end today in **Simulated** mode (synthetic data, no ECU
or interface hardware required) — this is how it's been built and verified
so far, entirely on macOS. It has **not yet been run against a real J2534
or USB-ISOTP interface or a real ECU**, and the Windows `.exe` has not yet
been built (PyInstaller doesn't cross-compile, so this needs to happen on
Windows). That's the next step.

### What works right now
- **Live tab**: scrolling multi-channel canvas graph with a channel
  checklist (pick which of the loaded CSV's channels to plot, each gets a
  color), plus a live-value tile grid for every enabled channel.
- **Table tab**: MoTeC-style binned table — pick X, Y, and a Z (cell value)
  channel from dropdowns; incoming samples are binned by nearest breakpoint
  on X/Y and averaged into cells live, with a heatmap color scale and a
  minimum-samples-per-cell threshold before a cell lights up.
- **Setup tab**: pick interface (Simulated / J2534 / USB-ISOTP), device
  path, parameter CSV, poll rate (fps), then Connect.
- **Backend**: `LoggerEngine` reproduces VW_Flash's `simos_hsl.py` protocol
  byte-for-byte (the `3E`/`HSL` bulk-read setup + poll sequence), decoding
  with the same Equation/assignment scaling, HP/TQ calc, and CSV log format
  — so log output stays compatible with any tooling built around
  `simos_hsl.py`'s CSVs.
- **Connections**: `backend/connections/` is vendored from VW_Flash
  (BSD-2-Clause, see `THIRD_PARTY_NOTICES.md`) — `J2534Connection` and
  `USBISOTPConnection` are wired in and should work as-is, but are
  untested against real hardware from this dev environment.

### Explicitly deferred (do not build unless asked)
- Additional workspace tabs beyond Live/Table/Setup.
- Math channels beyond the existing HP/TQ calc.
- Log-trigger-conditional recording (start/stop logging based on a PID
  expression) — `simos_hsl.py` has this; this app currently just logs
  continuously for the duration Start/Stop is toggled.
- Editable table-axis breakpoints (currently auto-generated evenly across
  each channel's CSV `ProgMin`/`ProgMax`, fixed at 12 bins).

## Project layout

```
app.py                    # pywebview entry point + JS-API bridge (Api class)
backend/
  connections/            # vendored from VW_Flash/lib/connections (BSD-2-Clause)
  logger_engine.py        # LoggerEngine: real ECU polling, ported from simos_hsl.py
  simulated_engine.py     # SimulatedEngine: synthetic data, no hardware needed
  constants.py
ui/
  index.html, app.js, style.css   # dark MoTeC-derived theme, matches the
                                    # user's other "SRE Tuner Tools" apps
configs/                   # parameter_3e_*.csv files (channel definitions)
logs/                      # CSV log output (gitignored)
build.spec                 # PyInstaller spec, see "Building the .exe" below
verify_backend.py          # headless backend sanity check (SimulatedEngine)
THIRD_PARTY_NOTICES.md     # BSD-2-Clause attribution for VW_Flash-derived code
```

## Setup (Windows)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`pythonnet` (commented out in `requirements.txt`) is needed on Windows for
pywebview's `edgechromium` (WebView2) backend — uncomment that line, or
just `pip install pythonnet` alongside the rest. WebView2 itself ships with
current Windows 10/11 by default, so it shouldn't need a separate install.

## Running in development

```bash
python app.py
```

On first launch, use the **Setup** tab, pick interface `Simulated (no
hardware)`, pick a parameter CSV (e.g. `parameters_3e_S50.csv`), and hit
Connect — this needs no hardware and is how the app has been tested so far.
For real hardware, pick `J2534` (needs the vendor's J2534 DLL — Tactrix
ships one — installed separately, same as VW_Flash itself) or `USBISOTP`
(needs a serial port / COM port, e.g. a Macchina A0).

`python verify_backend.py` runs a fast headless sanity check of the
backend + CSV output against `configs/parameters_3e_S50.csv`, no UI needed.

## Building the portable .exe

Must be built **on Windows** — PyInstaller does not cross-compile.

```bash
pip install pyinstaller
pyinstaller build.spec
```

Output: `dist/VW-HSL-Logger.exe`. It's a single-file build; `ui/` and the
default `configs/*.csv` are bundled inside it. On first run, the app
creates writable `configs/` and `logs/` folders **next to the .exe** and
seeds `configs/` from the bundled defaults — so the result stays a
genuinely portable "one exe + one folder beside it" app, and you can drop
your own parameter CSVs into that `configs/` folder without rebuilding.

This has been spec-validated (built successfully as a macOS binary from
this same spec, and the resource-path/first-run-seeding logic was
confirmed working) but **the actual Windows exe has not been produced or
tested yet** — that's the next thing to do once you're on Windows.

## Where the channel definitions come from

`configs/*.csv` are HSL-mode parameter definitions (channel name, ECU RAM
address, byte length, signedness, scaling equation, ProgMin/ProgMax, warn
thresholds) — one file per ECU calibration (`S50`, `O30`, `A05`, etc.).
These are calibration-specific: a CSV built for one Simos18 software
version's RAM layout will not read correct values from a different
calibration. `parameters_3e_*.csv` are for `3E`/HSL bulk-read mode (fast,
needs the ECU's application software to already contain a compatible
logging patch); `parameters_22.csv` is for the slower standard-UDS `22`
mode, which the app currently does not implement (see logger_engine.py's
docstring — only 3E/HSL is ported).

## License

[MIT](LICENSE): anyone can use, change and fork it. The parts taken from
VW_Flash (`backend/connections/`, `configs/`, and the protocol in
`backend/logger_engine.py`) stay under BSD-2-Clause, see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

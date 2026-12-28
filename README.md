# VW HSL Logger

A Windows desktop app that live-logs VW/Audi Simos18-family ECU data over the
same ISO-TP/UDS connection [VW_Flash](https://github.com/bri3d/VW_Flash) uses,
with live multi-channel graphs, value tiles and a binned table view.

It is one portable 32-bit `.exe`: no installer.

![Live tab in Simulated mode](docs/live.png)

> **Hardware status:** the v1.0 code is tested automatically against scripted ECU
> replies and a stand-in J2534 driver, but this release has not been verified on
> a real interface or car. Please [report](../../issues) what works and what does
> not, with your ECU software version, interface and `app.log`.

## Install

1. Download `VW-HSL-Logger.exe` from the [latest release](../../releases/latest).
2. Put it in its own folder and run it. It creates `configs/`, `logs/` and
   `app.log` beside itself. In a read-only folder it uses
   `%LOCALAPPDATA%\VW-HSL-Logger` instead.

The exe is not code-signed, so Windows SmartScreen may warn the first time.
`SHA256SUMS.txt` in the release lets you check the download.

**You need**
- Windows 10 or 11 with the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)
  (normally already installed).
- For real logging: an ECU whose software contains a compatible HSL logging
  patch, and one of these interfaces:
  - **J2534**, with the vendor's 32-bit driver. The default DLL path is Tactrix
    OpenPort 2.0; enter another path in Setup if yours differs.
  - **USB-ISOTP** (e.g. Macchina A0) on a serial port such as `COM5`.

## Use

1. **Setup** tab: pick the interface, the parameter config that matches your ECU
   software, and the poll rate, then **Connect**. `Simulated` needs no hardware.
2. **Start log**. Each run writes a CSV to `logs/`.
3. **Live** tab: choose which channels to plot; every channel has a value tile.
4. **Table** tab: pick X, Y and Z channels. Samples are averaged into the nearest
   cell, which lights up after two samples.

If no valid data arrives for 3 seconds, the status pill shows `no data` and
nothing is logged until it returns.

`parameters_22.csv` is first in the list, but it is for the slower standard-UDS
`22` mode, which is only usable with `Simulated` here. With real hardware,
choose a `parameters_3e_*.csv` file.

**Safety:** do not operate the app while driving. Have a passenger do it, or
review the log afterwards.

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
docstring — only 3E/HSL is ported). The shipped files are unmodified copies from
VW_Flash.

To add your own, put the CSV in the `configs/` folder beside the exe. Equations
may use arithmetic, comparisons, `a if b else c`, the names in the `Assign To`
column, and `abs`, `min`, `max`, `round`, `pow`, `int` and `float`.

## Development

Python 3.11 or newer. Simulated mode and the tests also run on macOS and Linux.

```bash
python -m pip install -r requirements-dev.txt
python app.py
python -m pytest
```

To build the exe, use **32-bit Python on Windows**. J2534 driver DLLs are 32-bit
and cannot be loaded by a 64-bit program.

```bash
python packaging/collect_licenses.py
python -m PyInstaller build.spec
```

GitHub Actions does this for every push, then runs the built exe through a short
Simulated log. Pushing a `v*` tag publishes the release.

```
app.py                 window and the functions the page can call
smoke_test.py          drives the built exe in CI (--smoke-test)
backend/
  logger_engine.py     ECU polling, decoding, CSV output (from simos_hsl.py)
  simulated_engine.py  synthetic data, no hardware needed
  equation.py          safe evaluator for the CSVs' Equation column
  connections/         J2534 and USB-ISOTP, from VW_Flash
ui/                    the page: plain HTML, CSS and JavaScript
configs/               parameter CSVs, one per ECU software version
tests/                 includes requests and rows recorded from the original code
```

Not included: `22` mode, maths channels beyond HP/TQ, log triggers, and editable
table breakpoints.

## License

[MIT](LICENSE): anyone can use, change and fork it. The parts taken from
VW_Flash (`backend/connections/`, `configs/`, and the protocol in
`backend/logger_engine.py`) stay under BSD-2-Clause, see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Not affiliated with or endorsed by Volkswagen, Audi, Tactrix or Macchina.

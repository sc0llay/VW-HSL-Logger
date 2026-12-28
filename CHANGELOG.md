# Changelog

## 1.1.0

**Added**
- Mode 22 logging on real ECUs, stock or patched, including the default
  `parameters_22.csv`. The requests and scaling match VW_Flash's.
- Channels the ECU does not support are left blank instead of showing 0, and do
  not stop the others from logging.
- 20 more parameter lists: mode 22 (including Mk8 and imperial) and HSL for A05,
  H6G, H85, LB6, O20, O30, S50 and V30.

**Changed**
- The mode is chosen from the config file, so there is nothing new to set.
- An update adds its new parameter files to an existing `configs/` folder. Files
  already there are never changed.
- If an ECU rejects HSL logging, the message suggests a mode 22 config.

## 1.0.0

The look, the ECU requests, the J2534 call order and the CSV log format are
unchanged from 0.9.0.

**Fixed**
- Unplugging the adapter or losing the ECU no longer logs the last values as if
  they were live. Logging pauses and the status shows `no data`.
- ECU error replies are no longer decoded as channel data.
- A late ECU reply no longer shifts every following sample by one.
- Quickly stopping and restarting a log cannot leave two logging loops running.
- A missing J2534 adapter is reported instead of showing "Connected".
- Knock channels (range 0 to -5) plot and bin correctly.
- `°C` and `°` display correctly on Windows, and CSVs saved by Excel load.
- A config made for `22` mode is refused before anything is sent to the ECU.
- A full disk stops the log with a message instead of silently.
- Negative values in signed 4-byte channels no longer drop the sample.
- Closing the window releases the interface.
- Graph points use the time each sample was taken.

**Security**
- Equations in parameter CSVs can no longer run code.
- Names in CSVs can no longer inject scripts into the page, and the page can only
  call the six functions it needs.

**Changed**
- `app.log` is limited to about 15 MB.
- The app works from a read-only folder, and says so if WebView2 is missing.
- Automated tests, pinned dependencies and a tested 32-bit Windows build.

## 0.9.0

- First public build.

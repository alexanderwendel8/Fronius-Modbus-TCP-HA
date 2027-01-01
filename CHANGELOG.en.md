[Deutsch](CHANGELOG.md) | **English**

# Changelog

## Unreleased

## 0.2.7

Back faster after a short connection outage, without ERROR packets in the log. Checked with the
prerelease 0.2.7b1 on a real Symo GEN24 8.0 (test system): during a nightly network outage on
2027-01-01 the values were back after 85 seconds (with 0.2.6 on the other system only after 6 minutes),
the new hint appeared in the log, and the "transaction_id … but got id" messages did not occur.

### Fixed

- If a response does not arrive, the connection is dropped and re-established with the next poll.
  Previously a late response ended up with the next request; pymodbus discarded it with "request ask
  for transaction_id=… but got id=…" plus the data packet as an ERROR in the log (seen on the GEN24).
- GEN24, Tauro and Verto: if the inverter does not respond, the log hint reads "Netzwerk oder Neustart
  des Wechselrichters?" ("network or inverter restart?") instead of "usual at night for Datamanager
  devices", and after three failed attempts it is checked every minute instead of every 5 minutes. A short
  outage previously lasted up to 6 minutes. Datamanager devices stay at 5 minutes.

### Documentation and development

- README: further tests with 0.2.6 on a real Symo GEN24 8.0 added – *Charge only* and the discharge
  limit in watts (grid charging at 3 kW up to the target state of charge via automation).
- Release workflows: GitHub Action `softprops/action-gh-release` updated to v3.1.1 (bug fixes).

## 0.2.6

More convenient battery control: ready-made battery modes, forced power and limits in watts. Plus an
important fix: battery settings ended on the GEN24 after the fallback time; the integration now keeps
them active. Checked via the prereleases 0.2.6b1–b2 on a real Symo GEN24 8.0 (test system): *Hold*,
*Forced charging*, *Forced discharging* and *Automatic* work, and a setting lasts longer than the fallback
time. *Charge only*, *Discharge only* and the limits in watts are checked by automated tests only.

### New

- **Battery mode** select (with "Allow control" and a battery): *Automatic*, *Charge only*,
  *Discharge only*, *Hold*, *Forced charging* and *Forced discharging* set the charge and discharge limits
  including their switches accordingly, following the examples in the Fronius manual. The mode shown is
  detected from the registers; limits set individually to something else appear as *Custom limits*.
- **Battery forced power** number (W) for the two forced modes; a change takes effect immediately while
  a forced mode is running.
- Charge and discharge limits also in watts: **Battery charge limit (power)** and
  **Battery discharge limit (power)**, converted via the storage rating `WChaMax`.

### Fixed

- The battery charge and discharge limits ended on the GEN24 after the fallback time (default 5 minutes)
  although Home Assistant was running: read requests do not extend the timer there, unlike described in
  the manual. Active settings are now rewritten after half the fallback time.

### Documentation and development

- README: battery mode, status changes in Solar.web and how the minimum reserve wakes a battery from
  standby (according to the Fronius manual).

## 0.2.5

Quieter log during the nightly shutdown, more reliable Smart Meter detection on the GEN24 and a new option for
reading the grid power quickly. Checked via the pre-releases 0.2.5b1–b2: meter detection on the real system, fast
reading and the slower polling of the switched-off Symo on the test system. The info level at a start without the
device is checked by automated tests only.

### New

- Option **Fast grid power** (in the **Configure** dialog, 1–60 s, default off): additionally reads only the
  Smart Meter's grid power at a short interval, e.g. for a battery control that follows feed-in and draw.
  The meter's *Power* entity then shows this value.

### Fixed

- The Smart Meter of a GEN24 was sometimes not detected during setup although the field was left empty
  (automatic search). The search no longer gives up when the inverter reports once that the meter did not
  respond (Modbus gateway error 10/11), but asks a second time.
- If the automatic search finds no meter during setup, a note is now written to the log and the
  integration keeps searching every 15 minutes during operation. A meter found is stored permanently. With
  0 in the field ("no Smart Meter") there is no search, as before; both cases are now stored separately.
  Applies to new setups and after **Reconfigure**.

### Improved

- Fewer error messages in the log when the inverter switches off in the evening (Datamanager devices such
  as the Symo): the message now says that this is usual at night, and after three failed attempts the
  integration polls only every 5 minutes until it responds again. Previously every poll added new
  pymodbus error messages.
- If the device merely does not respond (connection, timeout, gateway error 10/11), Home Assistant's
  "Error fetching …" message is now logged as info instead of ERROR, as the Home Assistant rule
  "log-when-unavailable" requires. If the device answers with an error, it stays an ERROR.
- If the inverter does not respond when Home Assistant starts, "Start mit der zuletzt erkannten
  Gerätestruktur" (start with the most recently detected device structure) is now also logged as info
  instead of a warning (error responses from the device remain a warning).

### Documentation and development

- Documentation: README with a section "Advantages at a glance"; status and storage control brought up to
  date with the tests on the real Symo GEN24 8.0 (until now it said GEN24, battery and Smart Meter had only
  been tested against simulations).
- Development: The update check (`update-check.yml`) now runs daily at 01:23 UTC (02:23 or 03:23 in Vienna) instead of weekly on Monday.

## 0.2.4

Control tested on the real Symo GEN24 8.0 and a bug found during the test fixed. The fix itself is checked by
automated tests, not yet on the test system.

### Fixed
- When **Allow control** was switched off, the number and switch entities of the control remained as "unavailable". They are now removed; the display sensors return as before.

### Documentation and development
- Development: GitHub Action `softprops/action-gh-release` to v3.1.0 (new outputs, stricter checks when uploading files – the workflows upload none), `ruff` to 0.17.8, `mypy` to 2.5.0. Test environment: `habluetooth` kept below 10 for now because the test plugin no longer runs with 10.x.
- Documentation: Control tested on the real Symo GEN24 8.0 (power limitation, feed-in off/on, discharge limit, minimum reserve) and added to "Tested devices".

## 0.2.3

Adapted to Home Assistant 2026.12 and tested on a real GEN24 for the first time: Symo GEN24 8.0 with battery and
Smart Meter TS 65A-3 under Home Assistant 2026.12.3, checked via the pre-releases 0.2.3b1–b2. Control has not been
tested on the GEN24.

### Home Assistant 2026.12
- After **Reconfigure**, Home Assistant 2026.12 reported "has an update listener and should use it for scheduling a reload" because the entry was reloaded twice. Changed options now reload via Home Assistant's own mechanism (`OptionsFlowWithReload`) instead of a custom listener.
- From 2026.12, `DeviceInfo` is an object instead of a dictionary; reading by key is deprecated and caused warnings in the log at every start (removal in 2027.12 according to Home Assistant). Device details are now passed in a way that works with all supported versions from 2026.2.

### Improved
- More robust Smart Meter search during setup: longer timeout per attempt (5 instead of 3 s) and a second attempt if the meter does not respond. On the real GEN24, the meter was not found automatically during the first setup.

### Documentation and development
- Documentation: Real Symo GEN24 8.0 with battery and Smart Meter under Home Assistant 2026.12.3 added to "Tested devices".
- Development: GitHub Action `softprops/action-gh-release` updated to v3.0.6 in the release and pre-release workflows (bug fixes and maintenance of the action), `ruff` in CI to 0.17.7.

## 0.2.2

More robust detection on the Datamanager, adjusted battery control for the Symo Hybrid and complete
Fronius documents. Checked on the test system (Symo 3.0-3-M behind a Datamanager 2.0, Home Assistant
2026.11) via the pre-release 0.2.2b1; the Symo Hybrid changes are tested against simulated devices only.

### Fixed
- On the Datamanager, the reported serial number can be a substitute value that changes during operation (according to the Fronius register map, always on the Symo Hybrid). Device and entities now keep the serial number from setup instead of being created twice after a change; a mismatch is logged as a warning. Existing entries do not change.

### Symo Hybrid
- The device does not support the fallback time for the charge and discharge limits. The integration no longer writes it there and notes once in the log that active limits remain until switched off. README extended, including the note that the limit values on the Datamanager show only Modbus settings.

### Documentation
- Both Fronius register archives are now complete in the repository, including the register maps of inverters behind the Datamanager (with model 124 for the Symo Hybrid) and of Smart Meters behind the Datamanager. New script `scripts/xlsx_to_csv.py` creates the CSV versions.
- Note on the origin and rights of the Fronius documents and the state texts taken from them; they are not covered by the project licence. New section "Licence" in the README.

## 0.2.1

Bug fixes and preparation for newer Home Assistant versions. Checked on the test system (Symo 3.0-3-M behind a
Datamanager 2.0, Home Assistant 2026.11) via the pre-releases 0.2.1b1–b4.

### Fixed
- Every restart or reload logged "Error fetching fronius_modbus_tcp data: … Request cancelled outside library" as an ERROR. When a running poll is cancelled, this is now treated as a cancellation rather than a connection error.
- The diagnostics download read the pymodbus version through a file operation in the event loop; Home Assistant reported this as "Detected blocking call". The version now comes directly from the module.
- The diagnostics download failed with an internal error while the entry was not loaded (e.g. device not reachable at startup). It now returns the state, the error message, the entry data and the most recently stored device structure.

### Prepared for newer Home Assistant versions
- Smart Meters are linked to the inverter via `via_device_id` instead of the deprecated `via_device` (Home Assistant removes it in 2027.8; from 2026.10 a warning appears in the log otherwise). Form schemas use `probatio` where Home Assistant ships it, otherwise `voluptuous` as before. Home Assistant 2026.2 remains supported; lint and type check now run against both versions.

### Documentation and development
- Documentation: English versions of the README (`README.en.md`) and the changelog (`CHANGELOG.en.md`). Both language versions are maintained in parallel; a test checks that they have the same structure.
- Development: New workflow `prerelease.yml` manually creates a pre-release (`vX.Y.Zb1`, `b2` …) from the current state of `main`, with the notes from "Unreleased". This allows changes to be tested via the Marketplace (switch **Pre-release** for the repository) without making a release.

## 0.2.0

More robust detection and polling, new settings and control options and much broader test coverage.
On the real device (Symo 3.0-3-M behind a Datamanager 2.0), only version 0.1.0 including control has been
tested so far; everything new in this release has been checked against simulated devices.

### Important when updating
- **Minimum version: Home Assistant 2026.2** (previously stated incorrectly as 2025.2; the code only ran from 2025.3).
  pymodbus from 3.11.2, which ships with Home Assistant 2026.2.
- With "Allow control" and a battery present, new number and switch entities replace the previous
  sensors Battery charge limit, discharge limit, minimum reserve and charging source.

### New
- **Change connection settings** (**Reconfigure** in the entry menu): adjust host, port and Modbus addresses
  without deleting the entry. A device with a different serial number is rejected.
- **Battery control** for devices with battery (model 124, only with "Allow control"): charge and
  discharge limit with switches, minimum reserve and charging from the grid. Invalid power windows are
  rejected before writing.
- **Several Smart Meters** per entry: enter additional meters (GEN24: 201–204, Datamanager: 241–244) with their
  Modbus addresses; each appears as a separate device.
- **Configurable polling interval** (options, 5–60 s, default 10 s). The fallback time for settings is at
  least three times the interval.
- **Network discovery** via DHCP (MAC prefix 00:03:AC): if the device answers via Modbus TCP with the
  default settings, the setup is suggested; a new IP address of a device that is already set up is
  taken over automatically.
- **Start without a reachable device:** The most recently detected device structure is stored. If the
  inverter does not respond when Home Assistant starts (e.g. at night), the entry is set up anyway;
  the entities are "unavailable" until the first response instead of missing entirely.
- **Extended diagnostics download:** options, pymodbus version, polling interval and the raw registers of all
  SunSpec models of the inverter and Smart Meters (Datamanager: also the Fronius registers). Host and
  serial numbers are removed.
- Icons for entities without a device class, e.g. status, power limit, feed-in, battery limits.
- A changed fallback time takes effect immediately on currently active settings (power limit, standby,
  battery limits) instead of only on the next write.

### More robust
- Optional sensors that have delivered a value before are no longer deleted when the value is temporarily
  missing at a later start. Name, entity ID and settings are kept.
- A Smart Meter that does not respond at startup is searched for again every 5 minutes; its sensors
  then appear without a manual reload. Outage and recovery during operation are logged once.
- Detection "Datamanager or GEN24": a temporary Modbus error no longer permanently misclassifies the device.
  The definite result is stored in the entry. If a device does not respond to the Fronius registers
  at all, the setup no longer fails.
- SunSpec models that are too short are skipped with a warning instead of aborting the whole poll.
  Incomplete Modbus responses count as read errors.
- Several inverters behind the same Datamanager share one Modbus connection; they are polled
  one after the other instead of in parallel (Fronius requirement).
- Power limit: reading the scale factor and writing the setting run as one atomic sequence.

### Fixed
- After **Reconfigure** or an address change, the Modbus connection to the old address stayed open.
- Error responses when writing now carry the Modbus exception code, as when reading.

### Tested
- Control on the real Symo 3.0-3-M (Datamanager 2.0) with version 0.1.0: power limitation and feed-in
  off/on.
- Simulated only: GEN24, battery control, several Smart Meters, DHCP discovery, start without a reachable device.

### Development
- Tests run with Python 3.13 (Home Assistant 2026.2, pymodbus 3.11.2) and Python 3.14 (current Home
  Assistant, pymodbus 3.13.1 and latest version); coverage of the integration code 100 %. The test simulator
  is a dedicated Modbus TCP server.
- CI: lint (`ruff`) and type check (`mypy`), checks also every night and before every release, faster
  runs, GitHub Actions updated to current versions and pinned to commit SHAs.
- Workflow `update-check.yml`: checks GitHub Actions, pinned Python packages and new Home Assistant
  releases weekly and opens issues labelled `aktualisierung` for outdated components.
- Issue templates for bug reports, device reports and feature requests; no `assert` and `type: ignore`
  left in the integration code.

## 0.1.0

First release of the Home Assistant integration for Fronius inverters via Modbus TCP (SunSpec).

### Devices
- **GEN24 / Tauro / Verto** (unit ID 1) and **Datamanager devices** (Symo, Primo, Galvo, Eco, Symo Hybrid …;
  unit ID = inverter number, 00 → 100)
- SunSpec models are detected at runtime (no fixed register addresses), float and int+SF
- Fronius Smart Meter (201–204 / 211–214) as a separate device, automatic search (unit ID 200 or 240)

### Measurements
- AC: power, energy, currents, voltages, frequency, apparent/reactive power, power factor
- PV: total power and current, power/current/voltage/energy per string
- Battery (GEN24 Plus, Verto Plus, Symo Hybrid): power, voltage, energy counters, state of charge,
  state, minimum reserve, charging source, capacity
- Datamanager: site power, energy today / this year / total
- Ratings (rated power, rated current …), precise total energy (64-bit), isolation resistance (GEN24)

### Status and errors
- Operating state, Fronius state, state code and state message in plain text (Datamanager)
- Binary sensor Error (GEN24 also Warning), active error classes and SunSpec events in plain text
- "Power low" / "DC low" during shutdown and start-up do not count as errors

### Control (optional, option "Allow control")
- Power limit (0–100 %) and on/off, feed-in (standby), fallback time
- Reset events (Datamanager)
- Every setting with a fallback time: if Home Assistant fails, the inverter returns to normal operation
  by itself

### Other
- Sensors only for values the device actually provides
- Detailed logging of setup errors, diagnostics export
- Texts in German and English
- Manufacturer documentation with summary under `docs/fronius/`

**Tested** with a Symo 3.0-3-M behind a Datamanager 2.0 and with simulated GEN24, Symo Hybrid and
Smart Meter devices. Control has not yet been tried on the real device.

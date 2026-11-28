# TCU Workbench

Local web GUI for running junkyard automatic transmissions standalone: bench-wiring diagrams,
repo/tool downloader, USB-CAN/K+DCAN/ENET/ESP32 detection, a live CAN bench simulator, and an
ESP32-S3 dual-CAN bridge firmware generator.

## Install & launch

Lives in `TCU-Workbench/` of the turbo-goggles monorepo, next to `ECU-Workbench/`.

```
git clone <this repo> ~/turbo-goggles
~/turbo-goggles/TCU-Workbench/Launch-TCU-Workbench.sh   # Windows: double-click TCU-Workbench\Launch-TCU-Workbench.bat
```

Or symlink/copy the folder to `~/TCU-Workbench` (`C:\TCU-Workbench`): everything is relative to it.

The launcher creates `.venv`, installs `requirements.txt` (re-installs when it changes), starts
`http://localhost:8081` (bound to 127.0.0.1 only) and opens the browser. Python 3.9+ required.
Env vars: `TCU_WORKBENCH_PORT`, `GITHUB_TOKEN` (avoids API rate limits), `ECU_WORKBENCH_URL`,
`TCU_WORKBENCH_NO_BROWSER=1`.

Runs standalone, or next to ECU-Workbench (port 8080): the dashboard detects `~/ECU-Workbench` or the sibling `../ECU-Workbench` folder and links to its
URL (default `http://localhost:8080`, editable). The two don't share any state.

## What's inside

| Page | Does |
|---|---|
| Repositories | Clones `ultimate-nag52-fw` and `ultimate_nag52` (PCB/schematics), sparse-clones opendbc and copies `bmw_e9x_e8x.dbc` / `gm_global_a_powertrain*.dbc` into `ZF-8HP/dbc` and `GM-6L80/dbc`, downloads latest PcmHammer + UniversalPatcher release assets into `GM-6L80/tools` (falls back to the github.com release page if the API rate-limits). Live progress. |
| Hardware | 3 s rescans: candleLight/gs_usb, SLCAN, PCAN, Kvaser, OBDLink, FTDI K+DCAN, ENET (169.254.x.x link), ESP32 native-USB / CP210x / CH34x boards, SocketCAN. |
| Wizards A/B/C | SVG connector diagrams (click a pin to edit; edits persist), checklists, flash/calibration guidance, launch into the CAN bench. Wizard C parses the real GPIO map per board revision from `board_config.cpp` and wraps `pio run [-t upload]`. |
| CAN Bench | python-can (virtual/slcan/gs_usb/socketcan/pcan/kvaser): periodic simulated ECU frames with live sliders; decodes GWS/EGS or GMLAN PRNDL frames. `virtual` + demo TCU works with no hardware. |
| Bridge Generator | Inputs (analog 0.5–4.5 V, tach pulse, digital, MCP2515 CAN, const) → torque model (8-point curve, scale, pedal gamma) → profile frames with counters and optional sum8/xor8/CRC8 checksums. Exports a PlatformIO project (zip + `esp32-can-bridge/<name>/`), build/upload from the UI. |
| DBC Browser | Browse the offline DBCs; check a built-in profile against a DBC. |
| EWS / ISN Unlock | ISO-TP/UDS read of identity + stored ISN from a bench module, ISN compare (pairing check), EEPROM-dump ISN alignment for an owned pair (with mandatory backup), and the three legitimate standalone routes. Demo EGS on the virtual bus needs no hardware. |
| Manual-Auth Tools | Path slots + checklist for WinKFP, E-Sys, PSdZData, SP-Daten, INPA/EDIABAS. |

## Data honesty, read this first

* **Pinouts for the 8HP 16-pin, GWS 10-pin and T43 16-pin are your supplied assignments**, shown with an
  *unverified* badge. The 722.6 13-pin pin numbers are left unassigned on purpose; assign them from WIS. The Ultimate-NAG52 v1.3 Rev B board connector *is* sourced (from its schematic).
* **CAN profiles are copied from opendbc**: the BMW one is the E8x/E9x PT-CAN DBC, not F-series 8HP;
  the GM one is Global-A, not 2007–14 HS-GMLAN. They're starting points. Capture your donor and edit
  `app/data/profiles/*.json`. Checksums default to *none*, because no algorithm is published for these frames.
* opendbc's BMW `EngineTorque` (0x0A8) scaling is internally inconsistent (12-bit × 0.03125 caps at ±64 Nm).
* Ultimate-NAG52 targets the classic ESP32 (`esp-wrover-kit`), not the ESP32-S3.
* PCM Hammer targets P01/P59-family PCMs, so confirm T43 support in whatever tool you use for the 6L80 TCM.
* **EWS / ISN:** the EWS page does diagnostics (read/compare ISN), aligns an EEPROM dump for a pair you own, and documents the standalone routes. It deliberately does **not** compute BMW's SecurityAccess seed→key, ship patched EWS-delete firmware, or program/clone keys — those are the theft-enabling parts. SecurityAccess sends a key you supply; it never derives one. Module diagnostic addresses and the ISN DID are placeholders marked unverified: set them from your car. Back up before writing anything to a module.

## Tests

```
.venv/bin/pip install pytest httpx && .venv/bin/python -m pytest -q
```
`tests/test_ews.py` checks ISO-TP multi-frame transport, UDS reads against a simulated ECU, and the ISN compare/align helpers;
`tests/test_canpack.py` checks the packer against cantools for every profile signal;
`tests/test_codegen_host.py` compiles the generated `config.h` + `can_pack.h` with g++ and checks the
frames match the Python encoder bit-for-bit.

# ECU-Workbench

Local bench & tuning workbench for **Bosch ME7.5 (VAG 1.8T)** and **Siemens MS43 (BMW M54)**, with one dark-mode dashboard on `http://localhost:8080`.

## Install

```bash
# Linux / macOS  (ME7Sum build needs: gcc make libgmp-dev)
ln -s "$PWD" ~/ECU-Workbench      # optional
./setup.sh
./workbench-ui/start-workbench.sh
```
```powershell
# Windows — copy/clone this folder to C:\ECU-Workbench, then:
powershell -ExecutionPolicy Bypass -File .\setup.ps1
workbench-ui\start-workbench.bat
```
The setup scripts are idempotent: re-run them to `git pull` every repo.

## Layout

```
ECU-Workbench/
├─ ME7.5/
│  ├─ tools/ME7Sum           nyetwurk/ME7Sum (built → tools/bin/me7sum)
│  ├─ tools/ecuxplot         nyetwurk/ecuxplot
│  ├─ firmware-hanicore/HaniCore   MartinHani/HaniCore (+ me7boot flasher CLI)
│  ├─ xdf-bins/              your ME7.5 XDFs + stock bins
│  └─ backups/               EEPROM/flash dumps, me7sum-corrected outputs
├─ MS43/
│  ├─ flasher/MS43X-Custom-Firmware   ms4x-net (MS43X001 bins/XDFs/asm)
│  ├─ flasher/ms4x_flasher            ms4x-net (changelog; installers via releases)
│  ├─ xdf-bins/ms43                   ms4x-net (MS430069 512K bins + XDFs v1.16)
│  └─ backups/
├─ workbench-ui/   FastAPI backend (server.py) + static SPA
├─ DOWNLOAD_LINKS.md   manual GUI installers
└─ setup.sh / setup.ps1
```
Cloned repos, backups and local config are git-ignored. Only the workbench itself is versioned.

## Dashboard

| Tab | What it does |
|---|---|
| Overview | Repo revisions, external tool paths (`config.json`), file browser, open-folder |
| COM / FTDI | Live port scan (2 s), FTDI/CH340/PL2303 detection by VID:PID, Linux latency-timer readout, driver + 1 ms latency instructions |
| ME7.5 Bench | Upload a bin → `me7sum` verify / fix (writes a new `*_csfixed_<ts>.bin` to `backups/`). 95040 / boot-mode / HaniCore me7boot command generator (port from the scanner, editable templates). Searchable T121 bench pinout with evidence + source per row, wiring diagram, 29F800 pin 24 boot procedure |
| MS43 Bench | 11-step MS430069 checklist (persists), launch TunerPro / MS4X Flasher, base-bin inventory, X60001/X60004 pinout table (editable, saved to `pinouts.local.json`) |
| M42B18 Calc | KRKTE + ReqFuel (displacement / cyl / cc/min / rated vs 3.0–4.0 bar / density / AFR) with the working shown; M42 ↔ 1.8T 60-2 + cam checklist |

The server binds to `127.0.0.1` only, and file APIs are confined to the workbench root.

## Accuracy notes — read before wiring

* **ME7.5 pinout** comes from HaniCore's pin descriptors (VERIFIED for cavities 1, 2, 43, 62) plus the VAG→Porsche terminal moves in its README (DERIVED for 3, 21, 121). Check against your part number's wiring diagram.
* **MS43 X60001/X60004 pin numbers are left blank on purpose.** They weren't verifiable when this was built. Fill them from the ms4x.net wiki or BMW ETM in the dashboard. Edited rows are tagged `USER`.
* **me7_95040 / 95040sum flags** are editable templates, not verified syntax. The HaniCore `me7boot` and `me7sum` commands are verified.

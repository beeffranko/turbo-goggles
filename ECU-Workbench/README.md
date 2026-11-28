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


## From bench to tuned: the flow

1. **⚙ Run / update setup** once. It downloads repos and tools, including C167BootTool for ME7 boot mode.
2. **COM / FTDI**: plug in the cable, confirm it's FTDI, set latency to 1 ms.
3. **Wizard A / B**: bench-wire the ECU (photos + pin markers), boot-mode pin for ME7.5.
4. **Flash → step 1: read the ECU.** This is mandatory. Writing stays locked until a full read is in `backups/`. Copy it off the PC too.
5. **Tune Profiles**: enter your parts → *Preview* → make a working copy → *Apply*. MS43 checksums are fixed automatically.
6. **Map Editor**: fine-tune any map. Watch the checksum status and press *Fix checksums* after edits.
7. **Flash → step 3**: ME7.5 writes over boot mode with full readback verify. MS43 prepares a flash-ready file, then you write it with MS4X Flasher.

The server refuses to write unless: an ECU read exists, the image is the right size, checksums are valid, and you typed `FLASH`.
Every read/write/prepare is logged with SHA-256 hashes in `flash-log.jsonl`.

## Checksums

| ECU | How | Verified against |
|---|---|---|
| MS43 (430069, MS43X001) | built-in: 3× CRC16 (boot/program/cal) + 2× additive32 monitor sums, ranges read from the image's own descriptors | all 23 stock bins (`tests/test_ms43_checksum.py`) |
| ME7.x | ME7Sum (open source) | ME7Sum's own test corpus |

MS43 parameters are credited to the MIT-licensed reference in KingAiCodeForge/tunerpro-xdf-bin-cli-map-editor (citing the ms4x.net wiki).
One file in the ms4x-net/ms43 repo (`E39_M54B25_EU4_LHD`) ships with a stale calibration CRC. The checker flags it, and Fix repairs exactly those 2 bytes.

## Flash

* **ME7.5:** boot-mode read / write / verify through HaniCore's `hanicore_me7boot.py` + EcuProg7/C167BootTool, output streamed live.
  Writes always do a full readback verify. Bosch images must pass ME7Sum. HaniCore release images are written as-is.
* **MS43:** MS4X Flasher does the K-line read and write, and checks checksums again. This app checks the image (size, OSID, all five checksums),
  confirms you picked your original ECU read, warns when the software ID changes (e.g. 430069 → 43X001 = full write), and saves a
  flash-ready copy with its SHA-256 to `MS43/flash-ready/`.
* **Not tested on hardware from here.** The flash paths were tested up to the point where the tool is started. Do your first
  read on the bench, and keep the backup before you ever write.

## Tests

`python workbench-ui/tests/test_xdf.py`, `test_profiles.py`, `test_ms43_checksum.py` (run from `ECU-Workbench/` after setup).

## One-click launch (GUI wizard app)

Double-click **`Launch-ECU-Workbench.sh`** (Linux/macOS) or **`Launch-ECU-Workbench.bat`** (Windows).
It creates a `.venv`, installs FastAPI/uvicorn/pyserial if missing, starts the server, and opens the browser.

The dashboard adds two **guided wizards** with on-screen SVG diagrams and live streaming consoles:

* **Wizard A — ME7.5 (1.8T → M42 standalone):** step-locked flow — (1) 121-pin + OBD2 wiring diagram, (2) opened-PCB boot-mode map (C167CR + 29F800BB TSOP-44, pin-24 highlight) with a 4-step hold/countdown timer, (3) 95040 read + a **transparent, byte-level immo-off patcher** that shows a full before/after diff and never writes without you reviewing it, (4) one-click ME7Sum checksum fix + M42B18 KRKTE quick calc.
* **Wizard B — MS43 (M54 standalone):** X60004/X60001 wiring diagram, backup/flash checklist, one-click MS4X Flasher / TunerPro launch, MS430069 + MS43X base-bin inventory.

Top-bar **⚙ Run / update setup** streams a live progress bar while it clones/updates every repo and tries the GitHub release binaries (ME7Sum .exe, MS43X, MS4X Flasher) — falling back to `DOWNLOAD_LINKS.md` when a host is blocked.

### Safety / honesty notes on the wizards
* The **immo-off patcher writes exactly the bytes you enter** and shows the diff. The pre-filled offsets (`0x12`, `0x22`) and the optional page-checksum method are **community starting points, not verified** — confirm the diff against a known-good immo-off dump for your exact DME/cluster before writing. A wrong edit bricks the EEPROM.
* `me7_95040` read/write command strings are **editable templates** (flags vary by build); run the tool with no args to confirm its syntax.
* MS43 pin numbers in Wizard B are the community values you supplied, shown for visual guidance and flagged **UNVERIFIED** — verify against the ms4x.net wiki / BMW ETM.



## Tune Profiles (parts → calculated map changes)

**Tune Profiles** tab: describe your hardware and the app works out the map changes.

* Engine, injectors (flow at rated pressure), fuel and rail pressure, flex fuel, load sensor (MAF / MAP / Alpha-N), MAP-sensor
  calibration, boost mode and overboost cut, rev-limiter type, launch control and rpm, gearbox (for the TCU side).
* **MS43X001** (standalone firmware) recipe sets `c_inj_flow`, `c_eng_disp`, fuel density/stoich, `c_conf_load`,
  the MAP-sensor table, boost config and overboost threshold, limiter mode, and launch config and rpm.
  **ME7** recipe calculates `KRKTE` (needs your own ME7 XDF).
* **Preview** lists every item: current value → new value as stored at the map's resolution, and the formula used.
  **Map** jumps to the item in the Map Editor. **Apply** writes to a working copy only, and saves a `.profile.json`
  record next to it.
* Parts library (`workbench-ui/partslib/parts.json`): every value cites its source (most are read from the MS43X base bins).
  Profiles save locally (`profiles/`, git-ignored) and export/import as JSON. Imported profiles are tagged with where they came from.
* Also: injector dead time from data-sheet points, soft/hard rev limiter per gear (MT/AT), and boost target per gear. Limits,
  launch rpm and overboost cut always round **down** to the map step.
* Tests: `python workbench-ui/tests/test_profiles.py`. A stock profile makes 0 byte changes on all 5 MS43X001 base bins.

## Built-in Map Editor (TunerPro replacement)

**Map Editor** tab: open any XDF + bin and browse, search, view and edit every table, constant and flag.
No TunerPro needed.

* Heat-mapped grid with real axis values, plus a line graph (one line per row)
* Multi-cell select (drag / Shift+click / Shift+arrows), with set / add / scale % / interpolate / revert to original
* Type-to-edit, undo, and highlighting of changed cells against the original stock bin
* **Diff**: compare two bins and list exactly which maps differ
* Stock bins are read-only. Edits go to a working copy in `ME7.5/backups` or `MS43/backups`
* Engine: `workbench-ui/xdf.py` (safe equation evaluator; no `eval`). Regression test: `python workbench-ui/tests/test_xdf.py`
  round-trips all 65,180 cells of the MS430069 and MS43X001 XDFs byte-for-byte.

**Checksums:** a live status is shown under every map: ✓ valid / ✗ invalid. **Fix checksums** repairs a working copy:
MS43 uses the built-in `ms43_checksum.py` (all five records), ME7 uses ME7Sum.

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

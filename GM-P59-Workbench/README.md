# GM P59 Workbench

A local web GUI on **http://localhost:8082** for GM **P59** 1 MB Blue/Green 80-pin PCMs (hardware/service 12586242 / 12589463 / 12576106, OS 12587603 & 12592618). It runs alongside ECU-Workbench (:8080) and TCU-Workbench (:8081).

## Start
Copy or clone this folder to `~/GM-P59-Workbench` or `C:\GM-P59-Workbench`, then double-click:
- **Windows:** `Launch-GM-P59-Workbench.bat`
- **Linux/macOS:** `Launch-GM-P59-Workbench.sh`

The launcher creates `.venv`, installs `fastapi`, `uvicorn`, `pyserial` and `python-multipart`, starts the server (it listens only on 127.0.0.1) and opens your browser. The first time you open the GUI, it runs **Fetch / Update Tools** for you.

Env vars: `WORKBENCH_PORT`, `GM_P59_NO_UPDATE=1`, `GM_P59_NO_BROWSER=1`, `GITHUB_TOKEN` (lifts the GitHub API rate limit).

## What it does
| Tab | |
|---|---|
| Dashboard | Repository/tool status. The live J1850 VPW adapter scan runs every 3 s: OBDLink SX/EX/MX+ and AllPro show as recommended, CH340/PL2303 ELM327 clones get a warning. |
| 1 · Wiring | Interactive SVGs for the bench harness (Blue C1 → OBD2), the DBW TAC module, pedal and throttle body, and the flex-fuel sensor (C1-56). Includes a checklist. |
| 2 · Read & Backup | Launches PCM Hammer with the detected port, adapter and baud rate. Drop the read here and it is validated, then stored in `backups/` with a `.sha256` file. |
| 3 · Standalone | Universal Patcher checklists: VATS delete, transmission segment swap or manual/standalone mode, 2-/3-bar speed density, and emissions/rear O2 DTCs. |
| 4 · IFR / MAP | IFR table (0–80 kPa vacuum) for a 58 psi returnless or 43.5 psi vacuum-referenced rail. Also MAP linear/offset from two sensor points, with copy and CSV export. |
| Harness Pinout | Searchable table of keep / optional / depin pins, editable in place. |
| Bin Validator | Requires exactly 1,048,576 bytes. It rejects 512 KB P01 images, blank or padded images and P01 OS IDs. It reads the OS ID (0x504), hardware number, VIN and calibration ID. |
| Tools & Files | Sets tool paths and links TunerPro RT. **Open in TunerPro** auto-matches the XDF to the bin's OS. |

## Folders
`tools/` (PcmHammer, UniversalPatcher), `xdf-os-patches/` (cloned XDF repos), `stock-bins/`, `backups/`. All four are gitignored.

## Notes
- PCM Hammer and Universal Patcher are Windows .NET programs. On Linux/macOS they are launched through `wine` (or `mono`) if one is installed.
- `LegacyNCE/PcmHammer` is tried first, then falls back to `LegacyNsfw/PcmHammer` (the actual upstream). `LegacyNCE/PCM-Hacking-XDFs` was not reachable when this was built and is skipped with a warning. `BoredTruckOwner/LS_Based_Engine_Repository` clones fine. It holds the 12587603 P59 XDF, a 1 MB checksum plugin for TunerPro, and about 50 stock P59 images, which appear as segment-swap donors.
- The bench, flex-fuel and C1 power pins come from the build brief. Engine-harness rows marked **FSM** have no pin number: take it from the GM wiring diagram for your model year and enter it in the table. MAP presets are typical values; confirm them against your sensor's datasheet.
- TunerPro arguments default to `{bin} {xdf}`. You can change this on the Tools tab.

## Tests
```
.venv/bin/python -m pip install -r app/requirements-dev.txt
.venv/bin/python -m pytest -q app/tests
```
The tests cover the validator (synthetic images plus the real library images when cloned), adapter classification, the API, and the downloader against a mocked GitHub API (release zip, zip-slip guard, repo fallback, missing repo).

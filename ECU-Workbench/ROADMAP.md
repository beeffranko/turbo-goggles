# Workbench roadmap — full tune suite (ECU + TCU)

Goal: one self-owned interface. Flash the controller, make it standalone, tune it from
**part profiles + calculators**, log, and repeat. Today that's ECU Workbench (ME7.5, MS43) and
TCU Workbench (NAG52 / 8HP / 6L80). Eventually it's one app.

## Status

| Area | Status | Verifiable without hardware? |
|---|---|---|
| Setup / downloader, cable scanner, wizards, photos | ✅ done | yes |
| Map Editor (TunerPro replacement) | ✅ done, 65k-cell round-trip test | yes |
| ME7 checksums | ✅ via ME7Sum → 🔜 own Python port | yes (ME7Sum test corpus) |
| MS43 checksums (3× CRC16 + 2× additive32) | ✅ verified on all 23 stock bins, auto-fix on apply | yes |
| Part profiles → calculators → map changes | ✅ MS43X001 (injectors, dead time, load/MAP, boost by gear, limits, launch) + ME7 KRKTE | yes |
| Flash: ME7.5 boot-mode R/W/verify, MS43 via MS4X Flasher | ✅ built with server-side gates; **first run on your bench** | **no — bench test** |
| Own K-line flasher (no MS4X/NefMoto), 95040 EEPROM | later, after bench reads are proven | **no — bench test** |
| Live data / logging | later | **no — bench test** |

## Part profiles (the tune flow)

1. **Vehicle/parts profile** (JSON): engine (displacement, cylinders), injectors (cc/min @ bar,
   dead-time table), fuel pressure, MAF/MAP sensor + housing diameter, turbo/boost target,
   trigger/cam setup, rev limit, gearbox (shared with TCU).
2. **Calculators** turn the profile into concrete edits: KRKTE / TVUB (ME7), injector constant +
   dead times (MS43), MAF scaling, rev limit, boost/load limits, etc. Each edit names the XDF
   item and new values.
3. **Preview → apply**: the edits show as a diff in the Map Editor, and are applied to a working
   copy only. Then checksum, then flash.
4. **Sources for base profiles**: built-in part library (injectors, sensors), HaniCore presets,
   MS43X configurations, and profiles you save or share. Anything imported from online records
   where it came from, and is never auto-applied.

## Keeping it up to date

* **The app**: the launchers run `git pull --ff-only` on every start. Skip with `ECU_WORKBENCH_NO_UPDATE=1`.
* **Community repos and tools** (ME7Sum, HaniCore, ms43, MS43X, flasher): ⚙ *Run / update setup*.
* **Your data** (backups, working copies, photos, markers, tool paths) is git-ignored and never touched by updates.

## Working alongside the TCU Workbench

* Both apps run side by side: ECU on :8080, TCU on :8081. Each shows a link to the other when it's running.
* Shared conventions (keep them aligned so the merge is mechanical):
  FastAPI + vanilla JS, no build step · bind 127.0.0.1 · `/api/status` health endpoint ·
  NDJSON streaming for long jobs · evidence badges (VERIFIED / DERIVED / UNVERIFIED) on every pinout ·
  user data git-ignored · stock files read-only, edits go to working copies.
* **Merge plan**: monorepo on `main` with `ECU-Workbench/` and `TCU-Workbench/`, then extract a
  shared `core/` (cable detection, downloader, job runner, photos, map editor), then one launcher
  with ECU and TCU as modules.

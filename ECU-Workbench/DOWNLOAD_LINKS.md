# Manual downloads (Windows GUI tools / licensed software)

These tools are closed-source, license-gated, or only published as forum attachments, so `setup.sh` / `setup.ps1` can't fetch them.
After you install one, put its path in the dashboard (**Overview → External tools**) or in `workbench-ui/config.json`.

| Tool | Used for | Where to get it | Notes |
|---|---|---|---|
| **TunerPro RT** | Editing bins with XDFs (ME7.5 + MS43) | https://www.tunerpro.net/download.htm | Free; registration is optional (donation). Default path `C:\Program Files (x86)\TunerPro RT\TunerPro.exe` |
| **NefMoto ME7 ECU Flasher** | ME7.5 K-line read/write (car or bench) | NefMoto forum, *Flashing and Chipping → NefMoto ECU Flasher* board: https://nefariousmotorsports.com/forum/ | Free, forum login needed for attachments. Needs FTDI KKL cable, latency 1 ms, COM ≤ 9 |
| **me7_95040** | ME7 95040 EEPROM read/write in boot mode | NefMoto forum — search “me7_95040” | Command templates in the dashboard are editable. Run `me7_95040.exe` with no args and match its flags |
| **95040sum / ME7 immo tools** | EEPROM checksum fix / immo-off on a 95040 dump | NefMoto forum — search “95040 immo off” | Always work on a copy of the EEPROM read |
| **ME7Logger** | ME7 logging (CSV → ECUxPlot) | http://nefariousmotorsports.com/forum/index.php/topic,837.0title,.html | |
| **ME7Sum (Windows exe)** | Checksum CLI | https://github.com/nyetlabs/ME7Sum/releases/latest | `setup.ps1` tries this automatically, then falls back to `build.cmd` (VS Build Tools) |
| **ECUxPlot (installer)** | Log plotting | https://github.com/nyetlabs/ecuxplot/releases/latest | The source is cloned into `ME7.5/tools/ecuxplot`; the installer is easier on Windows |
| **C167BootTool / ME7BootTool** | ME7 boot-mode full flash R/W | Installed by HaniCore: `ME7.5\firmware-hanicore\HaniCore\tools\flash\me7boot\install.ps1` | GPL-3.0; wrapped by `hanicore_me7boot.py` |
| **MS4X Flasher** | MS43 read/write over K-line | Releases: https://github.com/ms4x-net/ms4x_flasher/releases · Tools / license info: https://www.ms4x.net/index.php?title=Flashing_Tools | Needs a license file (stored in `C:\ProgramData\MS4x Flasher` or `/var/lib/ms4x-flasher`) |
| **FTDI VCP driver** | K+DCAN / KKL cables | https://ftdichip.com/drivers/vcp-drivers/ | Then set Latency Timer = 1 ms |
| **.NET runtime** | MS4X Flasher ≥ 1.5 | https://dotnet.microsoft.com/download/dotnet/9.0 | Usually bundled with the installer |

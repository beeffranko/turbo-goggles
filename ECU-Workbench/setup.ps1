# ECU-Workbench bootstrap for Windows (PowerShell). Idempotent — re-run to update.
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Tip: clone/copy this folder to C:\ECU-Workbench first.
$ErrorActionPreference = "Continue"
$Root = $PSScriptRoot; Set-Location $Root
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Error "Git for Windows is required: https://git-scm.com/download/win"; exit 1 }

$repos = @(
  @("https://github.com/nyetwurk/ME7Sum.git",                "ME7.5\tools\ME7Sum"),
  @("https://github.com/MartinHani/HaniCore.git",            "ME7.5\firmware-hanicore\HaniCore"),
  @("https://github.com/nyetwurk/ecuxplot.git",              "ME7.5\tools\ecuxplot"),
  @("https://github.com/ms4x-net/ms43.git",                  "MS43\xdf-bins\ms43"),
  @("https://github.com/ms4x-net/MS43X-Custom-Firmware.git", "MS43\flasher\MS43X-Custom-Firmware"),
  @("https://github.com/ms4x-net/ms4x_flasher.git",          "MS43\flasher\ms4x_flasher"),
  @("https://github.com/EcuProg7/C167BootTool.git",          "ME7.5\tools\C167BootTool")
)
"ME7.5\tools","ME7.5\firmware-hanicore","ME7.5\xdf-bins","ME7.5\backups","MS43\flasher","MS43\xdf-bins","MS43\backups" |
  ForEach-Object { New-Item -ItemType Directory -Force -Path $_ | Out-Null }

foreach ($r in $repos) {
  if (Test-Path "$($r[1])\.git") { Write-Host "[update] $($r[1])"; git -C $r[1] pull --ff-only -q }
  else { Write-Host "[clone ] $($r[0])"; git clone --depth 1 -q $r[0] $r[1] }
}

# ME7Sum Windows binary: latest GitHub release asset, else build.cmd (needs VS Build Tools)
$rel = "ME7.5\tools\ME7Sum-release"
if (-not (Test-Path $rel)) {
  try {
    $j = Invoke-RestMethod "https://api.github.com/repos/nyetlabs/ME7Sum/releases/latest" -Headers @{ "User-Agent" = "ecu-workbench" }
    $a = $j.assets | Where-Object { $_.name -match "win|\.zip|\.exe" } | Select-Object -First 1
    if ($a) {
      New-Item -ItemType Directory -Force $rel | Out-Null
      Invoke-WebRequest $a.browser_download_url -OutFile "$rel\$($a.name)"
      if ($a.name -like "*.zip") { Expand-Archive -Force "$rel\$($a.name)" $rel }
      Write-Host "  ME7Sum release $($j.tag_name) -> $rel"
    } else { Write-Host "  no ME7Sum release asset; trying build.cmd" }
  } catch { Write-Host "  GitHub API unreachable; trying build.cmd" }
}
if (-not (Get-ChildItem -Recurse -Filter me7sum.exe "ME7.5\tools" -ErrorAction SilentlyContinue)) {
  Push-Location "ME7.5\tools\ME7Sum"; cmd /c build.cmd; Pop-Location
}

if (Get-Command py -ErrorAction SilentlyContinue) { $py = "py" } else { $py = "python" }
& $py -m pip install -q -r workbench-ui\requirements.txt

Write-Host "`nVerification:"
foreach ($r in $repos) {
  $rev = git -C $r[1] rev-parse --short HEAD 2>$null
  if ($rev) { Write-Host ("  OK   {0,-40} {1}" -f $r[1], $rev) } else { Write-Host "  MISS $($r[1])" }
}
Write-Host "`nLaunch: workbench-ui\start-workbench.bat  ->  http://localhost:8080"

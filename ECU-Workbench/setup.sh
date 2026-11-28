#!/usr/bin/env bash
# ECU-Workbench bootstrap: clones all open-source repos, builds ME7Sum,
# installs the dashboard's Python deps. Idempotent — re-run to update.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

clone() { # url dest
  local url="$1" dest="$2"
  if [ -d "$dest/.git" ]; then
    echo "[update] $dest"; git -C "$dest" pull --ff-only -q || echo "  ! pull failed (local changes?)"
  else
    echo "[clone ] $url -> $dest"; mkdir -p "$(dirname "$dest")"
    git clone --depth 1 -q "$url" "$dest" || { echo "  ! clone failed: $url"; FAIL=1; }
  fi
}
FAIL=0
mkdir -p ME7.5/{tools,firmware-hanicore,xdf-bins,backups} MS43/{flasher,xdf-bins,backups}

clone https://github.com/nyetwurk/ME7Sum.git                ME7.5/tools/ME7Sum
clone https://github.com/MartinHani/HaniCore.git            ME7.5/firmware-hanicore/HaniCore
clone https://github.com/nyetwurk/ecuxplot.git              ME7.5/tools/ecuxplot
clone https://github.com/ms4x-net/ms43.git                  MS43/xdf-bins/ms43
clone https://github.com/ms4x-net/MS43X-Custom-Firmware.git MS43/flasher/MS43X-Custom-Firmware
clone https://github.com/ms4x-net/ms4x_flasher.git          MS43/flasher/ms4x_flasher
clone https://github.com/EcuProg7/C167BootTool.git          ME7.5/tools/C167BootTool

# --- ME7Sum: build from source (Linux/macOS; needs gcc, make, libgmp-dev).
#     Windows: build.cmd (MSVC, bundled MPIR) or the release .exe — see DOWNLOAD_LINKS.md
if command -v make >/dev/null && command -v gcc >/dev/null; then
  echo "[build ] ME7Sum"
  if ( cd ME7.5/tools/ME7Sum && make >build.log 2>&1 ); then
    BIN=$(ls ME7.5/tools/ME7Sum/build/*/bin/me7sum 2>/dev/null | head -1)
    mkdir -p ME7.5/tools/bin && ln -sf "$ROOT/$BIN" ME7.5/tools/bin/me7sum
    echo "  ok: ME7.5/tools/bin/me7sum -> $BIN"
  else
    echo "  ! build failed (missing libgmp-dev? sudo apt install libgmp-dev) — see ME7.5/tools/ME7Sum/build.log"
  fi
else
  echo "  ! gcc/make missing — skipping ME7Sum build"
fi

# --- ME7Sum release binary (Windows zip), if the GitHub API is reachable
REL_DIR=ME7.5/tools/ME7Sum-release
if command -v curl >/dev/null && [ ! -d "$REL_DIR" ]; then
  URL=$(curl -fsSL https://api.github.com/repos/nyetlabs/ME7Sum/releases/latest 2>/dev/null \
        | grep -o '"browser_download_url": *"[^"]*"' | head -1 | cut -d'"' -f4)
  if [ -n "${URL:-}" ]; then
    mkdir -p "$REL_DIR" && echo "[fetch ] $URL" && curl -fsSL -o "$REL_DIR/$(basename "$URL")" "$URL" \
      && (cd "$REL_DIR" && { unzip -oq ./*.zip 2>/dev/null || true; })
  else
    echo "  (no ME7Sum GitHub release asset found — using source build)"
  fi
fi

# --- Dashboard deps
PY=$(command -v python3 || command -v python)
if [ -n "$PY" ]; then
  echo "[pip   ] workbench-ui requirements"
  "$PY" -m pip install -q -r workbench-ui/requirements.txt 2>/dev/null \
    || "$PY" -m pip install -q --user -r workbench-ui/requirements.txt \
    || "$PY" -m pip install -q --break-system-packages -r workbench-ui/requirements.txt
fi

echo; echo "Verification:"
for d in ME7.5/tools/ME7Sum ME7.5/firmware-hanicore/HaniCore ME7.5/tools/ecuxplot \
         MS43/xdf-bins/ms43 MS43/flasher/MS43X-Custom-Firmware MS43/flasher/ms4x_flasher ME7.5/tools/C167BootTool; do
  if git -C "$d" rev-parse --short HEAD >/dev/null 2>&1; then
    printf "  OK   %-40s %s  (%s files)\n" "$d" "$(git -C "$d" rev-parse --short HEAD)" "$(git -C "$d" ls-files | wc -l)"
  else printf "  MISS %s\n" "$d"; FAIL=1; fi
done
echo; echo "Launch: ./workbench-ui/start-workbench.sh  ->  http://localhost:8080"
exit $FAIL

# Installation Guide

Full step-by-step install for LuminAI on Ubuntu (native or WSL2). Tested on
Ubuntu 24.04 (GCC 13) and Ubuntu 26.04 (GCC 15). Both work with the
instructions below; GCC 15 needs the extra compile flags noted in Phase 4.

Total time: roughly 45 to 60 minutes, dominated by the Radiance build.

---

## Phase 1: System prerequisites

```bash
sudo apt update && sudo apt upgrade -y

sudo apt install -y \
  python3-full python3-pip python3-venv \
  build-essential cmake git perl \
  libgl-dev libglu1-mesa-dev libx11-dev libtiff-dev \
  unzip curl
```

Verify GCC version:

```bash
gcc --version
```

If GCC is 13 or 14: standard build. If GCC is 15+: the flags in Phase 4
handle the C99-strict changes automatically.

---

## Phase 2: Python virtual environment

```bash
python3 -m venv ~/luminai_venv
source ~/luminai_venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python -c "import flask, flask_socketio, anthropic, PIL, reportlab; print('all good')"
```

You should see `all good`. Keep the venv active for the rest of the install.

---

## Phase 3: Build Radiance from source

Radiance 6.0.2 (`rad6R0P2`) is required. It has several files that do not
compile cleanly under modern GCC or against modern GLU. The recipe below
applies the known workarounds up front so the build succeeds on the first
try.

### Step 3a: Clone

```bash
cd /tmp
rm -rf Radiance
git clone https://github.com/LBNL-ETA/Radiance.git
cd Radiance
git checkout rad6R0P2
```

### Step 3b: Excise the `rgl` OpenGL preview library

`rgl` will not compile against modern GLU headers, and it is only used by
interactive OpenGL preview tools (`rad`, `glrad`, `objview`) that are not
needed for headless daylighting. Comment out the `add_library(rgl ...)` block:

```bash
sed -i '127,134 s/^/# /' src/common/CMakeLists.txt
```

Verify:

```bash
sed -n '125,138p' src/common/CMakeLists.txt
```

Lines 127 to 134 should all start with `# `.

### Step 3c: Configure

```bash
mkdir build && cd build

cmake .. \
  -DCMAKE_INSTALL_PREFIX=/usr/local/radiance \
  -DBUILD_HEADLESS=ON \
  -DCMAKE_C_FLAGS="-std=gnu11 -Wno-error -w -fcommon" \
  -DCMAKE_CXX_FLAGS="-fpermissive -Wno-error -w"
```

The flags:
- `-std=gnu11` accepts both K&R-style and C99-style loop declarations
- `-fcommon` restores the pre-GCC 10 default for tentative global definitions
- `-Wno-error -w` suppresses warnings that newer GCC promotes to errors
- `-fpermissive` allows the C++ bits through

### Step 3d: Build

```bash
make -k -j$(nproc)
```

The `-k` flag keeps make going past known non-critical failures:
- `genssky` and `gensdaymtx` (spectral sky tools) — not used by LuminAI
- `genglaze` — glass-glazing generator, not used
- `normtiff` — TIFF utility, not used

If any of the 18 required tools listed in `README.md` are missing after the
first pass, rerun make with targeted tool names, for example:

```bash
make -k -j$(nproc) evalglare rfluxmtx rmtxop rcollate
```

### Step 3e: Verify the 18 core tools built

```bash
for tool in rpict rtrace oconv gensky ra_ppm pcond evalglare getinfo \
            pcomb pcompos falsecolor rfluxmtx dctimestep rmtxop rcollate \
            epw2wea gendaymtx pfilt; do
  [ -f /tmp/Radiance/build/bin/$tool ] && echo "OK $tool" || echo "MISSING $tool"
done
```

You want 18 OK lines and zero MISSING.

### Step 3f: Install

```bash
sudo mkdir -p /usr/local/radiance/bin /usr/local/radiance/lib
sudo cp /tmp/Radiance/build/bin/* /usr/local/radiance/bin/
sudo cp -r /tmp/Radiance/build/lib/* /usr/local/radiance/lib/ 2>/dev/null
sudo chmod +x /usr/local/radiance/bin/*
```

### Step 3g: PATH and RAYPATH

```bash
echo 'export PATH="/usr/local/radiance/bin:$PATH"' >> ~/.bashrc
echo 'export RAYPATH="/usr/local/radiance/lib:."' >> ~/.bashrc
source ~/.bashrc
```

Verify:

```bash
which rpict         # /usr/local/radiance/bin/rpict
rpict -version      # RADIANCE 6.0.2 ...
```

---

## Phase 4: Anthropic API key

Get one at https://console.anthropic.com (Settings → API Keys → Create Key).

```bash
echo 'export ANTHROPIC_API_KEY="sk-ant-api03-your-key-here"' >> ~/.bashrc
source ~/.bashrc
echo $ANTHROPIC_API_KEY | head -c 20   # should print sk-ant-api03-...
```

The API is pay-as-you-go, separate from any Claude.ai subscription. Vision
calls (sketch parsing) cost more than text calls; budget accordingly.

---

## Phase 5: Launch

```bash
source ~/luminai_venv/bin/activate
cd /path/to/luminai_complex
python app.py
```

Open http://localhost:5001 in your browser.

Stop with `Ctrl+C`.

### Optional: launcher alias

```bash
echo 'alias luminai="source ~/luminai_venv/bin/activate && cd ~/projects/luminai_complex && python app.py"' >> ~/.bashrc
source ~/.bashrc
```

Then type `luminai` in any terminal to launch.

---

## Troubleshooting

**`gluTessCallback` error during Radiance build**
The `rgl` excision in Step 3b was skipped or applied to the wrong lines.
Re-check `src/common/CMakeLists.txt` lines 127–134.

**`atmos.c: 'for' loop initial declarations` error**
Rebuild with `-std=gnu11` (not `gnu89`) in `CMAKE_C_FLAGS`.

**Only 14–15 of 18 tools built**
`normtiff` (in `src/px/`) is failing in parallel and blocking downstream
`src/util/` targets. Run `make -k -j$(nproc) evalglare rfluxmtx rmtxop
rcollate` to build them directly.

**`ANTHROPIC_API_KEY` not found at runtime**
The env var was not exported in the same shell you ran `python app.py`
from. Rerun `source ~/.bashrc` or explicitly `export
ANTHROPIC_API_KEY="..."` before launching.

**Address already in use (port 5001)**
Another process is bound to 5001. Find it with `sudo lsof -i :5001` or
run on a different port: `PORT=5002 python app.py`.

**Simulation outputs missing / empty**
Confirm PATH includes `/usr/local/radiance/bin` in the same shell you
launched `python app.py`. If Radiance tools are not on PATH, the pipeline
silently produces empty output.

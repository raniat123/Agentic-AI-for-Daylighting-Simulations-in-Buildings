# LuminAI

**Agentic AI Daylighting Simulation Dashboard**

LuminAI is an open-source research tool that lets architects, engineers, and
building science students run full Radiance daylighting simulations from
natural-language descriptions, hand-drawn sketches, or CAD screenshots.
Claude (Anthropic) parses the input into Radiance geometry, and a Flask +
SocketIO dashboard drives point-in-time and annual daylight metrics
(sDA, ASE, DA, cDA, UDI) plus glare analysis (DGP, DGI, UGR, VCP, CGI, Lveil).

Developed at the **AI for High-Performance Buildings Lab, Prairie View A&M
University** by Rania Labib, PhD.

---

## Features

**Geometry engine (any shape, not just rectangles)**
- Rectangles, L-shapes, U-shapes, T-shapes, circles (as N-gons), hexagons,
  trapezoids, and arbitrary polygons from vertex lists.
- Automatic wall decomposition with window openings on any wall segment.
- Point-in-polygon sensor grids using ray casting.

**Three input modes**
- Text description (natural language)
- Sketch or image upload (Claude vision parses floor plans, CAD screenshots,
  hand-drawn sketches, 3D model images)
- Sketch + user notes (override / correct AI parsing)

**Full daylighting pipeline**
- `rpict` for perspective and fisheye rendering
- `rtrace` for point-in-time illuminance grids
- `falsecolor` for luminance false-color images
- `evalglare` for full glare metrics
- Two-phase daylight coefficient annual simulation
  (`epw2wea` → `gendaymtx` → `rfluxmtx` → `dctimestep`)
  producing real sDA / ASE / DA / cDA / UDI

**Interactive dashboard (7 tabs)**
- Room Input · Simulation Setup · File Generation · Run Simulation ·
  Results · Glare · Chat
- Custom camera tool: click floor plan to place, drag to aim
- PDF reports with all metrics, compliance summary, and rendered images

---

## Requirements

- **OS**: Ubuntu 22.04 or later, or WSL2 on Windows (Ubuntu 24.04 / 26.04
  tested)
- **Radiance**: 6.0.2 (`rad6R0P2`), built from source with the 18 core tools
  listed below
- **Python**: 3.10+ (3.14 tested)
- **Anthropic API key** (set via `ANTHROPIC_API_KEY` env var)

### Required Radiance tools (18)

```
rpict     rtrace    oconv     gensky    ra_ppm    pcond
evalglare getinfo   pcomb     pcompos   falsecolor rfluxmtx
dctimestep rmtxop   rcollate  epw2wea   gendaymtx pfilt
```

---

## Installation

Full step-by-step build instructions (including GCC 15 workarounds and known
build stragglers) are in **[INSTALL.md](INSTALL.md)**.

Short version:

```bash
# 1. System deps
sudo apt install -y python3-full python3-pip python3-venv \
  build-essential cmake git perl libgl-dev libglu1-mesa-dev \
  libx11-dev libtiff-dev

# 2. Python env
python3 -m venv ~/luminai_venv
source ~/luminai_venv/bin/activate
pip install -r requirements.txt

# 3. Radiance (see INSTALL.md for GCC 15 workarounds)
# ... build Radiance 6.0.2 from source ...

# 4. Set API key
export ANTHROPIC_API_KEY="sk-ant-api03-..."

# 5. Run
python app.py
# open http://localhost:5001
```

---

## Configuration

Environment variables:

| Variable            | Required | Description                                    |
|---------------------|----------|------------------------------------------------|
| `ANTHROPIC_API_KEY` | yes      | Anthropic API key (get one at console.anthropic.com) |
| `SECRET_KEY`        | no       | Flask session secret. If unset, a random one is generated per launch. Set explicitly if deploying. |
| `PORT`              | no       | Port to bind (default 5001)                    |

---

## Usage

1. Launch `python app.py` and open `http://localhost:5001`
2. **Room Input tab**: type a description, upload a sketch, or both
3. Click **Parse with Claude** — geometry appears in the polygon viewer
4. **Simulation Setup tab**: adjust resolution, ambient bounces, sky type
5. **File Generation tab**: Claude generates and validates Radiance files
6. **Run Simulation tab**: click **Full Pipeline**, upload an EPW for annual
   metrics
7. **Results tab**: view images, illuminance maps, DA maps, metrics, and
   download PDF report
8. **Chat tab**: ask Claude free-form questions about your results

---

## Project structure

```
luminai_complex/
├── app.py              # Flask backend, geometry engine, all routes
├── requirements.txt    # Python dependencies
├── static/
│   ├── css/style.css   # Dark navy + amber theme
│   └── js/app.js       # Dashboard logic (7 tabs, polygon viewer, camera tool)
├── templates/
│   └── index.html      # Dashboard shell
├── projects/           # Auto-created, per-project simulation outputs
├── uploads/            # Auto-created, uploaded sketches
├── README.md
├── INSTALL.md          # Full Radiance + system install guide
├── LICENSE             # MIT
├── CONTRIBUTING.md
└── .gitignore
```

`projects/` and `uploads/` are created at first run and gitignored.

---

## Citation

If you use LuminAI in academic work, please cite:

```bibtex
@software{labib2026luminai,
  author = {Labib, Rania},
  title  = {LuminAI: Agentic AI Daylighting Simulation Dashboard},
  year   = {2026},
  url    = {https://github.com/YOUR-USERNAME/luminai},
  institution = {AI for High-Performance Buildings Lab,
                 Prairie View A\&M University}
}
```

---

## License

MIT License. See [LICENSE](LICENSE) for details.

## Acknowledgments

- Radiance is developed by Lawrence Berkeley National Laboratory
- Claude is developed by Anthropic
- Development supported by the AI+HPB Lab at PVAMU

## Contact

Rania Labib, PhD, Associate Professor, School of Architecture
Prairie View A&M University
Email: ralabib@pvamu.edu

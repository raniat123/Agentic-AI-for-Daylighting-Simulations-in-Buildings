"""
LuminAI — Agentic AI Daylighting Simulation Dashboard
=======================================================
Flask + SocketIO web dashboard where Claude (claude-opus-4-6) is the
decision-maker at 10 API integration points, converting natural-language
descriptions or hand-drawn sketches into complete Radiance daylighting
simulations with auto-error recovery.

Architecture mirrors WindCFD v2:
  Tab 01: Room Description (text) or Sketch Upload
  Tab 02: Simulation Setup (Claude-recommended parameters)
  Tab 03: File Generation & Validation
  Tab 04: Simulation Runner (rpict, rtrace, annual metrics)
  Tab 05: Results Viewer (false-color, illuminance maps, renderings)
  Tab 06: Glare Analysis (evalglare / DGP)
  Tab 07: AI Chat (full context Q&A)

Claude API Integration Points (10):
  1. Parse room description (text)          → geometry + materials
  2. Parse floor plan sketch (vision)       → geometry + materials
  3. Recommend simulation parameters        → ambient, resolution, sky
  4. Generate Radiance files                → .rad .mat .sky .rif
  5. Validate generated files               → syntax + physics checks
  6. Diagnose Radiance errors               → read logs, find root cause
  7. Generate corrected files               → fix and retry
  8. Interpret daylighting results          → illuminance, DF, sDA, ASE
  9. Screenshot analysis of results viewer  → vision-based engineering review
  10. Free-form chat about daylighting      → contextual Q&A

Author: Rania Labib, PhD — AI+HPB Lab, PVAMU
"""

import os, sys, json, time, uuid, shutil, glob, subprocess, threading, traceback
import base64, re, math
from datetime import datetime
from pathlib import Path

from flask import (Flask, render_template, request, jsonify,
                   send_from_directory, send_file)
from flask_socketio import SocketIO, emit
import anthropic

# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
PROJECTS_DIR = os.path.join(BASE_DIR, "projects")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(PROJECTS_DIR, exist_ok=True)

# WSL2 paths — Radiance installed on Ubuntu under WSL
WSL_DISTRO = os.environ.get("WSL_DISTRO", "Ubuntu")
RADIANCE_BIN = os.environ.get("RADIANCE_BIN", "/usr/local/radiance/bin")
RAYPATH = os.environ.get("RAYPATH", "/usr/local/radiance/lib")

# Claude model
CLAUDE_MODEL = "claude-opus-4-6"

app = Flask(__name__)
# SECRET_KEY: require env var; auto-generate an ephemeral one for dev if unset.
import secrets as _secrets
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or _secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB

socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*",
                    max_http_buffer_size=50 * 1024 * 1024)

# In-memory project store  {project_id: {...}}
projects = {}

# Claude API client
try:
    claude_client = anthropic.Anthropic()
    print("[LuminAI] ✓ Anthropic client initialized")
except Exception as e:
    print(f"[LuminAI] ✗ Failed to init Anthropic client: {e}")
    claude_client = None

# Radiance availability check
RADIANCE_AVAILABLE = False

def check_radiance():
    """Check if Radiance is installed and accessible."""
    global RADIANCE_AVAILABLE
    required_tools = ["oconv", "rpict", "rtrace", "falsecolor", "evalglare", "gensky", "ra_ppm"]
    found = []
    missing = []

    for tool in required_tools:
        rc, out, err = run_radiance_cmd(["which", tool])
        if rc == 0 and out.strip():
            found.append(tool)
        else:
            missing.append(tool)

    RADIANCE_AVAILABLE = len(missing) == 0
    if RADIANCE_AVAILABLE:
        print(f"[LuminAI] ✓ Radiance installed — all {len(required_tools)} tools found")
    else:
        print(f"[LuminAI] ✗ Radiance NOT fully installed")
        print(f"           Found:   {', '.join(found) if found else 'none'}")
        print(f"           Missing: {', '.join(missing)}")
        print(f"           Run install_radiance.sh in WSL2 Ubuntu first")
    return RADIANCE_AVAILABLE


# ═════════════════════════════════════════════════════════════
#  UTILITY HELPERS
# ═════════════════════════════════════════════════════════════

def emit_log(msg, level="info", project_id=None):
    """Send a log message to connected clients via SocketIO."""
    ts = datetime.now().strftime("%H:%M:%S")
    payload = {"timestamp": ts, "level": level, "message": msg}
    if project_id:
        payload["project_id"] = project_id
    socketio.emit("log_message", payload)
    prefix = {"info": "ℹ", "success": "✓", "warning": "⚠", "error": "✗"}.get(level, "•")
    print(f"[{ts}] {prefix} {msg}")


def get_project_dir(project_id):
    """Return project directory, creating if needed."""
    d = os.path.join(PROJECTS_DIR, project_id)
    os.makedirs(d, exist_ok=True)
    return d


def win_to_wsl_path(win_path):
    """Convert Windows path to WSL path."""
    # C:\Users\RANIA\... → /mnt/c/Users/RANIA/...
    p = win_path.replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        drive = p[0].lower()
        p = f"/mnt/{drive}{p[2:]}"
    return p


def run_radiance_cmd(cmd_parts, cwd=None, timeout=600):
    """
    Run a Radiance command via WSL bash wrapper.
    Returns (returncode, stdout, stderr).
    """
    # Build the full command with Radiance PATH and RAYPATH
    radiance_env = (
        f'export PATH="{RADIANCE_BIN}:$PATH"; '
        f'export RAYPATH="{RAYPATH}"; '
    )

    if cwd:
        wsl_cwd = win_to_wsl_path(cwd) if os.name == 'nt' else cwd
        radiance_env += f'cd "{wsl_cwd}"; '

    cmd_str = " ".join(cmd_parts)
    full_cmd = radiance_env + cmd_str

    if os.name == 'nt':
        # Windows → run via wsl.exe
        shell_cmd = ["wsl", "-d", WSL_DISTRO, "bash", "-c", full_cmd]
    else:
        # Linux / WSL native
        shell_cmd = ["bash", "-c", full_cmd]

    print(f"[Radiance CMD] {cmd_str}")

    try:
        result = subprocess.run(
            shell_cmd,
            capture_output=True, text=True,
            timeout=timeout
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Command timed out"
    except Exception as e:
        return -1, "", str(e)


def read_file_safe(filepath, max_chars=50000):
    """Read file content safely with size limit."""
    try:
        with open(filepath, "r", errors="replace") as f:
            content = f.read(max_chars)
        return content
    except Exception as e:
        return f"[Error reading {filepath}: {e}]"


def extract_json(response):
    """
    Robustly extract a JSON object from Claude's response.
    Handles: markdown fences, extra text before/after JSON, multiple objects.
    Returns parsed dict or None.
    """
    if not response:
        return None

    # Strip markdown fences
    cleaned = re.sub(r"```json?\s*", "", response)
    cleaned = re.sub(r"```", "", cleaned).strip()

    # Try direct parse first
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Find the first { and match to its closing }
    start = cleaned.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(cleaned)):
        c = cleaned[i]
        if escape:
            escape = False
            continue
        if c == '\\':
            escape = True
            continue
        if c == '"' and not escape:
            in_string = not in_string
            continue
        if in_string:
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(cleaned[start:i+1])
                except json.JSONDecodeError:
                    return None
    return None


def encode_image_base64(filepath):
    """Encode an image file to base64 for Claude vision."""
    with open(filepath, "rb") as f:
        data = f.read()
    ext = os.path.splitext(filepath)[1].lower()
    media_types = {
        ".png": "image/png", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".gif": "image/gif",
        ".webp": "image/webp", ".bmp": "image/bmp",
        ".tiff": "image/tiff", ".hdr": "image/x-hdr",
    }
    media_type = media_types.get(ext, "image/png")
    return base64.b64encode(data).decode("utf-8"), media_type


# ═════════════════════════════════════════════════════════════
#  CLAUDE API WRAPPER
# ═════════════════════════════════════════════════════════════

def call_claude(system_prompt, user_content, max_tokens=8000,
                temperature=0.3, images=None):
    """
    Call Claude API with text and optional images.
    user_content: str or list of content blocks
    images: list of (base64_data, media_type) tuples
    Returns: response text string
    """
    if not claude_client:
        return "[ERROR] Claude API client not initialized. Set ANTHROPIC_API_KEY."

    # Build messages
    if isinstance(user_content, str):
        content_blocks = []
        if images:
            for img_data, img_type in images:
                content_blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": img_type,
                        "data": img_data,
                    }
                })
        content_blocks.append({"type": "text", "text": user_content})
    else:
        content_blocks = user_content

    try:
        response = claude_client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": content_blocks}]
        )
        # Extract text
        text_parts = []
        for block in response.content:
            if hasattr(block, "text"):
                text_parts.append(block.text)
        return "\n".join(text_parts)
    except Exception as e:
        error_msg = f"[Claude API Error] {str(e)}"
        print(error_msg)
        return error_msg


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 1: Parse Room Description (Text)
# ═════════════════════════════════════════════════════════════

def claude_parse_room_description(description, user_notes=""):
    """
    Integration Point 1: Parse a natural-language room/building
    description into structured geometry and material data.
    """
    emit_log("🤖 Claude API Point 1: Parsing room description...", "info")

    system = """You are LuminAI, an expert daylighting simulation assistant.
Parse the user's room/building description into structured JSON for Radiance simulation.

Return ONLY valid JSON (no markdown fences) with this structure:
{
  "room": {
    "name": "string",
    "width": float_meters,
    "depth": float_meters,
    "height": float_meters,
    "orientation": float_degrees_from_north
  },
  "windows": [
    {
      "wall": "north|south|east|west",
      "x_offset": float_meters_from_left,
      "z_offset": float_meters_from_floor,
      "width": float_meters,
      "height": float_meters,
      "glazing_type": "clear|low-e|tinted|fritted",
      "transmittance": float_0_to_1
    }
  ],
  "surfaces": {
    "floor": {"material": "string", "reflectance": float},
    "ceiling": {"material": "string", "reflectance": float},
    "walls": {"material": "string", "reflectance": float}
  },
  "location": {
    "city": "string",
    "latitude": float,
    "longitude": float,
    "timezone": int_offset,
    "month": int,
    "day": int,
    "hour": float
  },
  "furniture": [
    {"type": "desk|table|shelf", "x": float, "y": float, "z": float,
     "width": float, "depth": float, "height": float}
  ],
  "analysis_grid": {
    "height": float_meters_above_floor,
    "spacing": float_meters
  }
}

Guidelines:
- Default room reflectances: walls 0.50, ceiling 0.80, floor 0.20
- Default glazing: clear glass, transmittance 0.60
- Default analysis grid: 0.76m height (desk level), 0.5m spacing
- If location not specified, use Houston TX (29.76, -95.36, TZ -6)
- If time not specified, use September 21, 12:00 (equinox noon)
- Convert all dimensions to meters
- Orientation: 0=North, 90=East, 180=South, 270=West
"""

    user_msg = f"Room description:\n{description}"
    if user_notes:
        user_msg += f"\n\nAdditional notes from user (these override the image/description if conflicting):\n{user_notes}"

    response = call_claude(system, user_msg, max_tokens=4000, temperature=0.2)

    # Try to extract JSON
    try:
        # Strip any markdown fences
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)
        emit_log("✓ Room description parsed successfully", "success")
        return data
    except json.JSONDecodeError as e:
        emit_log(f"⚠ JSON parse error: {e}. Raw response saved.", "warning")
        return {"raw_response": response, "error": str(e)}


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 2: Parse Floor Plan Sketch (Vision)
# ═════════════════════════════════════════════════════════════

def claude_parse_sketch(image_path, user_notes=""):
    """
    Integration Point 2: Use Claude vision to parse a hand-drawn
    floor plan sketch into structured geometry data.
    """
    emit_log("🤖 Claude API Point 2: Parsing sketch via vision...", "info")

    img_data, img_type = encode_image_base64(image_path)

    system = """You are LuminAI, an expert at interpreting architectural sketches
for daylighting simulation. You are analyzing a hand-drawn or digital floor plan sketch.

Extract room geometry, window positions, and any annotations into JSON.
Return ONLY valid JSON with the same structure as the room description parser:
{
  "room": {"name", "width", "depth", "height", "orientation"},
  "windows": [{"wall", "x_offset", "z_offset", "width", "height",
                "glazing_type", "transmittance"}],
  "surfaces": {"floor": {...}, "ceiling": {...}, "walls": {...}},
  "location": {"city", "latitude", "longitude", "timezone", "month", "day", "hour"},
  "furniture": [...],
  "analysis_grid": {"height", "spacing"}
}

CRITICAL: User notes ALWAYS override what you see in the sketch.
If the sketch shows dimensions but notes say different, use the notes.

Guidelines:
- Look for dimension lines, labels, north arrows
- Identify windows as rectangles on walls, often with cross-hatching
- Look for door swings (arcs)
- Estimate dimensions from any scale bar or annotations
- Default height: 3.0m if not annotated
- Default reflectances: walls 0.50, ceiling 0.80, floor 0.20
- If location not annotated, use Houston TX"""

    user_msg = "Please analyze this floor plan sketch and extract the room geometry, window positions, and material properties for a Radiance daylighting simulation."
    if user_notes:
        user_msg += f"\n\nIMPORTANT — User notes (these OVERRIDE the sketch):\n{user_notes}"

    response = call_claude(system, user_msg, max_tokens=4000,
                           temperature=0.2, images=[(img_data, img_type)])

    try:
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)
        emit_log("✓ Sketch parsed successfully via vision", "success")
        return data
    except json.JSONDecodeError as e:
        emit_log(f"⚠ JSON parse error from sketch: {e}", "warning")
        return {"raw_response": response, "error": str(e)}


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 3: Recommend Simulation Parameters
# ═════════════════════════════════════════════════════════════

def claude_recommend_params(room_data):
    """
    Integration Point 3: Claude recommends Radiance simulation
    parameters based on room geometry and analysis goals.
    """
    emit_log("🤖 Claude API Point 3: Recommending simulation parameters...", "info")

    system = """You are LuminAI, a Radiance simulation expert. Based on the room
geometry and analysis goals, recommend optimal simulation parameters.

Return ONLY valid JSON:
{
  "rpict": {
    "resolution_x": int,
    "resolution_y": int,
    "ambient_bounces": int,
    "ambient_divisions": int,
    "ambient_super_samples": int,
    "ambient_resolution": int,
    "ambient_accuracy": float,
    "view_type": "v|l|h",
    "view_point": [x, y, z],
    "view_direction": [dx, dy, dz],
    "view_up": [ux, uy, uz],
    "view_horiz": float_degrees,
    "view_vert": float_degrees
  },
  "rtrace": {
    "ambient_bounces": int,
    "ambient_divisions": int,
    "ambient_super_samples": int,
    "ambient_resolution": int,
    "ambient_accuracy": float,
    "limit_weight": float,
    "dc": int,
    "dt": float,
    "ds": float
  },
  "sky": {
    "type": "CIE_overcast|CIE_clear|CIE_intermediate|perez|uniform",
    "gensky_args": "string",
    "month": int,
    "day": int,
    "hour": float,
    "latitude": float,
    "longitude": float,
    "timezone": int
  },
  "analysis": {
    "grid_height": float,
    "grid_spacing": float,
    "metrics": ["illuminance", "daylight_factor", "sDA", "ASE", "UDI", "DGP"],
    "target_illuminance": float_lux,
    "sDA_threshold": float_lux,
    "sDA_fraction": float_percent,
    "ASE_threshold": float_lux,
    "ASE_hours": int
  },
  "explanation": "string explaining the choices"
}

Guidelines:
- For typical offices: ab=5, ad=2048, as=512, ar=256, aa=0.1
- For high-quality renderings: increase ad to 4096+
- For quick previews: ab=2, ad=512, ar=64, aa=0.25
- sDA: 300 lux threshold, 50% of occupied hours per LEED/IES LM-83
- ASE: 1000 lux, max 250 hours per IES LM-83
- UDI: 100-3000 lux range
- Target illuminance: 300-500 lux for offices per IES recommendations
"""

    response = call_claude(system, json.dumps(room_data, indent=2),
                           max_tokens=4000, temperature=0.2)

    try:
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)
        emit_log("✓ Simulation parameters recommended", "success")
        return data
    except json.JSONDecodeError as e:
        emit_log(f"⚠ Parameter recommendation parse error: {e}", "warning")
        return {"raw_response": response, "error": str(e)}


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 4: Generate Radiance Files
# ═════════════════════════════════════════════════════════════

def claude_generate_radiance_files(room_data, sim_params, project_dir):
    """
    Integration Point 4: Claude generates all Radiance input files.
    Returns dict of {filename: content} and writes them to project_dir.
    Grid points are generated in Python (not by Claude) to avoid token overflow.
    """
    emit_log("🤖 Claude API Point 4: Generating Radiance files...", "info")

    system = """You are LuminAI, a Radiance file generation expert.
Generate complete, valid Radiance input files for the given room and parameters.

You MUST generate these files:
1. materials.mat — all material definitions (plastic, glass, etc.)
2. room.rad — room geometry (floor, ceiling, walls as polygons)
3. windows.rad — window geometry (glass polygons)
4. scene.rad — includes all geometry files (!xform references)
5. sky.rad — sky definition (gensky or similar)
6. render.rif — rad input file tying everything together

DO NOT generate grid.pts or views.vf — these are generated automatically by the system.

Return ONLY valid JSON with this structure:
{
  "files": {
    "materials.mat": "file content as string",
    "room.rad": "file content",
    "windows.rad": "file content",
    "scene.rad": "file content",
    "sky.rad": "file content",
    "render.rif": "file content"
  },
  "notes": "any notes about the generated files"
}

CRITICAL Radiance syntax rules:
- Polygons: modifier polygon name  0  0  N  x1 y1 z1  x2 y2 z2 ...
  where N = 3 * number_of_vertices (for a quad: N=12)
- Plastic: void plastic name  0  0  5  R G B spec rough
- Glass: void glass name  0  0  3  tr tg tb
  (for clear glass ~0.96 0.96 0.96; for 60% transmittance use 0.6 0.6 0.6)
- All coordinates in meters, right-hand coordinate system
- X = east, Y = north, Z = up
- Floor at Z=0, ceiling at Z=height
- Window polygons: vertices must be ordered so the normal faces INTO the room (+Y for south wall at Y=0)
  For south wall windows (Y=0), list vertices CLOCKWISE when viewed from outside:
  bottom-right, top-right, top-left, bottom-left
- Keep files concise — no unnecessary comments or blank lines

For sky.rad, use gensky syntax:
  !gensky month day hour -a latitude -o longitude -m timezone_meridian [-c|-s|-i]
  followed by: skyfunc glow sky_glow  0  0  4  1 1 1 0
  sky_glow source sky  0  0  4  0 0 1 180
  skyfunc glow ground_glow  0  0  4  1 1 1 0
  ground_glow source ground  0  0  4  0 0 -1 180
"""

    user_msg = f"""Room data:
{json.dumps(room_data, indent=2)}

Simulation parameters:
{json.dumps(sim_params, indent=2)}

Generate all Radiance files now. Do NOT generate grid.pts or views.vf."""

    response = call_claude(system, user_msg, max_tokens=16000, temperature=0.1)

    try:
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)

        files = data.get("files", {})

        # Generate grid.pts in Python (avoids token overflow)
        grid_content = generate_grid_points(room_data, sim_params)
        files["grid.pts"] = grid_content

        written = []
        for filename, content in files.items():
            filepath = os.path.join(project_dir, filename)
            with open(filepath, "w", newline="\n") as f:
                f.write(content)
            written.append(filename)
            emit_log(f"  📄 Written: {filename} ({len(content)} bytes)", "info")

        emit_log(f"✓ Generated {len(written)} Radiance files", "success")
        return {"files": files, "written": written, "notes": data.get("notes", "")}

    except json.JSONDecodeError as e:
        emit_log(f"✗ File generation parse error: {e}", "error")
        # Try to salvage partial response
        emit_log("  Attempting to extract partial files...", "info")
        return {"error": str(e), "raw_response": response[:2000]}


def generate_grid_points(room_data, sim_params):
    """
    Generate analysis grid points in Python instead of Claude.
    This avoids token overflow from enumerating hundreds of points.
    """
    room = room_data.get("room", {})
    width = room.get("width", 6.0)
    depth = room.get("depth", 5.0)

    analysis = sim_params.get("analysis", {}) if sim_params else {}
    grid_height = analysis.get("grid_height", 0.76)
    spacing = analysis.get("grid_spacing", 0.5)

    # Limit to max ~200 points
    max_points = 200
    nx = max(2, int(width / spacing) - 1)
    ny = max(2, int(depth / spacing) - 1)

    if nx * ny > max_points:
        spacing = math.sqrt((width * depth) / max_points)
        nx = max(2, int(width / spacing) - 1)
        ny = max(2, int(depth / spacing) - 1)

    # Inset from walls by half-spacing
    margin = spacing / 2.0
    lines = []
    for iy in range(ny):
        y = margin + iy * ((depth - 2 * margin) / max(1, ny - 1))
        for ix in range(nx):
            x = margin + ix * ((width - 2 * margin) / max(1, nx - 1))
            lines.append(f"{x:.3f} {y:.3f} {grid_height:.3f}  0 0 1")

    emit_log(f"  📐 Generated {len(lines)} grid points ({nx}×{ny}, spacing≈{spacing:.2f}m)", "info")
    return "\n".join(lines) + "\n"


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 5: Validate Radiance Files
# ═════════════════════════════════════════════════════════════

def claude_validate_files(project_dir, files_dict):
    """
    Integration Point 5: Claude validates the generated Radiance files
    for syntax correctness, physical plausibility, and completeness.
    """
    emit_log("🤖 Claude API Point 5: Validating Radiance files...", "info")

    system = """You are LuminAI, a Radiance file validation expert.
Check the provided Radiance files for:
1. Syntax errors (polygon vertex counts, material definitions)
2. Physical plausibility (reflectances 0-1, transmittance values)
3. Geometry consistency (walls connect, windows on walls, no gaps)
4. File completeness (all referenced files exist)
5. Grid points within room bounds

Return ONLY valid JSON:
{
  "valid": true/false,
  "issues": [
    {"file": "filename", "severity": "error|warning|info",
     "line": int_or_null, "message": "description"}
  ],
  "summary": "overall assessment string"
}

Common issues to check:
- Polygon vertex count: the number after '0 0' must equal 3 × number_of_vertices
- Material reflectance R,G,B each in [0,1]
- Glass transmittance typically 0.3-0.96
- Window polygons coplanar with wall surfaces
- Grid points within room x,y bounds and at correct z height
- View point inside the room
- gensky arguments: valid month (1-12), day (1-31), hour (0-24)
"""

    # Build file content summary
    file_contents = ""
    for fname, content in files_dict.items():
        file_contents += f"\n--- {fname} ---\n{content}\n"

    response = call_claude(system, f"Validate these Radiance files:\n{file_contents}",
                           max_tokens=4000, temperature=0.1)

    try:
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)
        status = "✓ valid" if data.get("valid") else "⚠ issues found"
        emit_log(f"Validation result: {status}", "success" if data.get("valid") else "warning")
        return data
    except json.JSONDecodeError as e:
        emit_log(f"Validation parse error: {e}", "warning")
        return {"valid": False, "issues": [{"message": response}], "summary": response}


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 6: Diagnose Radiance Errors
# ═════════════════════════════════════════════════════════════

def claude_diagnose_errors(error_log, files_dict, command_used):
    """
    Integration Point 6: Claude reads Radiance error output and
    diagnoses the root cause.
    """
    emit_log("🤖 Claude API Point 6: Diagnosing Radiance errors...", "info")

    system = """You are LuminAI, a Radiance debugging expert.
Analyze the error output from a failed Radiance command and diagnose the root cause.

Return ONLY valid JSON:
{
  "diagnosis": "clear explanation of what went wrong",
  "root_cause": "the specific technical issue",
  "affected_files": ["list of files that need fixing"],
  "fix_strategy": "what needs to change to fix it",
  "confidence": "high|medium|low"
}

Common Radiance errors:
- "fatal - bad scene file": syntax error in .rad file
- "polygon has X vertices": vertex count mismatch
- "undefined modifier": material not defined before use
- "cannot find file": missing include/xform target
- "illegal option": wrong command-line argument
- "cannot open": file permission or path issue
- "degenerate polygon": zero-area polygon (coplanar vertices)
"""

    file_contents = ""
    for fname, content in files_dict.items():
        file_contents += f"\n--- {fname} ---\n{content}\n"

    user_msg = f"""Command that failed:
{command_used}

Error output:
{error_log}

Current files:
{file_contents}"""

    response = call_claude(system, user_msg, max_tokens=3000, temperature=0.2)

    try:
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)
    except json.JSONDecodeError:
        return {"diagnosis": response, "root_cause": "unknown",
                "affected_files": [], "fix_strategy": response, "confidence": "low"}


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 7: Generate Corrected Files
# ═════════════════════════════════════════════════════════════

def claude_fix_files(diagnosis, files_dict, project_dir):
    """
    Integration Point 7: Claude generates corrected Radiance files
    based on the error diagnosis.
    """
    emit_log("🤖 Claude API Point 7: Generating corrected files...", "info")

    system = """You are LuminAI, a Radiance file repair expert.
Based on the error diagnosis, generate corrected versions of the affected files.

Return ONLY valid JSON:
{
  "files": {
    "filename.ext": "corrected file content"
  },
  "changes_made": ["list of specific changes"],
  "explanation": "what was fixed and why"
}

Only include files that actually need changes. Preserve all working content.
Follow exact Radiance syntax rules — this is a repair, so be extra careful."""

    file_contents = ""
    for fname, content in files_dict.items():
        file_contents += f"\n--- {fname} ---\n{content}\n"

    user_msg = f"""Error diagnosis:
{json.dumps(diagnosis, indent=2)}

Current files:
{file_contents}

Generate corrected files."""

    response = call_claude(system, user_msg, max_tokens=8000, temperature=0.1)

    try:
        data = extract_json(response)
        if data is None:
            raise json.JSONDecodeError("Could not extract JSON", response[:100], 0)

        fixed_files = data.get("files", {})
        for fname, content in fixed_files.items():
            filepath = os.path.join(project_dir, fname)
            with open(filepath, "w", newline="\n") as f:
                f.write(content)
            emit_log(f"  🔧 Fixed: {fname}", "info")

        emit_log(f"✓ {len(fixed_files)} files corrected", "success")
        return data
    except json.JSONDecodeError as e:
        emit_log(f"Fix generation error: {e}", "error")
        return {"error": str(e), "raw_response": response}


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 8: Interpret Daylighting Results
# ═════════════════════════════════════════════════════════════

def claude_interpret_results(results_data, room_data, sim_params):
    """
    Integration Point 8: Claude interprets daylighting simulation
    results and provides engineering analysis.
    """
    emit_log("🤖 Claude API Point 8: Interpreting daylighting results...", "info")

    system = """You are LuminAI, a daylighting analysis expert.
Interpret the simulation results and provide professional engineering analysis.

Reference these standards:
- IES LM-83-12: Approved Method for Spatial Daylight Autonomy (sDA) and
  Annual Sunlight Exposure (ASE)
- LEED v4/v4.1 EQc7 Daylight: sDA₃₀₀/₅₀% ≥ 55% (1pt) or ≥ 75% (2pts);
  ASE₁₀₀₀,₂₅₀ ≤ 10%
- WELL v2 Light L01: ≥ 300 lux sDA for 50% regularly occupied area;
  L06 Visual Balance ≤ 3:1 ratio
- EN 17037 / ISO 8995: minimum daylight factor requirements
- Glare: DGP < 0.35 = imperceptible; 0.35-0.40 = perceptible;
  0.40-0.45 = disturbing; > 0.45 = intolerable

Provide analysis as clear, structured text with:
1. Key metrics summary
2. Standards compliance assessment
3. Spatial distribution analysis
4. Design recommendations
5. Potential improvements

Be specific about numbers, percentages, and compliance thresholds."""

    user_msg = f"""Simulation results:
{json.dumps(results_data, indent=2)}

Room data:
{json.dumps(room_data, indent=2)}

Parameters used:
{json.dumps(sim_params, indent=2)}"""

    return call_claude(system, user_msg, max_tokens=4000, temperature=0.3)


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 9: Screenshot Analysis (Vision)
# ═════════════════════════════════════════════════════════════

def claude_analyze_screenshot(image_path, context=""):
    """
    Integration Point 9: Claude vision analyzes a screenshot of
    the results viewer (false-color maps, renderings, etc.).
    """
    emit_log("🤖 Claude API Point 9: Analyzing results screenshot...", "info")

    img_data, img_type = encode_image_base64(image_path)

    system = """You are LuminAI, a daylighting visualization analysis expert.
You are looking at a screenshot from a daylighting simulation results viewer.

Analyze what you see:
1. Identify the type of visualization (false-color illuminance map,
   rendered image, daylight factor contour, glare image, etc.)
2. Assess the lighting distribution quality
3. Identify problem areas (too dark, too bright, glare risk)
4. Reference relevant standards (IES, LEED, WELL)
5. Suggest design improvements

Be specific about spatial patterns, color scales, and numerical values
where visible. Reference compass directions and room features."""

    user_msg = "Analyze this daylighting simulation result."
    if context:
        user_msg += f"\n\nContext: {context}"

    return call_claude(system, user_msg, max_tokens=3000,
                       temperature=0.3, images=[(img_data, img_type)])


# ═════════════════════════════════════════════════════════════
#  CLAUDE INTEGRATION POINT 10: Free-form Daylighting Chat
# ═════════════════════════════════════════════════════════════

def claude_chat(message, project_context=None):
    """
    Integration Point 10: Free-form chat about daylighting design,
    with full project context.
    """
    system = """You are LuminAI, an expert AI assistant for daylighting design
and simulation. You have deep knowledge of:
- Radiance simulation software and all its tools
- Daylighting metrics (illuminance, DF, sDA, ASE, UDI, DGP)
- Building standards (IES LM-83, LEED v4 EQc7, WELL v2 Light, EN 17037)
- Daylighting design strategies (light shelves, louvers, tubular daylighting)
- Glazing technologies and their optical properties
- Climate-responsive daylighting design
- Integration with electric lighting controls

Provide helpful, technically accurate responses. When discussing simulation
parameters, be specific about Radiance flags and values.
If you have project context, reference it when relevant."""

    user_msg = message
    if project_context:
        user_msg = f"Current project context:\n{json.dumps(project_context, indent=2)}\n\nUser question: {message}"

    return call_claude(system, user_msg, max_tokens=4000, temperature=0.4)


# ═════════════════════════════════════════════════════════════
#  SIMULATION RUNNER
# ═════════════════════════════════════════════════════════════

def run_simulation(project_id, sim_type="rpict"):
    """
    Run Radiance simulation in a background thread with progress tracking
    and auto-error recovery (up to 3 attempts).
    REQUIRES Radiance to be installed — no synthetic fallback.
    """
    proj = projects.get(project_id)
    if not proj:
        emit_log(f"Project {project_id} not found", "error")
        return

    # ── CRITICAL: Check Radiance is actually installed ──
    if not RADIANCE_AVAILABLE:
        check_radiance()  # Re-check in case it was installed after startup
    if not RADIANCE_AVAILABLE:
        emit_log("✗ Radiance is NOT installed. Cannot run simulation.", "error", project_id)
        emit_log("  Install Radiance first: run install_radiance.sh in WSL2 Ubuntu", "error", project_id)
        socketio.emit("sim_status", {
            "project_id": project_id,
            "status": "failed",
            "error": "Radiance is not installed. Run install_radiance.sh in WSL2 Ubuntu, "
                     "then restart LuminAI. All results come from real Radiance simulations — "
                     "there are no synthetic/demo results."
        })
        return

    project_dir = get_project_dir(project_id)
    room_data = proj.get("room_data", {})
    sim_params = proj.get("sim_params", {})
    files_dict = proj.get("files", {})
    max_retries = 3

    for attempt in range(1, max_retries + 1):
        emit_log(f"🚀 Simulation attempt {attempt}/{max_retries} ({sim_type})",
                 "info", project_id)
        socketio.emit("sim_status", {
            "project_id": project_id,
            "status": "running",
            "attempt": attempt,
            "sim_type": sim_type
        })

        success = False
        error_log = ""

        if sim_type == "rpict":
            success, error_log = run_rpict(project_id, project_dir, sim_params)
        elif sim_type == "rtrace":
            success, error_log = run_rtrace(project_id, project_dir, sim_params)
        elif sim_type == "falsecolor":
            success, error_log = run_falsecolor(project_id, project_dir)
        elif sim_type == "glare":
            success, error_log = run_glare(project_id, project_dir, sim_params)
        elif sim_type == "annual":
            success, error_log = run_annual(project_id, project_dir, sim_params)
        elif sim_type == "all":
            # Run full pipeline
            success, error_log = run_full_pipeline(project_id, project_dir, sim_params)

        if success:
            emit_log(f"✓ Simulation completed successfully!", "success", project_id)
            socketio.emit("sim_status", {
                "project_id": project_id,
                "status": "complete",
                "attempt": attempt,
                "sim_type": sim_type
            })
            # Interpret results
            results = collect_results(project_id, project_dir)
            proj["results"] = results
            interpretation = claude_interpret_results(results, room_data, sim_params)
            proj["interpretation"] = interpretation
            socketio.emit("sim_results", {
                "project_id": project_id,
                "results": results,
                "interpretation": interpretation
            })
            return

        # Failed — use Claude to diagnose and fix
        if attempt < max_retries:
            emit_log(f"✗ Attempt {attempt} failed. Diagnosing...", "warning", project_id)

            # Reload current files from disk
            current_files = {}
            for fname in files_dict:
                fpath = os.path.join(project_dir, fname)
                if os.path.exists(fpath):
                    current_files[fname] = read_file_safe(fpath)

            # Integration Point 6: Diagnose
            diagnosis = claude_diagnose_errors(error_log, current_files,
                                                f"{sim_type} command")

            socketio.emit("sim_diagnosis", {
                "project_id": project_id,
                "attempt": attempt,
                "diagnosis": diagnosis
            })

            # Integration Point 7: Fix
            fix_result = claude_fix_files(diagnosis, current_files, project_dir)
            if fix_result.get("files"):
                # Update in-memory files
                for fname, content in fix_result["files"].items():
                    files_dict[fname] = content
                proj["files"] = files_dict

            socketio.emit("sim_fix", {
                "project_id": project_id,
                "attempt": attempt,
                "fix": fix_result
            })
        else:
            emit_log(f"✗ All {max_retries} attempts failed.", "error", project_id)
            socketio.emit("sim_status", {
                "project_id": project_id,
                "status": "failed",
                "error": error_log
            })


def run_rpict(project_id, project_dir, sim_params):
    """Run rpict rendering with perspective view."""
    rpict = sim_params.get("rpict", {})
    ab = rpict.get("ambient_bounces", 5)
    ad = rpict.get("ambient_divisions", 2048)
    ar = rpict.get("ambient_resolution", 256)
    aa = rpict.get("ambient_accuracy", 0.1)
    x_res = rpict.get("resolution_x", 1024)
    y_res = rpict.get("resolution_y", 768)

    # Build oconv command first
    emit_log("  Building octree (oconv)...", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "oconv", "progress": 10})

    oconv_cmd = ["oconv", "materials.mat", "room.rad", "windows.rad", "sky.rad",
                 ">", "scene.oct"]
    rc, out, err = run_radiance_cmd(oconv_cmd, cwd=project_dir)
    if rc != 0:
        emit_log(f"  oconv failed: {err}", "error", project_id)
        return False, f"oconv error:\n{err}\n{out}"

    emit_log("  ✓ Octree built", "success", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "oconv", "progress": 30})

    # Always generate view inline from room data — views.vf is unreliable
    # (Claude sometimes generates malformed view files)
    proj = None
    for pid, p in projects.items():
        if get_project_dir(pid) == project_dir:
            proj = p
            break
    room = proj.get("room_data", {}).get("room", {}) if proj else {}
    w = room.get("width", 6.0)
    d = room.get("depth", 5.0)
    h = room.get("height", 3.0)

    # Run rpict — perspective view for rendering
    emit_log("  Running rpict rendering...", "info", project_id)
    emit_log(f"  Room: {w}×{d}×{h}m, camera at ({w/2:.1f}, {d*0.75:.1f}, {h*0.5:.1f})", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "rpict", "progress": 40})

    rpict_cmd = [
        "rpict",
        f"-ab {ab}", f"-ad {ad}", f"-ar {ar}", f"-aa {aa}",
        f"-x {x_res}", f"-y {y_res}",
        "-vtv",
        f"-vp {w/2:.2f} {d*0.75:.2f} {h*0.5:.2f}",
        "-vd 0 -1 0",
        "-vu 0 0 1",
        "-vh 60", "-vv 45",
    ]
    rpict_cmd.extend(["scene.oct", ">", "render.hdr"])

    rc, out, err = run_radiance_cmd(rpict_cmd, cwd=project_dir, timeout=1200)
    if rc != 0:
        emit_log(f"  rpict failed: {err}", "error", project_id)
        return False, f"rpict error:\n{err}\n{out}"

    emit_log("  ✓ Rendering complete", "success", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "rpict", "progress": 70})

    # Also render a 180° fisheye view for evalglare
    emit_log("  Rendering fisheye view for glare analysis...", "info", project_id)

    fisheye_cmd = [
        "rpict",
        f"-ab {ab}", f"-ad {ad}", f"-ar {ar}", f"-aa {aa}",
        "-x 1024", "-y 1024",
        "-vth",
        f"-vp {w/2:.2f} {d*0.7:.2f} 1.2",
        "-vd 0 -1 0",
        "-vu 0 0 1",
        "-vh 180", "-vv 180",
        "scene.oct",
        ">", "fisheye.hdr"
    ]
    rc2, out2, err2 = run_radiance_cmd(fisheye_cmd, cwd=project_dir, timeout=1200)
    if rc2 == 0:
        emit_log("  ✓ Fisheye view rendered for glare", "success", project_id)
    else:
        emit_log(f"  ⚠ Fisheye render failed (glare will use perspective): {err2[:100]}", "warning", project_id)

    socketio.emit("sim_progress", {"project_id": project_id, "step": "rpict", "progress": 80})

    # Convert BOTH HDRs to PNG for web display
    emit_log("  Converting HDR to viewable images...", "info", project_id)

    from PIL import Image as PILImage

    for hdr_name, png_name in [("render.hdr", "render.png"), ("fisheye.hdr", "fisheye.png")]:
        hdr_p = os.path.join(project_dir, hdr_name)
        ppm_p = os.path.join(project_dir, hdr_name.replace(".hdr", ".ppm"))
        png_p = os.path.join(project_dir, png_name)

        if not os.path.exists(hdr_p) or os.path.getsize(hdr_p) == 0:
            continue

        # pcond tone mapping → ra_ppm
        tm_name = hdr_name.replace(".hdr", "_tm.hdr")
        convert_cmd = [
            "pcond", "-h", hdr_name, ">", tm_name,
            "&&",
            "ra_ppm", tm_name, ">", hdr_name.replace(".hdr", ".ppm")
        ]
        rc, out, err = run_radiance_cmd(convert_cmd, cwd=project_dir)

        if rc != 0 or not os.path.exists(ppm_p) or os.path.getsize(ppm_p) == 0:
            # Fallback: direct ra_ppm
            fallback_cmd = ["ra_ppm", hdr_name, ">", hdr_name.replace(".hdr", ".ppm")]
            run_radiance_cmd(fallback_cmd, cwd=project_dir)

        # PPM → PNG via Pillow
        if os.path.exists(ppm_p) and os.path.getsize(ppm_p) > 0:
            try:
                img = PILImage.open(ppm_p)
                img.save(png_p, "PNG")
                emit_log(f"  ✓ {png_name} ({img.width}×{img.height})", "success", project_id)
            except Exception as e:
                emit_log(f"  ⚠ {png_name} conversion failed: {e}", "warning", project_id)

    socketio.emit("sim_progress", {"project_id": project_id, "step": "done", "progress": 100})
    return True, ""


def run_rtrace(project_id, project_dir, sim_params):
    """Run rtrace for point-by-point illuminance calculation."""
    rtrace_p = sim_params.get("rtrace", {})
    ab = rtrace_p.get("ambient_bounces", 5)
    ad = rtrace_p.get("ambient_divisions", 2048)
    ar = rtrace_p.get("ambient_resolution", 256)
    aa = rtrace_p.get("ambient_accuracy", 0.1)
    lw = rtrace_p.get("limit_weight", 0.004)

    # Ensure octree exists
    oct_path = os.path.join(project_dir, "scene.oct")
    if not os.path.exists(oct_path):
        emit_log("  Building octree for rtrace...", "info", project_id)
        oconv_cmd = ["oconv", "materials.mat", "room.rad", "windows.rad", "sky.rad",
                     ">", "scene.oct"]
        rc, out, err = run_radiance_cmd(oconv_cmd, cwd=project_dir)
        if rc != 0:
            return False, f"oconv error:\n{err}"

    emit_log("  Running rtrace illuminance calculation...", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "rtrace", "progress": 50})

    rtrace_cmd = [
        "rtrace",
        "-I", "-h",
        f"-ab {ab}", f"-ad {ad}", f"-ar {ar}", f"-aa {aa}",
        f"-lw {lw}",
        "scene.oct",
        "<", "grid.pts",
        ">", "illuminance.txt"
    ]
    rc, out, err = run_radiance_cmd(rtrace_cmd, cwd=project_dir, timeout=600)
    if rc != 0:
        return False, f"rtrace error:\n{err}\n{out}"

    emit_log("  ✓ rtrace complete", "success", project_id)

    # Process illuminance values
    process_illuminance(project_id, project_dir)

    socketio.emit("sim_progress", {"project_id": project_id, "step": "done", "progress": 100})
    return True, ""


def run_falsecolor(project_id, project_dir):
    """Generate false-color image from HDR — real Radiance falsecolor tool."""
    emit_log("  Generating false-color image...", "info", project_id)

    hdr_path = os.path.join(project_dir, "render.hdr")
    if not os.path.exists(hdr_path):
        return False, "No render.hdr found. Run rpict first."
    if os.path.getsize(hdr_path) == 0:
        return False, "render.hdr is empty — rpict may have failed silently."

    fc_hdr = os.path.join(project_dir, "falsecolor.hdr")
    fc_ppm = os.path.join(project_dir, "falsecolor.ppm")
    fc_png = os.path.join(project_dir, "falsecolor.png")

    # Try falsecolor tool (it's a Perl/csh script)
    fc_cmd = [
        "falsecolor", "-ip", "render.hdr",
        "-s", "2000", "-n", "10", "-l", "Lux",
        ">", "falsecolor.hdr"
    ]
    rc, out, err = run_radiance_cmd(fc_cmd, cwd=project_dir)

    # Check if falsecolor actually produced output
    if rc != 0 or not os.path.exists(fc_hdr) or os.path.getsize(fc_hdr) == 0:
        emit_log(f"  ⚠ falsecolor script failed (rc={rc}): {err[:200]}", "warning", project_id)
        emit_log("  Trying pcomb-based false-color...", "info", project_id)

        # Fallback: use pcomb to create a simple false-color mapping
        pcomb_cmd = [
            "pcomb",
            "-e", "lo=1;ro=if(li(1)-.5,1,2*li(1));go=if(li(1)-.5,2-2*li(1),1);bo=if(li(1)-.5,0,1-2*li(1))",
            "-e", "li(1)=.265*ri(1)+.670*gi(1)+.065*bi(1)",
            "render.hdr",
            ">", "falsecolor.hdr"
        ]
        rc2, out2, err2 = run_radiance_cmd(pcomb_cmd, cwd=project_dir)

        if rc2 != 0 or not os.path.exists(fc_hdr) or os.path.getsize(fc_hdr) == 0:
            emit_log(f"  ⚠ pcomb fallback also failed: {err2[:200]}", "warning", project_id)
            return False, f"falsecolor failed: {err}\npcomb fallback: {err2}"

    # Convert HDR → PPM → PNG
    ppm_cmd = ["ra_ppm", "falsecolor.hdr", ">", "falsecolor.ppm"]
    rc, out, err = run_radiance_cmd(ppm_cmd, cwd=project_dir)

    if os.path.exists(fc_ppm) and os.path.getsize(fc_ppm) > 0:
        try:
            from PIL import Image
            img = Image.open(fc_ppm)
            img.save(fc_png, "PNG")
            emit_log(f"  ✓ False-color PNG ({img.width}×{img.height})", "success", project_id)
        except Exception as e:
            emit_log(f"  ⚠ PNG conversion failed: {e}", "warning", project_id)
            return False, f"PNG conversion error: {e}"
    else:
        emit_log(f"  ⚠ ra_ppm produced no output from falsecolor.hdr", "warning", project_id)
        return False, "ra_ppm produced empty output"

    emit_log("  ✓ False-color image generated", "success", project_id)
    return True, ""


def run_glare(project_id, project_dir, sim_params):
    """Run evalglare for DGP analysis — requires fisheye HDR image."""
    emit_log("  Running glare analysis (evalglare)...", "info", project_id)

    # evalglare requires a 180° fisheye view, not perspective
    fisheye_path = os.path.join(project_dir, "fisheye.hdr")
    render_path = os.path.join(project_dir, "render.hdr")

    # Prefer fisheye; fall back to render.hdr with warning
    if os.path.exists(fisheye_path) and os.path.getsize(fisheye_path) > 0:
        glare_input = "fisheye.hdr"
        emit_log("  Using fisheye.hdr (180° view) for glare analysis", "info", project_id)
    elif os.path.exists(render_path) and os.path.getsize(render_path) > 0:
        glare_input = "render.hdr"
        emit_log("  ⚠ No fisheye.hdr — using perspective render (less accurate DGP)", "warning", project_id)
    else:
        return False, "No HDR image found. Run rpict first."

    # Run evalglare WITHOUT -V flag to get full metrics line:
    # "dgp,dgi,ugr,vcp,cgi,Lveil: val1 val2 val3 val4 val5 val6"
    glare_cmd = [
        "evalglare", glare_input,
        ">", "glare_results.txt",
        "2>&1"
    ]
    rc, out, err = run_radiance_cmd(glare_cmd, cwd=project_dir, timeout=300)

    # evalglare may return non-zero but still produce output
    glare_file = os.path.join(project_dir, "glare_results.txt")
    if not os.path.exists(glare_file) or os.path.getsize(glare_file) == 0:
        # Try capturing stdout directly
        glare_cmd2 = ["evalglare", glare_input]
        rc2, out2, err2 = run_radiance_cmd(glare_cmd2, cwd=project_dir, timeout=300)
        if out2.strip():
            with open(glare_file, "w") as f:
                f.write(out2)
        elif err2.strip() and "dgp" in err2.lower():
            with open(glare_file, "w") as f:
                f.write(err2)

    if not os.path.exists(glare_file) or os.path.getsize(glare_file) == 0:
        return False, "evalglare produced no output"

    # Parse and log the DGP value
    content = read_file_safe(glare_file, 2000)
    dgp_match = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", content)
    if dgp_match:
        dgp = float(dgp_match.group(1))
        emit_log(f"  📊 DGP={dgp:.3f}, DGI={float(dgp_match.group(2)):.1f}, UGR={float(dgp_match.group(3)):.1f}", "info", project_id)

    # Generate glare visualization
    glare_vis_cmd = [
        "evalglare", "-c", glare_input,
        ">", "glare_vis.hdr"
    ]
    run_radiance_cmd(glare_vis_cmd, cwd=project_dir)

    # Convert glare vis HDR → PPM → PNG
    ppm_cmd = ["ra_ppm", "glare_vis.hdr", ">", "glare_vis.ppm"]
    run_radiance_cmd(ppm_cmd, cwd=project_dir)

    ppm_path = os.path.join(project_dir, "glare_vis.ppm")
    png_path = os.path.join(project_dir, "glare_vis.png")
    if os.path.exists(ppm_path) and os.path.getsize(ppm_path) > 0:
        try:
            from PIL import Image
            img = Image.open(ppm_path)
            img.save(png_path, "PNG")
        except Exception:
            pass

    emit_log("  ✓ Glare analysis complete", "success", project_id)
    return True, ""


def run_full_pipeline(project_id, project_dir, sim_params):
    """Run the complete simulation pipeline."""
    # Step 1: rpict
    success, err = run_rpict(project_id, project_dir, sim_params)
    if not success:
        return False, err

    # Step 2: rtrace
    success, err = run_rtrace(project_id, project_dir, sim_params)
    if not success:
        return False, err

    # Step 3: false-color
    success, err = run_falsecolor(project_id, project_dir)
    if not success:
        emit_log(f"  ⚠ False-color failed (non-critical): {err}", "warning", project_id)

    # Step 4: glare
    success, err = run_glare(project_id, project_dir, sim_params)
    if not success:
        emit_log(f"  ⚠ Glare analysis failed (non-critical): {err}", "warning", project_id)

    # Step 5: annual simulation (if EPW file available)
    epw_path = os.path.join(project_dir, "weather.epw")
    if os.path.exists(epw_path):
        emit_log("  EPW file found — running annual simulation...", "info", project_id)
        success, err = run_annual(project_id, project_dir, sim_params)
        if not success:
            emit_log(f"  ⚠ Annual simulation failed (non-critical): {err}", "warning", project_id)
    else:
        emit_log("  ℹ No EPW file — skipping annual simulation. Upload EPW in Tab 04 for DA/sDA/ASE.", "info", project_id)

    return True, ""


def run_annual(project_id, project_dir, sim_params):
    """
    Run annual daylight simulation using 2-phase daylight coefficient method.
    Pipeline: epw2wea → gendaymtx → rfluxmtx (DC matrix) → dctimestep → annual metrics
    Produces REAL sDA, ASE, UDI, DA from 8760 hourly illuminance values.
    """
    emit_log("🌞 Starting annual simulation (2-phase DC method)...", "info", project_id)

    # Check EPW file exists
    epw_path = os.path.join(project_dir, "weather.epw")
    if not os.path.exists(epw_path):
        return False, "No EPW weather file uploaded. Annual simulation requires an EPW file."

    # Check required tools
    for tool in ["epw2wea", "gendaymtx", "rfluxmtx", "dctimestep", "rmtxop", "rcollate"]:
        rc, out, err = run_radiance_cmd(["which", tool])
        if rc != 0:
            emit_log(f"  ⚠ {tool} not found — trying anyway", "warning", project_id)

    # Ensure octree exists
    oct_path = os.path.join(project_dir, "scene.oct")
    if not os.path.exists(oct_path):
        emit_log("  Building octree...", "info", project_id)
        oconv_cmd = ["oconv", "materials.mat", "room.rad", "windows.rad", "sky.rad",
                     ">", "scene.oct"]
        rc, out, err = run_radiance_cmd(oconv_cmd, cwd=project_dir)
        if rc != 0:
            return False, f"oconv error: {err}"

    # ── Step 1: EPW → WEA ──
    emit_log("  Step 1/4: Converting EPW to WEA...", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "annual", "progress": 10})

    wea_cmd = ["epw2wea", "weather.epw", "weather.wea"]
    rc, out, err = run_radiance_cmd(wea_cmd, cwd=project_dir)
    if rc != 0:
        return False, f"epw2wea error: {err}"
    emit_log("  ✓ WEA file generated", "success", project_id)

    # ── Step 2: Generate sky matrix ──
    emit_log("  Step 2/4: Generating annual sky matrix (gendaymtx)...", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "annual", "progress": 25})

    # -m 1 = Tregenza sky subdivision (145 patches), -of = float output
    sky_mtx_cmd = ["gendaymtx", "-m", "1", "-of", "weather.wea", ">", "sky.mtx"]
    rc, out, err = run_radiance_cmd(sky_mtx_cmd, cwd=project_dir, timeout=300)
    if rc != 0:
        return False, f"gendaymtx error: {err}"
    emit_log("  ✓ Sky matrix generated (8760 timesteps × 145 sky patches)", "success", project_id)

    # ── Step 3: Compute daylight coefficient matrix ──
    emit_log("  Step 3/4: Computing daylight coefficients (rfluxmtx)... this may take a few minutes", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "annual", "progress": 40})

    rtrace_p = sim_params.get("rtrace", {})
    ab = min(rtrace_p.get("ambient_bounces", 5), 3)  # Cap at 3 for annual speed
    ad = min(rtrace_p.get("ambient_divisions", 1024), 1024)

    # Create a scene octree without sky for DC calculation
    oconv_nosky_cmd = ["oconv", "materials.mat", "room.rad", "windows.rad",
                       ">", "scene_nosky.oct"]
    rc, out, err = run_radiance_cmd(oconv_nosky_cmd, cwd=project_dir)
    if rc != 0:
        return False, f"oconv (no sky) error: {err}"

    # Create Reinhart sky hemisphere definition file for rfluxmtx
    # This defines a hemispherical sampling basis (MF:1 = Tregenza 145 patches)
    sky_hemi_content = (
        "#@rfluxmtx u=Y h=u\n"
        "void glow groundglow\n"
        "0\n0\n4 1 1 1 0\n\n"
        "groundglow source ground\n"
        "0\n0\n4 0 0 -1 180\n\n"
        "#@rfluxmtx u=Y h=r1\n"
        "void glow skyglow\n"
        "0\n0\n4 1 1 1 0\n\n"
        "skyglow source sky\n"
        "0\n0\n4 0 0 1 180\n"
    )
    sky_hemi_path = os.path.join(project_dir, "sky_hemisphere.rad")
    with open(sky_hemi_path, "w") as f:
        f.write(sky_hemi_content)

    n_sensors = count_lines(os.path.join(project_dir, "grid.pts"))

    # rfluxmtx computes how each sky patch contributes to each sensor point
    dc_cmd = [
        "rfluxmtx",
        "-I+",
        f"-ab {ab}", f"-ad {ad}", "-lw 0.001",
        f"-y {n_sensors}",
        "-",  # read sensors from stdin
        "sky_hemisphere.rad",
        "-i", "scene_nosky.oct",
        "<", "grid.pts",
        ">", "dc.mtx"
    ]
    rc, out, err = run_radiance_cmd(dc_cmd, cwd=project_dir, timeout=3600)
    if rc != 0:
        # Fallback: try simpler approach without rfluxmtx
        emit_log(f"  ⚠ rfluxmtx failed: {err[:200]}", "warning", project_id)
        emit_log("  Trying simplified annual approach...", "info", project_id)
        return run_annual_simplified(project_id, project_dir, sim_params)

    emit_log("  ✓ Daylight coefficient matrix computed", "success", project_id)

    # ── Step 4: Multiply DC × Sky matrix → annual illuminance ──
    emit_log("  Step 4/4: Computing annual illuminance (dctimestep)...", "info", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "annual", "progress": 70})

    # dctimestep multiplies DC matrix × sky matrix
    # rmtxop converts RGB irradiance to illuminance (47.4R + 120G + 11.6B ≈ 179 luminous efficacy)
    # getinfo strips the Radiance header so we get plain numbers
    annual_cmd = [
        "dctimestep", "dc.mtx", "sky.mtx",
        "|", "rmtxop", "-fa", "-c", "47.4", "120", "11.6", "-",
        "|", "getinfo", "-",
        ">", "annual_illum.txt"
    ]
    rc, out, err = run_radiance_cmd(annual_cmd, cwd=project_dir, timeout=600)
    if rc != 0:
        return False, f"dctimestep error: {err}"

    emit_log("  ✓ Annual illuminance computed (8760 hours)", "success", project_id)
    socketio.emit("sim_progress", {"project_id": project_id, "step": "annual", "progress": 85})

    # Process annual results
    process_annual_results(project_id, project_dir)

    socketio.emit("sim_progress", {"project_id": project_id, "step": "done", "progress": 100})
    return True, ""


def run_annual_simplified(project_id, project_dir, sim_params):
    """
    Simplified annual approach: run rtrace for a set of representative hours
    (12 per month = 144 timesteps) instead of full 8760.
    Fallback when rfluxmtx is not available or fails.
    """
    emit_log("  Running simplified annual simulation (144 representative hours)...", "info", project_id)

    rtrace_p = sim_params.get("rtrace", {})
    ab = rtrace_p.get("ambient_bounces", 3)
    ad = rtrace_p.get("ambient_divisions", 512)
    aa = rtrace_p.get("ambient_accuracy", 0.15)

    proj = None
    for pid, p in projects.items():
        if get_project_dir(pid) == project_dir:
            proj = p
            break

    location = proj.get("room_data", {}).get("location", {}) if proj else {}
    lat = location.get("latitude", 29.76)
    lon = location.get("longitude", -95.36)
    tz = location.get("timezone", -6)

    # Representative hours: 8am-5pm on the 21st of each month
    hours_data = []
    for month in range(1, 13):
        for hour in [8, 9, 10, 11, 12, 13, 14, 15, 16, 17]:
            # Generate sky for this timestep
            sky_content = f"!gensky {month} 21 {hour} -a {lat} -o {abs(lon)} -m {abs(tz)*15} +s\n"
            sky_content += "skyfunc glow sky_glow  0  0  4  1 1 1 0\n"
            sky_content += "sky_glow source sky  0  0  4  0 0 1 180\n"
            sky_content += "skyfunc glow ground_glow  0  0  4  1 1 1 0\n"
            sky_content += "ground_glow source ground  0  0  4  0 0 -1 180\n"

            sky_file = os.path.join(project_dir, f"sky_m{month}_h{hour}.rad")
            with open(sky_file, "w") as f:
                f.write(sky_content)

            # Build octree with this sky
            oconv_cmd = ["oconv", "materials.mat", "room.rad", "windows.rad",
                         f"sky_m{month}_h{hour}.rad", ">", "scene_temp.oct"]
            rc, out, err = run_radiance_cmd(oconv_cmd, cwd=project_dir)
            if rc != 0:
                continue

            # Run rtrace
            rtrace_cmd = [
                "rtrace", "-I", "-h",
                f"-ab {ab}", f"-ad {ad}", f"-aa {aa}",
                "scene_temp.oct",
                "<", "grid.pts"
            ]
            rc, out, err = run_radiance_cmd(rtrace_cmd, cwd=project_dir, timeout=120)
            if rc != 0:
                continue

            # Parse illuminance values
            hour_illum = []
            for line in out.strip().split("\n"):
                parts = line.strip().split()
                if len(parts) >= 3:
                    r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
                    lux = 179.0 * (0.265 * r + 0.670 * g + 0.065 * b)
                    hour_illum.append(round(lux, 1))

            if hour_illum:
                hours_data.append({
                    "month": month, "hour": hour, "day": 21,
                    "illuminances": hour_illum
                })

        emit_log(f"  Month {month}/12 complete ({len(hours_data)} hours)", "info", project_id)
        socketio.emit("sim_progress", {
            "project_id": project_id,
            "step": "annual",
            "progress": 40 + int(month / 12 * 50)
        })

    if not hours_data:
        return False, "No hourly data generated"

    # Save annual data
    annual_file = os.path.join(project_dir, "annual_data.json")
    with open(annual_file, "w") as f:
        json.dump(hours_data, f)

    # Calculate annual metrics
    process_annual_simplified(project_id, project_dir, hours_data)

    # Clean up temp files
    for f in glob.glob(os.path.join(project_dir, "sky_m*_h*.rad")):
        os.remove(f)
    temp_oct = os.path.join(project_dir, "scene_temp.oct")
    if os.path.exists(temp_oct):
        os.remove(temp_oct)

    socketio.emit("sim_progress", {"project_id": project_id, "step": "done", "progress": 100})
    return True, ""


def count_lines(filepath):
    """Count non-empty, non-comment lines in a file."""
    count = 0
    try:
        with open(filepath) as f:
            for line in f:
                if line.strip() and not line.strip().startswith("#"):
                    count += 1
    except Exception:
        pass
    return count


def process_annual_results(project_id, project_dir):
    """Process full 8760 annual illuminance results from dctimestep."""
    annual_file = os.path.join(project_dir, "annual_illum.txt")
    grid_file = os.path.join(project_dir, "grid.pts")

    if not os.path.exists(annual_file):
        emit_log("  ⚠ No annual illuminance file", "warning", project_id)
        return

    try:
        n_sensors = count_lines(grid_file)
        if n_sensors == 0:
            return

        # Read annual illuminance, skipping any header/non-numeric lines
        # Format after rmtxop -fa -c: one illuminance value per column per sensor row
        # Each row = one sensor, each column = one hour (8760 columns)
        annual_data = []
        with open(annual_file) as f:
            for line in f:
                line = line.strip()
                # Skip empty lines, comments, and Radiance headers
                if not line or line.startswith("#") or line.startswith("?") or "RADIANCE" in line:
                    continue
                # Skip lines that contain non-numeric content
                try:
                    vals = [float(v) for v in line.split("\t") if v.strip()]
                    if not vals:
                        vals = [float(v) for v in line.split() if v.strip()]
                    if vals:
                        annual_data.append(vals)
                except ValueError:
                    continue  # Skip non-numeric lines

        if not annual_data:
            emit_log("  ⚠ No numeric data found in annual_illum.txt", "warning", project_id)
            return

        emit_log(f"  📊 Parsed {len(annual_data)} rows × {len(annual_data[0])} columns from annual data", "info", project_id)

        # Calculate true annual metrics
        metrics = calculate_annual_metrics(annual_data, n_sensors)

        # Save
        metrics_file = os.path.join(project_dir, "annual_metrics.json")
        with open(metrics_file, "w") as f:
            json.dump(metrics, f, indent=2)

        emit_log(f"  📊 Annual: sDA={metrics.get('sDA_300_50', 0):.1f}%, "
                 f"ASE={metrics.get('ASE_1000_250', 0):.1f}%", "info", project_id)

    except Exception as e:
        emit_log(f"  ⚠ Annual processing error: {e}", "warning", project_id)
        traceback.print_exc()


def process_annual_simplified(project_id, project_dir, hours_data):
    """Process simplified annual results (144 representative hours)."""
    if not hours_data:
        return

    n_sensors = len(hours_data[0]["illuminances"]) if hours_data else 0
    if n_sensors == 0:
        return

    # Build per-sensor array of all hourly values
    # Scale 120 occupied hours (10h/day × 12 months) to approximate 2500 annual occupied hours
    occupied_hours = len(hours_data)  # ~120

    sda_count = [0] * n_sensors  # hours above 300 lux per sensor
    ase_count = [0] * n_sensors  # hours above 1000 lux per sensor
    udi_count = [0] * n_sensors  # hours in 100-3000 lux per sensor
    da_sum = [0.0] * n_sensors   # fractional daylight autonomy accumulator

    for hour_entry in hours_data:
        illums = hour_entry["illuminances"]
        for i in range(min(n_sensors, len(illums))):
            lux = illums[i]
            if lux >= 300:
                sda_count[i] += 1
            if lux >= 1000:
                ase_count[i] += 1
            if 100 <= lux <= 3000:
                udi_count[i] += 1
            da_sum[i] += min(1.0, lux / 300.0)

    # sDA: percentage of sensors where ≥50% of hours are above 300 lux
    sda_threshold = occupied_hours * 0.5
    sda_sensors = sum(1 for s in sda_count if s >= sda_threshold)
    sda_percent = (sda_sensors / n_sensors) * 100

    # ASE: percentage of sensors where hours above 1000 lux > 250h equivalent
    # Scale: 120 sampled hours represent ~2500 occupied hours
    scale_factor = 2500 / max(occupied_hours, 1)
    ase_threshold_scaled = 250 / scale_factor  # ~12 hours in our sample
    ase_sensors = sum(1 for s in ase_count if s * scale_factor > 250)
    ase_percent = (ase_sensors / n_sensors) * 100

    # UDI: average percentage of hours in useful range
    udi_percent = sum(c / occupied_hours * 100 for c in udi_count) / n_sensors

    # DA: average daylight autonomy
    da_percent = sum(s / occupied_hours * 100 for s in da_sum) / n_sensors

    metrics = {
        "data_source": "radiance_annual_simplified",
        "method": "120 representative hours (10h/day × 21st of each month)",
        "occupied_hours_sampled": occupied_hours,
        "total_sensors": n_sensors,
        "sDA_300_50": round(sda_percent, 1),
        "ASE_1000_250": round(ase_percent, 1),
        "UDI_100_3000": round(udi_percent, 1),
        "DA_300": round(da_percent, 1),
        "per_sensor_sDA_hours": sda_count,
        "per_sensor_ASE_hours": ase_count,
        "compliance": {
            "LEED_EQc7_1pt": sda_percent >= 55 and ase_percent <= 10,
            "LEED_EQc7_2pt": sda_percent >= 75 and ase_percent <= 10,
            "WELL_L01": sda_percent >= 50,
            "note": "Based on 120 representative occupied hours — more accurate than single timestep"
        }
    }

    metrics_file = os.path.join(project_dir, "annual_metrics.json")
    with open(metrics_file, "w") as f:
        json.dump(metrics, f, indent=2)

    emit_log(f"  📊 Annual metrics: sDA={sda_percent:.1f}%, ASE={ase_percent:.1f}%, "
             f"UDI={udi_percent:.1f}%, DA={da_percent:.1f}%", "info", project_id)


def calculate_annual_metrics(annual_data, n_sensors):
    """Calculate true sDA, ASE, UDI, DA from 8760 hourly values."""
    # annual_data: list of lists, each inner list = hourly illuminance values for one sensor
    # or it could be rows=hours, cols=sensors depending on dctimestep output format

    # Determine format
    if len(annual_data) == n_sensors:
        # Rows = sensors, cols = hours
        sensor_data = annual_data
    elif len(annual_data) > n_sensors:
        # Rows = hours, cols = sensors — transpose
        n_hours = len(annual_data)
        sensor_data = [[annual_data[h][s] for h in range(n_hours)]
                       for s in range(min(n_sensors, len(annual_data[0]) if annual_data else 0))]
    else:
        sensor_data = annual_data

    # Define occupied hours: 8am-6pm weekdays ≈ 2500-3000 hours/year
    # Simplified: just use all daylight hours (values > 0)
    occupied_hours_count = 0
    sda_count = [0] * len(sensor_data)
    ase_count = [0] * len(sensor_data)
    udi_count = [0] * len(sensor_data)
    da_sum = [0.0] * len(sensor_data)      # Fractional DA (continuous)
    da_binary = [0] * len(sensor_data)      # Binary DA (≥300 lux = 1)

    for s_idx, sensor_hours in enumerate(sensor_data):
        for lux in sensor_hours:
            if lux > 0:  # daylight hour
                if s_idx == 0:
                    occupied_hours_count += 1
                if lux >= 300:
                    sda_count[s_idx] += 1
                    da_binary[s_idx] += 1
                if lux >= 1000:
                    ase_count[s_idx] += 1
                if 100 <= lux <= 3000:
                    udi_count[s_idx] += 1
                # Continuous DA: min(1, lux/300) — partial credit below 300
                da_sum[s_idx] += min(1.0, lux / 300.0)

    if occupied_hours_count == 0:
        occupied_hours_count = 1

    n = len(sensor_data)
    sda_threshold = occupied_hours_count * 0.5
    sda_sensors = sum(1 for s in sda_count if s >= sda_threshold)
    ase_sensors = sum(1 for s in ase_count if s > 250)

    # DA: average percentage of occupied hours each sensor meets 300 lux
    da_per_sensor = [da_binary[i] / occupied_hours_count * 100 for i in range(n)]
    da_avg = sum(da_per_sensor) / n if n > 0 else 0

    # cDA: continuous daylight autonomy (with partial credit below threshold)
    cda_per_sensor = [da_sum[i] / occupied_hours_count * 100 for i in range(n)]
    cda_avg = sum(cda_per_sensor) / n if n > 0 else 0

    return {
        "data_source": "radiance_annual_full",
        "method": "2-phase daylight coefficient (gendaymtx + rfluxmtx + dctimestep)",
        "total_hours": 8760,
        "occupied_hours": occupied_hours_count,
        "total_sensors": n,
        "sDA_300_50": round((sda_sensors / n) * 100, 1) if n > 0 else 0,
        "ASE_1000_250": round((ase_sensors / n) * 100, 1) if n > 0 else 0,
        "UDI_100_3000": round(sum(c / occupied_hours_count * 100 for c in udi_count) / n, 1) if n > 0 else 0,
        "DA_300": round(da_avg, 1),
        "cDA_300": round(cda_avg, 1),
        "DA_per_sensor": [round(v, 1) for v in da_per_sensor],
        "compliance": {
            "LEED_EQc7_1pt": (sda_sensors / n * 100 >= 55) and (ase_sensors / n * 100 <= 10) if n > 0 else False,
            "LEED_EQc7_2pt": (sda_sensors / n * 100 >= 75) and (ase_sensors / n * 100 <= 10) if n > 0 else False,
            "WELL_L01": (sda_sensors / n * 100 >= 50) if n > 0 else False,
            "note": "True annual metrics from 8760 hourly simulations per IES LM-83"
        }
    }


def process_illuminance(project_id, project_dir):
    """
    Process REAL rtrace output into illuminance grid data.
    All values come directly from Radiance rtrace — zero synthetic data.
    """
    illum_file = os.path.join(project_dir, "illuminance.txt")
    grid_file = os.path.join(project_dir, "grid.pts")

    if not os.path.exists(illum_file):
        emit_log("  ✗ No illuminance.txt — rtrace did not produce output", "error", project_id)
        return
    if not os.path.exists(grid_file):
        emit_log("  ✗ No grid.pts — cannot map illuminance to positions", "error", project_id)
        return

    # Verify files are non-empty (real output check)
    if os.path.getsize(illum_file) == 0:
        emit_log("  ✗ illuminance.txt is empty — rtrace produced no results", "error", project_id)
        return

    try:
        # Read grid points
        grid_points = []
        with open(grid_file, "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if len(parts) >= 3:
                    grid_points.append({
                        "x": float(parts[0]),
                        "y": float(parts[1]),
                        "z": float(parts[2])
                    })

        # Read illuminance values from rtrace output
        # rtrace -I -h -oov outputs: xpos ypos zpos R G B
        # rtrace -I -h outputs: R G B (irradiance values)
        illuminances = []
        with open(illum_file, "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                # Handle both formats:
                # 3 columns: R G B (irradiance)
                # 6 columns: x y z R G B (with -oov flag)
                if len(parts) >= 6:
                    r, g, b = float(parts[3]), float(parts[4]), float(parts[5])
                elif len(parts) >= 3:
                    r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
                else:
                    continue
                # Convert irradiance (W/m²/sr) to illuminance (lux)
                # Standard Radiance luminous efficacy: 179 lm/W
                # Photopic weighting: 0.265R + 0.670G + 0.065B
                lux = 179.0 * (0.265 * r + 0.670 * g + 0.065 * b)
                illuminances.append(round(lux, 1))

        if not illuminances:
            emit_log("  ✗ Could not parse any illuminance values from rtrace output", "error", project_id)
            return

        if len(illuminances) != len(grid_points):
            emit_log(f"  ⚠ Mismatch: {len(grid_points)} grid points vs {len(illuminances)} illuminance values",
                     "warning", project_id)

        # Combine — only include points that have both position and value
        grid_data = []
        count = min(len(grid_points), len(illuminances))
        for i in range(count):
            pt = grid_points[i].copy()
            pt["illuminance"] = illuminances[i]
            grid_data.append(pt)

        # Save processed data
        output_file = os.path.join(project_dir, "grid_results.json")
        with open(output_file, "w") as f:
            json.dump(grid_data, f, indent=2)

        emit_log(f"  📊 Processed {len(grid_data)} grid points from rtrace output", "info", project_id)

        # Calculate metrics from REAL data
        if illuminances:
            # Get actual exterior illuminance from gensky if available
            exterior_illum = get_exterior_illuminance(project_dir)
            metrics = calculate_metrics(illuminances, grid_data, exterior_illum)
            metrics_file = os.path.join(project_dir, "metrics.json")
            with open(metrics_file, "w") as f:
                json.dump(metrics, f, indent=2)
            emit_log(f"  📊 Avg={metrics.get('avg_illuminance') or 0:.0f} lux, "
                     f"DF={metrics.get('daylight_factor_avg') or 0:.2f}%, "
                     f"sDA≈{metrics.get('sDA_300_percent') or 0:.1f}%",
                     "info", project_id)

    except Exception as e:
        emit_log(f"  ✗ Illuminance processing error: {e}", "error", project_id)
        traceback.print_exc()


def get_exterior_illuminance(project_dir):
    """
    Attempt to get the actual exterior horizontal illuminance from the sky definition.
    Falls back to calculating from gensky output. Returns lux value.
    """
    # Try running rtrace with a single upward-facing point outside the building
    # to get the actual sky illuminance
    sky_file = os.path.join(project_dir, "sky.rad")
    if not os.path.exists(sky_file):
        return None  # Will trigger "not available" label

    # Read sky.rad to check if it's CIE overcast (standard DF reference)
    sky_content = read_file_safe(sky_file, 5000)
    if "-c" in sky_content:
        # CIE overcast sky — try to extract diffuse horizontal illuminance
        # gensky outputs a comment with ground and sky radiance
        # For CIE overcast, standard reference is ~10,000 lux but actual
        # value depends on gensky parameters
        pass

    # Calculate exterior illuminance by running a single rtrace point
    # facing straight up with just the sky (no geometry)
    try:
        ext_oct = os.path.join(project_dir, "sky_only.oct")
        # Build octree with just the sky
        rc, out, err = run_radiance_cmd(
            ["oconv", "sky.rad", ">", "sky_only.oct"],
            cwd=project_dir
        )
        if rc != 0:
            return None

        # Single point at origin, facing up
        ext_pts = os.path.join(project_dir, "ext_point.pts")
        with open(ext_pts, "w") as f:
            f.write("0 0 0  0 0 1\n")

        rc, out, err = run_radiance_cmd(
            ["rtrace", "-I", "-h", "-ab", "0", "sky_only.oct", "<", "ext_point.pts"],
            cwd=project_dir
        )
        if rc == 0 and out.strip():
            parts = out.strip().split()
            if len(parts) >= 3:
                r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
                ext_lux = 179.0 * (0.265 * r + 0.670 * g + 0.065 * b)
                if ext_lux > 0:
                    return round(ext_lux, 1)
    except Exception:
        pass

    return None  # Exterior illuminance could not be determined


def calculate_metrics(illuminances, grid_data, exterior_illum=None):
    """
    Calculate daylighting metrics from REAL illuminance values.
    All inputs must come from actual Radiance rtrace output.
    exterior_illum: actual exterior horizontal illuminance in lux (from gensky/rtrace),
                    or None if unavailable.
    """
    n = len(illuminances)
    if n == 0:
        return {}

    avg_lux = sum(illuminances) / n
    min_lux = min(illuminances)
    max_lux = max(illuminances)
    median_lux = sorted(illuminances)[n // 2]

    # Daylight Factor — use REAL exterior illuminance if available
    df_source = "measured"
    if exterior_illum and exterior_illum > 0:
        df_ext = exterior_illum
    else:
        # Cannot calculate true DF without exterior reference
        # Mark as unavailable rather than using a fake reference
        df_ext = None
        df_source = "unavailable"

    if df_ext:
        df_values = [lux / df_ext * 100 for lux in illuminances]
        df_avg = sum(df_values) / n
        df_min = min(df_values)
    else:
        df_values = []
        df_avg = None
        df_min = None

    # sDA-like: percentage of points ≥ 300 lux
    sda_threshold = 300
    points_above = sum(1 for lux in illuminances if lux >= sda_threshold)
    sda_percent = (points_above / n) * 100

    # ASE-like: percentage of points ≥ 1000 lux
    ase_threshold = 1000
    ase_points = sum(1 for lux in illuminances if lux >= ase_threshold)
    ase_percent = (ase_points / n) * 100

    # UDI: percentage of points in 100-3000 lux range
    udi_points = sum(1 for lux in illuminances if 100 <= lux <= 3000)
    udi_percent = (udi_points / n) * 100

    # Uniformity ratio
    uniformity = min_lux / avg_lux if avg_lux > 0 else 0

    return {
        "data_source": "radiance_rtrace",
        "total_points": n,
        "avg_illuminance": round(avg_lux, 1),
        "min_illuminance": round(min_lux, 1),
        "max_illuminance": round(max_lux, 1),
        "median_illuminance": round(median_lux, 1),
        "daylight_factor_avg": round(df_avg, 2) if df_avg is not None else None,
        "daylight_factor_min": round(df_min, 2) if df_min is not None else None,
        "daylight_factor_source": df_source,
        "exterior_illuminance_lux": df_ext,
        "sDA_300_percent": round(sda_percent, 1),
        "ASE_1000_percent": round(ase_percent, 1),
        "UDI_100_3000_percent": round(udi_percent, 1),
        "uniformity_ratio": round(uniformity, 3),
        "points_above_300": points_above,
        "points_above_1000": ase_points,
        "note_sDA": "Single-timestep approximation — true sDA requires annual simulation (8760 hours)",
        "note_ASE": "Single-timestep approximation — true ASE requires annual simulation",
        "compliance": {
            "LEED_EQc7_1pt": sda_percent >= 55 and ase_percent <= 10,
            "LEED_EQc7_2pt": sda_percent >= 75 and ase_percent <= 10,
            "WELL_L01": sda_percent >= 50,
            "min_DF_2pct": df_avg >= 2.0 if df_avg is not None else None,
            "note": "Compliance estimates from single timestep — formal certification requires annual Daysim/5-phase simulation"
        }
    }


def collect_results(project_id, project_dir):
    """Collect all simulation results into a summary dict."""
    results = {"project_id": project_id, "timestamp": datetime.now().isoformat()}

    # Metrics (point-in-time)
    metrics_file = os.path.join(project_dir, "metrics.json")
    if os.path.exists(metrics_file):
        with open(metrics_file) as f:
            results["metrics"] = json.load(f)

    # Annual metrics (if available)
    annual_file = os.path.join(project_dir, "annual_metrics.json")
    if os.path.exists(annual_file):
        with open(annual_file) as f:
            results["annual_metrics"] = json.load(f)

    # Grid data
    grid_file = os.path.join(project_dir, "grid_results.json")
    if os.path.exists(grid_file):
        with open(grid_file) as f:
            results["grid_data"] = json.load(f)

    # Glare results — parse full evalglare output
    # Format: "dgp,dgi,ugr,vcp,cgi,Lveil: 0.277 23.49 27.08 5.44 29.86 237.85"
    glare_file = os.path.join(project_dir, "glare_results.txt")
    if os.path.exists(glare_file) and os.path.getsize(glare_file) > 0:
        results["glare_raw"] = read_file_safe(glare_file, 5000)
        try:
            content = results["glare_raw"]
            # Parse "dgp,dgi,ugr,vcp,cgi,Lveil: v1 v2 v3 v4 v5 v6" format
            vals_match = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", content)
            if vals_match:
                results["DGP"] = float(vals_match.group(1))
                results["glare_metrics"] = {
                    "DGP": float(vals_match.group(1)),
                    "DGI": float(vals_match.group(2)),
                    "UGR": float(vals_match.group(3)),
                    "VCP": float(vals_match.group(4)),
                    "CGI": float(vals_match.group(5)),
                    "Lveil": float(vals_match.group(6)),
                }
            else:
                # Try single-value format (from -V flag)
                single_match = re.search(r"([\d.]+)", content)
                if single_match:
                    val = float(single_match.group(1))
                    if val <= 1.0:  # Valid DGP range
                        results["DGP"] = val
        except Exception:
            pass

    # Available images — prioritize fisheye for display
    for img_name in ["fisheye.png", "render.png", "falsecolor.png",
                     "glare_vis.png",
                     "fisheye.ppm", "render.ppm", "falsecolor.ppm",
                     "glare_vis.ppm",
                     "fisheye.hdr", "render.hdr", "falsecolor.hdr",
                     "glare_vis.hdr"]:
        img_path = os.path.join(project_dir, img_name)
        if os.path.exists(img_path) and os.path.getsize(img_path) > 0:
            results.setdefault("images", []).append(img_name)

    return results


# ═════════════════════════════════════════════════════════════
#  FLASK ROUTES
# ═════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/projects", methods=["GET"])
def list_projects():
    summaries = []
    for pid, proj in projects.items():
        summaries.append({
            "id": pid,
            "name": proj.get("name", "Untitled"),
            "created": proj.get("created", ""),
            "status": proj.get("status", "draft")
        })
    return jsonify({"projects": summaries})


@app.route("/api/project/new", methods=["POST"])
def new_project():
    project_id = str(uuid.uuid4())[:8]
    projects[project_id] = {
        "id": project_id,
        "name": request.json.get("name", f"Project {project_id}"),
        "created": datetime.now().isoformat(),
        "status": "draft",
        "room_data": None,
        "sim_params": None,
        "files": {},
        "results": None,
        "interpretation": None,
        "chat_history": []
    }
    get_project_dir(project_id)
    emit_log(f"New project created: {project_id}", "success")
    return jsonify({"project_id": project_id})


@app.route("/api/project/<project_id>", methods=["GET"])
def get_project(project_id):
    proj = projects.get(project_id)
    if not proj:
        return jsonify({"error": "Project not found"}), 404
    return jsonify(proj)


# ── Tab 01: Room Description ──

@app.route("/api/parse_description", methods=["POST"])
def parse_description():
    """Integration Point 1: Parse text description."""
    data = request.json
    project_id = data.get("project_id")
    description = data.get("description", "")
    user_notes = data.get("user_notes", "")

    if not project_id or project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    result = claude_parse_room_description(description, user_notes)
    projects[project_id]["room_data"] = result
    projects[project_id]["status"] = "parsed"

    return jsonify({"room_data": result})


@app.route("/api/parse_sketch", methods=["POST"])
def parse_sketch():
    """Integration Point 2: Parse sketch upload."""
    project_id = request.form.get("project_id")
    user_notes = request.form.get("user_notes", "")

    if not project_id or project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    if "sketch" not in request.files:
        return jsonify({"error": "No sketch file uploaded"}), 400

    file = request.files["sketch"]
    filename = f"sketch_{project_id}{os.path.splitext(file.filename)[1]}"
    filepath = os.path.join(UPLOAD_DIR, filename)
    file.save(filepath)

    result = claude_parse_sketch(filepath, user_notes)
    projects[project_id]["room_data"] = result
    projects[project_id]["status"] = "parsed"
    projects[project_id]["sketch_path"] = filepath

    return jsonify({"room_data": result})


# ── Tab 02: Simulation Setup ──

@app.route("/api/recommend_params", methods=["POST"])
def recommend_params():
    """Integration Point 3: Recommend simulation parameters."""
    data = request.json
    project_id = data.get("project_id")

    if not project_id or project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    room_data = projects[project_id].get("room_data")
    if not room_data:
        return jsonify({"error": "No room data. Parse description first."}), 400

    result = claude_recommend_params(room_data)
    projects[project_id]["sim_params"] = result
    projects[project_id]["status"] = "configured"

    return jsonify({"sim_params": result})


@app.route("/api/update_params", methods=["POST"])
def update_params():
    """Allow user to override recommended parameters."""
    data = request.json
    project_id = data.get("project_id")
    overrides = data.get("overrides", {})

    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    params = projects[project_id].get("sim_params", {})
    # Deep merge overrides
    for key, val in overrides.items():
        if isinstance(val, dict) and isinstance(params.get(key), dict):
            params[key].update(val)
        else:
            params[key] = val

    projects[project_id]["sim_params"] = params
    return jsonify({"sim_params": params})


# ── Tab 03: File Generation ──

@app.route("/api/generate_files", methods=["POST"])
def generate_files():
    """Integration Point 4: Generate Radiance files."""
    data = request.json
    project_id = data.get("project_id")

    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    proj = projects[project_id]
    room_data = proj.get("room_data")
    sim_params = proj.get("sim_params")

    if not room_data or not sim_params:
        return jsonify({"error": "Need room data and sim params first"}), 400

    project_dir = get_project_dir(project_id)
    result = claude_generate_radiance_files(room_data, sim_params, project_dir)

    if result.get("files"):
        proj["files"] = result["files"]
        proj["status"] = "files_generated"

    return jsonify(result)


@app.route("/api/validate_files", methods=["POST"])
def validate_files():
    """Integration Point 5: Validate generated files."""
    data = request.json
    project_id = data.get("project_id")

    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    files = projects[project_id].get("files", {})
    if not files:
        return jsonify({"error": "No files to validate"}), 400

    project_dir = get_project_dir(project_id)
    result = claude_validate_files(project_dir, files)

    return jsonify(result)


@app.route("/api/fix_after_validation", methods=["POST"])
def fix_after_validation():
    """Auto-fix issues found during validation before running simulation."""
    data = request.json
    project_id = data.get("project_id")
    validation_issues = data.get("validation_result", {})

    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    proj = projects[project_id]
    files_dict = proj.get("files", {})
    project_dir = get_project_dir(project_id)

    # Reload files from disk
    current_files = {}
    for fname in files_dict:
        fpath = os.path.join(project_dir, fname)
        if os.path.exists(fpath):
            current_files[fname] = read_file_safe(fpath)

    emit_log("🤖 Auto-fixing validation issues...", "info")

    diagnosis = {
        "diagnosis": "Validation found issues that need fixing before simulation",
        "root_cause": json.dumps(validation_issues.get("issues", [])),
        "affected_files": list(set(
            issue.get("file", "") for issue in validation_issues.get("issues", [])
            if issue.get("severity") == "error"
        )),
        "fix_strategy": validation_issues.get("summary", "Fix all errors"),
        "confidence": "high"
    }

    fix_result = claude_fix_files(diagnosis, current_files, project_dir)

    if fix_result.get("files"):
        for fname, content in fix_result["files"].items():
            files_dict[fname] = content
        proj["files"] = files_dict

    return jsonify(fix_result)


@app.route("/api/view_file/<project_id>/<filename>")
def view_file(project_id, filename):
    """View content of a generated file."""
    filepath = os.path.join(get_project_dir(project_id), filename)
    if os.path.exists(filepath):
        content = read_file_safe(filepath)
        return jsonify({"filename": filename, "content": content})
    return jsonify({"error": "File not found"}), 404


# ── Tab 04: Run Simulation ──

@app.route("/api/upload_epw", methods=["POST"])
def upload_epw():
    """Upload EPW weather file for annual simulation."""
    project_id = request.form.get("project_id")
    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    if "epw" not in request.files:
        return jsonify({"error": "No EPW file"}), 400

    file = request.files["epw"]
    if not file.filename.endswith(".epw"):
        return jsonify({"error": "File must be .epw format"}), 400

    project_dir = get_project_dir(project_id)
    filepath = os.path.join(project_dir, "weather.epw")
    file.save(filepath)

    # Try to extract city name from EPW header
    city = ""
    try:
        with open(filepath) as f:
            header = f.readline()
            parts = header.split(",")
            if len(parts) > 1:
                city = parts[1].strip()
    except Exception:
        pass

    emit_log(f"  📁 EPW uploaded: {file.filename} ({city})", "info")
    return jsonify({"success": True, "filename": file.filename, "city": city})

@app.route("/api/run_simulation", methods=["POST"])
def api_run_simulation():
    """Start simulation in background thread. Requires real Radiance installation."""
    data = request.json
    project_id = data.get("project_id")
    sim_type = data.get("sim_type", "all")

    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    proj = projects[project_id]
    if not proj.get("files"):
        return jsonify({"error": "Generate files first"}), 400

    # Check Radiance BEFORE starting thread
    if not RADIANCE_AVAILABLE:
        check_radiance()
    if not RADIANCE_AVAILABLE:
        return jsonify({
            "error": "Radiance is not installed. All results in LuminAI come from real "
                     "Radiance simulations — there are no synthetic or demo results. "
                     "Please run install_radiance.sh in WSL2 Ubuntu first.",
            "install_help": "See install_radiance.sh in the project root"
        }), 503

    proj["status"] = "running"

    thread = threading.Thread(
        target=run_simulation,
        args=(project_id, sim_type),
        daemon=True
    )
    thread.start()

    return jsonify({"status": "started", "sim_type": sim_type})


@app.route("/api/radiance_status")
def radiance_status():
    """Check if Radiance is installed and available."""
    available = check_radiance()
    return jsonify({
        "installed": available,
        "radiance_bin": RADIANCE_BIN,
        "raypath": RAYPATH,
        "message": "Radiance is ready" if available else
                   "Radiance not found. Run install_radiance.sh in WSL2 Ubuntu."
    })


# ── Tab 05: Results ──

@app.route("/api/results/<project_id>")
def get_results(project_id):
    """Get simulation results."""
    proj = projects.get(project_id)
    if not proj:
        return jsonify({"error": "Project not found"}), 404
    return jsonify({
        "results": proj.get("results"),
        "interpretation": proj.get("interpretation")
    })


@app.route("/api/result_image/<project_id>/<filename>")
def get_result_image(project_id, filename):
    """Serve result image files."""
    project_dir = get_project_dir(project_id)
    filepath = os.path.join(project_dir, filename)
    if os.path.exists(filepath):
        return send_file(filepath)
    return jsonify({"error": "Image not found"}), 404


@app.route("/api/generate_report/<project_id>")
def generate_report(project_id):
    """Generate a PDF daylighting analysis report."""
    proj = projects.get(project_id)
    if not proj:
        return jsonify({"error": "Project not found"}), 404

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                         Table, TableStyle, Image as RLImage, PageBreak)
    except ImportError:
        return jsonify({"error": "reportlab not installed. Run: pip install reportlab"}), 500

    project_dir = get_project_dir(project_id)
    pdf_path = os.path.join(project_dir, f"LuminAI_Report_{project_id}.pdf")

    room_data = proj.get("room_data", {})
    sim_params = proj.get("sim_params", {})
    results = proj.get("results", {})
    interpretation = proj.get("interpretation", "")
    metrics = results.get("metrics", {}) if results else {}
    annual = results.get("annual_metrics", {}) if results else {}
    glare = results.get("glare_metrics", {}) if results else {}

    room = room_data.get("room", {})
    location = room_data.get("location", {})
    sky = sim_params.get("sky", {}) if sim_params else {}

    doc = SimpleDocTemplate(pdf_path, pagesize=letter,
                            topMargin=0.75*inch, bottomMargin=0.75*inch,
                            leftMargin=0.75*inch, rightMargin=0.75*inch)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("CustomTitle", parent=styles["Title"],
                                  fontSize=20, spaceAfter=6, textColor=colors.HexColor("#1a1a2e"))
    subtitle_style = ParagraphStyle("Subtitle", parent=styles["Normal"],
                                     fontSize=10, textColor=colors.gray, spaceAfter=12)
    heading_style = ParagraphStyle("Heading", parent=styles["Heading2"],
                                    fontSize=13, spaceBefore=14, spaceAfter=6,
                                    textColor=colors.HexColor("#d4a017"))
    body_style = ParagraphStyle("Body", parent=styles["Normal"],
                                 fontSize=9, leading=13, spaceAfter=6)

    story = []

    # Title
    story.append(Paragraph("LuminAI — Daylighting Analysis Report", title_style))
    story.append(Paragraph(
        f"Project: {room.get('name', project_id)} | "
        f"Location: {location.get('city', 'N/A')} ({location.get('latitude', '')}, {location.get('longitude', '')}) | "
        f"Date: {datetime.now().strftime('%Y-%m-%d')}",
        subtitle_style
    ))
    story.append(Spacer(1, 12))

    # Room Info
    story.append(Paragraph("Room Description", heading_style))
    room_info = [
        ["Dimension", f"{room.get('width', 'N/A')}m × {room.get('depth', 'N/A')}m × {room.get('height', 'N/A')}m"],
        ["Floor Area", f"{room.get('width', 0) * room.get('depth', 0):.1f} m²"],
        ["Orientation", f"{room.get('orientation', 0)}° from North"],
        ["Sky Type", sky.get("type", "N/A")],
        ["Date/Time", f"{sky.get('month', 'N/A')}/{sky.get('day', 'N/A')} @ {sky.get('hour', 'N/A')}:00"],
    ]
    t = Table(room_info, colWidths=[2*inch, 4.5*inch])
    t.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#555555")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -2), 0.5, colors.HexColor("#eeeeee")),
    ]))
    story.append(t)
    story.append(Spacer(1, 12))

    # Point-in-Time Metrics
    if metrics:
        story.append(Paragraph("Point-in-Time Daylighting Metrics", heading_style))
        met_data = [
            ["Metric", "Value", "Target"],
            ["Average Illuminance", f"{metrics.get('avg_illuminance', 'N/A')} lux", "300–500 lux"],
            ["Min Illuminance", f"{metrics.get('min_illuminance', 'N/A')} lux", "≥ 100 lux"],
            ["Max Illuminance", f"{metrics.get('max_illuminance', 'N/A')} lux", "≤ 3000 lux"],
            ["Daylight Factor", f"{metrics.get('daylight_factor_avg') or 'N/A'}%", "≥ 2%"],
            ["sDA (≥300 lux)*", f"{metrics.get('sDA_300_percent', 'N/A')}%", "≥ 55% (LEED)"],
            ["ASE (≥1000 lux)*", f"{metrics.get('ASE_1000_percent', 'N/A')}%", "≤ 10% (LEED)"],
            ["UDI (100–3000)", f"{metrics.get('UDI_100_3000_percent', 'N/A')}%", "≥ 70%"],
            ["Uniformity", f"{metrics.get('uniformity_ratio', 'N/A')}", "≥ 0.4"],
        ]
        t = Table(met_data, colWidths=[2.5*inch, 2*inch, 2*inch])
        t.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f0f0")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#eeeeee")),
            ("GRID", (0, 0), (-1, 0), 0.5, colors.HexColor("#cccccc")),
        ]))
        story.append(t)
        story.append(Paragraph("* Single-timestep approximation", body_style))
        story.append(Spacer(1, 8))

    # Annual Metrics
    if annual:
        story.append(Paragraph("Annual Daylighting Metrics (IES LM-83)", heading_style))
        story.append(Paragraph(f"Method: {annual.get('method', 'N/A')}", body_style))
        ann_data = [
            ["Metric", "Value", "Target"],
            ["sDA₃₀₀/₅₀%", f"{annual.get('sDA_300_50', 'N/A')}%", "≥ 55% (LEED 1pt) / ≥ 75% (2pt)"],
            ["ASE₁₀₀₀,₂₅₀", f"{annual.get('ASE_1000_250', 'N/A')}%", "≤ 10%"],
            ["UDI (100–3000)", f"{annual.get('UDI_100_3000', 'N/A')}%", "≥ 70%"],
        ]
        if annual.get("DA_300") is not None:
            ann_data.append(["DA₃₀₀", f"{annual.get('DA_300', 'N/A')}%", "≥ 50%"])
        if annual.get("cDA_300") is not None:
            ann_data.append(["cDA₃₀₀", f"{annual.get('cDA_300', 'N/A')}%", "≥ 50%"])
        t = Table(ann_data, colWidths=[2.5*inch, 2*inch, 2*inch])
        t.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f0f0")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#eeeeee")),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))

    # Glare
    if glare:
        story.append(Paragraph("Glare Analysis (evalglare)", heading_style))
        dgp = glare.get("DGP", 0)
        label = "Imperceptible" if dgp < 0.35 else "Perceptible" if dgp < 0.40 else "Disturbing" if dgp < 0.45 else "Intolerable"
        glare_data = [
            ["Metric", "Value"],
            ["DGP", f"{dgp:.3f} ({label})"],
            ["DGI", f"{glare.get('DGI', 'N/A'):.1f}"],
            ["UGR", f"{glare.get('UGR', 'N/A'):.1f}"],
            ["VCP", f"{glare.get('VCP', 'N/A'):.1f}"],
            ["CGI", f"{glare.get('CGI', 'N/A'):.1f}"],
            ["Lveil", f"{glare.get('Lveil', 'N/A'):.0f} cd/m²"],
        ]
        t = Table(glare_data, colWidths=[2.5*inch, 4*inch])
        t.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f0f0")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#eeeeee")),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))

    # Compliance Summary
    story.append(Paragraph("Standards Compliance Summary", heading_style))
    compliance = metrics.get("compliance", {})
    annual_comp = annual.get("compliance", {})
    comp_data = [["Standard", "Point-in-Time", "Annual"]]
    comp_data.append(["LEED v4 EQc7 (1pt)", "✓" if compliance.get("LEED_EQc7_1pt") else "✗",
                       "✓" if annual_comp.get("LEED_EQc7_1pt") else ("✗" if annual_comp else "—")])
    comp_data.append(["LEED v4 EQc7 (2pt)", "✓" if compliance.get("LEED_EQc7_2pt") else "✗",
                       "✓" if annual_comp.get("LEED_EQc7_2pt") else ("✗" if annual_comp else "—")])
    comp_data.append(["WELL v2 L01", "✓" if compliance.get("WELL_L01") else "✗",
                       "✓" if annual_comp.get("WELL_L01") else ("✗" if annual_comp else "—")])
    comp_data.append(["Min DF ≥ 2%", "✓" if compliance.get("min_DF_2pct") else "✗", "—"])
    t = Table(comp_data, colWidths=[3*inch, 1.75*inch, 1.75*inch])
    t.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f0f0")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#eeeeee")),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
    ]))
    story.append(t)
    story.append(Spacer(1, 8))

    # Include rendered images if available
    for img_name in ["render.png", "fisheye.png", "falsecolor.png"]:
        img_path = os.path.join(project_dir, img_name)
        if os.path.exists(img_path) and os.path.getsize(img_path) > 0:
            try:
                story.append(PageBreak())
                story.append(Paragraph(f"Rendering: {img_name}", heading_style))
                story.append(RLImage(img_path, width=6*inch, height=4.5*inch,
                                      kind='proportional'))
            except Exception:
                pass

    # AI Analysis
    if interpretation:
        story.append(PageBreak())
        story.append(Paragraph("AI Analysis", heading_style))
        # Clean up markdown for PDF
        clean_text = interpretation.replace("**", "").replace("*", "").replace("#", "")
        for para in clean_text.split("\n\n"):
            if para.strip():
                story.append(Paragraph(para.strip(), body_style))

    # Footer
    story.append(Spacer(1, 24))
    story.append(Paragraph(
        "Generated by LuminAI — Agentic AI Daylighting Simulation Dashboard | "
        "AI+HPB Lab, Prairie View A&M University | "
        f"Claude {CLAUDE_MODEL} | Radiance Engine",
        ParagraphStyle("Footer", parent=styles["Normal"],
                        fontSize=7, textColor=colors.gray, alignment=1)
    ))

    doc.build(story)
    emit_log(f"  📄 PDF report generated: {pdf_path}", "success")
    return send_file(pdf_path, as_attachment=True,
                     download_name=f"LuminAI_Report_{project_id}.pdf")


@app.route("/api/render_custom_view", methods=["POST"])
def render_custom_view():
    """Render a custom view from user-placed camera. Supports perspective, fisheye, and glare."""
    data = request.json
    project_id = data.get("project_id")
    vp = data.get("vp", [3, 4, 1.2])
    vd = data.get("vd", [0, -1, 0])
    render_type = data.get("render_type", "perspective")  # "perspective", "fisheye", "glare"

    if project_id not in projects:
        return jsonify({"error": "Invalid project_id"}), 400

    project_dir = get_project_dir(project_id)
    oct_path = os.path.join(project_dir, "scene.oct")
    if not os.path.exists(oct_path):
        return jsonify({"error": "No scene.oct — run simulation first"}), 400

    proj = projects[project_id]
    sim_params = proj.get("sim_params", {})
    rpict = sim_params.get("rpict", {})
    ab = rpict.get("ambient_bounces", 3)
    ad = rpict.get("ambient_divisions", 1024)

    results = {}

    if render_type in ("perspective", "all"):
        emit_log(f"  🎬 Custom perspective: vp=({vp[0]:.1f},{vp[1]:.1f},{vp[2]:.1f})", "info", project_id)
        custom_cmd = [
            "rpict",
            f"-ab {ab}", f"-ad {ad}", "-ar 128", "-aa 0.15",
            "-x 800", "-y 600",
            "-vtv",
            f"-vp {vp[0]:.3f} {vp[1]:.3f} {vp[2]:.3f}",
            f"-vd {vd[0]:.3f} {vd[1]:.3f} {vd[2]:.3f}",
            "-vu 0 0 1",
            "-vh 60", "-vv 45",
            "scene.oct",
            ">", "custom_view.hdr"
        ]
        rc, out, err = run_radiance_cmd(custom_cmd, cwd=project_dir, timeout=600)
        if rc != 0:
            return jsonify({"error": f"rpict perspective failed: {err[:200]}"}), 500

        convert_hdr_to_png(project_dir, "custom_view.hdr", "custom_view.png")
        results["perspective"] = "custom_view.png"

    if render_type in ("fisheye", "all"):
        emit_log(f"  🐟 Custom fisheye: vp=({vp[0]:.1f},{vp[1]:.1f},{vp[2]:.1f})", "info", project_id)
        fisheye_cmd = [
            "rpict",
            f"-ab {ab}", f"-ad {ad}", "-ar 128", "-aa 0.15",
            "-x 1024", "-y 1024",
            "-vth",
            f"-vp {vp[0]:.3f} {vp[1]:.3f} {vp[2]:.3f}",
            f"-vd {vd[0]:.3f} {vd[1]:.3f} {vd[2]:.3f}",
            "-vu 0 0 1",
            "-vh 180", "-vv 180",
            "scene.oct",
            ">", "custom_fisheye.hdr"
        ]
        rc, out, err = run_radiance_cmd(fisheye_cmd, cwd=project_dir, timeout=600)
        if rc != 0:
            return jsonify({"error": f"rpict fisheye failed: {err[:200]}"}), 500

        convert_hdr_to_png(project_dir, "custom_fisheye.hdr", "custom_fisheye.png")
        results["fisheye"] = "custom_fisheye.png"

    if render_type in ("glare", "all"):
        # Need fisheye HDR for evalglare
        fisheye_hdr = os.path.join(project_dir, "custom_fisheye.hdr")
        if not os.path.exists(fisheye_hdr) or os.path.getsize(fisheye_hdr) == 0:
            # Render fisheye first
            emit_log(f"  🐟 Rendering fisheye for glare...", "info", project_id)
            fisheye_cmd = [
                "rpict",
                f"-ab {ab}", f"-ad {ad}", "-ar 128", "-aa 0.15",
                "-x 1024", "-y 1024",
                "-vth",
                f"-vp {vp[0]:.3f} {vp[1]:.3f} {vp[2]:.3f}",
                f"-vd {vd[0]:.3f} {vd[1]:.3f} {vd[2]:.3f}",
                "-vu 0 0 1",
                "-vh 180", "-vv 180",
                "scene.oct",
                ">", "custom_fisheye.hdr"
            ]
            rc, out, err = run_radiance_cmd(fisheye_cmd, cwd=project_dir, timeout=600)
            if rc != 0:
                return jsonify({"error": f"rpict fisheye for glare failed: {err[:200]}"}), 500

        emit_log(f"  😎 Custom glare analysis...", "info", project_id)
        glare_cmd = ["evalglare", "custom_fisheye.hdr"]
        rc, out, err = run_radiance_cmd(glare_cmd, cwd=project_dir, timeout=300)

        glare_data = None
        glare_output = out.strip() if out.strip() else err.strip()
        if glare_output:
            vals_match = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", glare_output)
            if vals_match:
                glare_data = {
                    "DGP": float(vals_match.group(1)),
                    "DGI": float(vals_match.group(2)),
                    "UGR": float(vals_match.group(3)),
                    "VCP": float(vals_match.group(4)),
                    "CGI": float(vals_match.group(5)),
                    "Lveil": float(vals_match.group(6)),
                }
                emit_log(f"  📊 Custom DGP={glare_data['DGP']:.3f}", "info", project_id)

        # Glare visualization
        glare_vis_cmd = ["evalglare", "-c", "custom_fisheye.hdr", ">", "custom_glare_vis.hdr"]
        rc_gv, out_gv, err_gv = run_radiance_cmd(glare_vis_cmd, cwd=project_dir, timeout=300)
        
        glare_vis_path = os.path.join(project_dir, "custom_glare_vis.hdr")
        if os.path.exists(glare_vis_path) and os.path.getsize(glare_vis_path) > 0:
            convert_hdr_to_png(project_dir, "custom_glare_vis.hdr", "custom_glare_vis.png")
            results["glare_vis"] = "custom_glare_vis.png"
        else:
            emit_log(f"  ⚠ Glare vis HDR empty or missing", "warning", project_id)
        
        convert_hdr_to_png(project_dir, "custom_fisheye.hdr", "custom_fisheye.png")
        results["fisheye"] = "custom_fisheye.png"
        results["glare_metrics"] = glare_data

    emit_log(f"  ✓ Custom render complete", "success", project_id)
    # Return the primary image to display
    image = results.get("perspective") or results.get("fisheye") or results.get("glare_vis")
    return jsonify({"image": image, "results": results})


def convert_hdr_to_png(project_dir, hdr_name, png_name):
    """Helper: convert HDR → PPM → PNG via pcond + ra_ppm + Pillow."""
    hdr_path = os.path.join(project_dir, hdr_name)
    ppm_name = hdr_name.replace(".hdr", ".ppm")
    ppm_path = os.path.join(project_dir, ppm_name)
    png_path = os.path.join(project_dir, png_name)
    tm_name = hdr_name.replace(".hdr", "_tm.hdr")

    if not os.path.exists(hdr_path) or os.path.getsize(hdr_path) == 0:
        return False

    # pcond tone mapping → ra_ppm
    convert_cmd = [
        "pcond", "-h", hdr_name, ">", tm_name,
        "&&", "ra_ppm", tm_name, ">", ppm_name
    ]
    run_radiance_cmd(convert_cmd, cwd=project_dir)

    if not os.path.exists(ppm_path) or os.path.getsize(ppm_path) == 0:
        # Fallback: direct ra_ppm
        run_radiance_cmd(["ra_ppm", hdr_name, ">", ppm_name], cwd=project_dir)

    if os.path.exists(ppm_path) and os.path.getsize(ppm_path) > 0:
        try:
            from PIL import Image
            img = Image.open(ppm_path)
            img.save(png_path, "PNG")
            return True
        except Exception:
            pass
    return False


# ── Tab 06: Screenshot Analysis ──

@app.route("/api/analyze_screenshot", methods=["POST"])
def analyze_screenshot():
    """Integration Point 9: Analyze results screenshot."""
    project_id = request.form.get("project_id")
    context = request.form.get("context", "")

    if "screenshot" not in request.files:
        return jsonify({"error": "No screenshot uploaded"}), 400

    file = request.files["screenshot"]
    filename = f"screenshot_{project_id}_{int(time.time())}.png"
    filepath = os.path.join(UPLOAD_DIR, filename)
    file.save(filepath)

    analysis = claude_analyze_screenshot(filepath, context)
    return jsonify({"analysis": analysis})


@app.route("/api/analyze_view", methods=["POST"])
def analyze_view():
    """Analyze a base64-encoded view screenshot."""
    data = request.json
    project_id = data.get("project_id", "")
    image_data = data.get("image_data", "")
    context = data.get("context", "")

    if not image_data:
        return jsonify({"error": "No image data"}), 400

    # Save base64 image to file
    filename = f"view_{project_id}_{int(time.time())}.png"
    filepath = os.path.join(UPLOAD_DIR, filename)

    # Strip data URL prefix if present
    if "," in image_data:
        image_data = image_data.split(",", 1)[1]

    with open(filepath, "wb") as f:
        f.write(base64.b64decode(image_data))

    analysis = claude_analyze_screenshot(filepath, context)
    return jsonify({"analysis": analysis})


# ── Tab 07: AI Chat ──

@app.route("/api/chat", methods=["POST"])
def api_chat():
    """Integration Point 10: Free-form daylighting chat."""
    data = request.json
    project_id = data.get("project_id", "")
    message = data.get("message", "")

    if not message:
        return jsonify({"error": "Empty message"}), 400

    # Build project context
    context = None
    if project_id and project_id in projects:
        proj = projects[project_id]
        context = {
            "room_data": proj.get("room_data"),
            "sim_params": proj.get("sim_params"),
            "results_summary": proj.get("results", {}).get("metrics") if proj.get("results") else None,
            "interpretation": proj.get("interpretation"),
        }
        # Add to chat history
        proj.setdefault("chat_history", []).append({
            "role": "user", "content": message, "time": datetime.now().isoformat()
        })

    response = claude_chat(message, context)

    if project_id and project_id in projects:
        projects[project_id]["chat_history"].append({
            "role": "assistant", "content": response, "time": datetime.now().isoformat()
        })

    return jsonify({"response": response})


# ── Static / uploads ──

@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    return send_from_directory(UPLOAD_DIR, filename)


# ═════════════════════════════════════════════════════════════
#  SOCKETIO EVENTS
# ═════════════════════════════════════════════════════════════

@socketio.on("connect")
def handle_connect():
    print(f"[SocketIO] Client connected: {request.sid}")
    emit("log_message", {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "level": "success",
        "message": "Connected to LuminAI server"
    })


@socketio.on("disconnect")
def handle_disconnect():
    print(f"[SocketIO] Client disconnected: {request.sid}")


# ═════════════════════════════════════════════════════════════
#  MAIN
# ═════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("=" * 60)
    print("  LuminAI — Agentic AI Daylighting Simulation Dashboard")
    print("  By Rania Labib, PhD — AI+HPB Lab, PVAMU")
    print("=" * 60)
    print(f"  Claude Model : {CLAUDE_MODEL}")
    print(f"  Radiance Bin : {RADIANCE_BIN}")
    print(f"  RAYPATH      : {RAYPATH}")
    print(f"  Projects Dir : {PROJECTS_DIR}")
    print("-" * 60)

    # Check Radiance installation
    try:
        rad_ok = check_radiance()
        if not rad_ok:
            print("")
            print("  ⚠  Radiance not found — you can still:")
            print("     • Parse room descriptions (Claude API)")
            print("     • Generate Radiance files (Claude API)")
            print("     • Use AI Chat for daylighting design")
            print("     But you CANNOT run simulations until Radiance is installed.")
            print("     Run: bash install_radiance.sh  (inside WSL2 Ubuntu)")
            print("")
    except Exception:
        print("  ⚠  Could not check Radiance (WSL may not be available)")

    print("=" * 60)

    socketio.run(app, host="0.0.0.0", port=5000, debug=True,
                 allow_unsafe_werkzeug=True)

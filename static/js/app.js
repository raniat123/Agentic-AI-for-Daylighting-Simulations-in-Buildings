/* ═══════════════════════════════════════════════════════════
   LuminAI — Client-Side Application
   ═══════════════════════════════════════════════════════════ */

// ── Global State ──
let currentProject = null;
let socket = null;

// ── DOM Ready ──
document.addEventListener("DOMContentLoaded", () => {
    initSocket();
    initTabs();
    initTab01();
    initTab02();
    initTab03();
    initTab04();
    initTab05();
    initTab06();
    initTab07();
    initModal();
    checkRadianceStatus();
});

// ═══════════════ RADIANCE STATUS CHECK ═══════════════

async function checkRadianceStatus() {
    try {
        const resp = await fetch("/api/radiance_status");
        const data = await resp.json();
        if (!data.installed) {
            addLogEntry({
                timestamp: new Date().toLocaleTimeString(),
                level: "warning",
                message: "⚠ Radiance is NOT installed. You can parse descriptions and generate files, " +
                         "but running simulations requires Radiance. See install_radiance.sh."
            });
        }
    } catch (e) {
        // Server not yet ready, that's fine
    }
}

// ═══════════════ SOCKET.IO ═══════════════

function initSocket() {
    socket = io();

    socket.on("connect", () => {
        console.log("[LuminAI] Socket connected");
        setStatus("Connected", "ready");
    });

    socket.on("disconnect", () => {
        setStatus("Disconnected", "error");
    });

    socket.on("log_message", (data) => {
        addLogEntry(data);
    });

    socket.on("sim_status", (data) => {
        handleSimStatus(data);
    });

    socket.on("sim_progress", (data) => {
        handleSimProgress(data);
    });

    socket.on("sim_results", (data) => {
        handleSimResults(data);
    });

    socket.on("sim_diagnosis", (data) => {
        handleSimDiagnosis(data);
    });

    socket.on("sim_fix", (data) => {
        handleSimFix(data);
    });
}

// ═══════════════ STATUS BAR ═══════════════

function setStatus(text, state) {
    const dot = document.getElementById("statusDot");
    const label = document.getElementById("statusText");
    label.textContent = text;
    dot.className = "status-indicator" + (state === "busy" ? " busy" : state === "error" ? " error" : "");
}

// ═══════════════ TAB NAVIGATION ═══════════════

function initTabs() {
    document.querySelectorAll(".tab").forEach(tab => {
        tab.addEventListener("click", () => {
            document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
            document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
            tab.classList.add("active");
            document.getElementById(tab.dataset.tab).classList.add("active");
        });
    });
}

function switchTab(tabId) {
    document.querySelectorAll(".tab").forEach(t => {
        t.classList.toggle("active", t.dataset.tab === tabId);
    });
    document.querySelectorAll(".tab-panel").forEach(p => {
        p.classList.toggle("active", p.id === tabId);
    });
}

// ═══════════════ PROJECT MANAGEMENT ═══════════════

async function createProject(name) {
    try {
        const resp = await fetch("/api/project/new", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: name || "New Project" })
        });
        const data = await resp.json();
        currentProject = data.project_id;
        document.getElementById("projectLabel").textContent = `Project: ${currentProject}`;
        return data.project_id;
    } catch (e) {
        console.error("Failed to create project:", e);
        return null;
    }
}

async function ensureProject() {
    if (!currentProject) {
        await createProject("LuminAI Project");
    }
    return currentProject;
}

// ═══════════════ TAB 01: Room Description ═══════════════

function initTab01() {
    // Mode toggle
    document.querySelectorAll(".mode-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            document.querySelectorAll(".mode-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            const mode = btn.dataset.mode;
            document.getElementById("textMode").classList.toggle("hidden", mode !== "text");
            document.getElementById("sketchMode").classList.toggle("hidden", mode !== "sketch");
        });
    });

    // Sketch upload
    const sketchInput = document.getElementById("sketchInput");
    const dropZone = document.getElementById("sketchDropZone");
    const preview = document.getElementById("sketchPreview");

    sketchInput.addEventListener("change", (e) => {
        if (e.target.files[0]) {
            showSketchPreview(e.target.files[0]);
        }
    });

    dropZone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropZone.classList.add("drag-over");
    });

    dropZone.addEventListener("dragleave", () => {
        dropZone.classList.remove("drag-over");
    });

    dropZone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropZone.classList.remove("drag-over");
        if (e.dataTransfer.files[0]) {
            showSketchPreview(e.dataTransfer.files[0]);
            sketchInput.files = e.dataTransfer.files;
        }
    });

    // Parse button
    document.getElementById("btnParse").addEventListener("click", parseRoomDescription);

    // New project button
    document.getElementById("btnNewProject").addEventListener("click", async () => {
        const name = prompt("Project name:", "LuminAI Project");
        if (name) await createProject(name);
    });

    // Continue button
    document.getElementById("btnToSetup").addEventListener("click", () => switchTab("tab02"));
}

function showSketchPreview(file) {
    const preview = document.getElementById("sketchPreview");
    const reader = new FileReader();
    reader.onload = (e) => {
        preview.src = e.target.result;
        preview.classList.remove("hidden");
    };
    reader.readAsDataURL(file);
}

async function parseRoomDescription() {
    await ensureProject();
    const isSketch = document.querySelector(".mode-btn.active").dataset.mode === "sketch";
    const userNotes = document.getElementById("userNotes").value;

    setStatus("Parsing with Claude...", "busy");
    document.getElementById("btnParse").disabled = true;
    const startTime = performance.now();

    try {
        let result;
        if (isSketch) {
            const fileInput = document.getElementById("sketchInput");
            if (!fileInput.files[0]) {
                alert("Please upload a sketch first");
                return;
            }
            const formData = new FormData();
            formData.append("project_id", currentProject);
            formData.append("sketch", fileInput.files[0]);
            formData.append("user_notes", userNotes);

            const resp = await fetch("/api/parse_sketch", {
                method: "POST",
                body: formData
            });
            result = await resp.json();
        } else {
            const description = document.getElementById("roomDescription").value;
            if (!description.trim()) {
                alert("Please enter a room description");
                return;
            }
            const resp = await fetch("/api/parse_description", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    project_id: currentProject,
                    description: description,
                    user_notes: userNotes
                })
            });
            result = await resp.json();
        }

        const elapsed = ((performance.now() - startTime) / 1000).toFixed(1);
        displayParsedResult(result.room_data);
        setStatus(`Room parsed in ${elapsed}s`, "ready");

        // Show parse time on dashboard
        const parseTimeEl = document.getElementById("parseTime");
        if (parseTimeEl) parseTimeEl.textContent = `⏱ Parse time: ${elapsed}s`;
    } catch (e) {
        console.error("Parse error:", e);
        setStatus("Parse failed", "error");
    } finally {
        document.getElementById("btnParse").disabled = false;
    }
}

function displayParsedResult(data) {
    const container = document.getElementById("parsedResult");

    if (data.error) {
        container.innerHTML = `<div style="color: var(--error)">Parse error: ${data.error}</div>`;
        if (data.raw_response) {
            container.innerHTML += `<pre>${escapeHtml(data.raw_response)}</pre>`;
        }
        return;
    }

    container.textContent = JSON.stringify(data, null, 2);
    document.getElementById("btnToSetup").classList.remove("hidden");

    // Draw geometry — use computed polygon if available, else rectangle fallback
    if (data.computed && data.computed.vertices && data.computed.vertices.length >= 3) {
        drawPolygonPreview(data.computed, data.windows || []);
    } else {
        drawGeometryPreview(data);
    }
}

function drawGeometryPreview(data) {
    const canvas = document.getElementById("geomCanvas");
    if (!canvas) { console.error("geomCanvas not found"); return; }
    const room = data.room;
    if (!room) { console.error("No room data"); return; }

    // Ensure room has required dimensions with defaults
    room.width = room.width || 6;
    room.depth = room.depth || 5;
    room.height = room.height || 3;

    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    const windows = data.windows || [];
    const surfaces = data.surfaces || {};

    ctx.fillStyle = "#111827";
    ctx.fillRect(0, 0, W, H);

    // Build window legend entries
    const legend = [];
    windows.forEach((win, i) => {
        const label = `W${i + 1}`;
        legend.push({
            label,
            wall: win.wall || '?',
            width: win.width || 0,
            height: win.height || 0,
            sill: win.z_offset || 0,
            offset: win.x_offset || 0,
            glazing: win.glazing_type || 'clear',
            transmittance: win.transmittance || 0.6,
        });
        win._label = label;
    });

    // ── Layout: Plan (top), 4 elevations (2×2 grid), Legend (bottom) ──
    const planH = 200;
    const elevH = 170;
    const gap = 10;
    const halfW = (W - gap) / 2;
    const elevY1 = planH + gap;
    const elevY2 = elevY1 + elevH + gap;
    const legendY = elevY2 + elevH + gap;

    drawPlanView(ctx, 0, 0, W, planH, room, windows);
    drawElev(ctx, 0, elevY1, halfW, elevH, room, windows, "south");
    drawElev(ctx, halfW + gap, elevY1, halfW, elevH, room, windows, "north");
    drawElev(ctx, 0, elevY2, halfW, elevH, room, windows, "east");
    drawElev(ctx, halfW + gap, elevY2, halfW, elevH, room, windows, "west");
    drawLegend(ctx, 0, legendY, W, H - legendY, room, legend, surfaces);
}

function drawPlanView(ctx, ox, oy, w, h, room, windows) {
    const margin = 35;
    const scaleX = (w - 2 * margin) / room.width;
    const scaleY = (h - 2 * margin - 20) / room.depth;
    const scale = Math.min(scaleX, scaleY);
    const rx = ox + (w - room.width * scale) / 2;
    const ry = oy + margin;

    // Title
    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 11px Inter, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("PLAN VIEW", ox + w / 2, oy + 14);

    // Grid
    ctx.strokeStyle = "rgba(255,255,255,0.04)";
    ctx.lineWidth = 0.5;
    for (let gx = 0; gx <= room.width; gx += 1) {
        const x = rx + gx * scale;
        ctx.beginPath(); ctx.moveTo(x, ry); ctx.lineTo(x, ry + room.depth * scale); ctx.stroke();
    }
    for (let gy = 0; gy <= room.depth; gy += 1) {
        const y = ry + gy * scale;
        ctx.beginPath(); ctx.moveTo(rx, y); ctx.lineTo(rx + room.width * scale, y); ctx.stroke();
    }

    // Room
    ctx.fillStyle = "rgba(212, 160, 23, 0.04)";
    ctx.fillRect(rx, ry, room.width * scale, room.depth * scale);
    ctx.strokeStyle = "#3a4f7a";
    ctx.lineWidth = 2;
    ctx.strokeRect(rx, ry, room.width * scale, room.depth * scale);

    // Windows with labels
    windows.forEach(win => {
        ctx.fillStyle = "rgba(96, 165, 250, 0.7)";
        let wx, wy, ww, wh, lx, ly;
        if (win.wall === "south") {
            wx = rx + (win.x_offset || 0) * scale;
            wy = ry + room.depth * scale - 3;
            ww = win.width * scale; wh = 6;
            lx = wx + ww / 2; ly = wy + 16;
        } else if (win.wall === "north") {
            wx = rx + (win.x_offset || 0) * scale;
            wy = ry - 3; ww = win.width * scale; wh = 6;
            lx = wx + ww / 2; ly = wy - 5;
        } else if (win.wall === "east") {
            wy = ry + (win.x_offset || 0) * scale;
            wx = rx + room.width * scale - 3;
            ww = 6; wh = win.width * scale;
            lx = wx + 14; ly = wy + wh / 2;
        } else if (win.wall === "west") {
            wy = ry + (win.x_offset || 0) * scale;
            wx = rx - 3; ww = 6; wh = win.width * scale;
            lx = wx - 10; ly = wy + wh / 2;
        } else return;
        ctx.fillRect(wx, wy, ww, wh);
        // Label
        ctx.fillStyle = "#60a5fa";
        ctx.font = "bold 9px JetBrains Mono";
        ctx.textAlign = "center";
        ctx.fillText(win._label || "", lx, ly);
    });

    // Dimensions
    ctx.fillStyle = "#8896b3";
    ctx.strokeStyle = "#5a6a8a";
    ctx.lineWidth = 0.5;
    ctx.font = "10px JetBrains Mono";
    // Width
    const dimY = ry + room.depth * scale + 16;
    ctx.beginPath(); ctx.moveTo(rx, dimY); ctx.lineTo(rx + room.width * scale, dimY); ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillText(`${room.width}m`, rx + room.width * scale / 2, dimY + 12);
    // Depth
    const dimX = rx + room.width * scale + 14;
    ctx.beginPath(); ctx.moveTo(dimX, ry); ctx.lineTo(dimX, ry + room.depth * scale); ctx.stroke();
    ctx.save();
    ctx.translate(dimX + 12, ry + room.depth * scale / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(`${room.depth}m`, 0, 0);
    ctx.restore();

    // N arrow + compass
    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 10px Inter";
    ctx.textAlign = "center";
    ctx.fillText("N", rx - 16, ry + 4);
    ctx.beginPath();
    ctx.moveTo(rx - 16, ry + 7); ctx.lineTo(rx - 20, ry + 15); ctx.lineTo(rx - 12, ry + 15);
    ctx.closePath(); ctx.fill();
    ctx.fillStyle = "#5a6a8a"; ctx.font = "8px Inter";
    ctx.fillText("S", rx + room.width * scale / 2, ry + room.depth * scale + 28);
    ctx.fillText("E", rx + room.width * scale + 8, ry + room.depth * scale / 2 + 3);
    ctx.fillText("W", rx - 8, ry + room.depth * scale / 2 + 3);
}

function drawElev(ctx, ox, oy, w, h, room, windows, wall) {
    const margin = 25;
    const isNS = (wall === "south" || wall === "north");
    const wallWidth = isNS ? room.width : room.depth;
    const wallHeight = room.height;

    const scaleX = (w - 2 * margin) / wallWidth;
    const scaleY = (h - 2 * margin - 10) / wallHeight;
    const scale = Math.min(scaleX, scaleY);

    const rx = ox + (w - wallWidth * scale) / 2;
    const ry = oy + margin + 5;

    // Title
    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 9px Inter, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(`${wall.toUpperCase()} ELEVATION`, ox + w / 2, oy + 12);

    // Grid (1m)
    ctx.strokeStyle = "rgba(255,255,255,0.04)";
    ctx.lineWidth = 0.5;
    for (let gx = 0; gx <= wallWidth; gx += 1) {
        const x = rx + gx * scale;
        ctx.beginPath(); ctx.moveTo(x, ry); ctx.lineTo(x, ry + wallHeight * scale); ctx.stroke();
    }
    for (let gy = 0; gy <= wallHeight; gy += 1) {
        const y = ry + (wallHeight - gy) * scale;
        ctx.beginPath(); ctx.moveTo(rx, y); ctx.lineTo(rx + wallWidth * scale, y); ctx.stroke();
    }

    // Wall
    ctx.fillStyle = "rgba(100, 120, 150, 0.06)";
    ctx.fillRect(rx, ry, wallWidth * scale, wallHeight * scale);
    ctx.strokeStyle = "#3a4f7a";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(rx, ry, wallWidth * scale, wallHeight * scale);

    // Floor line
    const floorY = ry + wallHeight * scale;
    ctx.strokeStyle = "#5a6a8a";
    ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(rx - 3, floorY); ctx.lineTo(rx + wallWidth * scale + 3, floorY); ctx.stroke();
    ctx.setLineDash([]);

    // Windows
    const wallWindows = windows.filter(win => win.wall === wall);
    wallWindows.forEach(win => {
        const wx = rx + (win.x_offset || 0) * scale;
        const wz = ry + (wallHeight - (win.z_offset || 0) - win.height) * scale;
        const ww = win.width * scale;
        const wh = win.height * scale;

        ctx.fillStyle = "rgba(96, 165, 250, 0.2)";
        ctx.fillRect(wx, wz, ww, wh);
        ctx.strokeStyle = "#60a5fa";
        ctx.lineWidth = 1.5;
        ctx.strokeRect(wx, wz, ww, wh);

        // X pattern
        ctx.strokeStyle = "rgba(96, 165, 250, 0.25)";
        ctx.lineWidth = 0.5;
        ctx.beginPath();
        ctx.moveTo(wx, wz); ctx.lineTo(wx + ww, wz + wh);
        ctx.moveTo(wx + ww, wz); ctx.lineTo(wx, wz + wh);
        ctx.stroke();

        // Window label (letter only — details in legend)
        ctx.fillStyle = "#60a5fa";
        ctx.font = "bold 10px JetBrains Mono";
        ctx.textAlign = "center";
        ctx.fillText(win._label || "", wx + ww / 2, wz + wh / 2 + 4);
    });

    // Height dimension (left)
    ctx.fillStyle = "#8896b3";
    ctx.font = "8px JetBrains Mono";
    ctx.strokeStyle = "#5a6a8a";
    ctx.lineWidth = 0.5;
    ctx.beginPath(); ctx.moveTo(rx - 6, ry); ctx.lineTo(rx - 6, floorY); ctx.stroke();
    ctx.save();
    ctx.translate(rx - 14, ry + wallHeight * scale / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.textAlign = "center";
    ctx.fillText(`${wallHeight}m`, 0, 0);
    ctx.restore();

    // Width dimension (bottom)
    const dimY2 = floorY + 10;
    ctx.beginPath(); ctx.moveTo(rx, dimY2); ctx.lineTo(rx + wallWidth * scale, dimY2); ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillText(`${wallWidth}m`, rx + wallWidth * scale / 2, dimY2 + 10);

    // "No windows" label for empty walls
    if (wallWindows.length === 0) {
        ctx.fillStyle = "#3a4f7a";
        ctx.font = "italic 8px Inter";
        ctx.textAlign = "center";
        ctx.fillText("(no windows)", rx + wallWidth * scale / 2, ry + wallHeight * scale / 2 + 3);
    }
}

function drawLegend(ctx, ox, oy, w, h, room, legend, surfaces) {
    // Background
    ctx.fillStyle = "rgba(30, 45, 74, 0.3)";
    ctx.fillRect(ox + 8, oy, w - 16, h);

    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 10px Inter";
    ctx.textAlign = "left";
    ctx.fillText("DIMENSIONS & PROPERTIES", ox + 14, oy + 14);

    let y = oy + 28;
    ctx.font = "9px JetBrains Mono, monospace";

    // Room dimensions
    ctx.fillStyle = "#8896b3";
    ctx.fillText(`Room: ${room.width}m × ${room.depth}m × ${room.height}m`, ox + 14, y);
    ctx.fillText(`Floor area: ${(room.width * room.depth).toFixed(1)} m²`, ox + 260, y);
    y += 14;
    ctx.fillText(`Volume: ${(room.width * room.depth * room.height).toFixed(1)} m³`, ox + 14, y);
    y += 14;

    // Surface reflectances
    const fl = surfaces.floor || {};
    const cl = surfaces.ceiling || {};
    const wl = surfaces.walls || {};
    ctx.fillText(`Surfaces: floor ρ=${fl.reflectance || '?'}  walls ρ=${wl.reflectance || '?'}  ceiling ρ=${cl.reflectance || '?'}`, ox + 14, y);
    y += 16;

    // Window table
    if (legend.length > 0) {
        ctx.fillStyle = "#5a6a8a";
        ctx.font = "8px JetBrains Mono";
        ctx.fillText("LABEL   WALL     WIDTH    HEIGHT   SILL     OFFSET   GLAZING     τ", ox + 14, y);
        y += 2;
        ctx.strokeStyle = "#2a3a5a";
        ctx.beginPath(); ctx.moveTo(ox + 14, y); ctx.lineTo(ox + w - 14, y); ctx.stroke();
        y += 10;

        ctx.fillStyle = "#e8ecf4";
        ctx.font = "9px JetBrains Mono";
        legend.forEach(item => {
            ctx.fillStyle = "#60a5fa";
            ctx.fillText(item.label, ox + 14, y);
            ctx.fillStyle = "#e8ecf4";
            ctx.fillText(item.wall, ox + 72, y);
            ctx.fillText(`${item.width}m`, ox + 135, y);
            ctx.fillText(`${item.height}m`, ox + 200, y);
            ctx.fillText(`${item.sill}m`, ox + 268, y);
            ctx.fillText(`${item.offset}m`, ox + 335, y);
            ctx.fillText(item.glazing, ox + 400, y);
            ctx.fillText(item.transmittance.toFixed(2), ox + 490, y);
            y += 13;
        });
    }
}

// ═══════════════ POLYGON GEOMETRY VIEWER (Complex Shapes) ═══════════════

function setupHiDPICanvas(canvas, logicalW, logicalH) {
    const dpr = window.devicePixelRatio || 1;
    canvas.width = logicalW * dpr;
    canvas.height = logicalH * dpr;
    canvas.style.width = logicalW + 'px';
    canvas.style.height = logicalH + 'px';
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    return { ctx, W: logicalW, H: logicalH };
}

function drawPolygonPreview(comp, windows) {
    const canvas = document.getElementById("geomCanvas");
    if (!canvas) return;
    const { ctx, W, H } = setupHiDPICanvas(canvas, 540, 700);
    const vertices = comp.vertices || [];

    ctx.fillStyle = "#111827";
    ctx.fillRect(0, 0, W, H);

    if (vertices.length < 3) {
        ctx.fillStyle = "#5a6a8a";
        ctx.font = "14px Inter";
        ctx.textAlign = "center";
        ctx.fillText("No valid polygon (need 3+ vertices)", W/2, H/2);
        return;
    }

    const [minX, minY, maxX, maxY] = comp.bounds || [0, 0, 6, 5];
    const rangeX = maxX - minX || 1;
    const rangeY = maxY - minY || 1;
    const height = comp.height || 3;

    // Layout: plan (top 50%), legend (bottom 50%)
    const planH = H * 0.52;
    const infoY = planH + 8;

    // ═══ PLAN VIEW ═══
    const pm = 40;
    const psX = (W - 2 * pm) / rangeX;
    const psY = (planH - 2 * pm) / rangeY;
    const ps = Math.min(psX, psY);
    const pOffX = (W - rangeX * ps) / 2;
    const pOffY = pm;

    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 13px Inter";
    ctx.textAlign = "center";
    ctx.fillText("PLAN VIEW", W / 2, 14);

    // Grid (1m)
    ctx.strokeStyle = "rgba(255,255,255,0.04)";
    ctx.lineWidth = 0.5;
    for (let gx = Math.floor(minX); gx <= Math.ceil(maxX); gx++) {
        const x = pOffX + (gx - minX) * ps;
        ctx.beginPath(); ctx.moveTo(x, pOffY); ctx.lineTo(x, pOffY + rangeY * ps); ctx.stroke();
    }
    for (let gy = Math.floor(minY); gy <= Math.ceil(maxY); gy++) {
        const y = pOffY + (maxY - gy) * ps;
        ctx.beginPath(); ctx.moveTo(pOffX, y); ctx.lineTo(pOffX + rangeX * ps, y); ctx.stroke();
    }

    // Polygon fill + outline
    ctx.fillStyle = "rgba(212, 160, 23, 0.06)";
    ctx.beginPath();
    vertices.forEach((v, i) => {
        const x = pOffX + (v[0] - minX) * ps;
        const y = pOffY + (maxY - v[1]) * ps;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#3a7fba";
    ctx.lineWidth = 2;
    ctx.stroke();

    // Windows on plan
    (windows || []).forEach((win, wi) => {
        const seg = win.wall_segment !== undefined ? win.wall_segment : (win.wall === "south" ? 0 : 0);
        if (seg >= vertices.length) return;
        const v1 = vertices[seg];
        const v2 = vertices[(seg + 1) % vertices.length];
        const dx = v2[0] - v1[0], dy = v2[1] - v1[1];
        const wl = Math.sqrt(dx*dx + dy*dy);
        if (wl === 0) return;
        const ux = dx/wl, uy = dy/wl;
        const off = win.offset_along_wall || win.x_offset || 0;
        const ww = win.width || 1.5;

        const p1x = pOffX + (v1[0] + ux * off - minX) * ps;
        const p1y = pOffY + (maxY - (v1[1] + uy * off)) * ps;
        const p2x = pOffX + (v1[0] + ux * (off + ww) - minX) * ps;
        const p2y = pOffY + (maxY - (v1[1] + uy * (off + ww))) * ps;

        ctx.strokeStyle = "#60a5fa";
        ctx.lineWidth = 4;
        ctx.beginPath(); ctx.moveTo(p1x, p1y); ctx.lineTo(p2x, p2y); ctx.stroke();

        ctx.fillStyle = "#60a5fa";
        ctx.font = "bold 10px JetBrains Mono";
        ctx.textAlign = "center";
        const nx = uy * 14, ny = ux * 14;
        ctx.fillText(`W${wi+1}`, (p1x+p2x)/2 + nx, (p1y+p2y)/2 + ny);
    });

    // Vertex dots + wall lengths
    for (let i = 0; i < vertices.length; i++) {
        const v = vertices[i];
        const x = pOffX + (v[0] - minX) * ps;
        const y = pOffY + (maxY - v[1]) * ps;

        ctx.fillStyle = "#ffd700";
        ctx.beginPath(); ctx.arc(x, y, 3, 0, Math.PI * 2); ctx.fill();

        ctx.fillStyle = "#8896b3";
        ctx.font = "10px JetBrains Mono";
        ctx.textAlign = "center";
        ctx.fillText(`V${i}`, x, y - 7);

        const j = (i + 1) % vertices.length;
        const v2 = vertices[j];
        const mx = pOffX + ((v[0] + v2[0]) / 2 - minX) * ps;
        const my = pOffY + (maxY - (v[1] + v2[1]) / 2) * ps;
        const len = Math.sqrt((v2[0]-v[0])**2 + (v2[1]-v[1])**2);
        if (len > 0.1) {
            ctx.fillStyle = "#5a6a8a";
            ctx.font = "10px JetBrains Mono";
            ctx.fillText(`${len.toFixed(1)}m`, mx, my + 12);
        }
    }

    // N arrow
    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 13px Inter";
    ctx.textAlign = "center";
    ctx.fillText("N", W - 22, 14);
    ctx.beginPath();
    ctx.moveTo(W - 22, 17); ctx.lineTo(W - 26, 25); ctx.lineTo(W - 18, 25);
    ctx.closePath(); ctx.fill();

    // ═══ LEGEND TABLE ═══
    ctx.fillStyle = "rgba(30, 45, 74, 0.3)";
    ctx.fillRect(8, infoY, W - 16, H - infoY - 4);

    ctx.fillStyle = "#ffd700";
    ctx.font = "bold 12px Inter";
    ctx.textAlign = "left";
    ctx.fillText("ROOM PROPERTIES", 16, infoY + 16);

    ctx.fillStyle = "#e8ecf4";
    ctx.font = "12px JetBrains Mono";
    let ly = infoY + 32;
    ctx.fillText(`Shape: ${comp.n_walls}-sided  |  Area: ${comp.floor_area} m²  |  Perim: ${comp.perimeter} m  |  H: ${height}m  |  Vol: ${(comp.floor_area * height).toFixed(1)} m³`, 16, ly);
    ly += 16;

    // Wall segments table
    ctx.fillStyle = "#ffd700"; ctx.font = "bold 13px Inter";
    ctx.fillText("WALL SEGMENTS", 16, ly); ly += 12;
    ctx.fillStyle = "#5a6a8a"; ctx.font = "10px JetBrains Mono";
    ctx.fillText("SEG   LENGTH    FROM → TO", 16, ly); ly += 10;
    ctx.fillStyle = "#8896b3"; ctx.font = "11px JetBrains Mono";
    const maxShow = Math.min(vertices.length, 12);
    for (let i = 0; i < maxShow; i++) {
        const j = (i + 1) % vertices.length;
        const v1 = vertices[i], v2 = vertices[j];
        const len = Math.sqrt((v2[0]-v1[0])**2 + (v2[1]-v1[1])**2);
        ctx.fillText(`W${i}   ${len.toFixed(2)}m   (${v1[0].toFixed(1)},${v1[1].toFixed(1)})→(${v2[0].toFixed(1)},${v2[1].toFixed(1)})`, 16, ly);
        ly += 11;
    }
    if (vertices.length > maxShow) { ctx.fillText(`... +${vertices.length - maxShow} more walls`, 16, ly); ly += 11; }

    // Windows table
    if (windows && windows.length > 0) {
        ly += 6;
        ctx.fillStyle = "#ffd700"; ctx.font = "bold 13px Inter";
        ctx.fillText("WINDOWS", 16, ly); ly += 12;
        ctx.fillStyle = "#5a6a8a"; ctx.font = "10px JetBrains Mono";
        ctx.fillText("ID   WALL    WIDTH   HEIGHT  SILL    GLAZING", 16, ly); ly += 10;
        ctx.fillStyle = "#60a5fa"; ctx.font = "11px JetBrains Mono";
        windows.forEach((win, wi) => {
            const wallRef = win.wall_segment !== undefined ? `seg${win.wall_segment}` : (win.wall || '?');
            ctx.fillText(`W${wi+1}   ${wallRef}    ${(win.width||0)}m    ${(win.height||0)}m    ${(win.z_offset||0)}m    ${win.glazing_type||'clear'}`, 16, ly);
            ly += 11;
        });
    }
}

// ═══════════════ TAB 02: Simulation Setup ═══════════════

function initTab02() {
    document.getElementById("btnRecommend").addEventListener("click", recommendParams);
    document.getElementById("btnToFileGen").addEventListener("click", () => switchTab("tab03"));
    document.getElementById("btnApplyParams").addEventListener("click", applyParamChanges);
}

async function recommendParams() {
    if (!currentProject) { alert("Create a project first"); return; }

    setStatus("Getting AI recommendations...", "busy");
    document.getElementById("btnRecommend").disabled = true;

    try {
        const resp = await fetch("/api/recommend_params", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ project_id: currentProject })
        });
        const data = await resp.json();
        displayParams(data.sim_params);
        setStatus("Parameters configured", "ready");
    } catch (e) {
        console.error("Recommend error:", e);
        setStatus("Recommendation failed", "error");
    } finally {
        document.getElementById("btnRecommend").disabled = false;
    }
}

function displayParams(params) {
    if (!params || params.error) return;

    // Show editable params section
    document.getElementById("editableParams").classList.remove("hidden");

    // Populate fields from AI recommendations
    const rpict = params.rpict || {};
    const sky = params.sky || {};
    const analysis = params.analysis || {};

    document.getElementById("param_res_x").value = rpict.resolution_x || 1024;
    document.getElementById("param_res_y").value = rpict.resolution_y || 768;
    document.getElementById("param_ab").value = rpict.ambient_bounces || 5;
    document.getElementById("param_ad").value = rpict.ambient_divisions || 2048;
    document.getElementById("param_aa").value = rpict.ambient_accuracy || 0.1;
    document.getElementById("param_ar").value = rpict.ambient_resolution || 256;

    // Sky type mapping
    const skyTypeMap = {
        "CIE_clear": "CIE_clear",
        "CIE_overcast": "CIE_overcast",
        "CIE_intermediate": "CIE_intermediate",
        "uniform": "uniform",
    };
    const skyVal = sky.type || "CIE_clear";
    document.getElementById("param_sky_type").value =
        skyTypeMap[skyVal] || (skyVal.includes("clear") ? "CIE_clear" : "CIE_clear");
    document.getElementById("param_month").value = sky.month || 9;
    document.getElementById("param_day").value = sky.day || 21;
    document.getElementById("param_hour").value = sky.hour || 12;

    document.getElementById("param_grid_h").value = analysis.grid_height || 0.76;
    document.getElementById("param_grid_s").value = analysis.grid_spacing || 0.5;

    // Show analysis config
    const analysisDiv = document.getElementById("analysisConfig");
    analysisDiv.textContent = JSON.stringify(analysis, null, 2);

    // Show explanation
    if (params.explanation) {
        const explDiv = document.getElementById("paramExplanation");
        explDiv.textContent = params.explanation;
        explDiv.classList.remove("hidden");
    }

    document.getElementById("btnToFileGen").classList.remove("hidden");
}

async function applyParamChanges() {
    if (!currentProject) return;

    const overrides = {
        rpict: {
            resolution_x: parseInt(document.getElementById("param_res_x").value),
            resolution_y: parseInt(document.getElementById("param_res_y").value),
            ambient_bounces: parseInt(document.getElementById("param_ab").value),
            ambient_divisions: parseInt(document.getElementById("param_ad").value),
            ambient_accuracy: parseFloat(document.getElementById("param_aa").value),
            ambient_resolution: parseInt(document.getElementById("param_ar").value),
        },
        rtrace: {
            ambient_bounces: parseInt(document.getElementById("param_ab").value),
            ambient_divisions: parseInt(document.getElementById("param_ad").value),
            ambient_accuracy: parseFloat(document.getElementById("param_aa").value),
            ambient_resolution: parseInt(document.getElementById("param_ar").value),
        },
        sky: {
            type: document.getElementById("param_sky_type").value,
            month: parseInt(document.getElementById("param_month").value),
            day: parseInt(document.getElementById("param_day").value),
            hour: parseFloat(document.getElementById("param_hour").value),
        },
        analysis: {
            grid_height: parseFloat(document.getElementById("param_grid_h").value),
            grid_spacing: parseFloat(document.getElementById("param_grid_s").value),
        }
    };

    try {
        const resp = await fetch("/api/update_params", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ project_id: currentProject, overrides })
        });
        const data = await resp.json();
        setStatus("Parameters updated", "ready");

        // Flash the button to confirm
        const btn = document.getElementById("btnApplyParams");
        btn.textContent = "✓ Applied!";
        btn.style.background = "rgba(52, 211, 153, 0.2)";
        setTimeout(() => {
            btn.textContent = "✓ Apply Changes";
            btn.style.background = "";
        }, 1500);
    } catch (e) {
        console.error("Update params error:", e);
    }
}

// ═══════════════ TAB 03: File Generation ═══════════════

function initTab03() {
    document.getElementById("btnGenFiles").addEventListener("click", generateFiles);
    document.getElementById("btnValidate").addEventListener("click", validateFiles);
    document.getElementById("btnFixIssues").addEventListener("click", fixValidationIssues);
    document.getElementById("fileSelect").addEventListener("change", viewSelectedFile);
    document.getElementById("btnToRun").addEventListener("click", () => switchTab("tab04"));
}

// Store last validation result for fix button
let lastValidationResult = null;

async function generateFiles() {
    if (!currentProject) { alert("Create a project first"); return; }

    setStatus("Generating Radiance files...", "busy");
    document.getElementById("btnGenFiles").disabled = true;

    try {
        const resp = await fetch("/api/generate_files", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ project_id: currentProject })
        });
        const data = await resp.json();

        if (data.error) {
            alert("File generation error: " + data.error);
            return;
        }

        displayFileList(data);
        document.getElementById("btnValidate").disabled = false;
        setStatus("Files generated", "ready");
    } catch (e) {
        console.error("Generate error:", e);
        setStatus("Generation failed", "error");
    } finally {
        document.getElementById("btnGenFiles").disabled = false;
    }
}

function displayFileList(data) {
    const list = document.getElementById("fileList");
    const select = document.getElementById("fileSelect");

    list.innerHTML = "";
    select.innerHTML = '<option value="">Select a file...</option>';

    const files = data.files || data.written || {};
    const fileNames = Array.isArray(files) ? files : Object.keys(files);

    fileNames.forEach(fname => {
        const content = typeof files === "object" && !Array.isArray(files) ? files[fname] : "";
        const size = content ? `${content.length} B` : "";

        list.innerHTML += `<div class="file-item" data-file="${fname}" onclick="selectFile('${fname}')">
            <span class="file-name">📄 ${fname}</span>
            <span class="file-size">${size}</span>
        </div>`;

        select.innerHTML += `<option value="${fname}">${fname}</option>`;
    });

    document.getElementById("btnToRun").classList.remove("hidden");
}

function selectFile(fname) {
    document.querySelectorAll(".file-item").forEach(item => {
        item.classList.toggle("active", item.dataset.file === fname);
    });
    document.getElementById("fileSelect").value = fname;
    viewFile(fname);
}

async function viewSelectedFile() {
    const fname = document.getElementById("fileSelect").value;
    if (fname) viewFile(fname);
}

async function viewFile(fname) {
    try {
        const resp = await fetch(`/api/view_file/${currentProject}/${fname}`);
        const data = await resp.json();
        document.getElementById("fileContent").querySelector("code").textContent =
            data.content || data.error || "Empty file";
    } catch (e) {
        console.error("View file error:", e);
    }
}

async function validateFiles() {
    if (!currentProject) return;

    setStatus("Validating files...", "busy");
    document.getElementById("btnValidate").disabled = true;

    try {
        const resp = await fetch("/api/validate_files", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ project_id: currentProject })
        });
        const data = await resp.json();
        displayValidation(data);
        setStatus("Validation complete", "ready");
    } catch (e) {
        console.error("Validation error:", e);
        setStatus("Validation failed", "error");
    } finally {
        document.getElementById("btnValidate").disabled = false;
    }
}

function displayValidation(data) {
    const div = document.getElementById("validationResult");
    div.classList.remove("hidden");

    lastValidationResult = data;

    if (data.valid) {
        div.className = "validation-result valid";
        div.innerHTML = `<strong>✓ All files valid</strong><p>${data.summary || ""}</p>`;
        document.getElementById("btnFixIssues").classList.add("hidden");
    } else {
        div.className = "validation-result invalid";
        let html = `<strong>⚠ Issues found</strong>`;
        if (data.issues) {
            data.issues.forEach(issue => {
                const sev = issue.severity || "info";
                html += `<div class="validation-issue severity-${sev}">
                    ${issue.file ? `<strong>${issue.file}</strong>: ` : ""}
                    ${issue.message}
                </div>`;
            });
        }
        if (data.summary) html += `<p>${data.summary}</p>`;
        div.innerHTML = html;

        // Show fix button if there are errors
        const hasErrors = (data.issues || []).some(i => i.severity === "error");
        if (hasErrors) {
            document.getElementById("btnFixIssues").classList.remove("hidden");
        }
    }
}

async function fixValidationIssues() {
    if (!currentProject || !lastValidationResult) return;

    setStatus("Auto-fixing validation issues...", "busy");
    document.getElementById("btnFixIssues").disabled = true;
    document.getElementById("btnFixIssues").textContent = "🔧 Fixing...";

    try {
        const resp = await fetch("/api/fix_after_validation", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                validation_result: lastValidationResult
            })
        });
        const data = await resp.json();

        if (data.files) {
            // Re-display file list
            displayFileList({ files: data.files });
            setStatus("Issues fixed — re-validate to confirm", "ready");

            // Show what was fixed
            const fixDiv = document.getElementById("validationResult");
            fixDiv.className = "validation-result valid";
            let html = `<strong>🔧 Files fixed:</strong><ul>`;
            (data.changes_made || []).forEach(change => {
                html += `<li>${change}</li>`;
            });
            html += `</ul><p>Click Validate again to confirm fixes.</p>`;
            fixDiv.innerHTML = html;
        } else {
            setStatus("Fix failed", "error");
        }
    } catch (e) {
        console.error("Fix error:", e);
        setStatus("Fix failed", "error");
    } finally {
        document.getElementById("btnFixIssues").disabled = false;
        document.getElementById("btnFixIssues").textContent = "🔧 Fix Issues";
    }
}

// ═══════════════ TAB 04: Simulation Runner ═══════════════

function initTab04() {
    document.getElementById("btnRunSim").addEventListener("click", runSimulation);
    document.getElementById("btnClearLog").addEventListener("click", () => {
        document.getElementById("logEntries").innerHTML = "";
    });

    // Show/hide EPW upload when annual or full pipeline is selected
    document.getElementById("simTypeSelect").addEventListener("change", (e) => {
        const epwSection = document.getElementById("epwUploadSection");
        epwSection.style.display = (e.target.value === "annual" || e.target.value === "all") ? "block" : "none";
    });
    // Show EPW upload by default since Full Pipeline is the default selection
    document.getElementById("epwUploadSection").style.display = "block";

    // EPW file upload handler
    document.getElementById("epwFileInput").addEventListener("change", async (e) => {
        if (!e.target.files[0] || !currentProject) return;
        const formData = new FormData();
        formData.append("epw", e.target.files[0]);
        formData.append("project_id", currentProject);

        try {
            const resp = await fetch("/api/upload_epw", {
                method: "POST",
                body: formData
            });
            const data = await resp.json();
            document.getElementById("epwStatus").textContent =
                data.success ? `✓ ${data.filename} (${data.city || ''})` : `✗ ${data.error}`;
            document.getElementById("epwStatus").style.color =
                data.success ? "var(--success)" : "var(--error)";
        } catch (err) {
            document.getElementById("epwStatus").textContent = "Upload failed";
        }
    });
}

async function runSimulation() {
    if (!currentProject) { alert("Create a project first"); return; }

    const simType = document.getElementById("simTypeSelect").value;
    const btn = document.getElementById("btnRunSim");
    btn.disabled = true;
    btn.textContent = "⏳ Running...";

    document.getElementById("progressSection").classList.remove("hidden");
    document.getElementById("errorRecovery").classList.add("hidden");
    setStatus("Running simulation...", "busy");

    try {
        const resp = await fetch("/api/run_simulation", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                sim_type: simType
            })
        });
        const data = await resp.json();

        if (!resp.ok) {
            // Radiance not installed or other error
            btn.disabled = false;
            btn.textContent = "▶ Run Simulation";
            setStatus("Cannot run — Radiance not installed", "error");

            addLogEntry({
                timestamp: new Date().toLocaleTimeString(),
                level: "error",
                message: data.error || "Simulation failed to start"
            });

            if (data.error && data.error.includes("not installed")) {
                addLogEntry({
                    timestamp: new Date().toLocaleTimeString(),
                    level: "warning",
                    message: "All LuminAI results come from real Radiance simulations. " +
                             "Install Radiance in WSL2 Ubuntu first (see install_radiance.sh)."
                });
            }
            return;
        }
    } catch (e) {
        console.error("Run error:", e);
        btn.disabled = false;
        btn.textContent = "▶ Run Simulation";
        setStatus("Run failed", "error");
    }
}

function addLogEntry(data) {
    const entries = document.getElementById("logEntries");
    const entry = document.createElement("div");
    entry.className = `log-entry ${data.level}`;
    entry.innerHTML = `<span class="log-time">${data.timestamp}</span>${escapeHtml(data.message)}`;
    entries.appendChild(entry);
    entries.scrollTop = entries.scrollHeight;
}

function handleSimStatus(data) {
    if (data.project_id !== currentProject) return;

    const btn = document.getElementById("btnRunSim");

    if (data.status === "complete") {
        btn.disabled = false;
        btn.textContent = "▶ Run Simulation";
        setStatus("Simulation complete!", "ready");
    } else if (data.status === "failed") {
        btn.disabled = false;
        btn.textContent = "▶ Run Simulation";
        setStatus("Simulation failed", "error");
    } else if (data.status === "running") {
        setStatus(`Running (attempt ${data.attempt})...`, "busy");
    }
}

function handleSimProgress(data) {
    if (data.project_id !== currentProject) return;

    const bar = document.getElementById("progressBar");
    const label = document.getElementById("progressLabel");
    const step = document.getElementById("progressStep");

    bar.style.width = `${data.progress}%`;
    label.textContent = `${data.progress}%`;

    const stepNames = {
        "oconv": "Building octree...",
        "rpict": "Rendering (rpict)...",
        "rtrace": "Calculating illuminance (rtrace)...",
        "falsecolor": "Generating false-color...",
        "glare": "Analyzing glare (evalglare)...",
        "done": "Complete!"
    };
    step.textContent = stepNames[data.step] || data.step;
}

function handleSimResults(data) {
    if (data.project_id !== currentProject) return;

    // Switch to results tab
    switchTab("tab05");
    displayResults(data.results, data.interpretation);
}

function handleSimDiagnosis(data) {
    if (data.project_id !== currentProject) return;

    const div = document.getElementById("errorRecovery");
    div.classList.remove("hidden");

    document.getElementById("diagnosisDisplay").innerHTML = `
        <h4>Diagnosis (Attempt ${data.attempt})</h4>
        <pre>${escapeHtml(JSON.stringify(data.diagnosis, null, 2))}</pre>
    `;
}

function handleSimFix(data) {
    if (data.project_id !== currentProject) return;

    document.getElementById("fixDisplay").innerHTML = `
        <h4>Fix Applied</h4>
        <pre>${escapeHtml(JSON.stringify(data.fix?.changes_made || data.fix?.explanation || "Applying fixes...", null, 2))}</pre>
    `;
}

// ═══════════════ TAB 05: Results Viewer ═══════════════

let cameraState = { pos: null, dir: null, dragging: false, startPos: null };

function initTab05() {
    document.getElementById("resultImageSelect").addEventListener("change", loadResultImage);
    document.getElementById("btnAskAI").addEventListener("click", askAIAboutView);
    document.getElementById("btnDownloadReport").addEventListener("click", downloadReport);
    initCameraTool();
}

async function downloadReport() {
    if (!currentProject) return;
    const btn = document.getElementById("btnDownloadReport");
    btn.disabled = true;
    btn.textContent = "📄 Generating...";

    try {
        const resp = await fetch(`/api/generate_report/${currentProject}`);
        if (resp.ok) {
            const blob = await resp.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `LuminAI_Report_${currentProject}.pdf`;
            a.click();
            URL.revokeObjectURL(url);
        } else {
            const data = await resp.json();
            alert("Report generation failed: " + (data.error || "Unknown error"));
        }
    } catch (e) {
        console.error("Report error:", e);
    } finally {
        btn.disabled = false;
        btn.textContent = "📄 Download PDF Report";
    }
}

function initCameraTool() {
    const canvas = document.getElementById("cameraCanvas");
    if (!canvas) return;

    canvas.addEventListener("mousedown", onCameraMouseDown);
    canvas.addEventListener("mousemove", onCameraMouseMove);
    canvas.addEventListener("mouseup", onCameraMouseUp);
    document.getElementById("btnRenderCustom").addEventListener("click", renderCustomView);
    document.getElementById("btnResetCamera").addEventListener("click", resetCamera);
}

function drawCameraFloorPlan() {
    const canvas = document.getElementById("cameraCanvas");
    const ctx = canvas.getContext("2d");

    // Get room data from current project
    let room = { width: 6, depth: 5, height: 3 };
    let windows = [];
    let vertices = null;
    let computed = null;

    // Try to get from displayed parsed result
    const parsedEl = document.getElementById("parsedResult");
    if (parsedEl && parsedEl.textContent.trim().startsWith("{")) {
        try {
            const data = JSON.parse(parsedEl.textContent);
            if (data.room) room = data.room;
            if (data.windows) windows = data.windows;
            if (data.computed && data.computed.vertices) {
                computed = data.computed;
                vertices = computed.vertices;
            }
            if (room.vertices) vertices = room.vertices;
        } catch(e) {}
    }

    const w = canvas.width;
    const h = canvas.height;
    const margin = 30;

    // Use polygon bounds if available, else room width/depth
    let minX = 0, minY = 0, maxX = room.width || 6, maxY = room.depth || 5;
    if (vertices && vertices.length >= 3) {
        minX = Math.min(...vertices.map(v => v[0]));
        minY = Math.min(...vertices.map(v => v[1]));
        maxX = Math.max(...vertices.map(v => v[0]));
        maxY = Math.max(...vertices.map(v => v[1]));
    }
    if (computed && computed.bounds) {
        [minX, minY, maxX, maxY] = computed.bounds;
    }

    const rangeX = maxX - minX || 1;
    const rangeY = maxY - minY || 1;
    const scaleX = (w - 2 * margin) / rangeX;
    const scaleY = (h - 2 * margin) / rangeY;
    const scale = Math.min(scaleX, scaleY);
    const offX = (w - rangeX * scale) / 2;
    const offY = (h - rangeY * scale) / 2;

    // Store for mouse mapping
    canvas._roomScale = scale;
    canvas._roomOffX = offX;
    canvas._roomOffY = offY;
    canvas._room = room;
    canvas._minX = minX;
    canvas._minY = minY;
    canvas._maxX = maxX;
    canvas._maxY = maxY;
    canvas._rangeX = rangeX;
    canvas._rangeY = rangeY;
    canvas._vertices = vertices;

    // Background
    ctx.fillStyle = "#111827";
    ctx.fillRect(0, 0, w, h);

    if (vertices && vertices.length >= 3) {
        // ── Draw polygon room ──
        ctx.fillStyle = "rgba(212, 160, 23, 0.03)";
        ctx.beginPath();
        vertices.forEach((v, i) => {
            const x = offX + (v[0] - minX) * scale;
            const y = offY + (maxY - v[1]) * scale;
            i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        });
        ctx.closePath();
        ctx.fill();
        ctx.strokeStyle = "#3a4f7a";
        ctx.lineWidth = 2;
        ctx.stroke();

        // Windows on polygon walls
        ctx.fillStyle = "rgba(96, 165, 250, 0.6)";
        (windows || []).forEach(win => {
            const seg = win.wall_segment !== undefined ? win.wall_segment : 0;
            if (seg >= vertices.length) return;
            const v1 = vertices[seg];
            const v2 = vertices[(seg + 1) % vertices.length];
            const dx = v2[0] - v1[0], dy = v2[1] - v1[1];
            const wl = Math.sqrt(dx*dx + dy*dy);
            if (wl === 0) return;
            const ux = dx/wl, uy = dy/wl;
            const wOff = win.offset_along_wall || win.x_offset || 0;
            const ww = win.width || 1.5;

            const p1x = offX + (v1[0] + ux * wOff - minX) * scale;
            const p1y = offY + (maxY - (v1[1] + uy * wOff)) * scale;
            const p2x = offX + (v1[0] + ux * (wOff + ww) - minX) * scale;
            const p2y = offY + (maxY - (v1[1] + uy * (wOff + ww))) * scale;

            ctx.strokeStyle = "#60a5fa";
            ctx.lineWidth = 4;
            ctx.beginPath(); ctx.moveTo(p1x, p1y); ctx.lineTo(p2x, p2y); ctx.stroke();
        });

        // Vertex dots
        vertices.forEach((v, i) => {
            const x = offX + (v[0] - minX) * scale;
            const y = offY + (maxY - v[1]) * scale;
            ctx.fillStyle = "#3a4f7a";
            ctx.beginPath(); ctx.arc(x, y, 2, 0, Math.PI * 2); ctx.fill();
        });

        // Dimension labels
        ctx.fillStyle = "#5a6a8a";
        ctx.font = "11px Inter, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(`${rangeX.toFixed(1)}m`, w / 2, offY + rangeY * scale + 18);
        ctx.fillText("N", w / 2, offY - 8);
    } else {
        // ── Fallback: draw rectangle ──
        ctx.strokeStyle = "#3a4f7a";
        ctx.lineWidth = 2;
        ctx.strokeRect(offX, offY, room.width * scale, room.depth * scale);
        ctx.fillStyle = "rgba(212, 160, 23, 0.03)";
        ctx.fillRect(offX, offY, room.width * scale, room.depth * scale);

        // Windows
        ctx.fillStyle = "rgba(96, 165, 250, 0.6)";
        (windows || []).forEach(win => {
            if (win.wall === "south" || win.wall === "north") {
                const wx = offX + (win.x_offset || 0) * scale;
                const wy = win.wall === "south" ? offY + room.depth * scale - 2 : offY;
                ctx.fillRect(wx, wy, win.width * scale, 4);
            }
        });

        ctx.fillStyle = "#5a6a8a";
        ctx.font = "11px Inter, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(`${room.width}m`, w / 2, offY + room.depth * scale + 18);
        ctx.fillText("S (windows)", w / 2, offY + room.depth * scale + 28);
        ctx.fillText("N", w / 2, offY - 8);
        ctx.save();
        ctx.translate(offX - 12, h / 2);
        ctx.rotate(-Math.PI / 2);
        ctx.fillText(`${room.depth}m`, 0, 0);
        ctx.restore();
    }

    // Draw camera if set
    if (cameraState.pos) {
        const cx = offX + (cameraState.pos.x - minX) * scale;
        const cy = offY + (maxY - cameraState.pos.y) * scale;

        // Camera dot
        ctx.fillStyle = "#ffd700";
        ctx.beginPath();
        ctx.arc(cx, cy, 6, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = "#0a0e1a";
        ctx.lineWidth = 1.5;
        ctx.stroke();

        // Direction arrow
        if (cameraState.dir) {
            const arrowLen = 40;
            const ax = cx + cameraState.dir.x * arrowLen;
            const ay = cy - cameraState.dir.y * arrowLen;
            ctx.strokeStyle = "#ffd700";
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(cx, cy);
            ctx.lineTo(ax, ay);
            ctx.stroke();

            // FOV cone
            const fov = 60 * Math.PI / 180;
            const coneLen = 50;
            const angle = Math.atan2(-cameraState.dir.y, cameraState.dir.x);
            ctx.fillStyle = "rgba(255, 215, 0, 0.1)";
            ctx.beginPath();
            ctx.moveTo(cx, cy);
            ctx.lineTo(cx + Math.cos(angle - fov/2) * coneLen, cy + Math.sin(angle - fov/2) * coneLen);
            ctx.lineTo(cx + Math.cos(angle + fov/2) * coneLen, cy + Math.sin(angle + fov/2) * coneLen);
            ctx.closePath();
            ctx.fill();
        }
    }

    // Instructions
    ctx.fillStyle = "#5a6a8a";
    ctx.font = "10px Inter";
    ctx.textAlign = "left";
    ctx.fillText("Click = camera pos, drag = aim direction", 4, h - 4);
}

function onCameraMouseDown(e) {
    const canvas = e.target;
    const rect = canvas.getBoundingClientRect();
    const mx = (e.clientX - rect.left) * (canvas.width / rect.width);
    const my = (e.clientY - rect.top) * (canvas.height / rect.height);
    const scale = canvas._roomScale || 1;
    const offX = canvas._roomOffX || 0;
    const offY = canvas._roomOffY || 0;
    const minX = canvas._minX || 0;
    const maxY = canvas._maxY || (canvas._room?.depth || 5);

    // Convert to room coordinates
    const rx = (mx - offX) / scale + minX;
    const ry = maxY - (my - offY) / scale;

    // Check if click is within room bounds (use bounding box for simplicity)
    const rangeX = canvas._rangeX || (canvas._room?.width || 6);
    const rangeY = canvas._rangeY || (canvas._room?.depth || 5);
    const minY = canvas._minY || 0;

    if (rx >= minX && rx <= (minX + rangeX) && ry >= minY && ry <= (minY + rangeY)) {
        cameraState.pos = { x: rx, y: ry };
        cameraState.dir = null;
        cameraState.dragging = true;
        cameraState.startPos = { mx, my };
        drawCameraFloorPlan();
    }
}

function onCameraMouseMove(e) {
    if (!cameraState.dragging || !cameraState.pos) return;
    const canvas = e.target;
    const rect = canvas.getBoundingClientRect();
    const mx = (e.clientX - rect.left) * (canvas.width / rect.width);
    const my = (e.clientY - rect.top) * (canvas.height / rect.height);

    const dx = mx - cameraState.startPos.mx;
    const dy = -(my - cameraState.startPos.my);
    const len = Math.sqrt(dx*dx + dy*dy);
    if (len > 5) {
        cameraState.dir = { x: dx / len, y: dy / len };
        drawCameraFloorPlan();
        updateCameraInfo();
    }
}

function onCameraMouseUp(e) {
    cameraState.dragging = false;
    updateCameraInfo();
}

function updateCameraInfo() {
    const info = document.getElementById("cameraInfo");
    const btn = document.getElementById("btnRenderCustom");
    if (cameraState.pos && cameraState.dir) {
        const p = cameraState.pos;
        const d = cameraState.dir;
        info.textContent = `Camera: (${p.x.toFixed(1)}, ${p.y.toFixed(1)}, 1.2m) → dir (${d.x.toFixed(2)}, ${d.y.toFixed(2)}, 0)`;
        btn.disabled = false;
    } else if (cameraState.pos) {
        info.textContent = `Position set: (${cameraState.pos.x.toFixed(1)}, ${cameraState.pos.y.toFixed(1)}) — drag to set direction`;
        btn.disabled = true;
    }
}

function resetCamera() {
    cameraState = { pos: null, dir: null, dragging: false, startPos: null };
    document.getElementById("cameraInfo").textContent = "Click on the floor plan to set camera position";
    document.getElementById("btnRenderCustom").disabled = true;
    drawCameraFloorPlan();
}

async function renderCustomView() {
    if (!currentProject || !cameraState.pos || !cameraState.dir) return;
    const btn = document.getElementById("btnRenderCustom");
    const renderType = document.getElementById("customRenderType").value;
    btn.disabled = true;
    btn.textContent = "⏳ Rendering...";
    setStatus(`Rendering custom ${renderType} view...`, "busy");

    try {
        const resp = await fetch("/api/render_custom_view", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                vp: [cameraState.pos.x, cameraState.pos.y, 1.2],
                vd: [cameraState.dir.x, cameraState.dir.y, 0],
                render_type: renderType,
            })
        });
        const data = await resp.json();
        if (data.image) {
            // Add all result images to dropdown
            const select = document.getElementById("resultImageSelect");
            const allImages = [data.image];
            if (data.results) {
                for (const key of ["perspective", "fisheye", "glare_vis"]) {
                    if (data.results[key] && !allImages.includes(data.results[key])) {
                        allImages.push(data.results[key]);
                    }
                }
            }
            allImages.forEach(img => {
                if (!Array.from(select.options).some(o => o.value === img)) {
                    select.innerHTML += `<option value="${img}">${img}</option>`;
                }
            });
            select.value = data.image;
            loadResultImage();

            // Show glare results if available
            if (data.results && data.results.glare_metrics) {
                const gm = data.results.glare_metrics;
                let cls = gm.DGP < 0.35 ? "imperceptible" : gm.DGP < 0.40 ? "perceptible" : gm.DGP < 0.45 ? "disturbing" : "intolerable";
                let label = gm.DGP < 0.35 ? "Imperceptible" : gm.DGP < 0.40 ? "Perceptible" : gm.DGP < 0.45 ? "Disturbing" : "Intolerable";
                document.getElementById("cameraInfo").innerHTML =
                    `<strong>DGP = ${gm.DGP.toFixed(3)}</strong> (${label}) | DGI=${gm.DGI.toFixed(1)} UGR=${gm.UGR.toFixed(1)} VCP=${gm.VCP.toFixed(1)}`;
            }

            setStatus("Custom view rendered!", "ready");
        } else if (data.error) {
            setStatus("Render failed: " + data.error, "error");
        }
    } catch (e) {
        console.error("Custom render error:", e);
        setStatus("Render failed", "error");
    } finally {
        btn.disabled = false;
        btn.textContent = "🎬 Render";
    }
}

function displayResults(results, interpretation) {
    if (!results) return;

    // Populate image selector
    const select = document.getElementById("resultImageSelect");
    select.innerHTML = '<option value="">Select view...</option>';
    (results.images || []).forEach(img => {
        select.innerHTML += `<option value="${img}">${img}</option>`;
    });

    // Display metrics
    displayMetrics(results.metrics);

    // Display illuminance map
    if (results.grid_data) {
        drawIlluminanceMap(results.grid_data);
    }

    // Display interpretation
    if (interpretation) {
        document.getElementById("interpretationDisplay").innerHTML =
            formatMarkdown(interpretation);
        document.getElementById("btnDownloadReport").classList.remove("hidden");
    }

    // Display glare
    if (results.DGP !== undefined) {
        displayGlare(results.DGP, results.glare_raw, results.glare_metrics);
    }

    // Display glare metrics in results tab too
    if (results.glare_metrics) {
        displayGlareInResults(results.glare_metrics);
    }

    // Display annual metrics if available
    if (results.annual_metrics) {
        displayAnnualMetrics(results.annual_metrics);

        // Draw DA map if per-sensor DA data exists and we have grid data
        if (results.annual_metrics.DA_per_sensor && results.grid_data) {
            drawDAMap(results.grid_data, results.annual_metrics.DA_per_sensor);
        }
    } else {
        // Explicitly hide DA map when no annual data
        const daCanvas = document.getElementById("daMap");
        const daTitle = document.getElementById("daMapTitle");
        if (daCanvas) daCanvas.classList.add("hidden");
        if (daTitle) daTitle.classList.add("hidden");
    }

    // Auto-load first image
    if (results.images && results.images.length > 0) {
        select.value = results.images[0];
        loadResultImage();
    }

    // Draw camera placement floor plan
    setTimeout(() => drawCameraFloorPlan(), 100);
}

function displayMetrics(metrics) {
    if (!metrics) return;

    const grid = document.getElementById("metricsDisplay");
    grid.innerHTML = "";

    // Show data provenance
    if (metrics.data_source === "radiance_rtrace") {
        grid.innerHTML = `<div class="metric-item" style="grid-column: 1/-1; text-align:left; padding:6px 10px;">
            <span style="color: var(--success); font-size: 0.72rem;">● Real Radiance rtrace data — ${metrics.total_points} grid points</span>
        </div>`;
    }

    const items = [
        { label: "Avg Illuminance", value: metrics.avg_illuminance, unit: "lux",
          cls: metrics.avg_illuminance >= 300 ? "good" : "bad" },
        { label: "Min Illuminance", value: metrics.min_illuminance, unit: "lux",
          cls: metrics.min_illuminance >= 100 ? "good" : "bad" },
        { label: "Max Illuminance", value: metrics.max_illuminance, unit: "lux",
          cls: metrics.max_illuminance <= 3000 ? "good" : "warn" },
        { label: "Daylight Factor",
          value: metrics.daylight_factor_avg !== null ? metrics.daylight_factor_avg : "N/A",
          unit: metrics.daylight_factor_avg !== null ? "%" : "(no ext. ref.)",
          cls: metrics.daylight_factor_avg !== null ?
               (metrics.daylight_factor_avg >= 2 ? "good" : "warn") : "" },
        { label: "sDA (≥300 lux)*", value: metrics.sDA_300_percent, unit: "%",
          cls: metrics.sDA_300_percent >= 55 ? "good" : metrics.sDA_300_percent >= 40 ? "warn" : "bad" },
        { label: "ASE (≥1000 lux)*", value: metrics.ASE_1000_percent, unit: "%",
          cls: metrics.ASE_1000_percent <= 10 ? "good" : "bad" },
        { label: "UDI (100-3000)", value: metrics.UDI_100_3000_percent, unit: "%",
          cls: metrics.UDI_100_3000_percent >= 70 ? "good" : "warn" },
        { label: "Uniformity", value: metrics.uniformity_ratio, unit: "min/avg",
          cls: metrics.uniformity_ratio >= 0.4 ? "good" : "warn" },
    ];

    items.forEach(item => {
        if (item.value !== undefined) {
            grid.innerHTML += `<div class="metric-item">
                <div class="metric-label">${item.label}</div>
                <div class="metric-value ${item.cls}">${item.value}</div>
                <div class="metric-unit">${item.unit}</div>
            </div>`;
        }
    });

    // Single-timestep note
    if (metrics.note_sDA) {
        grid.innerHTML += `<div class="metric-item" style="grid-column: 1/-1; text-align:left; padding:6px 10px;">
            <span style="color: var(--text-muted); font-size: 0.7rem;">
                * Single-timestep approximation. True sDA/ASE requires annual simulation (8760 hours via Daysim/5-phase method).
            </span>
        </div>`;
    }

    // Compliance
    if (metrics.compliance) {
        const compDiv = document.getElementById("complianceDisplay");
        compDiv.innerHTML = "";
        const checks = [
            ["LEED EQc7 (1pt)", metrics.compliance.LEED_EQc7_1pt],
            ["LEED EQc7 (2pt)", metrics.compliance.LEED_EQc7_2pt],
            ["WELL L01", metrics.compliance.WELL_L01],
            ["Min DF ≥ 2%", metrics.compliance.min_DF_2pct],
        ];
        checks.forEach(([name, pass]) => {
            compDiv.innerHTML += `<div class="compliance-item ${pass ? 'pass' : 'fail'}">
                <span class="compliance-icon">${pass ? '✅' : '❌'}</span>
                <span>${name}</span>
            </div>`;
        });
    }
}

function drawIlluminanceMap(gridData) {
    const canvas = document.getElementById("illuminanceMap");
    const ctx = canvas.getContext("2d");

    if (!gridData || gridData.length === 0) return;

    // Find bounds and unique x/y positions
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    let maxLux = 0;
    const xVals = new Set();
    const yVals = new Set();

    gridData.forEach(pt => {
        minX = Math.min(minX, pt.x);
        maxX = Math.max(maxX, pt.x);
        minY = Math.min(minY, pt.y);
        maxY = Math.max(maxY, pt.y);
        maxLux = Math.max(maxLux, pt.illuminance || 0);
        xVals.add(pt.x.toFixed(3));
        yVals.add(pt.y.toFixed(3));
    });

    const nx = xVals.size || 1;
    const ny = yVals.size || 1;
    const rangeX = maxX - minX || 1;
    const rangeY = maxY - minY || 1;

    // Set canvas size to match aspect ratio
    const aspect = rangeX / rangeY;
    const w = 400;
    const h = Math.round(w / aspect);
    canvas.width = w + 60;  // extra for color bar
    canvas.height = Math.max(h + 60, 200);

    const margin = 30;
    const plotW = w - margin;
    const plotH = canvas.height - 2 * margin;

    // Cell dimensions based on actual grid count
    const cellW = plotW / nx;
    const cellH = plotH / ny;

    // Background
    ctx.fillStyle = "#0d1321";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    // Cap maxLux for better color range (avoid one extreme point dominating)
    const p95 = [...gridData].sort((a, b) => a.illuminance - b.illuminance);
    const cappedMax = p95[Math.floor(p95.length * 0.95)]?.illuminance || maxLux;
    const colorMax = Math.min(maxLux, cappedMax * 1.2);

    // Draw grid cells
    gridData.forEach(pt => {
        const gx = Math.round(((pt.x - minX) / rangeX) * (nx - 1));
        const gy = Math.round(((pt.y - minY) / rangeY) * (ny - 1));
        const px = margin + gx * cellW;
        const py = margin + (ny - 1 - gy) * cellH;  // flip Y so south is bottom
        const lux = pt.illuminance || 0;
        const color = luxToColor(lux, colorMax);

        ctx.fillStyle = color;
        ctx.fillRect(px, py, cellW + 0.5, cellH + 0.5);
    });

    // Grid lines (subtle but visible)
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.lineWidth = 0.5;
    for (let ix = 0; ix <= nx; ix++) {
        const x = margin + ix * cellW;
        ctx.beginPath(); ctx.moveTo(x, margin); ctx.lineTo(x, margin + plotH); ctx.stroke();
    }
    for (let iy = 0; iy <= ny; iy++) {
        const y = margin + iy * cellH;
        ctx.beginPath(); ctx.moveTo(margin, y); ctx.lineTo(margin + plotW, y); ctx.stroke();
    }

    // Color bar (log scale)
    const barX = w + 10;
    const barW = 15;
    for (let i = 0; i < plotH; i++) {
        const frac = 1 - i / plotH;  // 1 at top, 0 at bottom
        // Convert fraction back to lux value using log scale
        const logMin2 = Math.log10(1);
        const logMax2 = Math.log10(Math.max(colorMax, 10));
        const logVal = logMin2 + frac * (logMax2 - logMin2);
        const luxVal = Math.pow(10, logVal);
        ctx.fillStyle = luxToColor(luxVal, colorMax);
        ctx.fillRect(barX, margin + i, barW, 1);
    }

    // Color bar labels — logarithmic scale
    ctx.fillStyle = "#8896b3";
    ctx.font = "9px Inter, sans-serif";
    ctx.textAlign = "left";
    const logSteps = [1, 10, 100, 500, 1000, 5000, 10000, 30000].filter(v => v <= colorMax * 1.1);
    const logMin = Math.log10(1);
    const logMaxVal = Math.log10(Math.max(colorMax, 10));
    logSteps.forEach(val => {
        const frac = 1 - (Math.log10(val) - logMin) / (logMaxVal - logMin);
        const yPos = margin + frac * plotH;
        if (yPos > margin && yPos < margin + plotH - 5) {
            ctx.fillStyle = "#5a6a8a";
            ctx.fillRect(barX - 2, yPos, barW + 4, 0.5);
            ctx.fillStyle = "#8896b3";
            ctx.fillText(`${val >= 1000 ? (val/1000)+'k' : val}`, barX + barW + 3, yPos + 3);
        }
    });
    ctx.fillText("lux", barX + barW + 3, margin + plotH + 14);

    // Axis labels
    ctx.fillStyle = "#e8ecf4";
    ctx.font = "11px Inter, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Illuminance Map", margin + plotW / 2, 14);

    // Direction labels
    ctx.fillStyle = "#5a6a8a";
    ctx.font = "9px Inter, sans-serif";
    ctx.fillText("S (windows)", margin + plotW / 2, canvas.height - 4);
    ctx.fillText("N", margin + plotW / 2, margin - 4);

    // Min/Max/Avg annotation
    const avg = gridData.reduce((s, p) => s + (p.illuminance || 0), 0) / gridData.length;
    ctx.fillStyle = "#8896b3";
    ctx.font = "8px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.fillText(`avg:${Math.round(avg)} min:${Math.round(Math.min(...gridData.map(p=>p.illuminance||0)))} max:${Math.round(maxLux)} lux`, margin, canvas.height - 4);
}

function luxToColor(lux, maxLux) {
    // Custom palette from user's recommended colors (diverging warm→cool)
    // Low lux = cool greens/blues, high lux = warm reds/oranges
    const palette = [
        [171, 221, 164],  // #abdda4 — low (cool green)
        [102, 194, 165],  // #66c2a5 — low-mid (teal)
        [50, 136, 189],   // #3288bd — mid-low (blue)
        [94, 79, 162],    // #5e4fa2 — mid (purple)
        [230, 245, 152],  // #e6f598 — mid (yellow-green)
        [254, 224, 139],  // #fee08b — mid-high (light gold)
        [253, 174, 97],   // #fdae61 — high (orange)
        [244, 109, 67],   // #f46d43 — high (red-orange)
        [213, 62, 79],    // #d53e4f — very high (red)
        [158, 1, 66],     // #9e0142 — extreme (dark magenta)
    ];

    if (lux <= 0) return 'rgb(30,40,50)';

    // Log scale mapping
    const logMin = Math.log10(1);
    const logMax = Math.log10(Math.max(maxLux, 10));
    const logVal = Math.log10(Math.max(lux, 1));
    const t = Math.min(1, Math.max(0, (logVal - logMin) / (logMax - logMin)));

    // Map t to palette index
    const idx = t * (palette.length - 1);
    const i = Math.min(Math.floor(idx), palette.length - 2);
    const f = idx - i;

    const r = Math.round(palette[i][0] * (1 - f) + palette[i + 1][0] * f);
    const g = Math.round(palette[i][1] * (1 - f) + palette[i + 1][1] * f);
    const b = Math.round(palette[i][2] * (1 - f) + palette[i + 1][2] * f);

    return `rgb(${r},${g},${b})`;
}

function daToColor(da) {
    // DA color scale: 0% = dark red → 50% = orange/yellow → 100% = deep green
    // Using the same user palette but mapped linearly (0-100%)
    const palette = [
        [158, 1, 66],     // 0% — dark magenta (fail)
        [213, 62, 79],    // ~12% — red
        [244, 109, 67],   // ~25% — red-orange
        [253, 174, 97],   // ~37% — orange
        [254, 224, 139],  // ~50% — gold
        [230, 245, 152],  // ~62% — yellow-green
        [171, 221, 164],  // ~75% — light green
        [102, 194, 165],  // ~87% — teal
        [50, 136, 189],   // 100% — blue (excellent)
    ];

    const t = Math.min(1, Math.max(0, da / 100));
    const idx = t * (palette.length - 1);
    const i = Math.min(Math.floor(idx), palette.length - 2);
    const f = idx - i;

    const r = Math.round(palette[i][0] * (1 - f) + palette[i + 1][0] * f);
    const g = Math.round(palette[i][1] * (1 - f) + palette[i + 1][1] * f);
    const b = Math.round(palette[i][2] * (1 - f) + palette[i + 1][2] * f);

    return `rgb(${r},${g},${b})`;
}

function drawDAMap(gridData, daPerSensor) {
    if (!gridData || !daPerSensor || gridData.length === 0) return;

    const canvas = document.getElementById("daMap");
    const titleEl = document.getElementById("daMapTitle");
    if (!canvas || !titleEl) return;

    // Show the canvas and title
    canvas.classList.remove("hidden");
    titleEl.classList.remove("hidden");

    const ctx = canvas.getContext("2d");

    // Find bounds and unique x/y positions
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    const xVals = new Set();
    const yVals = new Set();

    gridData.forEach(pt => {
        minX = Math.min(minX, pt.x);
        maxX = Math.max(maxX, pt.x);
        minY = Math.min(minY, pt.y);
        maxY = Math.max(maxY, pt.y);
        xVals.add(pt.x.toFixed(3));
        yVals.add(pt.y.toFixed(3));
    });

    const nx = xVals.size || 1;
    const ny = yVals.size || 1;
    const rangeX = maxX - minX || 1;
    const rangeY = maxY - minY || 1;

    // Set canvas size to match aspect ratio
    const aspect = rangeX / rangeY;
    const w = 400;
    const h = Math.round(w / aspect);
    canvas.width = w + 60;
    canvas.height = Math.max(h + 60, 200);

    const margin = 30;
    const plotW = w - margin;
    const plotH = canvas.height - 2 * margin;
    const cellW = plotW / nx;
    const cellH = plotH / ny;

    // Background
    ctx.fillStyle = "#0d1321";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    // Draw DA cells
    gridData.forEach((pt, idx) => {
        const gx = Math.round(((pt.x - minX) / rangeX) * (nx - 1));
        const gy = Math.round(((pt.y - minY) / rangeY) * (ny - 1));
        const px = margin + gx * cellW;
        const py = margin + (ny - 1 - gy) * cellH;
        const da = idx < daPerSensor.length ? daPerSensor[idx] : 0;

        ctx.fillStyle = daToColor(da);
        ctx.fillRect(px, py, cellW + 0.5, cellH + 0.5);
    });

    // Grid lines
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.lineWidth = 0.5;
    for (let ix = 0; ix <= nx; ix++) {
        const x = margin + ix * cellW;
        ctx.beginPath(); ctx.moveTo(x, margin); ctx.lineTo(x, margin + plotH); ctx.stroke();
    }
    for (let iy = 0; iy <= ny; iy++) {
        const y = margin + iy * cellH;
        ctx.beginPath(); ctx.moveTo(margin, y); ctx.lineTo(margin + plotW, y); ctx.stroke();
    }

    // Color bar (linear 0-100%)
    const barX = w + 10;
    const barW = 15;
    for (let i = 0; i < plotH; i++) {
        const frac = 1 - i / plotH;
        ctx.fillStyle = daToColor(frac * 100);
        ctx.fillRect(barX, margin + i, barW, 1);
    }

    // Color bar labels
    ctx.fillStyle = "#8896b3";
    ctx.font = "9px Inter, sans-serif";
    ctx.textAlign = "left";
    const daSteps = [0, 20, 40, 50, 60, 80, 100];
    daSteps.forEach(val => {
        const frac = 1 - val / 100;
        const yPos = margin + frac * plotH;
        ctx.fillStyle = "#5a6a8a";
        ctx.fillRect(barX - 2, yPos, barW + 4, 0.5);
        ctx.fillStyle = "#8896b3";
        ctx.fillText(`${val}%`, barX + barW + 3, yPos + 3);
    });

    // Title
    ctx.fillStyle = "#e8ecf4";
    ctx.font = "11px Inter, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Daylight Autonomy (DA₃₀₀)", margin + plotW / 2, 14);

    // Direction labels
    ctx.fillStyle = "#5a6a8a";
    ctx.font = "9px Inter, sans-serif";
    ctx.fillText("S (windows)", margin + plotW / 2, canvas.height - 4);
    ctx.fillText("N", margin + plotW / 2, margin - 4);

    // Stats
    const avgDA = daPerSensor.reduce((s, v) => s + v, 0) / daPerSensor.length;
    const minDA = Math.min(...daPerSensor);
    const maxDA = Math.max(...daPerSensor);
    ctx.fillStyle = "#8896b3";
    ctx.font = "8px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.fillText(`avg:${avgDA.toFixed(1)}% min:${minDA.toFixed(1)}% max:${maxDA.toFixed(1)}%`, margin, canvas.height - 4);
}

async function loadResultImage() {
    const select = document.getElementById("resultImageSelect");
    const filename = select.value;
    if (!filename || !currentProject) return;

    const viewer = document.getElementById("resultsViewer");
    const placeholder = document.getElementById("viewerPlaceholder");
    const canvas = document.getElementById("resultsCanvas");

    // For PPM/HDR, we'd need conversion. For PNG, load directly.
    if (filename.endsWith(".png") || filename.endsWith(".jpg")) {
        const img = new Image();
        img.onload = () => {
            canvas.width = img.width;
            canvas.height = img.height;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(img, 0, 0);
            if (placeholder) placeholder.style.display = "none";
        };
        img.src = `/api/result_image/${currentProject}/${filename}`;
    } else {
        // Show message for non-web formats
        if (placeholder) {
            placeholder.style.display = "block";
            placeholder.textContent = `${filename} (HDR/PPM format — use falsecolor for viewable output)`;
        }
    }
}

async function askAIAboutView() {
    const canvas = document.getElementById("resultsCanvas");
    if (!canvas.width) { alert("No view loaded"); return; }

    // Capture canvas to base64
    const imageData = canvas.toDataURL("image/png");

    showModal("Analyzing view with Claude vision...");

    try {
        const resp = await fetch("/api/analyze_view", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                image_data: imageData,
                context: `Current view: ${document.getElementById("resultImageSelect").value}`
            })
        });
        const data = await resp.json();
        document.getElementById("modalBody").innerHTML = formatMarkdown(data.analysis);
    } catch (e) {
        document.getElementById("modalBody").innerHTML =
            `<p style="color: var(--error)">Analysis failed: ${e.message}</p>`;
    }
}

// ═══════════════ TAB 06: Glare ═══════════════

function initTab06() {
    document.getElementById("btnAnalyzeGlare").addEventListener("click", analyzeGlare);
}

function displayGlare(dgp, rawText, glareMetrics) {
    const display = document.getElementById("dgpDisplay");
    let cls = "imperceptible";
    let label = "Imperceptible";

    if (dgp >= 0.45) { cls = "intolerable"; label = "Intolerable"; }
    else if (dgp >= 0.40) { cls = "disturbing"; label = "Disturbing"; }
    else if (dgp >= 0.35) { cls = "perceptible"; label = "Perceptible"; }

    let metricsHtml = "";
    if (glareMetrics) {
        metricsHtml = `
        <div style="margin-top:16px; display:grid; grid-template-columns:1fr 1fr 1fr; gap:8px;">
            <div class="metric-item"><div class="metric-label">DGP</div><div class="metric-value ${cls}">${glareMetrics.DGP?.toFixed(3) || 'N/A'}</div></div>
            <div class="metric-item"><div class="metric-label">DGI</div><div class="metric-value">${glareMetrics.DGI?.toFixed(1) || 'N/A'}</div></div>
            <div class="metric-item"><div class="metric-label">UGR</div><div class="metric-value">${glareMetrics.UGR?.toFixed(1) || 'N/A'}</div></div>
            <div class="metric-item"><div class="metric-label">VCP</div><div class="metric-value">${glareMetrics.VCP?.toFixed(1) || 'N/A'}</div></div>
            <div class="metric-item"><div class="metric-label">CGI</div><div class="metric-value">${glareMetrics.CGI?.toFixed(1) || 'N/A'}</div></div>
            <div class="metric-item"><div class="metric-label">L<sub>veil</sub></div><div class="metric-value">${glareMetrics.Lveil?.toFixed(0) || 'N/A'}</div><div class="metric-unit">cd/m²</div></div>
        </div>`;
    }

    display.innerHTML = `
        <div class="dgp-value ${cls}">${dgp.toFixed(3)}</div>
        <p style="text-align:center; color: var(--text-secondary)">${label} Glare</p>
        ${metricsHtml}
    `;
}

function displayGlareInResults(glareMetrics) {
    // Add glare summary to the metrics panel in Tab 05
    const compDiv = document.getElementById("complianceDisplay");
    if (!compDiv || !glareMetrics) return;

    const dgp = glareMetrics.DGP;
    let cls = "pass";
    let label = "Imperceptible";
    if (dgp >= 0.45) { cls = "fail"; label = "Intolerable"; }
    else if (dgp >= 0.40) { cls = "fail"; label = "Disturbing"; }
    else if (dgp >= 0.35) { cls = "fail"; label = "Perceptible"; }

    compDiv.innerHTML += `<div class="compliance-item ${cls}">
        <span class="compliance-icon">${dgp < 0.35 ? '✅' : '❌'}</span>
        <span>Glare DGP=${dgp.toFixed(3)} (${label})</span>
    </div>`;
}

function displayAnnualMetrics(annual) {
    if (!annual) return;

    const grid = document.getElementById("metricsDisplay");
    if (!grid) return;

    // Add annual header
    grid.innerHTML += `<div class="metric-item" style="grid-column: 1/-1; text-align:left; padding:8px 10px; margin-top:8px; border-top: 1px solid var(--border);">
        <span style="color: var(--text-accent); font-size: 0.82rem; font-weight:600;">🌞 Annual Metrics</span>
        <span style="color: var(--text-muted); font-size: 0.7rem; display:block;">${annual.method || 'Annual simulation'}</span>
    </div>`;

    const annualItems = [
        { label: "sDA₃₀₀/₅₀%", value: annual.sDA_300_50, unit: "%",
          cls: annual.sDA_300_50 >= 55 ? "good" : annual.sDA_300_50 >= 40 ? "warn" : "bad" },
        { label: "ASE₁₀₀₀,₂₅₀", value: annual.ASE_1000_250, unit: "%",
          cls: annual.ASE_1000_250 <= 10 ? "good" : "bad" },
        { label: "UDI (100-3000)", value: annual.UDI_100_3000, unit: "%",
          cls: annual.UDI_100_3000 >= 70 ? "good" : "warn" },
    ];

    if (annual.DA_300 !== undefined) {
        annualItems.push({ label: "DA₃₀₀", value: annual.DA_300, unit: "%",
            cls: annual.DA_300 >= 50 ? "good" : "warn" });
    }
    if (annual.cDA_300 !== undefined) {
        annualItems.push({ label: "cDA₃₀₀", value: annual.cDA_300, unit: "%",
            cls: annual.cDA_300 >= 50 ? "good" : "warn" });
    }

    annualItems.forEach(item => {
        if (item.value !== undefined) {
            grid.innerHTML += `<div class="metric-item">
                <div class="metric-label">${item.label}</div>
                <div class="metric-value ${item.cls}">${item.value}</div>
                <div class="metric-unit">${item.unit}</div>
            </div>`;
        }
    });

    // Update compliance with annual values
    const compDiv = document.getElementById("complianceDisplay");
    if (compDiv && annual.compliance) {
        // Prepend annual compliance (these are the real ones)
        const annualComp = `
            <div class="compliance-item" style="grid-column:1/-1; font-size:0.75rem; color:var(--text-accent); padding:4px 0; border-top:1px solid var(--border); margin-top:4px;">Annual (IES LM-83)</div>
            <div class="compliance-item ${annual.compliance.LEED_EQc7_1pt ? 'pass' : 'fail'}">
                <span class="compliance-icon">${annual.compliance.LEED_EQc7_1pt ? '✅' : '❌'}</span>
                <span>LEED EQc7 (1pt) — Annual</span>
            </div>
            <div class="compliance-item ${annual.compliance.LEED_EQc7_2pt ? 'pass' : 'fail'}">
                <span class="compliance-icon">${annual.compliance.LEED_EQc7_2pt ? '✅' : '❌'}</span>
                <span>LEED EQc7 (2pt) — Annual</span>
            </div>
            <div class="compliance-item ${annual.compliance.WELL_L01 ? 'pass' : 'fail'}">
                <span class="compliance-icon">${annual.compliance.WELL_L01 ? '✅' : '❌'}</span>
                <span>WELL L01 — Annual</span>
            </div>`;
        compDiv.innerHTML += annualComp;
    }
}

async function analyzeGlare() {
    const canvas = document.getElementById("glareCanvas");
    // If we have a glare visualization, analyze it
    showModal("Analyzing glare with Claude...");

    try {
        const resp = await fetch("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                message: "Please analyze the glare results for this project. What is the DGP value and what does it mean for visual comfort? Reference IES and WELL standards."
            })
        });
        const data = await resp.json();
        document.getElementById("modalBody").innerHTML = formatMarkdown(data.response);
    } catch (e) {
        document.getElementById("modalBody").innerHTML = `<p>Error: ${e.message}</p>`;
    }
}

// ═══════════════ TAB 07: AI Chat ═══════════════

function initTab07() {
    const input = document.getElementById("chatInput");
    const btn = document.getElementById("btnSendChat");

    btn.addEventListener("click", sendChatMessage);
    input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            sendChatMessage();
        }
    });
}

async function sendChatMessage() {
    const input = document.getElementById("chatInput");
    const message = input.value.trim();
    if (!message) return;

    await ensureProject();

    // Add user message
    addChatMessage("user", message);
    input.value = "";

    // Show typing indicator
    const typingId = addChatMessage("assistant", '<div class="spinner"></div> Thinking...');

    try {
        const resp = await fetch("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                message: message
            })
        });
        const data = await resp.json();

        // Replace typing indicator
        const typingEl = document.getElementById(typingId);
        if (typingEl) {
            typingEl.querySelector(".msg-content").innerHTML = formatMarkdown(data.response);
        }
    } catch (e) {
        const typingEl = document.getElementById(typingId);
        if (typingEl) {
            typingEl.querySelector(".msg-content").innerHTML =
                `<p style="color: var(--error)">Error: ${e.message}</p>`;
        }
    }
}

function addChatMessage(role, content) {
    const container = document.getElementById("chatMessages");
    const id = "msg-" + Date.now();
    const avatar = role === "user" ? "👤" : "☀️";

    const div = document.createElement("div");
    div.className = `chat-msg ${role}`;
    div.id = id;
    div.innerHTML = `
        <div class="msg-avatar">${avatar}</div>
        <div class="msg-content">${role === "user" ? escapeHtml(content) : content}</div>
    `;
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
    return id;
}

// ═══════════════ MODAL ═══════════════

function initModal() {
    document.getElementById("modalClose").addEventListener("click", hideModal);
    document.querySelector(".modal-overlay").addEventListener("click", hideModal);
    document.getElementById("btnFollowUp").addEventListener("click", sendFollowUp);
}

function showModal(loadingText) {
    const modal = document.getElementById("aiModal");
    modal.classList.remove("hidden");
    document.getElementById("modalBody").innerHTML =
        `<div class="spinner"></div><p>${loadingText || "Loading..."}</p>`;
}

function hideModal() {
    document.getElementById("aiModal").classList.add("hidden");
}

async function sendFollowUp() {
    const input = document.getElementById("followUpInput");
    const question = input.value.trim();
    if (!question) return;

    const body = document.getElementById("modalBody");
    const prevContent = body.innerHTML;
    body.innerHTML = prevContent + `<hr style="border-color: var(--border); margin: 12px 0">
        <p><strong>Q:</strong> ${escapeHtml(question)}</p>
        <div class="spinner"></div>`;
    input.value = "";

    try {
        const resp = await fetch("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                project_id: currentProject,
                message: question
            })
        });
        const data = await resp.json();
        body.innerHTML = prevContent + `<hr style="border-color: var(--border); margin: 12px 0">
            <p><strong>Q:</strong> ${escapeHtml(question)}</p>
            ${formatMarkdown(data.response)}`;
    } catch (e) {
        body.innerHTML = prevContent + `<p style="color: var(--error)">Error: ${e.message}</p>`;
    }
}

// ═══════════════ UTILITIES ═══════════════

function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

function formatMarkdown(text) {
    if (!text) return "";
    // Simple markdown-like formatting
    return text
        .replace(/```(\w*)\n([\s\S]*?)```/g, '<pre><code>$2</code></pre>')
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\*([^*]+)\*/g, '<em>$1</em>')
        .replace(/^### (.+)$/gm, '<h4>$1</h4>')
        .replace(/^## (.+)$/gm, '<h3>$1</h3>')
        .replace(/^# (.+)$/gm, '<h2>$1</h2>')
        .replace(/^- (.+)$/gm, '<li>$1</li>')
        .replace(/(<li>.*<\/li>)/gs, '<ul>$1</ul>')
        .replace(/\n{2,}/g, '</p><p>')
        .replace(/\n/g, '<br>')
        .replace(/^(.+)$/gm, function(match) {
            if (match.startsWith('<')) return match;
            return match;
        });
}

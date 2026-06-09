const API_BASE = "/api";
const REFRESH_INTERVAL = 5000;
const WINDFARM_CENTER = [31.20, 122.50];

const SHIP_TYPE_LABELS = {
    cargo: "货船", tanker: "油轮", fishing: "渔船", tug: "拖船",
    passenger: "客船", lng: "LNG船", chemical: "化学品船",
    pleasure: "游艇", sailing: "帆船", other: "其他"
};

const RISK_COLORS = {
    safe: "#00c864",
    warning: "#ffa502",
    danger: "#ff4757"
};

let map, overlayCanvas, overlayCtx;
let heatmapLayer = null;
let shipMarkers = {};
let turbineMarkers = [];
let cableLines = [];
let zoneCircles = [];
let collisionVectors = [];
let shipRiskData = {};
let activeShips = [];

function initMap() {
    map = L.map("map", {
        center: WINDFARM_CENTER,
        zoom: 12,
        zoomControl: true,
        attributionControl: false,
    });

    L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
        maxZoom: 19,
    }).addTo(map);

    overlayCanvas = document.getElementById("overlay-canvas");
    overlayCtx = overlayCanvas.getContext("2d");

    function resizeCanvas() {
        const container = document.getElementById("map-container");
        overlayCanvas.width = container.clientWidth;
        overlayCanvas.height = container.clientHeight;
    }
    resizeCanvas();
    window.addEventListener("resize", resizeCanvas);
    map.on("move zoom resize", () => {
        resizeCanvas();
        drawOverlay();
    });
}

async function loadTurbines() {
    try {
        const resp = await fetch(`${API_BASE}/turbines`);
        const data = await resp.json();
        const turbines = data.turbines || [];
        turbineMarkers.forEach(m => map.removeLayer(m));
        turbineMarkers = [];

        turbines.forEach(t => {
            const icon = L.divIcon({
                className: "turbine-marker",
                html: `<svg width="18" height="18" viewBox="0 0 24 24">
                    <polygon points="12,2 4,20 20,20" fill="white" stroke="#7fdbff" stroke-width="1.5" opacity="0.9"/>
                </svg>`,
                iconSize: [18, 18],
                iconAnchor: [9, 18],
            });
            const marker = L.marker([t.latitude, t.longitude], { icon: icon })
                .addTo(map)
                .bindPopup(`<b>${t.turbine_id}</b><br>冲刷深度: ${t.scour_depth}m<br>状态: ${t.status}`);
            turbineMarkers.push(marker);
        });
    } catch (e) {
        console.error("加载风机数据失败:", e);
    }
}

async function loadCableRoutes() {
    try {
        const resp = await fetch(`${API_BASE}/cable-routes`);
        const data = await resp.json();
        const routes = data.routes || [];
        cableLines.forEach(l => map.removeLayer(l));
        cableLines = [];

        routes.forEach(r => {
            const latlngs = r.points.map(p => [p.lat, p.lon]);
            const weight = r.cable_type === "220kV_export" ? 3 : 1.5;
            const dashArray = r.cable_type === "220kV_export" ? "8,6" : "4,4";
            const line = L.polyline(latlngs, {
                color: "#ff8c00",
                weight: weight,
                opacity: 0.7,
                dashArray: dashArray,
            }).addTo(map);
            line.bindPopup(`<b>${r.route_id}</b><br>类型: ${r.cable_type}<br>埋深: ${r.burial_depth}m`);
            cableLines.push(line);
        });
    } catch (e) {
        console.error("加载海缆数据失败:", e);
    }
}

async function loadRestrictedZones() {
    try {
        const resp = await fetch(`${API_BASE}/restricted-zones`);
        const data = await resp.json();
        const zones = data.zones || [];
        zoneCircles.forEach(c => map.removeLayer(c));
        zoneCircles = [];

        zones.forEach(z => {
            const circle = L.circle([z.center_lat, z.center_lon], {
                radius: z.radius_m,
                color: "rgba(255, 165, 2, 0.4)",
                fillColor: "rgba(255, 165, 2, 0.08)",
                fillOpacity: 0.3,
                weight: 1,
                dashArray: "3,5",
            }).addTo(map);
            circle.bindPopup(`<b>${z.zone_id}</b><br>${z.description}<br>半径: ${z.radius_m}m`);
            zoneCircles.push(circle);
        });
    } catch (e) {
        console.error("加载禁航区数据失败:", e);
    }
}

async function loadActiveShips() {
    try {
        const resp = await fetch(`${API_BASE}/ships/active?minutes=10`);
        const data = await resp.json();
        activeShips = data.ships || [];
        updateShipMarkers();
        document.getElementById("ship-count").textContent = `船舶: ${activeShips.length}`;
    } catch (e) {
        console.error("加载船舶数据失败:", e);
    }
}

function updateShipMarkers() {
    const currentMmsi = new Set(activeShips.map(s => s.mmsi));

    Object.keys(shipMarkers).forEach(mmsi => {
        if (!currentMmsi.has(mmsi)) {
            map.removeLayer(shipMarkers[mmsi]);
            delete shipMarkers[mmsi];
        }
    });

    activeShips.forEach(ship => {
        const risk = shipRiskData[ship.mmsi];
        const riskLevel = risk ? risk.risk_level : "safe";
        const color = RISK_COLORS[riskLevel] || RISK_COLORS.safe;
        const size = riskLevel === "danger" ? 12 : riskLevel === "warning" ? 10 : 8;

        const icon = L.divIcon({
            className: "ship-marker",
            html: `<div style="
                width:${size}px; height:${size}px;
                background:${color};
                border-radius:50%;
                border:2px solid rgba(255,255,255,0.6);
                box-shadow:0 0 ${riskLevel === 'danger' ? '12' : '6'}px ${color};
                ${riskLevel === 'danger' ? 'animation:pulse 1s infinite;' : ''}
                position:relative;
            ">
                <div style="
                    position:absolute;
                    top:50%; left:50%;
                    width:0; height:0;
                    border-left:6px solid transparent;
                    border-right:6px solid transparent;
                    border-bottom:${ship.sog > 0.5 ? '10' : '0'}px solid ${color};
                    transform:translate(-50%,-80%) rotate(${ship.cog}deg);
                    transform-origin:50% 100%;
                    opacity:0.7;
                "></div>
            </div>`,
            iconSize: [size, size],
            iconAnchor: [size / 2, size / 2],
        });

        if (shipMarkers[ship.mmsi]) {
            shipMarkers[ship.mmsi].setLatLng([ship.latitude, ship.longitude]);
            shipMarkers[ship.mmsi].setIcon(icon);
        } else {
            const marker = L.marker([ship.latitude, ship.longitude], { icon: icon });
            marker.on("click", () => showShipPanel(ship));
            marker.addTo(map);
            shipMarkers[ship.mmsi] = marker;
        }
    });

    drawOverlay();
}

function drawOverlay() {
    overlayCtx.clearRect(0, 0, overlayCanvas.width, overlayCanvas.height);

    if (!document.getElementById("layer-vectors").checked) return;

    collisionVectors.forEach(v => {
        const from = map.latLngToContainerPoint([v.from_lat, v.from_lon]);
        const to = map.latLngToContainerPoint([v.to_lat, v.to_lon]);

        overlayCtx.beginPath();
        overlayCtx.moveTo(from.x, from.y);
        overlayCtx.lineTo(to.x, to.y);
        overlayCtx.strokeStyle = "rgba(255, 71, 87, 0.7)";
        overlayCtx.lineWidth = 2;
        overlayCtx.setLineDash([6, 4]);
        overlayCtx.stroke();
        overlayCtx.setLineDash([]);

        const midX = (from.x + to.x) / 2;
        const midY = (from.y + to.y) / 2;
        overlayCtx.fillStyle = "#ff4757";
        overlayCtx.font = "11px sans-serif";
        overlayCtx.fillText(`DCPA:${v.dcpa}m`, midX + 5, midY - 5);
        overlayCtx.fillText(`TCPA:${v.tcpa}min`, midX + 5, midY + 10);
    });
}

function showShipPanel(ship) {
    const panel = document.getElementById("ship-panel");
    panel.classList.remove("hidden");

    const risk = shipRiskData[ship.mmsi];
    const riskLevel = risk ? risk.risk_level : "safe";

    document.getElementById("info-mmsi").textContent = ship.mmsi;
    document.getElementById("info-name").textContent = ship.ship_name || "--";
    document.getElementById("info-sog").textContent = `${ship.sog} kn`;
    document.getElementById("info-cog").textContent = `${ship.cog}°`;
    document.getElementById("info-draft").textContent = `${ship.draft} m`;
    document.getElementById("info-type").textContent = SHIP_TYPE_LABELS[ship.ship_type] || ship.ship_type;
    document.getElementById("info-dcpa").textContent = risk ? `${risk.dcpa} m` : "-- m";
    document.getElementById("info-tcpa").textContent = risk ? `${risk.tcpa} min` : "-- min";

    const riskEl = document.getElementById("info-risk");
    const riskLabels = { safe: "安全", warning: "注意", danger: "危险" };
    riskEl.textContent = riskLabels[riskLevel] || "安全";
    riskEl.className = `info-value risk-${riskLevel}`;

    fetch(`${API_BASE}/ships/${ship.mmsi}/detail`)
        .then(r => r.json())
        .then(data => {
            const entry = data.estimated_entry_time;
            document.getElementById("info-entry").textContent = entry
                ? new Date(entry).toLocaleTimeString("zh-CN")
                : "不在禁航区附近";
        })
        .catch(() => {
            document.getElementById("info-entry").textContent = "--";
        });

    document.getElementById("panel-title").textContent = `${ship.ship_name || ship.mmsi}`;
}

document.getElementById("panel-close").addEventListener("click", () => {
    document.getElementById("ship-panel").classList.add("hidden");
});

async function loadAlerts() {
    try {
        const resp = await fetch(`${API_BASE}/alerts?limit=20`);
        const data = await resp.json();
        const alerts = data.alerts || [];
        document.getElementById("alert-count").textContent = `告警: ${alerts.length}`;

        const list = document.getElementById("alert-list");
        if (alerts.length === 0) {
            list.innerHTML = '<div class="empty-state">暂无活跃告警</div>';
            return;
        }

        list.innerHTML = alerts.map(a => {
            const levelClass = a.alert_level === 1 ? "level1" : "level2";
            const levelText = a.alert_level === 1 ? "一级" : "二级";
            const time = new Date(a.timestamp).toLocaleTimeString("zh-CN");
            return `<div class="alert-item ${levelClass}" data-alert-id="${a.alert_id}">
                <div class="alert-item-header">
                    <span class="alert-item-level ${levelClass}">${levelText}</span>
                    <span class="alert-item-time">${time}</span>
                </div>
                <div class="alert-item-msg">${a.message}</div>
            </div>`;
        }).join("");

        list.querySelectorAll(".alert-item").forEach(el => {
            el.addEventListener("click", () => {
                const alertId = el.dataset.alertId;
                fetch(`${API_BASE}/alerts/${alertId}/acknowledge`, { method: "PUT" })
                    .then(() => loadAlerts())
                    .catch(console.error);
            });
        });
    } catch (e) {
        console.error("加载告警失败:", e);
    }
}

async function loadMonthlyStats() {
    try {
        const now = new Date();
        const resp = await fetch(`${API_BASE}/stats/monthly?year=${now.getFullYear()}&month=${now.getMonth() + 1}`);
        const stats = await resp.json();

        document.getElementById("stat-total").textContent = stats.total_alerts || 0;
        document.getElementById("stat-level1").textContent = stats.level1_alerts || 0;
        document.getElementById("stat-level2").textContent = stats.level2_alerts || 0;
        document.getElementById("stat-collision").textContent = stats.collision_warnings || 0;
        document.getElementById("stat-anchor").textContent = stats.anchor_warnings || 0;
        document.getElementById("stat-peak").textContent = stats.peak_hour != null ? `${stats.peak_hour}:00` : "--";
    } catch (e) {
        console.error("加载统计失败:", e);
    }
}

async function loadTrafficStats() {
    try {
        const resp = await fetch(`${API_BASE}/stats/traffic?hours=24`);
        const data = await resp.json();
        const stats = data.stats || [];
        drawTrafficChart(stats);
    } catch (e) {
        console.error("加载流量统计失败:", e);
    }
}

function drawTrafficChart(stats) {
    const canvas = document.getElementById("traffic-canvas");
    const ctx = canvas.getContext("2d");
    const container = canvas.parentElement;

    canvas.width = container.clientWidth * 2;
    canvas.height = container.clientHeight * 2;
    ctx.scale(2, 2);

    const w = container.clientWidth;
    const h = container.clientHeight;
    const padding = { top: 10, right: 10, bottom: 30, left: 35 };
    const chartW = w - padding.left - padding.right;
    const chartH = h - padding.top - padding.bottom;

    ctx.clearRect(0, 0, w, h);

    if (stats.length === 0) return;

    stats.sort((a, b) => new Date(a.hour) - new Date(b.hour));

    const maxCount = Math.max(...stats.map(s => s.ship_count), 1);

    ctx.strokeStyle = "rgba(127, 219, 255, 0.15)";
    ctx.lineWidth = 0.5;
    for (let i = 0; i <= 4; i++) {
        const y = padding.top + (chartH / 4) * i;
        ctx.beginPath();
        ctx.moveTo(padding.left, y);
        ctx.lineTo(w - padding.right, y);
        ctx.stroke();
    }

    const grad = ctx.createLinearGradient(0, padding.top, 0, h - padding.bottom);
    grad.addColorStop(0, "rgba(127, 219, 255, 0.3)");
    grad.addColorStop(1, "rgba(127, 219, 255, 0.02)");

    ctx.beginPath();
    ctx.moveTo(padding.left, h - padding.bottom);

    stats.forEach((s, i) => {
        const x = padding.left + (chartW / (stats.length - 1 || 1)) * i;
        const y = padding.top + chartH - (s.ship_count / maxCount) * chartH;
        if (i === 0) ctx.lineTo(x, y);
        else ctx.lineTo(x, y);
    });

    ctx.lineTo(padding.left + chartW, h - padding.bottom);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    stats.forEach((s, i) => {
        const x = padding.left + (chartW / (stats.length - 1 || 1)) * i;
        const y = padding.top + chartH - (s.ship_count / maxCount) * chartH;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = "#7fdbff";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.fillStyle = "#6a7b8f";
    ctx.font = "9px sans-serif";
    ctx.textAlign = "right";
    for (let i = 0; i <= 4; i++) {
        const val = Math.round((maxCount / 4) * (4 - i));
        const y = padding.top + (chartH / 4) * i;
        ctx.fillText(val, padding.left - 4, y + 3);
    }

    ctx.textAlign = "center";
    const labelStep = Math.max(1, Math.floor(stats.length / 6));
    stats.forEach((s, i) => {
        if (i % labelStep === 0) {
            const x = padding.left + (chartW / (stats.length - 1 || 1)) * i;
            const hour = new Date(s.hour).getHours();
            ctx.fillText(`${hour}:00`, x, h - padding.bottom + 14);
        }
    });
}

async function loadHeatmap() {
    try {
        const resp = await fetch(`${API_BASE}/heatmap?hours=24`);
        const data = await resp.json();
        const points = data.points || [];

        if (heatmapLayer) {
            map.removeLayer(heatmapLayer);
        }

        if (points.length > 0) {
            const heatData = points.map(p => [p.lat, p.lon, p.count]);
            heatmapLayer = L.heatLayer(heatData, {
                radius: 25,
                blur: 15,
                maxZoom: 15,
                gradient: {
                    0.2: "#0000ff",
                    0.4: "#00c864",
                    0.6: "#ffa502",
                    0.8: "#ff6b35",
                    1.0: "#ff4757",
                },
            });
        }
    } catch (e) {
        console.error("加载热力图失败:", e);
    }
}

function setupLayerControls() {
    document.getElementById("layer-turbines").addEventListener("change", e => {
        turbineMarkers.forEach(m => e.target.checked ? m.addTo(map) : map.removeLayer(m));
    });
    document.getElementById("layer-cables").addEventListener("change", e => {
        cableLines.forEach(l => e.target.checked ? l.addTo(map) : map.removeLayer(l));
    });
    document.getElementById("layer-ships").addEventListener("change", e => {
        Object.values(shipMarkers).forEach(m => e.target.checked ? m.addTo(map) : map.removeLayer(m));
    });
    document.getElementById("layer-zones").addEventListener("change", e => {
        zoneCircles.forEach(c => e.target.checked ? c.addTo(map) : map.removeLayer(c));
    });
    document.getElementById("layer-heatmap").addEventListener("change", e => {
        if (e.target.checked && heatmapLayer) {
            heatmapLayer.addTo(map);
        } else if (heatmapLayer) {
            map.removeLayer(heatmapLayer);
        }
    });
}

function updateTime() {
    const now = new Date();
    document.getElementById("current-time").textContent = now.toLocaleString("zh-CN", {
        year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
}

async function refreshData() {
    await loadActiveShips();
    await loadAlerts();
    collisionVectors = [];

    activeShips.forEach(ship => {
        const risk = shipRiskData[ship.mmsi];
        if (risk && risk.risk_level === "danger" && risk.dcpa < 500 && risk.tcpa < 10) {
            collisionVectors.push({
                from_lat: ship.latitude,
                from_lon: ship.longitude,
                to_lat: WINDFARM_CENTER[0],
                to_lon: WINDFARM_CENTER[1],
                dcpa: risk.dcpa,
                tcpa: risk.tcpa,
            });
        }
    });

    drawOverlay();
}

async function init() {
    initMap();
    updateTime();
    setInterval(updateTime, 1000);

    await loadTurbines();
    await loadCableRoutes();
    await loadRestrictedZones();
    await loadHeatmap();
    await loadMonthlyStats();
    await loadTrafficStats();
    await loadAlerts();
    await loadActiveShips();

    setupLayerControls();

    setInterval(refreshData, REFRESH_INTERVAL);
    setInterval(loadMonthlyStats, 60000);
    setInterval(loadTrafficStats, 60000);
    setInterval(loadHeatmap, 30000);

    const statusEl = document.getElementById("system-status");
    try {
        const resp = await fetch(`${API_BASE.replace("/api", "")}/health`);
        const data = await resp.json();
        if (data.status === "ok") {
            statusEl.textContent = "系统在线";
            statusEl.className = "status-badge status-online";
        } else {
            statusEl.textContent = "数据库异常";
            statusEl.className = "status-badge status-offline";
        }
    } catch {
        statusEl.textContent = "连接中断";
        statusEl.className = "status-badge status-offline";
    }
}

document.addEventListener("DOMContentLoaded", init);

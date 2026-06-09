from pymongo import MongoClient
from datetime import datetime, timedelta
import random
import math

client = MongoClient("mongodb://localhost:27017")
db = client["windfarm_warning"]

db.turbines.drop()
db.cable_routes.drop()
db.restricted_zones.drop()
db.ship_tracks.drop()
db.alerts.drop()
db.traffic_stats.drop()
db.ship_positions.drop()

turbines = []
center_lat = 31.20
center_lon = 122.50

rows = 8
cols = 10
spacing_lat = 0.009
spacing_lon = 0.012

for r in range(rows):
    for c in range(cols):
        offset = (spacing_lon / 2) if r % 2 == 1 else 0
        lat = center_lat + (r - rows / 2) * spacing_lat + random.uniform(-0.0005, 0.0005)
        lon = center_lon + (c - cols / 2) * spacing_lon + offset + random.uniform(-0.0005, 0.0005)
        turbines.append({
            "turbine_id": f"T{r * cols + c + 1:03d}",
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "status": "online",
            "scour_depth": round(random.uniform(0.5, 3.0), 2),
            "created_at": datetime.utcnow()
        })

db.turbines.insert_many(turbines)

cable_routes = []
for r in range(rows):
    route_points = []
    for c in range(cols - 1):
        idx = r * cols + c
        t1 = turbines[idx]
        t2 = turbines[idx + 1]
        route_points.append({"lat": t1["latitude"], "lon": t1["longitude"]})
    t_last = turbines[r * cols + cols - 1]
    route_points.append({"lat": t_last["latitude"], "lon": t_last["longitude"]})
    cable_routes.append({
        "route_id": f"CR-R{r + 1:02d}",
        "points": route_points,
        "cable_type": "33kV_inter_array",
        "burial_depth": round(random.uniform(1.0, 3.0), 1),
        "status": "active"
    })

for r in range(rows - 1):
    for c in range(cols):
        idx1 = r * cols + c
        idx2 = (r + 1) * cols + c
        t1 = turbines[idx1]
        t2 = turbines[idx2]
        cable_routes.append({
            "route_id": f"CR-C{r:02d}{c:02d}",
            "points": [
                {"lat": t1["latitude"], "lon": t1["longitude"]},
                {"lat": t2["latitude"], "lon": t2["longitude"]}
            ],
            "cable_type": "33kV_inter_array",
            "burial_depth": round(random.uniform(1.0, 3.0), 1),
            "status": "active"
        })

main_cable_points = []
for r in range(rows):
    t = turbines[r * cols]
    main_cable_points.append({"lat": t["latitude"], "lon": t["longitude"]})
main_cable_points.append({"lat": center_lat - rows / 2 * spacing_lat - 0.03, "lon": center_lon - 0.05})

cable_routes.append({
    "route_id": "CR-MAIN-01",
    "points": main_cable_points,
    "cable_type": "220kV_export",
    "burial_depth": round(random.uniform(2.0, 4.0), 1),
    "status": "active"
})

db.cable_routes.insert_many(cable_routes)

restricted_zones = []
for route in cable_routes:
    if route["cable_type"] == "220kV_export":
        for pt in route["points"]:
            restricted_zones.append({
                "zone_id": f"RZ-{route['route_id']}-{route['points'].index(pt):03d}",
                "center_lat": pt["lat"],
                "center_lon": pt["lon"],
                "radius_m": 500,
                "zone_type": "cable_protection",
                "description": f"海缆保护区 - {route['route_id']}"
            })
    else:
        for i in range(len(route["points"]) - 1):
            p1 = route["points"][i]
            p2 = route["points"][i + 1]
            mid_lat = (p1["lat"] + p2["lat"]) / 2
            mid_lon = (p1["lon"] + p2["lon"]) / 2
            restricted_zones.append({
                "zone_id": f"RZ-{route['route_id']}-{i:03d}",
                "center_lat": mid_lat,
                "center_lon": mid_lon,
                "radius_m": 300,
                "zone_type": "cable_protection",
                "description": f"海缆保护区 - {route['route_id']}段{i + 1}"
            })

db.restricted_zones.insert_many(restricted_zones)

db.alerts.create_index([("timestamp", -1)])
db.alerts.create_index([("alert_level", 1)])
db.alerts.create_index([("mmsi", 1)])
db.ship_positions.create_index([("mmsi", 1), ("timestamp", -1)])
db.ship_positions.create_index([("timestamp", -1)])
db.traffic_stats.create_index([("hour", 1)])
db.turbines.create_index([("turbine_id", 1)])

now = datetime.utcnow()
for h in range(24):
    hour = now - timedelta(hours=h)
    db.traffic_stats.insert_one({
        "hour": hour.replace(minute=0, second=0, microsecond=0),
        "ship_count": random.randint(5, 45),
        "avg_speed": round(random.uniform(3.0, 12.0), 1),
        "warning_count": random.randint(0, 8),
        "region": "windfarm_area"
    })

print(f"初始化完成:")
print(f"  风机: {len(turbines)} 台")
print(f"  海缆路由: {len(cable_routes)} 条")
print(f"  禁航区: {len(restricted_zones)} 个")
print(f"  流量统计: 24小时数据")

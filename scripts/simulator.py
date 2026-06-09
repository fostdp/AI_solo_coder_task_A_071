import requests
import random
import math
import time
import json
from datetime import datetime

API_BASE = "http://localhost:8000/api"

SHIP_TYPES = ["cargo", "tanker", "fishing", "tug", "passenger", "lng", "chemical", "pleasure", "sailing", "other"]
SHIP_NAMES = {
    "cargo": ["远洋货轮", "华运号", "东海货运", "中远海运", "振华轮"],
    "tanker": ["油运6号", "东方油轮", "中海油运", "远洋油1"],
    "fishing": ["浙渔12345", "闽渔54321", "苏渔67890", "沪渔11111"],
    "tug": ["港拖1号", "远洋拖轮", "海工拖3"],
    "passenger": ["嵊泗客运", "舟山渡轮", "东海游轮"],
    "lng": ["LNG先锋号", "液化气运2号"],
    "chemical": ["化运7号", "天原化运"],
    "pleasure": ["游艇001", "帆船003"],
    "sailing": ["帆船A01", "帆船B02"],
    "other": ["工作船A", "工程船B", "测量船C"],
}

WINDFARM_CENTER_LAT = 31.20
WINDFARM_CENTER_LON = 122.50
WINDFARM_RADIUS_NM = 5.0


def random_mmsi():
    return f"412{random.randint(100000, 999999)}"


def nm_to_deg_lat(nm):
    return nm / 60.0


def nm_to_deg_lon(nm, lat):
    return nm / (60.0 * math.cos(math.radians(lat)))


def generate_ship(count: int = 15):
    ships = []
    for _ in range(count):
        ship_type = random.choice(SHIP_TYPES)
        angle = random.uniform(0, 2 * math.pi)
        dist = random.uniform(0.5, WINDFARM_RADIUS_NM)

        lat = WINDFARM_CENTER_LAT + nm_to_deg_lat(dist) * math.cos(angle)
        lon = WINDFARM_CENTER_LON + nm_to_deg_lon(dist, WINDFARM_CENTER_LAT) * math.sin(angle)

        cog = random.uniform(0, 360)
        sog = random.uniform(0, 15)
        if ship_type == "fishing":
            sog = random.uniform(0, 4)
        elif ship_type == "tanker":
            sog = random.uniform(5, 12)
        elif ship_type == "cargo":
            sog = random.uniform(6, 14)
        elif ship_type == "pleasure":
            sog = random.uniform(2, 8)
        elif ship_type == "tug":
            sog = random.uniform(2, 6)

        draft = random.uniform(2, 14)
        if ship_type == "tanker":
            draft = random.uniform(8, 16)
        elif ship_type == "cargo":
            draft = random.uniform(5, 12)
        elif ship_type == "fishing":
            draft = random.uniform(2, 5)
        elif ship_type == "pleasure":
            draft = random.uniform(0.5, 2)

        mmsi = random_mmsi()
        names = SHIP_NAMES.get(ship_type, ["未知船舶"])
        ship_name = f"{random.choice(names)}-{mmsi[-4:]}"

        ships.append({
            "mmsi": mmsi,
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "sog": round(sog, 1),
            "cog": round(cog, 1),
            "heading": round(cog + random.uniform(-5, 5), 1),
            "ship_type": ship_type,
            "ship_name": ship_name,
            "draft": round(draft, 1),
            "length": round(random.uniform(20, 300), 1) if ship_type in ["cargo", "tanker", "passenger"] else round(random.uniform(10, 60), 1),
            "width": round(random.uniform(5, 45), 1) if ship_type in ["cargo", "tanker", "passenger"] else round(random.uniform(3, 12), 1),
            "nav_status": random.choice(["under_way", "anchored", "moored", "restricted_manoeuvrability"]),
            "source": random.choice(["ais", "radar", "sonar"]),
        })
    return ships


def move_ship(ship: dict, dt_seconds: float = 10) -> dict:
    sog_ms = ship["sog"] * 0.5144
    cog_rad = math.radians(ship["cog"])

    dlat = sog_ms * dt_seconds * math.cos(cog_rad) / 111320.0
    dlon = sog_ms * dt_seconds * math.sin(cog_rad) / (111320.0 * math.cos(math.radians(ship["latitude"])))

    ship["latitude"] = round(ship["latitude"] + dlat, 6)
    ship["longitude"] = round(ship["longitude"] + dlon, 6)

    ship["cog"] = round(ship["cog"] + random.uniform(-2, 2), 1) % 360
    ship["sog"] = max(0, round(ship["sog"] + random.uniform(-0.3, 0.3), 1))

    return ship


def generate_anchor_scenario():
    mmsi = random_mmsi()
    ship_type = random.choice(["cargo", "tanker", "fishing"])
    names = SHIP_NAMES.get(ship_type, ["未知船舶"])
    ship_name = f"{random.choice(names)}-{mmsi[-4:]}"

    lat = WINDFARM_CENTER_LAT + nm_to_deg_lat(random.uniform(0.5, 2.0)) * random.choice([-1, 1])
    lon = WINDFARM_CENTER_LON + nm_to_deg_lon(random.uniform(0.5, 2.0), WINDFARM_CENTER_LAT) * random.choice([-1, 1])

    return {
        "mmsi": mmsi,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "sog": 0.0,
        "cog": round(random.uniform(0, 360), 1),
        "heading": round(random.uniform(0, 360), 1),
        "ship_type": ship_type,
        "ship_name": ship_name,
        "draft": round(random.uniform(5, 12), 1),
        "length": round(random.uniform(50, 200), 1),
        "width": round(random.uniform(10, 30), 1),
        "nav_status": "anchored",
        "source": "ais",
    }


def generate_collision_scenario():
    mmsi = random_mmsi()
    ship_type = random.choice(["cargo", "tanker", "lng"])
    names = SHIP_NAMES.get(ship_type, ["未知船舶"])
    ship_name = f"{random.choice(names)}-{mmsi[-4:]}"

    target_lat = WINDFARM_CENTER_LAT + random.uniform(-0.03, 0.03)
    target_lon = WINDFARM_CENTER_LON + random.uniform(-0.03, 0.03)

    approach_angle = random.uniform(0, 2 * math.pi)
    offset_nm = 1.5
    lat = target_lat + nm_to_deg_lat(offset_nm) * math.cos(approach_angle)
    lon = target_lon + nm_to_deg_lon(offset_nm, target_lat) * math.sin(approach_angle)

    cog = (math.degrees(math.atan2(
        target_lon - lon, target_lat - lat
    )) + 360) % 360

    return {
        "mmsi": mmsi,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "sog": round(random.uniform(8, 14), 1),
        "cog": round(cog, 1),
        "heading": round(cog, 1),
        "ship_type": ship_type,
        "ship_name": ship_name,
        "draft": round(random.uniform(6, 14), 1),
        "length": round(random.uniform(100, 300), 1),
        "width": round(random.uniform(15, 45), 1),
        "nav_status": "under_way",
        "source": "ais",
    }


def simulate(interval: int = 10, ship_count: int = 15, scenario: str = "normal"):
    ships = generate_ship(ship_count)

    if scenario in ("anchor", "mixed"):
        for i in range(min(3, len(ships))):
            ships[i] = generate_anchor_scenario()

    if scenario in ("collision", "mixed"):
        for i in range(min(3, len(ships))):
            idx = len(ships) - 1 - i
            if idx >= 0:
                ships[idx] = generate_collision_scenario()

    print(f"[{datetime.utcnow().isoformat()}] 模拟器启动: {len(ships)}艘船舶, 场景={scenario}, 间隔={interval}s")
    print("-" * 60)

    cycle = 0
    try:
        while True:
            cycle += 1
            moved_ships = []
            for ship in ships:
                ship = move_ship(ship, interval)
                moved_ships.append(ship)

                dist_from_center = math.sqrt(
                    ((ship["latitude"] - WINDFARM_CENTER_LAT) * 111320) ** 2 +
                    ((ship["longitude"] - WINDFARM_CENTER_LON) * 111320 * math.cos(math.radians(WINDFARM_CENTER_LAT))) ** 2
                ) / 1852

                if dist_from_center > WINDFARM_RADIUS_NM * 2:
                    angle = random.uniform(0, 2 * math.pi)
                    ship["latitude"] = WINDFARM_CENTER_LAT + nm_to_deg_lat(WINDFARM_RADIUS_NM) * math.cos(angle)
                    ship["longitude"] = WINDFARM_CENTER_LON + nm_to_deg_lon(WINDFARM_RADIUS_NM, WINDFARM_CENTER_LAT) * math.sin(angle)
                    ship["cog"] = round(random.uniform(0, 360), 1)
                    ship["sog"] = round(random.uniform(3, 12), 1)

            try:
                resp = requests.post(f"{API_BASE}/ships/batch", json=moved_ships, timeout=5)
                if resp.status_code == 200:
                    data = resp.json()
                    risks = []
                    for r in data.get("results", []):
                        result = r.get("result", {})
                        risk = result.get("risk", {})
                        if risk.get("risk_level") != "safe":
                            risks.append(f"  ⚠ {r['mmsi']}: {risk['risk_level']} score={risk['risk_score']} DCPA={risk.get('dcpa')}m TCPA={risk.get('tcpa')}min")
                        anchor = result.get("anchor_risk")
                        if anchor:
                            risks.append(f"  ⚓ {r['mmsi']}: {anchor['risk_type']} zone={anchor.get('zone_id')}")

                    now_str = datetime.utcnow().strftime("%H:%M:%S")
                    print(f"[{now_str}] 周期#{cycle} 上报{len(moved_ships)}艘 {''.join(risks) if risks else '✓ 全部安全'}")
                else:
                    print(f"[周期#{cycle}] 上报失败: HTTP {resp.status_code}")
            except requests.exceptions.ConnectionError:
                print(f"[周期#{cycle}] 连接失败, 等待后端启动...")
            except Exception as e:
                print(f"[周期#{cycle}] 错误: {e}")

            time.sleep(interval)

    except KeyboardInterrupt:
        print("\n模拟器已停止")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="AIS/雷达模拟器")
    parser.add_argument("--interval", type=int, default=10, help="上报间隔(秒)")
    parser.add_argument("--ships", type=int, default=15, help="船舶数量")
    parser.add_argument("--scenario", choices=["normal", "anchor", "collision", "mixed"], default="mixed", help="模拟场景")
    args = parser.parse_args()

    simulate(args.interval, args.ships, args.scenario)

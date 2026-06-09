from fastapi import APIRouter, Query, HTTPException
from typing import Optional, List
from datetime import datetime, timedelta
from ..database import db
from ..models.schemas import ShipPosition, AlertInfo
from ..services.risk_engine import FuzzyRiskEngine, AnchorRiskDetector
from ..services.alert_manager import AlertManager
import math

router = APIRouter(prefix="/api", tags=["windfarm"])

risk_engine = FuzzyRiskEngine()
anchor_detector = AnchorRiskDetector()
alert_manager = AlertManager(db)

_cached_turbines = None
_cached_turbines_time = None
_cached_zones = None
_cached_zones_time = None
_CACHE_TTL = 30


async def _get_turbines():
    global _cached_turbines, _cached_turbines_time
    now = datetime.utcnow()
    if _cached_turbines is not None and _cached_turbines_time and (now - _cached_turbines_time).total_seconds() < _CACHE_TTL:
        return _cached_turbines
    cursor = db.turbines.find({})
    turbines = await cursor.to_list(length=80)
    _cached_turbines = turbines
    _cached_turbines_time = now
    return turbines


async def _get_restricted_zones():
    global _cached_zones, _cached_zones_time
    now = datetime.utcnow()
    if _cached_zones is not None and _cached_zones_time and (now - _cached_zones_time).total_seconds() < _CACHE_TTL:
        return _cached_zones
    cursor = db.restricted_zones.find({})
    zones = await cursor.to_list(length=1000)
    _cached_zones = zones
    _cached_zones_time = now
    return zones


@router.get("/turbines")
async def get_turbines():
    cursor = db.turbines.find({})
    turbines = []
    async for t in cursor:
        t["_id"] = str(t["_id"])
        turbines.append(t)
    return {"turbines": turbines, "count": len(turbines)}


@router.get("/cable-routes")
async def get_cable_routes():
    cursor = db.cable_routes.find({})
    routes = []
    async for r in cursor:
        r["_id"] = str(r["_id"])
        routes.append(r)
    return {"routes": routes, "count": len(routes)}


@router.get("/restricted-zones")
async def get_restricted_zones():
    cursor = db.restricted_zones.find({})
    zones = []
    async for z in cursor:
        z["_id"] = str(z["_id"])
        zones.append(z)
    return {"zones": zones, "count": len(zones)}


@router.post("/ships/position")
async def report_ship_position(ship: ShipPosition):
    doc = ship.dict()
    if doc["timestamp"] is None:
        doc["timestamp"] = datetime.utcnow()

    await db.ship_positions.insert_one(doc)

    turbines = await _get_turbines()
    restricted_zones = await _get_restricted_zones()

    ship_dict = {
        "mmsi": ship.mmsi,
        "latitude": ship.latitude,
        "longitude": ship.longitude,
        "sog": ship.sog,
        "cog": ship.cog,
        "ship_type": ship.ship_type,
        "draft": ship.draft,
    }
    batch_result = risk_engine.batch_compute_risks([ship_dict], turbines)
    result = batch_result.get(ship.mmsi, {})
    risk = result.get("risk", {"risk_level": "safe", "risk_score": 0.0, "dcpa": float("inf"), "tcpa": float("inf")})
    collision_vector = result.get("collision_vector")

    await alert_manager.process_collision_risk(
        ship.mmsi, risk, ship.latitude, ship.longitude, ship.ship_name or "",
    )

    anchor_detector.update_ship_position(
        ship.mmsi, ship.latitude, ship.longitude, ship.sog, ship.cog, doc["timestamp"],
    )
    anchor_risk = anchor_detector.check_anchor_risk(ship.mmsi, restricted_zones)

    if anchor_risk:
        await alert_manager.process_anchor_risk(anchor_risk, ship.ship_name or "")

    return {
        "status": "ok",
        "risk": risk,
        "collision_vector": collision_vector,
        "anchor_risk": anchor_risk,
    }


@router.post("/ships/batch")
async def report_ship_positions(ships: List[ShipPosition]):
    if not ships:
        return {"status": "ok", "count": 0, "results": []}

    now = datetime.utcnow()
    docs = []
    for ship in ships:
        doc = ship.dict()
        if doc["timestamp"] is None:
            doc["timestamp"] = now
        docs.append(doc)

    await db.ship_positions.insert_many(docs)

    turbines = await _get_turbines()
    restricted_zones = await _get_restricted_zones()

    ship_dicts = [
        {
            "mmsi": s.mmsi,
            "latitude": s.latitude,
            "longitude": s.longitude,
            "sog": s.sog,
            "cog": s.cog,
            "ship_type": s.ship_type,
            "draft": s.draft,
            "ship_name": s.ship_name,
        }
        for s in ships
    ]

    batch_results = risk_engine.batch_compute_risks(ship_dicts, turbines)

    results = []
    for ship in ships:
        result = batch_results.get(ship.mmsi, {})
        risk = result.get("risk", {"risk_level": "safe", "risk_score": 0.0, "dcpa": float("inf"), "tcpa": float("inf")})
        collision_vector = result.get("collision_vector")

        await alert_manager.process_collision_risk(
            ship.mmsi, risk, ship.latitude, ship.longitude, ship.ship_name or "",
        )

        anchor_detector.update_ship_position(
            ship.mmsi, ship.latitude, ship.longitude, ship.sog, ship.cog, now,
        )
        anchor_risk = anchor_detector.check_anchor_risk(ship.mmsi, restricted_zones)

        if anchor_risk:
            await alert_manager.process_anchor_risk(anchor_risk, ship.ship_name or "")

        results.append({
            "mmsi": ship.mmsi,
            "result": {
                "status": "ok",
                "risk": risk,
                "collision_vector": collision_vector,
                "anchor_risk": anchor_risk,
            },
        })

    return {"status": "ok", "count": len(results), "results": results}


@router.get("/ships/active")
async def get_active_ships(minutes: int = Query(default=10, description="最近N分钟内的活跃船舶")):
    cutoff = datetime.utcnow() - timedelta(minutes=minutes)
    pipeline = [
        {"$match": {"timestamp": {"$gte": cutoff}}},
        {"$sort": {"timestamp": -1}},
        {"$group": {
            "_id": "$mmsi",
            "latest": {"$first": "$$ROOT"},
        }},
    ]
    cursor = db.ship_positions.aggregate(pipeline)
    ships = []
    async for doc in cursor:
        s = doc["latest"]
        s["_id"] = str(s["_id"])
        ships.append(s)
    return {"ships": ships, "count": len(ships)}


@router.get("/ships/{mmsi}/detail")
async def get_ship_detail(mmsi: str):
    cutoff = datetime.utcnow() - timedelta(hours=1)
    cursor = db.ship_positions.find({"mmsi": mmsi, "timestamp": {"$gte": cutoff}}).sort("timestamp", -1).limit(60)
    positions = []
    async for p in cursor:
        p["_id"] = str(p["_id"])
        positions.append(p)

    restricted_zones_cursor = db.restricted_zones.find({})
    restricted_zones = await restricted_zones_cursor.to_list(length=1000)

    entry_time = None
    if positions:
        latest = positions[0]
        for zone in restricted_zones:
            dist = haversine_m(latest["latitude"], latest["longitude"], zone["center_lat"], zone["center_lon"])
            if dist <= zone["radius_m"]:
                for p in reversed(positions):
                    d = haversine_m(p["latitude"], p["longitude"], zone["center_lat"], zone["center_lon"])
                    if d > zone["radius_m"]:
                        entry_time = p["timestamp"]
                        break
                break

    return {
        "mmsi": mmsi,
        "positions": positions,
        "position_count": len(positions),
        "estimated_entry_time": entry_time,
    }


@router.get("/alerts")
async def get_alerts(level: Optional[int] = None, limit: int = 100):
    alerts = await alert_manager.get_active_alerts(level=level, limit=limit)
    return {"alerts": alerts, "count": len(alerts)}


@router.put("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: str):
    ok = await alert_manager.acknowledge_alert(alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"status": "ok"}


@router.get("/stats/monthly")
async def get_monthly_stats(year: int = Query(default=2026), month: int = Query(default=6)):
    stats = await alert_manager.get_monthly_stats(year, month)
    return stats


@router.get("/stats/traffic")
async def get_traffic_stats(hours: int = Query(default=24)):
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    cursor = db.traffic_stats.find({"hour": {"$gte": cutoff}}).sort("hour", 1)
    stats = []
    async for s in cursor:
        s["_id"] = str(s["_id"])
        stats.append(s)
    return {"stats": stats, "count": len(stats)}


@router.get("/heatmap")
async def get_heatmap_data(hours: int = Query(default=24)):
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    pipeline = [
        {"$match": {"timestamp": {"$gte": cutoff}}},
        {"$group": {
            "_id": {
                "lat": {"$round": ["$latitude", 3]},
                "lon": {"$round": ["$longitude", 3]},
            },
            "count": {"$sum": 1},
        }},
        {"$sort": {"count": -1}},
        {"$limit": 500},
    ]
    cursor = db.ship_positions.aggregate(pipeline)
    points = []
    async for doc in cursor:
        points.append({
            "lat": doc["_id"]["lat"],
            "lon": doc["_id"]["lon"],
            "count": doc["count"],
        })
    return {"points": points, "count": len(points)}


@router.get("/satcom/status")
async def get_satcom_status():
    stats = await alert_manager.satcom.get_outbox_stats()
    return stats


@router.put("/satcom/online")
async def set_satcom_online(online: bool = Query(default=True)):
    alert_manager.satcom.set_online(online)
    return {"status": "ok", "online": online}


@router.get("/satcom/pending")
async def get_satcom_pending():
    count = await alert_manager.satcom.get_pending_count()
    stats = await alert_manager.satcom.get_outbox_stats()
    return {"pending_count": count, "outbox_stats": stats}


def haversine_m(lat1, lon1, lat2, lon2):
    R = 6371000
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))

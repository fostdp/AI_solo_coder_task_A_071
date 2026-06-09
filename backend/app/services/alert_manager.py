from datetime import datetime, timedelta
from typing import List, Dict, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase
from .satcom_bridge import SatcomBridge
import uuid
import asyncio


class AlertManager:
    LEVEL1_COLLISION = 1
    LEVEL2_CABLE_ANCHOR = 2

    COLLISION_SUSTAIN_SECONDS = 60

    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db
        self._collision_timers: Dict[str, datetime] = {}
        self._alert_subscribers: List = []
        self._lock = asyncio.Lock()
        self.satcom = SatcomBridge(db)

    async def start(self):
        await self.satcom.start()

    async def stop(self):
        await self.satcom.stop()

    def subscribe(self, callback):
        self._alert_subscribers.append(callback)

    async def _notify_subscribers(self, alert: dict):
        for cb in self._alert_subscribers:
            try:
                if asyncio.iscoroutinefunction(cb):
                    await cb(alert)
                else:
                    cb(alert)
            except Exception:
                pass

    async def _push_via_satcom(self, alert: dict):
        try:
            await self.satcom.send(alert, targets=alert.get("pushed_to", []))
        except Exception:
            pass

    async def process_collision_risk(self, mmsi: str, risk: dict, lat: float, lon: float, ship_name: str = ""):
        risk_level = risk.get("risk_level", "safe")
        async with self._lock:
            if risk_level == "danger":
                now = datetime.utcnow()
                if mmsi in self._collision_timers:
                    first_seen = self._collision_timers[mmsi]
                    sustain = (now - first_seen).total_seconds()
                    if sustain >= self.COLLISION_SUSTAIN_SECONDS:
                        existing = await self.db.alerts.find_one({
                            "mmsi": mmsi,
                            "alert_type": "collision",
                            "alert_level": self.LEVEL1_COLLISION,
                            "acknowledged": False,
                            "timestamp": {"$gte": now - timedelta(minutes=5)},
                        })
                        if not existing:
                            alert = {
                                "alert_id": str(uuid.uuid4()),
                                "alert_level": self.LEVEL1_COLLISION,
                                "alert_type": "collision",
                                "mmsi": mmsi,
                                "ship_name": ship_name,
                                "message": f"一级碰撞告警: 船舶{mmsi}({ship_name}) DCPA={risk['dcpa']}m TCPA={risk['tcpa']}min 风险值={risk['risk_score']}",
                                "latitude": lat,
                                "longitude": lon,
                                "dcpa": risk["dcpa"],
                                "tcpa": risk["tcpa"],
                                "risk_score": risk["risk_score"],
                                "timestamp": now,
                                "acknowledged": False,
                                "pushed_to": ["maritime_center", "omv_vessel"],
                            }
                            await self.db.alerts.insert_one(alert)
                            await self._notify_subscribers(alert)
                            await self._push_via_satcom(alert)
                else:
                    self._collision_timers[mmsi] = now
            else:
                self._collision_timers.pop(mmsi, None)

    async def process_anchor_risk(self, anchor_risk: dict, ship_name: str = ""):
        async with self._lock:
            now = datetime.utcnow()
            mmsi = anchor_risk["mmsi"]
            existing = await self.db.alerts.find_one({
                "mmsi": mmsi,
                "alert_type": anchor_risk["risk_type"],
                "alert_level": self.LEVEL2_CABLE_ANCHOR,
                "acknowledged": False,
                "timestamp": {"$gte": now - timedelta(minutes=5)},
            })
            if not existing:
                anchor_type_cn = "拖锚" if anchor_risk["anchor_type"] == "drag_anchor" else "抛锚"
                alert = {
                    "alert_id": str(uuid.uuid4()),
                    "alert_level": self.LEVEL2_CABLE_ANCHOR,
                    "alert_type": anchor_risk["risk_type"],
                    "mmsi": mmsi,
                    "ship_name": ship_name,
                    "message": f"二级海缆告警: 船舶{mmsi}({ship_name})在{anchor_risk['zone_desc']}区域{anchor_type_cn}, 平均航速{anchor_risk['avg_speed']}kn",
                    "latitude": anchor_risk["latitude"],
                    "longitude": anchor_risk["longitude"],
                    "dcpa": None,
                    "tcpa": None,
                    "risk_score": None,
                    "timestamp": now,
                    "acknowledged": False,
                    "pushed_to": ["maritime_center", "omv_vessel"],
                }
                await self.db.alerts.insert_one(alert)
                await self._notify_subscribers(alert)
                await self._push_via_satcom(alert)

    async def get_active_alerts(self, level: Optional[int] = None, limit: int = 100) -> List[dict]:
        query = {"acknowledged": False}
        if level is not None:
            query["alert_level"] = level
        cursor = self.db.alerts.find(query).sort("timestamp", -1).limit(limit)
        alerts = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            alerts.append(doc)
        return alerts

    async def acknowledge_alert(self, alert_id: str) -> bool:
        result = await self.db.alerts.update_one(
            {"alert_id": alert_id},
            {"$set": {"acknowledged": True, "acknowledged_at": datetime.utcnow()}},
        )
        return result.modified_count > 0

    async def get_monthly_stats(self, year: int, month: int) -> dict:
        start = datetime(year, month, 1)
        if month == 12:
            end = datetime(year + 1, 1, 1)
        else:
            end = datetime(year, month + 1, 1)

        pipeline = [
            {"$match": {"timestamp": {"$gte": start, "$lt": end}}},
            {"$group": {
                "_id": None,
                "total": {"$sum": 1},
                "level1": {"$sum": {"$cond": [{"$eq": ["$alert_level", 1]}, 1, 0]}},
                "level2": {"$sum": {"$cond": [{"$eq": ["$alert_level", 2]}, 1, 0]}},
                "collision": {"$sum": {"$cond": [{"$eq": ["$alert_type", "collision"]}, 1, 0]}},
                "anchor": {"$sum": {"$cond": [{"$regexMatch": {"input": "$alert_type", "regex": "anchor"}}, 1, 0]}},
            }},
        ]
        result = await self.db.alerts.aggregate(pipeline).to_list(1)

        hour_pipeline = [
            {"$match": {"timestamp": {"$gte": start, "$lt": end}}},
            {"$group": {"_id": {"$hour": "$timestamp"}, "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": 1},
        ]
        hour_result = await self.db.alerts.aggregate(hour_pipeline).to_list(1)

        stats = result[0] if result else {"total": 0, "level1": 0, "level2": 0, "collision": 0, "anchor": 0}
        peak_hour = hour_result[0]["_id"] if hour_result else 0

        return {
            "month": f"{year}-{month:02d}",
            "total_alerts": stats.get("total", 0),
            "level1_alerts": stats.get("level1", 0),
            "level2_alerts": stats.get("level2", 0),
            "collision_warnings": stats.get("collision", 0),
            "anchor_warnings": stats.get("anchor", 0),
            "peak_hour": peak_hour,
        }

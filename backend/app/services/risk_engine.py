import numpy as np
import math
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from collections import defaultdict


class SpatialGrid:
    GRID_SIZE_DEG = 0.01

    def __init__(self):
        self._cells: Dict[str, List[dict]] = defaultdict(list)

    def _cell_key(self, lat: float, lon: float) -> str:
        return f"{int(lat / self.GRID_SIZE_DEG)}_{int(lon / self.GRID_SIZE_DEG)}"

    def insert(self, item: dict, lat_key: str = "latitude", lon_key: str = "longitude"):
        key = self._cell_key(item[lat_key], item[lon_key])
        self._cells[key].append(item)

    def query_nearby(self, lat: float, lon: float, radius_cells: int = 1) -> List[dict]:
        cx, cy = int(lat / self.GRID_SIZE_DEG), int(lon / self.GRID_SIZE_DEG)
        results = []
        for dx in range(-radius_cells, radius_cells + 1):
            for dy in range(-radius_cells, radius_cells + 1):
                key = f"{cx + dx}_{cy + dy}"
                results.extend(self._cells.get(key, []))
        return results

    def query_all(self) -> List[dict]:
        all_items = []
        for items in self._cells.values():
            all_items.extend(items)
        return all_items


def level_thresholds(level: str) -> float:
    return {"safe": 0.0, "warning": 0.4, "danger": 0.7}.get(level, 0.0)


class FuzzyRiskEngine:
    DCPA_SAFE = 2000.0
    DCPA_WARN = 1000.0
    DCPA_DANGER = 500.0
    TCPA_SAFE = 20.0
    TCPA_WARN = 10.0
    TCPA_DANGER = 5.0

    SHIP_TYPE_WEIGHTS = {
        "tanker": 1.5,
        "lng": 1.6,
        "chemical": 1.4,
        "passenger": 1.3,
        "cargo": 1.0,
        "fishing": 0.8,
        "tug": 0.7,
        "sailing": 0.5,
        "pleasure": 0.4,
        "other": 0.6,
    }

    def __init__(self):
        self._build_membership_functions()
        self._hysteresis_state: Dict[str, str] = {}
        self._HYSTERESIS_UP = 0.05
        self._HYSTERESIS_DOWN = 0.10

    def _build_membership_functions(self):
        self.dcpa_bins = np.linspace(0, 3000, 301)
        self.dcpa_safe = self._gaussmf(self.dcpa_bins, 2500, 600)
        self.dcpa_warn = self._gaussmf(self.dcpa_bins, 1000, 400)
        self.dcpa_danger = self._gaussmf(self.dcpa_bins, 250, 300)

        self.tcpa_bins = np.linspace(0, 30, 301)
        self.tcpa_safe = self._gaussmf(self.tcpa_bins, 25, 6)
        self.tcpa_warn = self._gaussmf(self.tcpa_bins, 12, 4)
        self.tcpa_danger = self._gaussmf(self.tcpa_bins, 2.5, 2.0)

        self.risk_bins = np.linspace(0, 1, 101)
        self.risk_low = self._trimf(self.risk_bins, 0, 0, 0.4)
        self.risk_medium = self._trimf(self.risk_bins, 0.2, 0.5, 0.8)
        self.risk_high = self._trimf(self.risk_bins, 0.6, 1.0, 1.0)

    @staticmethod
    def _trimf(x, a, b, c):
        return np.maximum(0, np.minimum(np.minimum((x - a) / max(b - a, 1e-9), (c - x) / max(c - b, 1e-9)), 1))

    @staticmethod
    def _gaussmf(x, mean, sigma):
        return np.exp(-((x - mean) ** 2) / (2 * sigma ** 2))

    @staticmethod
    def _smoothing_factor(alpha: float = 0.3) -> float:
        return alpha

    def _apply_hysteresis(self, mmsi: str, new_score: float) -> str:
        new_level = "safe"
        if new_score >= 0.7:
            new_level = "danger"
        elif new_score >= 0.4:
            new_level = "warning"

        prev_level = self._hysteresis_state.get(mmsi)
        if prev_level is None:
            self._hysteresis_state[mmsi] = new_level
            return new_level

        level_ranks = {"safe": 0, "warning": 1, "danger": 2}
        prev_rank = level_ranks[prev_level]
        new_rank = level_ranks[new_level]

        if new_rank > prev_rank:
            if new_score >= level_thresholds(prev_level) + self._HYSTERESIS_UP:
                self._hysteresis_state[mmsi] = new_level
                return new_level
            return prev_level
        elif new_rank < prev_rank:
            threshold = level_thresholds(new_level)
            if new_score <= threshold - self._HYSTERESIS_DOWN:
                self._hysteresis_state[mmsi] = new_level
                return new_level
            return prev_level

        self._hysteresis_state[mmsi] = new_level
        return new_level

    def compute_dcpa_tcpa(
        self,
        ship_lat: float,
        ship_lon: float,
        ship_sog: float,
        ship_cog: float,
        target_lat: float,
        target_lon: float,
    ) -> Tuple[float, float]:
        R = 6371000.0
        lat1, lon1 = math.radians(ship_lat), math.radians(ship_lon)
        lat2, lon2 = math.radians(target_lat), math.radians(target_lon)
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        dist = 2 * R * math.asin(math.sqrt(a))

        bearing = math.degrees(math.atan2(
            math.sin(dlon) * math.cos(lat2),
            math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon),
        )) % 360

        relative_bearing = (bearing - ship_cog) % 360
        speed_ms = ship_sog * 0.5144

        if speed_ms < 0.1:
            return dist, float("inf")

        tcpa = dist * math.cos(math.radians(relative_bearing)) / speed_ms
        dcpa = abs(dist * math.sin(math.radians(relative_bearing)))

        if tcpa < 0:
            tcpa = float("inf")
            dcpa = dist

        return dcpa, tcpa

    def get_ship_type_factor(self, ship_type: str) -> float:
        return self.SHIP_TYPE_WEIGHTS.get(ship_type.lower(), 0.6)

    def get_draft_factor(self, draft: float) -> float:
        if draft >= 12:
            return 1.5
        elif draft >= 8:
            return 1.3
        elif draft >= 5:
            return 1.0
        elif draft >= 3:
            return 0.8
        else:
            return 0.5

    def assess_risk(self, dcpa: float, tcpa: float, ship_type: str, draft: float, mmsi: str = "") -> Dict:
        if dcpa == float("inf") or tcpa == float("inf"):
            return {
                "risk_level": "safe",
                "risk_score": 0.0,
                "ship_type_factor": self.get_ship_type_factor(ship_type),
                "draft_factor": self.get_draft_factor(draft),
                "dcpa": dcpa,
                "tcpa": tcpa,
            }

        dcpa_idx = min(int(dcpa / 10), 300)
        tcpa_idx = min(int(tcpa * 10), 300)

        mu_dcpa_d = float(self.dcpa_danger[dcpa_idx])
        mu_dcpa_w = float(self.dcpa_warn[dcpa_idx])
        mu_dcpa_s = float(self.dcpa_safe[dcpa_idx])
        mu_tcpa_d = float(self.tcpa_danger[tcpa_idx])
        mu_tcpa_w = float(self.tcpa_warn[tcpa_idx])
        mu_tcpa_s = float(self.tcpa_safe[tcpa_idx])

        r_high = min(mu_dcpa_d, mu_tcpa_d)
        r_medium_dd = min(mu_dcpa_d, mu_tcpa_w)
        r_medium_dw = min(mu_dcpa_w, mu_tcpa_d)
        r_medium_ww = min(mu_dcpa_w, mu_tcpa_w)
        r_medium_sw = max(min(mu_dcpa_s, mu_tcpa_w), min(mu_dcpa_w, mu_tcpa_s))
        r_medium = max(r_medium_dd, r_medium_dw, r_medium_ww, r_medium_sw)
        r_low_ss = min(mu_dcpa_s, mu_tcpa_s)
        r_low = max(r_low_ss, r_medium_sw * 0.3)

        high_val = 0.9
        medium_val = 0.5
        low_val = 0.15

        numerator = r_high * high_val + r_medium * medium_val + r_low * low_val
        denominator = r_high + r_medium + r_low + 1e-9
        base_risk = numerator / denominator

        type_factor = self.get_ship_type_factor(ship_type)
        draft_factor = self.get_draft_factor(draft)

        adjusted_risk = min(base_risk * type_factor * draft_factor, 1.0)

        alpha = self._smoothing_factor()
        prev_score = self._prev_scores.get(mmsi, adjusted_risk) if hasattr(self, '_prev_scores') else adjusted_risk
        smoothed_risk = alpha * adjusted_risk + (1 - alpha) * prev_score
        if not hasattr(self, '_prev_scores'):
            self._prev_scores: Dict[str, float] = {}
        self._prev_scores[mmsi] = smoothed_risk

        if mmsi:
            risk_level = self._apply_hysteresis(mmsi, smoothed_risk)
        else:
            if smoothed_risk >= 0.7:
                risk_level = "danger"
            elif smoothed_risk >= 0.4:
                risk_level = "warning"
            else:
                risk_level = "safe"

        return {
            "risk_level": risk_level,
            "risk_score": round(smoothed_risk, 4),
            "raw_risk_score": round(adjusted_risk, 4),
            "ship_type_factor": type_factor,
            "draft_factor": draft_factor,
            "dcpa": round(dcpa, 1),
            "tcpa": round(tcpa, 1),
        }

    def batch_compute_risks(self, ships: List[dict], turbines: List[dict]) -> Dict[str, dict]:
        grid = SpatialGrid()
        for t in turbines:
            grid.insert(t)

        results = {}
        for ship in ships:
            mmsi = ship["mmsi"]
            nearby_turbines = grid.query_nearby(ship["latitude"], ship["longitude"], radius_cells=2)

            if not nearby_turbines:
                nearby_turbines = grid.query_nearby(ship["latitude"], ship["longitude"], radius_cells=5)
            if not nearby_turbines:
                nearby_turbines = grid.query_all()

            closest_dcpa = float("inf")
            closest_tcpa = float("inf")
            closest_turbine = None

            for t in nearby_turbines:
                dcpa, tcpa = self.compute_dcpa_tcpa(
                    ship["latitude"], ship["longitude"], ship["sog"], ship["cog"],
                    t["latitude"], t["longitude"],
                )
                if dcpa < closest_dcpa:
                    closest_dcpa = dcpa
                    closest_tcpa = tcpa
                    closest_turbine = t

            risk = self.assess_risk(closest_dcpa, closest_tcpa, ship.get("ship_type", "other"), ship.get("draft", 5.0), mmsi=mmsi)

            collision_vector = None
            if risk["risk_level"] == "danger" and closest_dcpa < 500 and closest_tcpa < 10 and closest_turbine:
                collision_vector = {
                    "from_lat": ship["latitude"],
                    "from_lon": ship["longitude"],
                    "to_lat": closest_turbine["latitude"],
                    "to_lon": closest_turbine["longitude"],
                    "dcpa": risk["dcpa"],
                    "tcpa": risk["tcpa"],
                    "risk_score": risk["risk_score"],
                }

            results[mmsi] = {
                "risk": risk,
                "collision_vector": collision_vector,
                "closest_turbine": closest_turbine,
            }

        return results


class AnchorRiskDetector:
    ANCHOR_SPEED_THRESHOLD = 0.5
    ANCHOR_LOITER_SPEED = 1.0
    ANCHOR_DURATION_SECONDS = 180
    CABLE_ZONE_RADIUS_M = 500

    def __init__(self):
        self._ship_history: Dict[str, List[dict]] = {}

    def update_ship_position(self, mmsi: str, lat: float, lon: float, sog: float, cog: float, timestamp: datetime):
        if mmsi not in self._ship_history:
            self._ship_history[mmsi] = []

        self._ship_history[mmsi].append({
            "lat": lat,
            "lon": lon,
            "sog": sog,
            "cog": cog,
            "timestamp": timestamp,
        })

        cutoff = timestamp - timedelta(minutes=10)
        self._ship_history[mmsi] = [p for p in self._ship_history[mmsi] if p["timestamp"] >= cutoff]

    def check_anchor_risk(self, mmsi: str, restricted_zones: List[dict]) -> Optional[dict]:
        history = self._ship_history.get(mmsi, [])
        if len(history) < 3:
            return None

        recent = history[-6:]
        avg_speed = sum(p["sog"] for p in recent) / len(recent)

        if avg_speed > self.ANCHOR_LOITER_SPEED:
            return None

        cog_changes = []
        for i in range(1, len(recent)):
            diff = abs(recent[i]["cog"] - recent[i - 1]["cog"])
            if diff > 180:
                diff = 360 - diff
            cog_changes.append(diff)
        avg_cog_change = sum(cog_changes) / len(cog_changes) if cog_changes else 0

        is_dragging = avg_speed > self.ANCHOR_SPEED_THRESHOLD and avg_speed <= self.ANCHOR_LOITER_SPEED
        is_anchored = avg_speed <= self.ANCHOR_SPEED_THRESHOLD

        if not is_anchored and not is_dragging:
            return None

        current_pos = recent[-1]
        for zone in restricted_zones:
            dist = self._haversine_m(
                current_pos["lat"], current_pos["lon"],
                zone["center_lat"], zone["center_lon"],
            )
            if dist <= self.CABLE_ZONE_RADIUS_M:
                stationary_time = 0
                if is_anchored:
                    for p in reversed(history):
                        time_diff = (current_pos["timestamp"] - p["timestamp"]).total_seconds()
                        if time_diff <= self.ANCHOR_DURATION_SECONDS + 60:
                            stationary_time = time_diff
                        else:
                            break
                else:
                    stationary_time = 60

                if stationary_time >= self.ANCHOR_DURATION_SECONDS or is_dragging:
                    anchor_type = "drag_anchor" if is_dragging else "anchor"
                    return {
                        "mmsi": mmsi,
                        "risk_type": f"cable_{anchor_type}_risk",
                        "anchor_type": anchor_type,
                        "zone_id": zone["zone_id"],
                        "zone_desc": zone.get("description", ""),
                        "latitude": current_pos["lat"],
                        "longitude": current_pos["lon"],
                        "avg_speed": round(avg_speed, 2),
                        "stationary_time_s": round(stationary_time, 0),
                        "cog_instability": round(avg_cog_change, 1),
                    }

        return None

    @staticmethod
    def _haversine_m(lat1, lon1, lat2, lon2):
        R = 6371000
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
        return 2 * R * math.asin(math.sqrt(a))

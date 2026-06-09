from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class ShipPosition(BaseModel):
    mmsi: str
    latitude: float
    longitude: float
    sog: float = Field(description="Speed over ground (knots)")
    cog: float = Field(description="Course over ground (degrees)")
    heading: Optional[float] = None
    ship_type: str = "cargo"
    ship_name: Optional[str] = None
    draft: float = Field(default=5.0, description="Draft depth (meters)")
    length: Optional[float] = None
    width: Optional[float] = None
    nav_status: Optional[str] = None
    timestamp: Optional[datetime] = None
    source: str = "ais"


class TurbineInfo(BaseModel):
    turbine_id: str
    latitude: float
    longitude: float
    status: str
    scour_depth: float


class CableRoute(BaseModel):
    route_id: str
    points: List[dict]
    cable_type: str
    burial_depth: float
    status: str


class RestrictedZone(BaseModel):
    zone_id: str
    center_lat: float
    center_lon: float
    radius_m: float
    zone_type: str
    description: str


class AlertInfo(BaseModel):
    alert_id: Optional[str] = None
    alert_level: int = Field(description="1=collision, 2=cable_anchor")
    alert_type: str
    mmsi: str
    ship_name: Optional[str] = None
    message: str
    latitude: float
    longitude: float
    dcpa: Optional[float] = None
    tcpa: Optional[float] = None
    risk_score: Optional[float] = None
    timestamp: datetime
    acknowledged: bool = False


class RiskAssessment(BaseModel):
    mmsi: str
    dcpa: float
    tcpa: float
    risk_level: str
    risk_score: float
    ship_type_factor: float
    draft_factor: float


class TrafficStats(BaseModel):
    hour: datetime
    ship_count: int
    avg_speed: float
    warning_count: int


class MonthlyStats(BaseModel):
    month: str
    total_alerts: int
    level1_alerts: int
    level2_alerts: int
    collision_warnings: int
    anchor_warnings: int
    peak_hour: int

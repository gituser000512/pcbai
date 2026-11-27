"""
PCB Data Models representing KiCad board structures, geometry, nets, and rules.
"""
from __future__ import annotations
from typing import List, Dict, Optional, Any, Tuple
from pydantic import BaseModel, Field


class Point(BaseModel):
    x: float
    y: float

    def distance_to(self, other: "Point") -> float:
        import math
        return math.hypot(self.x - other.x, self.y - other.y)


class Pad(BaseModel):
    number: str
    pad_type: str  # smd, thru_hole, np_thru_hole
    shape: str  # rect, circle, oval, roundrect
    at: Point
    size: Point
    layers: List[str]
    net_id: int = 0
    net_name: str = ""
    drill: float = 0.0
    rotation: float = 0.0


class Footprint(BaseModel):
    id: str
    reference: str
    value: str
    library_id: str
    layer: str
    at: Point
    rotation: float = 0.0
    pads: List[Pad] = Field(default_factory=list)
    is_locked: bool = False


class TrackSegment(BaseModel):
    start: Point
    end: Point
    width: float
    layer: str
    net_id: int
    tstamp: Optional[str] = None

    @property
    def length(self) -> float:
        return self.start.distance_to(self.end)


class Via(BaseModel):
    at: Point
    size: float
    drill: float
    layers: List[str]  # e.g. ["F.Cu", "B.Cu"]
    net_id: int
    tstamp: Optional[str] = None


class Net(BaseModel):
    id: int
    name: str
    pad_count: int = 0
    pins: List[Tuple[str, str]] = Field(default_factory=list)  # [(ref, pad_num)]


class NetClass(BaseModel):
    name: str
    description: str = ""
    clearance: float = 0.2
    trace_width: float = 0.2
    via_dia: float = 0.6
    via_drill: float = 0.3
    uvia_dia: float = 0.3
    uvia_drill: float = 0.1
    nets: List[str] = Field(default_factory=list)


class BoardOutline(BaseModel):
    min_x: float = 0.0
    min_y: float = 0.0
    max_x: float = 0.0
    max_y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    segments: List[Dict[str, Any]] = Field(default_factory=list)


class DRCViolation(BaseModel):
    id: str
    severity: str  # ERROR, WARNING, INFO
    error_type: str  # clearance, track_width, unconnected, short, via, edge
    description: str
    location: Optional[Any] = None
    net_id: Optional[int] = None
    net_name: Optional[str] = None
    items: List[str] = Field(default_factory=list)


class RoutingMetrics(BaseModel):
    total_wire_length_mm: float = 0.0
    via_count: int = 0
    total_connections: int = 0
    unconnected_count: int = 0
    completion_percentage: float = 0.0
    drc_violation_count: int = 0
    execution_time_seconds: float = 0.0
    engine: str = "PCBai PathFinder A*"

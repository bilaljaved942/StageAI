"""Validated Pydantic schemas for scenes, requests and jobs (scene version 1)."""
from __future__ import annotations

import math
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCENE_VERSION = 1
ASSET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PROJECT_ID_RE = re.compile(r"^[0-9a-f]{32}$")

ROOM_TYPES = ("living", "bedroom", "office", "other")
PROVENANCE = ("manual", "guided-photo-projection", "imported-glb", "worldbuilder")
GROUPS = ("furniture", "decor", "structure", "marker", "imported")

MAX_OBJECTS = 2000
MAX_WARNINGS = 100
MAX_META_JSON = 64 * 1024  # bytes of serialized camera/settings


def _finite(v: float, what: str) -> float:
    if v is None or not math.isfinite(float(v)):
        raise ValueError(f"{what} must be a finite number")
    return float(v)


def is_safe_asset_name(name: str) -> bool:
    return bool(ASSET_NAME_RE.match(name)) and ".." not in name


class Room(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: float = 5.0
    depth: float = 4.0
    height: float = 2.7
    source: Literal["estimated", "user-measured"] = "estimated"

    @field_validator("width", "depth")
    @classmethod
    def _wd(cls, v: float) -> float:
        v = _finite(v, "room size")
        if not 1.0 <= v <= 50.0:
            raise ValueError("room width/depth must be between 1 and 50 m")
        return v

    @field_validator("height")
    @classmethod
    def _h(cls, v: float) -> float:
        v = _finite(v, "room height")
        if not 1.8 <= v <= 10.0:
            raise ValueError("room height must be between 1.8 and 10 m")
        return v


class SceneObject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(min_length=1, max_length=40)
    group: Literal["furniture", "decor", "structure", "marker", "imported"] = "furniture"
    position: list[float] = Field(min_length=3, max_length=3)
    rotation: float = 0.0
    dimensions: list[float] = Field(min_length=3, max_length=3)
    base_dimensions: Optional[list[float]] = Field(default=None, min_length=3, max_length=3)
    color: Optional[str] = None
    asset: Optional[str] = None
    mesh_name: Optional[str] = Field(default=None, max_length=200)
    design: Optional[dict[str, Any]] = None  # AI-designed piece: parametric spec (see designer.py)
    model: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_\-]{1,64}$")  # ready-made model (catalog id)
    tint: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")       # recolour for a ready-made model
    visible: bool = True
    evidence: str = Field(default="", max_length=500)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError("object id must be 1-64 letters, digits, '-' or '_'")
        return v

    @field_validator("position")
    @classmethod
    def _pos(cls, v: list[float]) -> list[float]:
        v = [_finite(x, "position") for x in v]
        if any(abs(x) > 10_000 for x in v):
            raise ValueError("position is out of range")
        return v

    @field_validator("dimensions", "base_dimensions")
    @classmethod
    def _dims(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        if v is None:
            return v
        v = [_finite(x, "dimension") for x in v]
        if any(x <= 0 or x > 1000 for x in v):
            raise ValueError("dimensions must be positive and at most 1000 m")
        return v

    @field_validator("rotation")
    @classmethod
    def _rot(cls, v: float) -> float:
        v = _finite(v, "rotation")
        return ((v + 180.0) % 360.0) - 180.0

    @field_validator("color")
    @classmethod
    def _color(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not COLOR_RE.match(v):
            raise ValueError("color must look like #a1b2c3")
        return v

    @field_validator("design")
    @classmethod
    def _design(cls, v: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        if v is None:
            return v
        from .designer import DesignSpec  # local import avoids a module cycle
        return DesignSpec.model_validate(v).model_dump()

    @field_validator("asset")
    @classmethod
    def _asset(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not is_safe_asset_name(v):
            raise ValueError("invalid asset reference")
        return v


class Scene(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = SCENE_VERSION
    name: str = Field(default="Untitled room", min_length=1, max_length=120)
    room: Room = Field(default_factory=Room)
    room_type: Literal["living", "bedroom", "office", "other"] = "living"
    shell: bool = True
    floor_texture: Optional[str] = None
    ceiling_texture: Optional[str] = None
    wall_textures: dict[str, str] = Field(default_factory=dict)  # back/front/left/right -> asset
    openings: list[dict[str, Any]] = Field(default_factory=list, max_length=40)  # detected windows/doors
    wall_color: str = "#e1e5e2"
    objects: list[SceneObject] = Field(default_factory=list, max_length=MAX_OBJECTS)
    camera: dict[str, Any] = Field(default_factory=dict)
    settings: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list, max_length=MAX_WARNINGS)
    provenance: Literal["manual", "guided-photo-projection", "photo-3d", "imported-glb", "worldbuilder"] = "manual"

    @field_validator("wall_color")
    @classmethod
    def _wall(cls, v: str) -> str:
        if not COLOR_RE.match(v):
            raise ValueError("wall_color must look like #a1b2c3")
        return v

    @field_validator("floor_texture", "ceiling_texture")
    @classmethod
    def _tex(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not is_safe_asset_name(v):
            raise ValueError("invalid floor texture reference")
        return v

    @field_validator("wall_textures")
    @classmethod
    def _walls(cls, v: dict[str, str]) -> dict[str, str]:
        for k, name in v.items():
            if k not in ("back", "front", "left", "right") or not is_safe_asset_name(name):
                raise ValueError("invalid wall texture reference")
        return v

    @field_validator("warnings")
    @classmethod
    def _warn(cls, v: list[str]) -> list[str]:
        return [w[:500] for w in v]

    @field_validator("camera", "settings")
    @classmethod
    def _meta(cls, v: dict[str, Any]) -> dict[str, Any]:
        import json
        try:
            text = json.dumps(v, allow_nan=False)
        except ValueError as e:
            raise ValueError("camera/settings must contain only finite JSON values") from e
        if len(text) > MAX_META_JSON:
            raise ValueError("camera/settings metadata is too large")
        return v

    @model_validator(mode="after")
    def _unique_ids(self) -> "Scene":
        seen: set[str] = set()
        for o in self.objects:
            if o.id in seen:
                raise ValueError(f"duplicate object id '{o.id}'")
            seen.add(o.id)
        return self

    def referenced_assets(self) -> set[str]:
        refs = {o.asset for o in self.objects if o.asset}
        for t in (self.floor_texture, self.ceiling_texture, *self.wall_textures.values()):
            if t:
                refs.add(t)
        return refs


class Crop(BaseModel):
    left: float = 0.0
    top: float = 0.0
    right: float = 1.0
    bottom: float = 1.0


class ReconstructRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["guided", "photo3d", "worldbuilder"] = "guided"
    rotation: int = 0  # clockwise degrees, multiple of 90
    crop: list[float] = Field(default_factory=lambda: [0.0, 0.0, 1.0, 1.0], min_length=4, max_length=4)
    corners: Optional[list[list[float]]] = None  # BL, BR, FR, FL normalized on the prepared image
    room: Room = Field(default_factory=Room)
    room_type: Literal["living", "bedroom", "office", "other"] = "living"
    ceiling: bool = True
    quality: Literal["medium", "high"] = "medium"
    name: Optional[str] = Field(default=None, max_length=120)

    @field_validator("rotation")
    @classmethod
    def _rot(cls, v: int) -> int:
        if v % 90 != 0:
            raise ValueError("rotation must be a multiple of 90 degrees")
        return v % 360

    @field_validator("crop")
    @classmethod
    def _crop(cls, v: list[float]) -> list[float]:
        v = [_finite(x, "crop") for x in v]
        left, top, right, bottom = v
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError("crop must be [left, top, right, bottom] within 0-1")
        if right - left < 0.1 or bottom - top < 0.1:
            raise ValueError("crop must keep at least 10% of the image on each axis")
        return v


class JobState(BaseModel):
    id: str
    project_id: str
    mode: str
    status: Literal["queued", "running", "done", "failed", "interrupted"] = "queued"
    stage: str = "queued"
    progress: float = 0.0
    message: str = ""
    error: Optional[dict[str, str]] = None
    created: float = 0.0
    updated: float = 0.0

"""Configuration for independently trained electricity markets."""

import json
import os
from functools import lru_cache
from pathlib import Path
from re import fullmatch
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TARGETS = ("load_mw", "price")
CONFIG_FILE = Path(__file__).with_name("regions.example.json")


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=120)
    timezone: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    interval_minutes: Literal[15, 30, 60]
    utc_grid_offset_minutes: int = Field(default=0, ge=0, lt=60)
    factors: tuple[str, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def check_grid_offset(self):
        if self.utc_grid_offset_minutes >= self.interval_minutes:
            raise ValueError("UTC grid offset must be smaller than the sampling interval")
        return self

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("use a valid IANA time zone") from error
        return value

    @field_validator("factors")
    @classmethod
    def validate_factors(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("factor names must be unique")
        for name in values:
            if not fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or name in (*TARGETS, "datetime"):
                raise ValueError(f"invalid factor name: {name}")
        return values


@lru_cache(maxsize=1)
def regions() -> dict[str, Region]:
    path = Path(os.environ.get("REGION_CONFIG_FILE", CONFIG_FILE))
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("region configuration must be a JSON object")
    result = {}
    for code, values in data.items():
        if not fullmatch(r"[a-z][a-z0-9-]{0,47}", code):
            raise ValueError(f"invalid region code: {code}")
        result[code] = Region.model_validate(values)
    return result

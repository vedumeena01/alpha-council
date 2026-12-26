"""Local configuration. Dhan secrets are read from the environment by the provider."""

from datetime import date, time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from alphacouncil.live.calendar import NseCalendar


class CalendarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: date
    end: date
    holidays: frozenset[date]
    overrides: dict[date, tuple[time, time] | None] = Field(default_factory=dict)

    def build(self) -> NseCalendar:
        return NseCalendar(self.start, self.end, self.holidays, self.overrides)


class LivePaperConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    security_ids: dict[str, int] = Field(min_length=1, max_length=100)
    initial_capital: float = Field(default=100_000.0, ge=0.01, le=1e12)
    stale_after_seconds: float = Field(default=30.0, ge=3, le=120)
    history_days: int = Field(default=180, ge=60, le=730)
    slippage_bps: float = Field(default=5.0, ge=0, le=100)
    max_exposure_pct: float = Field(default=0.90, gt=0, le=1)
    calendar: CalendarConfig | None = None
    corporate_actions: dict[str, dict[date, float]] = Field(default_factory=dict)

    @field_validator("security_ids", mode="before")
    @classmethod
    def validate_ids(cls, value):
        if not isinstance(value, dict) or any(
            not isinstance(symbol, str) or not symbol or symbol != symbol.strip().upper()
            or type(security_id) is not int or not 0 < security_id < 2**31
            for symbol, security_id in value.items()
        ) or len(set(value.values())) != len(value):
            raise ValueError("Use unique positive Dhan security IDs and uppercase symbols")
        return value

    @model_validator(mode="after")
    def validate_actions(self):
        if not self.corporate_actions.keys() <= self.security_ids.keys() or any(
            not 1 <= factor <= 100 for actions in self.corporate_actions.values() for factor in actions.values()
        ):
            raise ValueError("Corporate actions need a configured symbol and a share multiplier from 1 to 100")
        return self

    @classmethod
    def load(cls, path: Path) -> "LivePaperConfig":
        return cls.model_validate_json(path.read_bytes())

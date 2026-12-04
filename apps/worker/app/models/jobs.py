"""Pydantic mirrors of the job payload contracts.

The authoritative definitions are the Zod schemas in ``packages/contracts``.
These classes exist so a processor receives a typed object instead of a raw
dict, and ``tests/test_contracts.py`` validates them against the JSON Schema
exported from Zod — that test is what catches the two sides drifting apart.
"""

from datetime import date, datetime
from datetime import date as date_type
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobPayload(BaseModel):
    """Rejects unknown keys so a renamed field fails loudly instead of silently."""

    model_config = ConfigDict(extra="forbid")


class IngestReadingsPayload(JobPayload):
    """Pull a window of readings for one device and write them to InfluxDB."""

    device_id: str = Field(min_length=1, alias="deviceId")
    from_: datetime = Field(alias="from")
    to: datetime


class QueryGoesArchivePayload(JobPayload):
    """One day and an increasing UTC time interval; selectors are validated by the reader."""

    product: Literal["SFXR", "SFEU", "GEOF", "MPSH", "SGPS"]
    parameter: str = Field(min_length=1, max_length=64)
    date: date
    start_time: str = Field(alias="startTime", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(alias="endTime", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class SuviPipelinePayload(JobPayload):
    """Ingest the newest incomplete hourly SUVI bundle (long-exposure frames) for one channel."""

    channel: Literal["Fe093", "Fe131", "Fe171", "Fe195", "Fe284", "He303"]
    spacecraft: int = Field(default=19)
    lookback_hours: int = Field(alias="lookbackHours", ge=1, le=48, default=6)


class ExisPipelinePayload(JobPayload):
    """Ingest one daily EXIS L1b file; without ``date``, the newest day in the lookback."""

    product: Literal["SFEU", "SFXR"]
    spacecraft: int = Field(default=19)
    lookback_days: int = Field(alias="lookbackDays", ge=1, le=31, default=3)
    date: date_type | None = None


class MagPipelinePayload(JobPayload):
    """Ingest one daily MAG L2 1-minute file; without ``date``, the newest day in the lookback."""

    spacecraft: int = Field(default=19)
    lookback_days: int = Field(alias="lookbackDays", ge=1, le=62, default=10)
    date: date_type | None = None


class SeissPipelinePayload(JobPayload):
    """Ingest one daily SEISS file; without ``date``, the newest day in the lookback."""

    product: Literal["EHIS", "SGPS", "MPSH"]
    spacecraft: int = Field(default=19)
    lookback_days: int = Field(alias="lookbackDays", ge=1, le=62, default=45)
    date: date_type | None = None

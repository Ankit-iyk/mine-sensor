"""Where the site is sinking, how fast, and where to add a sensor."""

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ai_engine.tracking.survey import MAX_SIDE_CM, MIN_SIDE_CM, survey_report
from app.config import settings
from app.processing.pipeline import pipeline
from app.services.tracking_service import TrackingService

router = APIRouter(prefix="/tracking", tags=["Ground tracking"])


@lru_cache(maxsize=1)
def _service() -> TrackingService:
    return TrackingService(settings.site_layout_path)


@router.get("", summary="Current trough estimate for the site")
def get_tracking(day: int | None = Query(None, ge=0, le=365)) -> dict[str, Any]:
    """``source`` is demo, nodes, survey or survey-simulated."""
    return _service().current(pipeline.tilt_changes(), day)


class Spot(BaseModel):
    id: str = Field(max_length=8)
    x: float = Field(ge=0, le=MAX_SIDE_CM)
    y: float = Field(ge=0, le=MAX_SIDE_CM)
    slope_x: float = Field(ge=-1000, le=1000)
    slope_y: float = Field(ge=-1000, le=1000)


class Survey(BaseModel):
    width_cm: float = Field(ge=MIN_SIDE_CM, le=MAX_SIDE_CM)
    height_cm: float = Field(ge=MIN_SIDE_CM, le=MAX_SIDE_CM)
    simulated: bool = False
    sensors: list[Spot] = Field(min_length=4, max_length=64)


@router.post("/survey", summary="Show a tabletop survey")
def post_survey(survey: Survey) -> dict[str, Any]:
    report = survey_report(
        survey.width_cm,
        survey.height_cm,
        [(s.id, s.x, s.y, s.slope_x, s.slope_y) for s in survey.sensors],
        simulated=survey.simulated,
    )
    _service().survey = report
    return report


@router.delete("/survey", summary="Return to the site view")
def clear_survey() -> dict[str, str]:
    _service().survey = None
    return {"status": "cleared"}

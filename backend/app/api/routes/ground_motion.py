"""Current slow-tilt status of every node that has sent telemetry."""

from fastapi import APIRouter

from app.processing.pipeline import pipeline

router = APIRouter(prefix="/ground-motion", tags=["Ground motion"])


@router.get("", summary="Slow-tilt status per node")
def get_ground_motion() -> dict[str, dict]:
    """State is COLLECTING until a node has about two days of data."""
    return pipeline.ground_motion_status()

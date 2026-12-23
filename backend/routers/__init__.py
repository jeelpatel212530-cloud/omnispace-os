"""OmniSpace Bounded Domain APIRouter Package (Step 5)."""

from backend.routers.auth import router as auth_router
from backend.routers.copilot import router as copilot_router
from backend.routers.health import router as health_router
from backend.routers.kiosks import router as kiosks_router
from backend.routers.spaces import router as spaces_router
from backend.routers.telemetry import router as telemetry_router

__all__ = [
    "auth_router",
    "copilot_router",
    "health_router",
    "kiosks_router",
    "spaces_router",
    "telemetry_router",
]

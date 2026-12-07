"""FastAPI application. Run with: uvicorn energize.api.main:create_app --factory --reload"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from energize import __version__
from energize.api.deps import build_workflow
from energize.api.routes import ROUTERS
from energize.repository.base import NotFoundError
from energize.services.sv05_case_record import (
    DecisionNotAllowed,
    FrozenLetterError,
    OverrideReasonRequired,
)
from energize.settings import Settings, get_settings
from energize.workflow.gates import GateClosedError
from energize.workflow.orchestrator import ReviewWorkflow


def _error(status: int, kind: str, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": kind, "detail": str(exc)})


def create_app(settings: Settings | None = None, workflow: ReviewWorkflow | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Energize POC (UC10)", version=__version__)
    app.state.workflow = workflow or build_workflow(settings)
    for router in ROUTERS:
        app.include_router(router)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {
            "status": "ok",
            "version": __version__,
            "llm_mode": settings.llm_mode,
            "disabled_capabilities": sorted(settings.disabled),
        }

    @app.exception_handler(GateClosedError)
    async def _gate(_: Request, exc: GateClosedError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"error": "gate_closed", "requirement": exc.requirement, "detail": str(exc)},
        )

    @app.exception_handler(FrozenLetterError)
    async def _frozen(_: Request, exc: FrozenLetterError) -> JSONResponse:
        return _error(409, "letter_frozen", exc)

    @app.exception_handler(DecisionNotAllowed)
    async def _decision(_: Request, exc: DecisionNotAllowed) -> JSONResponse:
        return _error(409, "decision_not_allowed", exc)

    @app.exception_handler(OverrideReasonRequired)
    async def _reason(_: Request, exc: OverrideReasonRequired) -> JSONResponse:
        return _error(422, "override_reason_required", exc)

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return _error(404, "not_found", exc)

    @app.exception_handler(ValidationError)
    async def _invalid(_: Request, exc: ValidationError) -> JSONResponse:
        return _error(422, "invalid_payload", exc)

    return app

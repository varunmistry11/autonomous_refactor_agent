from __future__ import annotations

from fastapi import FastAPI

from api.routes.approvals import router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Refactor Agent Approval API",
        version="0.1.0",
        description="Human approval workflow for YELLOW-tier refactoring plans.",
    )
    app.include_router(router)
    return app


app = create_app()

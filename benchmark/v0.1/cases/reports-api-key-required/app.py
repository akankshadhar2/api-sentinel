"""V2 requires an X-API-Key header on GET /reports (oasdiff: api-security-anonymous-access-removed, ERR)."""

from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import APIKeyHeader
from pydantic import BaseModel


class Report(BaseModel):
    id: int
    name: str


REPORTS = [Report(id=1, name="Q1 revenue"), Report(id=2, name="Q2 revenue")]


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Reports API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        @app.get("/reports", response_model=list[Report], operation_id="listReports")
        def list_reports() -> list[Report]:
            return REPORTS
    else:
        api_key = APIKeyHeader(name="X-API-Key", auto_error=False)

        def require_key(key: Optional[str] = Depends(api_key)) -> str:
            if not key:
                raise HTTPException(status_code=401, detail="missing API key")
            return key

        @app.get("/reports", response_model=list[Report], operation_id="listReports")
        def list_reports(_: str = Depends(require_key)) -> list[Report]:
            return REPORTS

    return app

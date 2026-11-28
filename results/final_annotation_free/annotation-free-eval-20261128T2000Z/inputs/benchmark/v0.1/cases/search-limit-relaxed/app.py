"""V2 raises the maximum of the `limit` query parameter from 50 to 100 (non-breaking)."""

from fastapi import FastAPI, Query
from pydantic import BaseModel


class Hit(BaseModel):
    id: int
    title: str


DOCS = [Hit(id=i, title=f"doc {i}") for i in range(1, 121)]


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Search API", version="1.0.0" if version == "v1" else "2.0.0")
    maximum = 50 if version == "v1" else 100

    @app.get("/search", response_model=list[Hit], operation_id="search")
    def search(q: str = Query(min_length=1), limit: int = Query(default=10, ge=1, le=maximum)) -> list[Hit]:
        return DOCS[:limit]

    return app

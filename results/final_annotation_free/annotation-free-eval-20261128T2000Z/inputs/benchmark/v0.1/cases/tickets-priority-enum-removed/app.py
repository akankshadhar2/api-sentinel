"""V2 removes the value `medium` from the `priority` query-parameter enum of GET /tickets."""

from enum import Enum
from typing import Optional

from fastapi import FastAPI, Query
from pydantic import BaseModel

TICKETS = [(1, "Login fails", "high"), (2, "Typo on page", "low"), (3, "Slow search", "medium")]


class Ticket(BaseModel):
    id: int
    title: str
    priority: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Tickets API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class Priority(str, Enum):
            low = "low"
            medium = "medium"
            high = "high"
    else:
        class Priority(str, Enum):
            low = "low"
            high = "high"

    @app.get("/tickets", response_model=list[Ticket], operation_id="listTickets")
    def list_tickets(priority: Optional[Priority] = Query(default=None)) -> list[Ticket]:
        return [Ticket(id=i, title=t, priority=p) for i, t, p in TICKETS
                if priority is None or p == priority.value]

    return app

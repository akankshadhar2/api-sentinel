"""V2 adds the value `archived` to the `status` response enum, and ticket 3 is now archived."""

from enum import Enum

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Tickets API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class Status(str, Enum):
            open = "open"
            closed = "closed"

        tickets = {1: ("Login fails", "open"), 2: ("Typo on page", "closed"), 3: ("Old report", "closed")}
    else:
        class Status(str, Enum):
            open = "open"
            closed = "closed"
            archived = "archived"

        tickets = {1: ("Login fails", "open"), 2: ("Typo on page", "closed"), 3: ("Old report", "archived")}

    class Ticket(BaseModel):
        id: int
        title: str
        status: Status

    @app.get("/tickets/{ticket_id}", response_model=Ticket, operation_id="getTicket")
    def get_ticket(ticket_id: int) -> Ticket:
        if ticket_id not in tickets:
            raise HTTPException(status_code=404, detail="ticket not found")
        title, status = tickets[ticket_id]
        return Ticket(id=ticket_id, title=title, status=Status(status))

    return app

"""V2 adds an optional `bio` property to the POST /users request body (non-breaking)."""

from typing import Optional

from fastapi import FastAPI
from pydantic import BaseModel


class Created(BaseModel):
    id: int
    name: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Users API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class NewUser(BaseModel):
            name: str
            email: str
    else:
        class NewUser(BaseModel):
            name: str
            email: str
            bio: Optional[str] = None

    @app.post("/users", response_model=Created, status_code=201, operation_id="createUser")
    def create_user(user: NewUser) -> Created:
        return Created(id=101, name=user.name)

    return app

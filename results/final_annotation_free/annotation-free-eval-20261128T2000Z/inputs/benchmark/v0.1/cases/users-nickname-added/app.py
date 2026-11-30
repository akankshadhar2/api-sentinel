"""V2 adds an optional `nickname` property to the user response (non-breaking)."""

from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

USERS = {1: ("Alice", "alice@example.com", "Al"), 2: ("Bob", "bob@example.com", None)}


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Users API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class User(BaseModel):
            id: int
            name: str
            email: str

        def build(uid: int) -> User:
            name, email, _ = USERS[uid]
            return User(id=uid, name=name, email=email)
    else:
        class User(BaseModel):
            id: int
            name: str
            email: str
            nickname: Optional[str] = None

        def build(uid: int) -> User:
            name, email, nickname = USERS[uid]
            return User(id=uid, name=name, email=email, nickname=nickname)

    @app.get("/users/{user_id}", response_model=User, operation_id="getUser")
    def get_user(user_id: int) -> User:
        if user_id not in USERS:
            raise HTTPException(status_code=404, detail="user not found")
        return build(user_id)

    return app

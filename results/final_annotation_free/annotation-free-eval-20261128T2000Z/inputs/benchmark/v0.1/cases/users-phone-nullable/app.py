"""V2 makes the response property `phone` nullable, and user 2 now has no phone."""

from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Users API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class User(BaseModel):
            id: int
            name: str
            phone: str

        users = {1: ("Alice", "+1-555-0100"), 2: ("Bob", "+1-555-0101")}
    else:
        class User(BaseModel):
            id: int
            name: str
            phone: Optional[str]

        users = {1: ("Alice", "+1-555-0100"), 2: ("Bob", None)}

    @app.get("/users/{user_id}", response_model=User, operation_id="getUser")
    def get_user(user_id: int) -> User:
        if user_id not in users:
            raise HTTPException(status_code=404, detail="user not found")
        name, phone = users[user_id]
        return User(id=user_id, name=name, phone=phone)

    return app

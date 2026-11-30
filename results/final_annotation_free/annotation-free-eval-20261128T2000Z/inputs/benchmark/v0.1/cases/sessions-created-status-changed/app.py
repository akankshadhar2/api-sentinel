"""V2 returns 200 instead of 201 from POST /sessions."""

from fastapi import FastAPI
from pydantic import BaseModel


class Credentials(BaseModel):
    username: str
    password: str


class Session(BaseModel):
    token: str
    username: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Auth API", version="1.0.0" if version == "v1" else "2.0.0")
    status = 201 if version == "v1" else 200

    @app.post("/sessions", response_model=Session, status_code=status, operation_id="createSession")
    def create_session(body: Credentials) -> Session:
        return Session(token="tok-" + body.username, username=body.username)

    return app

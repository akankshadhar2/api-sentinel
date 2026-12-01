"""V2 tightens the pattern of the request property `code` from ^[A-Z0-9]{3,10}$ to ^[A-Z]{3}[0-9]{3}$."""

from fastapi import FastAPI
from pydantic import BaseModel, Field


class Account(BaseModel):
    id: int
    code: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Accounts API", version="1.0.0" if version == "v1" else "2.0.0")
    pattern = r"^[A-Z0-9]{3,10}$" if version == "v1" else r"^[A-Z]{3}[0-9]{3}$"

    class NewAccount(BaseModel):
        code: str = Field(pattern=pattern)

    @app.post("/accounts", response_model=Account, status_code=201, operation_id="createAccount")
    def create_account(body: NewAccount) -> Account:
        return Account(id=500, code=body.code)

    return app

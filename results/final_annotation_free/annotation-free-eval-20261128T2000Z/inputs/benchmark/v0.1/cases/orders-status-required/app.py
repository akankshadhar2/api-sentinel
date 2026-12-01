"""V2 makes the `status` query parameter of GET /orders required."""

from typing import Optional

from fastapi import FastAPI, Query
from pydantic import BaseModel

ORDERS = [(1, "open", 25.0), (2, "shipped", 40.5), (3, "open", 12.0)]


class Order(BaseModel):
    id: int
    status: str
    total: float


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Orders API", version="1.0.0" if version == "v1" else "2.0.0")

    def select(status: Optional[str]) -> list[Order]:
        return [Order(id=i, status=s, total=t) for i, s, t in ORDERS if status is None or s == status]

    if version == "v1":
        @app.get("/orders", response_model=list[Order], operation_id="listOrders")
        def list_orders(status: Optional[str] = Query(default=None)) -> list[Order]:
            return select(status)
    else:
        @app.get("/orders", response_model=list[Order], operation_id="listOrders")
        def list_orders(status: str = Query()) -> list[Order]:
            return select(status)

    return app

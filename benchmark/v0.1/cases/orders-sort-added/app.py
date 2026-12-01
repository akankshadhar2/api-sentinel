"""V2 adds an optional `sort` query parameter to GET /orders; the default keeps V1 ordering (non-breaking)."""

from enum import Enum

from fastapi import FastAPI, Query
from pydantic import BaseModel

ORDERS = [(1, "open", 25.0), (2, "shipped", 40.5), (3, "open", 12.0)]


class Order(BaseModel):
    id: int
    status: str
    total: float


class SortOrder(str, Enum):
    asc = "asc"
    desc = "desc"


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Orders API", version="1.0.0" if version == "v1" else "2.0.0",
                  responses={422: {"description": "Validation Error"}})
    rows = [Order(id=i, status=s, total=t) for i, s, t in ORDERS]

    if version == "v1":
        @app.get("/orders", response_model=list[Order], operation_id="listOrders")
        def list_orders() -> list[Order]:
            return rows
    else:
        @app.get("/orders", response_model=list[Order], operation_id="listOrders")
        def list_orders(sort: SortOrder = Query(default=SortOrder.asc)) -> list[Order]:
            return rows if sort is SortOrder.asc else list(reversed(rows))

    return app

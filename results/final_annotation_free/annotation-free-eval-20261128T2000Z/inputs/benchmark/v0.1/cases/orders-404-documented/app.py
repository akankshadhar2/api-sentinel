"""V2 documents the 404 response that both implementations already return (non-breaking)."""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

ORDERS = {1: ("open", 25.0), 2: ("shipped", 40.5)}


class Order(BaseModel):
    id: int
    status: str
    total: float


class Error(BaseModel):
    detail: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Orders API", version="1.0.0" if version == "v1" else "2.0.0")
    responses = {} if version == "v1" else {404: {"model": Error, "description": "Order not found"}}

    @app.get("/orders/{order_id}", response_model=Order, responses=responses, operation_id="getOrder")
    def get_order(order_id: int) -> Order:
        if order_id not in ORDERS:
            raise HTTPException(status_code=404, detail="order not found")
        status, total = ORDERS[order_id]
        return Order(id=order_id, status=status, total=total)

    return app

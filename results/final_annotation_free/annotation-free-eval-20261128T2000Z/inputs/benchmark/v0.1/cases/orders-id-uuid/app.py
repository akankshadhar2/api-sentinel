"""V2 changes the path parameter `order_id` from integer to a UUID string."""

from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


class Order(BaseModel):
    id: str
    total: float


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Orders API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        orders = {"42": 99.5}

        @app.get("/orders/{order_id}", response_model=Order, operation_id="getOrder")
        def get_order(order_id: int) -> Order:
            if str(order_id) not in orders:
                raise HTTPException(status_code=404, detail="order not found")
            return Order(id=str(order_id), total=orders[str(order_id)])
    else:
        orders = {"7d9f1c2e-0000-4000-8000-000000000042": 99.5}

        @app.get("/orders/{order_id}", response_model=Order, operation_id="getOrder")
        def get_order(order_id: UUID) -> Order:
            if str(order_id) not in orders:
                raise HTTPException(status_code=404, detail="order not found")
            return Order(id=str(order_id), total=orders[str(order_id)])

    return app

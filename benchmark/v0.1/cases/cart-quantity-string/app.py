"""V2 changes the request property `quantity` from integer to string."""

from fastapi import FastAPI
from pydantic import BaseModel


class CartLine(BaseModel):
    sku: str
    quantity: int


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Cart API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class AddItem(BaseModel):
            sku: str
            quantity: int

        def qty(body: AddItem) -> int:
            return body.quantity
    else:
        class AddItem(BaseModel):
            sku: str
            quantity: str

        def qty(body: AddItem) -> int:
            return int(body.quantity) if body.quantity.isdigit() else 0

    @app.post("/cart/items", response_model=CartLine, status_code=201, operation_id="addCartItem")
    def add_item(body: AddItem) -> CartLine:
        return CartLine(sku=body.sku, quantity=qty(body))

    return app

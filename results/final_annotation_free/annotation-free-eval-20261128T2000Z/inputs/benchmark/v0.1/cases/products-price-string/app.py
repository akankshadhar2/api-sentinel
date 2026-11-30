"""V2 changes the response property `price` from number to a decimal string."""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

PRODUCTS = {1: ("Notebook", 4.5), 2: ("Pen", 1.25)}


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Products API", version="1.0.0" if version == "v1" else "2.0.0")

    if version == "v1":
        class Product(BaseModel):
            id: int
            name: str
            price: float

        def build(pid: int) -> Product:
            name, price = PRODUCTS[pid]
            return Product(id=pid, name=name, price=price)
    else:
        class Product(BaseModel):
            id: int
            name: str
            price: str

        def build(pid: int) -> Product:
            name, price = PRODUCTS[pid]
            return Product(id=pid, name=name, price=f"{price:.2f}")

    @app.get("/products/{product_id}", response_model=Product, operation_id="getProduct")
    def get_product(product_id: int) -> Product:
        if product_id not in PRODUCTS:
            raise HTTPException(status_code=404, detail="product not found")
        return build(product_id)

    return app

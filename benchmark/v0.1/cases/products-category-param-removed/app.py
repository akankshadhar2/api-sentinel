"""V2 removes the `category` query parameter from GET /products; the server silently ignores it."""

from typing import Optional

from fastapi import FastAPI, Query
from pydantic import BaseModel


class Product(BaseModel):
    id: int
    name: str
    category: str


PRODUCTS = [Product(id=1, name="Desk lamp", category="home"),
            Product(id=2, name="Novel", category="books"),
            Product(id=3, name="Atlas", category="books")]


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Products API", version="1.0.0" if version == "v1" else "2.0.0",
                  responses={422: {"description": "Validation Error"}})

    if version == "v1":
        @app.get("/products", response_model=list[Product], operation_id="listProducts")
        def list_products(category: Optional[str] = Query(default=None)) -> list[Product]:
            return [p for p in PRODUCTS if category is None or p.category == category]
    else:
        @app.get("/products", response_model=list[Product], operation_id="listProducts")
        def list_products() -> list[Product]:
            return PRODUCTS

    return app

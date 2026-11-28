"""V2 changes only the summary and description text of GET /inventory (non-breaking)."""

from fastapi import FastAPI
from pydantic import BaseModel


class StockLevel(BaseModel):
    sku: str
    quantity: int


STOCK = [StockLevel(sku="SKU-1", quantity=12), StockLevel(sku="SKU-2", quantity=0)]


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Inventory API", version="1.0.0" if version == "v1" else "2.0.0")
    summary, description = (
        ("List stock", "Returns stock levels.") if version == "v1"
        else ("List stock levels", "Returns current stock levels for every SKU, including zero-stock items.")
    )

    @app.get("/inventory", response_model=list[StockLevel], summary=summary, description=description,
             operation_id="listInventory")
    def list_inventory() -> list[StockLevel]:
        return STOCK

    return app

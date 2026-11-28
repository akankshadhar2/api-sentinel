"""V2 removes DELETE /items/{item_id} (GET on the same path remains)."""

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

ITEMS = {1: "lamp", 2: "desk"}


class Item(BaseModel):
    id: int
    name: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Items API", version="1.0.0" if version == "v1" else "2.0.0")
    items = dict(ITEMS)

    @app.get("/items/{item_id}", response_model=Item, operation_id="getItem")
    def get_item(item_id: int) -> Item:
        if item_id not in items:
            raise HTTPException(status_code=404, detail="item not found")
        return Item(id=item_id, name=items[item_id])

    if version == "v1":
        @app.delete("/items/{item_id}", status_code=204, response_class=Response, operation_id="deleteItem")
        def delete_item(item_id: int) -> Response:
            if items.pop(item_id, None) is None:
                raise HTTPException(status_code=404, detail="item not found")
            return Response(status_code=204)

    return app

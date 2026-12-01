"""V2 changes the default of the `page_size` query parameter from 20 to 10."""

from fastapi import FastAPI, Query
from pydantic import BaseModel


class Article(BaseModel):
    id: int
    title: str


ARTICLES = [Article(id=i, title=f"Article {i}") for i in range(1, 31)]


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Articles API", version="1.0.0" if version == "v1" else "2.0.0")
    default = 20 if version == "v1" else 10

    @app.get("/articles", response_model=list[Article], operation_id="listArticles")
    def list_articles(page_size: int = Query(default=default, ge=1, le=50)) -> list[Article]:
        return ARTICLES[:page_size]

    return app

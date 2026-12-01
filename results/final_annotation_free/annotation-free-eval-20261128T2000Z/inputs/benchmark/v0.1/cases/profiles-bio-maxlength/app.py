"""V2 decreases maxLength of the request property `bio` from 200 to 50."""

from fastapi import FastAPI
from pydantic import BaseModel, Field


class Profile(BaseModel):
    id: int
    bio: str


def make_app(version: str) -> FastAPI:
    app = FastAPI(title="Profiles API", version="1.0.0" if version == "v1" else "2.0.0")
    limit = 200 if version == "v1" else 50

    class ProfileUpdate(BaseModel):
        bio: str = Field(max_length=limit)

    @app.put("/profiles/{profile_id}", response_model=Profile, operation_id="updateProfile")
    def update_profile(profile_id: int, body: ProfileUpdate) -> Profile:
        return Profile(id=profile_id, bio=body.bio)

    return app

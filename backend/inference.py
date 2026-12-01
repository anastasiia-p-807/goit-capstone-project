import os
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .model import EmotionModel


class PredictionRequest(BaseModel):
    text: str = Field(min_length=1)


def create_app() -> FastAPI:
    model = EmotionModel(Path(os.environ["STILL_MODEL_STORAGE"]), os.environ["STILL_MODEL_VERSION"],
                         device="cpu", strict=True)
    app = FastAPI()

    @app.get("/health")
    def health():
        return model.info()

    @app.post("/predict")
    def predict(request: PredictionRequest):
        return model.predict(request.text)

    return app

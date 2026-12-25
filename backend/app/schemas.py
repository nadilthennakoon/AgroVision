from typing import Literal

from pydantic import BaseModel, Field

from .inference.release import ClassInfo


class Score(BaseModel):
    class_id: int
    crop: str
    condition: str
    score: float = Field(ge=0, le=1)


class Prediction(BaseModel):
    prediction: Score
    top_k: list[Score]
    uncertain: bool
    processing_ms: float = Field(ge=0)
    model_version: str


class Health(BaseModel):
    status: Literal["ready", "unavailable"]
    model_version: str | None = None
    code: str | None = None


class ModelInfo(BaseModel):
    architecture: str
    model_version: str
    num_classes: int
    input_width: int
    input_height: int
    dataset: dict
    split_id: str
    uncertainty_threshold: float
    fixture: bool


class ClassCatalog(BaseModel):
    model_version: str
    classes: list[ClassInfo]


class Problem(BaseModel):
    code: str
    message: str
    request_id: str


class Reports(BaseModel):
    schema_version: Literal[1]
    model_version: str
    fixture: bool
    evaluation: dict | None = None
    external: dict | None = None
    history: list[dict] = Field(default_factory=list)
    comparison: list[dict] = Field(default_factory=list)
    benchmarks: list[dict] = Field(default_factory=list)

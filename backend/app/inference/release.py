import math
import time
from pathlib import Path

import torch
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .images import load_rgb
from .io import read_json, sha256
from .models import build_model
from .transforms import Architecture, Recipe, preprocess


class ClassInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    class_id: int = Field(ge=0)
    label: str
    crop: str
    condition: str
    healthy: bool


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: int = Field(default=1, ge=1, le=1)
    model_version: str
    architecture: Architecture
    classes: list[ClassInfo] = Field(min_length=2)
    recipe: Recipe
    channels: tuple[int, ...] = (32, 64, 128, 256)
    dropout: float = Field(default=0.25, ge=0, lt=1)
    temperature: float = Field(default=1, gt=0, allow_inf_nan=False)
    uncertainty_threshold: float = Field(default=0, ge=0, le=1)
    dataset: dict
    split_id: str
    run_id: str
    code_commit: str | None = None
    code_digest: str | None = None
    mlflow_run_id: str | None = None
    fixture: bool = False

    @model_validator(mode="after")
    def catalog_is_ordered(self):
        if [entry.class_id for entry in self.classes] != list(range(len(self.classes))):
            raise ValueError("Class IDs must be consecutive and ordered")
        if len({entry.label for entry in self.classes}) != len(self.classes):
            raise ValueError("Class labels must be unique")
        return self


def resolve_model(metadata: Metadata, weights: Path, device="cpu"):
    model = build_model(
        metadata.architecture, len(metadata.classes), dropout=metadata.dropout,
        channels=metadata.channels,
    )
    state = torch.load(weights, map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True)
    return model.to(device).eval()


class Predictor:
    def __init__(self, metadata: Metadata, weights: Path, device="cpu"):
        self.metadata = metadata
        self.model = resolve_model(metadata, weights, device)
        self.device = device

    @torch.inference_mode()
    def logits(self, image: Image.Image):
        return self.model(preprocess(image, self.metadata.recipe).unsqueeze(0).to(self.device))[0]

    def predict(self, data: bytes) -> dict:
        started = time.perf_counter()
        image = load_rgb(data, upload=True)
        scores = self.logits(image).div(self.metadata.temperature).softmax(dim=0).cpu().tolist()
        if not all(math.isfinite(score) for score in scores):
            raise RuntimeError("Model generated nonfinite scores")
        ranked = sorted(enumerate(scores), key=lambda item: (-item[1], item[0]))[:3]
        top = []
        for index, score in ranked:
            item = self.metadata.classes[index]
            top.append({
                "class_id": item.class_id, "crop": item.crop, "condition": item.condition,
                "score": score,
            })
        return {
            "prediction": top[0], "top_k": top,
            "uncertain": top[0]["score"] < self.metadata.uncertainty_threshold,
            "processing_ms": (time.perf_counter() - started) * 1000,
            "model_version": self.metadata.model_version,
        }


def verify_release(path: Path) -> tuple[Metadata, dict]:
    manifest = read_json(path / "manifest.json")
    required = {"weights.pt", "model.json", "reports.json"}
    found = set(manifest.get("files", {}))
    if manifest.get("schema_version") != 1 or found not in (
        required, required | {"model-card.md"},
    ):
        raise ValueError("Unsupported release manifest format")
    for filename, checksum in manifest["files"].items():
        if sha256(path / filename) != checksum:
            raise ValueError(f"Release checksum mismatch for {filename}")
    metadata = Metadata.model_validate(read_json(path / "model.json"))
    reports = read_json(path / "reports.json")
    if manifest["model_version"] != metadata.model_version or reports.get("model_version") != (
        metadata.model_version
    ) or reports.get("schema_version") != 1 or reports.get("fixture") != metadata.fixture:
        raise ValueError("Release model and report versions do not match")
    return metadata, reports

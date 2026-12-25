import io
import json

import pytest
import torch
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.inference.images import REQUEST_BYTES, UPLOAD_BYTES
from backend.app.inference.io import sha256
from backend.app.inference.models import build_model
from backend.app.main import create_app


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    return create_fixture_release(tmp_path_factory.mktemp("api-bundle"))


def create_fixture_release(root):
    root.mkdir(parents=True, exist_ok=True)
    metadata = {
        "schema_version": 1, "model_version": "test-fixture", "fixture": True,
        "architecture": "custom_cnn", "dataset": {}, "split_id": "test", "run_id": "test",
        "recipe": {"resize": 64, "crop": 64, "interpolation": "bilinear"},
        "channels": [8, 16],
        "classes": [
            {"class_id": index, "crop": "Test crop", "condition": label, "label": label,
             "healthy": label == "Healthy"}
            for index, label in enumerate(("Healthy", "Scab", "Blight"))
        ],
    }
    weights = root / "weights.pt"
    torch.save(build_model("custom_cnn", 3, channels=(8, 16)).state_dict(), weights)
    write_json(root / "model.json", metadata)
    write_json(root / "reports.json", {
        "schema_version": 1, "model_version": metadata["model_version"], "fixture": True,
    })
    write_json(root / "manifest.json", {
        "schema_version": 1, "model_version": metadata["model_version"],
        "files": {name: sha256(root / name) for name in ("weights.pt", "model.json", "reports.json")},
    })
    return root


def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def photo(format="PNG", size=(48, 48)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "olive").save(buffer, format=format)
    return buffer.getvalue()


def test_ready_api_and_classifier(release):
    with TestClient(create_app(release, research_api=True)) as client:
        health = client.get("/api/v1/health")
        assert health.json()["status"] == "ready"
        assert health.headers.get("x-request-id")
        model = client.get("/api/v1/model/info").json()
        assert model["fixture"] and model["num_classes"] == 3
        assert len(client.get("/api/v1/classes").json()["classes"]) == 3
        assert client.get("/api/v1/model/reports").json()["evaluation"] is None
        predictor = client.app.state.predictor
        for _ in range(2):
            result = client.post("/api/v1/predict", files={"image": ("leaf.png", photo(), "image/png")})
            assert result.status_code == 200
            assert result.headers.get("x-request-id")
            payload = result.json()
            assert payload["model_version"] == model["model_version"]
            assert payload["prediction"] == payload["top_k"][0]
        assert client.app.state.predictor is predictor


@pytest.mark.parametrize(
    ("body", "code", "status"),
    [
        (lambda: b"bad", "invalid_image", 422),
        (lambda: photo("GIF"), "unsupported_format", 415),
        (lambda: photo(size=(16, 16)), "invalid_dimensions", 422),
        (lambda: b"x" * (UPLOAD_BYTES + 1), "upload_too_large", 413),
        (lambda: b"x" * (REQUEST_BYTES + 1), "upload_too_large", 413),
    ],
)
def test_image_errors_are_structured(release, body, code, status):
    with TestClient(create_app(release, research_api=True)) as client:
        response = client.post("/api/v1/predict", files={"image": ("leaf.png", body(), "image/png")})
    assert response.status_code == status
    assert response.json()["code"] == code
    assert response.json()["request_id"]
    assert response.headers.get("x-request-id") == response.json()["request_id"]


def test_predict_rejects_non_multipart_and_multiple_images(release):
    with TestClient(create_app(release, research_api=True)) as client:
        non_multipart = client.post("/api/v1/predict", json={"image": "leaf.png"})
        assert non_multipart.status_code == 415
        assert non_multipart.json()["code"] == "unsupported_request"
        assert non_multipart.headers.get("x-request-id") == non_multipart.json()["request_id"]

        multiple = client.post(
            "/api/v1/predict",
            files=[
                ("image", ("leaf1.png", photo(), "image/png")),
                ("image", ("leaf2.png", photo(), "image/png")),
            ],
        )
        assert multiple.status_code == 422
        assert multiple.json()["code"] == "invalid_request"
        assert multiple.headers.get("x-request-id") == multiple.json()["request_id"]


def test_missing_or_corrupt_bundle_reports_unavailable(tmp_path):
    with TestClient(create_app(tmp_path, research_api=True)) as client:
        assert client.get("/api/v1/health").status_code == 503
        assert client.get("/api/v1/classes").json()["code"] == "model_unavailable"
    write_json(tmp_path / "manifest.json", {"schema_version": 0})
    with TestClient(create_app(tmp_path, research_api=True)) as client:
        assert client.get("/api/v1/health").json()["status"] == "unavailable"


def test_public_app_has_no_research_or_standalone_upload_routes(release):
    with TestClient(create_app(release)) as client:
        for path in ("/api/v1/model/info", "/api/v1/model/reports", "/api/v1/classes", "/docs", "/openapi.json"):
            assert client.get(path).status_code == 404
        assert client.post("/api/v1/predict", files={"image": ("leaf.png", photo())}).status_code == 404

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import torch
from fastapi import APIRouter, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.datastructures import Headers, MutableHeaders

from .inference.images import REQUEST_BYTES, UPLOAD_BYTES, ImageError
from .inference.release import Predictor, verify_release
from .operations.api import router as operations_router
from .operations.cases import CaseError
from .operations.db import sessions_for
from .operations.settings import Settings
from .schemas import ClassCatalog, Health, ModelInfo, Prediction, Problem, Reports

LOG = logging.getLogger(__name__)
PREFIX = "/api/v1"
PREDICT = PREFIX + "/predict"
SUBMIT = PREFIX + "/incidents"


def problem(status, code, message, request_id):
    return JSONResponse(
        Problem(code=code, message=message, request_id=request_id).model_dump(), status_code=status,
    )


class PredictionIngress:
    def __init__(self, app, concurrency: int, research_api: bool):
        self.app = app
        self.research_api = research_api
        self.concurrency = asyncio.Semaphore(concurrency)
        self.uploads = asyncio.Semaphore(4)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message):
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers.setdefault("x-request-id", request_id)
                if scope["path"].startswith((SUBMIT, PREFIX + "/notifications", PREFIX + "/session")):
                    response_headers.setdefault("cache-control", "private, no-store")
            await send(message)

        path = scope["path"].rstrip("/")
        if scope["method"] != "POST" or (path != SUBMIT and not (self.research_api and path == PREDICT)):
            return await self.app(scope, receive, send_with_request_id)
        semaphore = self.concurrency if path == PREDICT else self.uploads
        if semaphore.locked():
            reply = problem(503, "busy", "An image is already being processed. Try again shortly.", request_id)
            return await reply(scope, receive, send_with_request_id)
        async with semaphore:
            headers = Headers(scope=scope)
            if not headers.get("content-type", "").lower().startswith("multipart/form-data"):
                reply = problem(415, "unsupported_request", "Send the image as multipart form data.", request_id)
                return await reply(scope, receive, send_with_request_id)
            length = headers.get("content-length", "")
            if length.isdecimal() and int(length) > REQUEST_BYTES:
                reply = problem(413, "upload_too_large", "The request is larger than 9 MiB.", request_id)
                return await reply(scope, receive, send_with_request_id)
            chunks = []
            count = 0
            try:
                async with asyncio.timeout(15):
                    while True:
                        event = await receive()
                        if event["type"] == "http.disconnect":
                            return
                        body = event.get("body", b"")
                        count += len(body)
                        if count > REQUEST_BYTES:
                            reply = problem(413, "upload_too_large", "The request is larger than 9 MiB.", request_id)
                            return await reply(scope, receive, send_with_request_id)
                        chunks.append(body)
                        if not event.get("more_body", False):
                            break
            except TimeoutError:
                reply = problem(408, "upload_timeout", "The upload took too long.", request_id)
                return await reply(scope, receive, send_with_request_id)
            content = b"".join(chunks)
            delivered = False

            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": content, "more_body": False}
                return await receive()

            return await self.app(scope, replay, send_with_request_id)


def create_app(release: Path | None = None, concurrency: int = 1, threads: int = 4,
               settings: Settings | None = None, *, research_api: bool = False) -> FastAPI:
    config = settings or Settings.from_env()
    db_sessions = sessions_for(config.database_url) if config.database_url else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.predictor = None
        app.state.reports = None
        directory = release or Path(os.getenv("AGROVISION_RELEASE", "releases/current"))
        try:
            metadata, report = verify_release(directory)
            report = Reports.model_validate(report)
            torch.set_num_threads(threads)
            app.state.predictor = Predictor(metadata, directory / "weights.pt")
            app.state.reports = report
            LOG.info("model_ready model_version=%s fixture=%s", metadata.model_version, metadata.fixture)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            LOG.exception("model_unavailable")
        yield
        if db_sessions:
            db_sessions.kw["bind"].dispose()

    app = FastAPI(
        title="AgroVision API", version="1.0", lifespan=lifespan,
        openapi_url="/openapi.json" if research_api else None,
    )
    app.state.settings = config
    app.state.db_sessions = db_sessions
    app.add_middleware(PredictionIngress, concurrency=concurrency, research_api=research_api)
    app.include_router(operations_router)

    @app.exception_handler(CaseError)
    async def operation_error(request, error):
        return problem(error.status, error.code, str(error), request.state.request_id)

    @app.exception_handler(OperationalError)
    async def database_error(request, _error):
        LOG.warning("database_operation_failed request_id=%s", request.state.request_id)
        return problem(503, "database_unavailable", "The incident store is unavailable.",
                       request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, _error):
        message = ("Provide one file in the image field." if request.url.path.rstrip("/") == PREDICT
                   else "Check the fields supplied with this request.")
        return problem(422, "invalid_request", message, request.state.request_id)

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        if error.status_code == 503:
            return problem(503, "model_unavailable", "The model release is unavailable.", request.state.request_id)
        return problem(error.status_code, "invalid_request", "The request could not be processed.", request.state.request_id)

    def model() -> Predictor:
        if app.state.predictor is None:
            raise HTTPException(503)
        return app.state.predictor

    if not research_api:
        return app

    research = APIRouter()

    @research.get(PREFIX + "/health", response_model=Health, responses={503: {"model": Health}})
    async def health():
        if app.state.predictor is None:
            body = Health(status="unavailable", code="model_unavailable").model_dump()
            return JSONResponse(body, status_code=503)
        return Health(status="ready", model_version=model().metadata.model_version)

    @research.get(PREFIX + "/model/info", response_model=ModelInfo, responses={503: {"model": Problem}})
    async def model_info():
        metadata = model().metadata
        return ModelInfo(
            architecture=metadata.architecture, model_version=metadata.model_version,
            num_classes=len(metadata.classes), input_width=metadata.recipe.crop,
            input_height=metadata.recipe.crop, dataset=metadata.dataset, split_id=metadata.split_id,
            uncertainty_threshold=metadata.uncertainty_threshold, fixture=metadata.fixture,
        )

    @research.get(PREFIX + "/classes", response_model=ClassCatalog, responses={503: {"model": Problem}})
    async def classes():
        metadata = model().metadata
        return ClassCatalog(model_version=metadata.model_version, classes=metadata.classes)

    @research.get(PREFIX + "/model/reports", response_model=Reports, responses={503: {"model": Problem}})
    async def reports():
        model()
        return app.state.reports

    @research.post(PREDICT, response_model=Prediction, responses={
        code: {"model": Problem} for code in (400, 408, 413, 415, 422, 500, 503)
    })
    async def predict(request: Request, image: Annotated[UploadFile, File()]):
        started = time.perf_counter()
        request_id = request.state.request_id
        try:
            predictor = model()
            if len((await request.form()).getlist("image")) != 1:
                return problem(422, "invalid_request", "Provide one image file.", request_id)
            data = await image.read(UPLOAD_BYTES + 1)
            result = await run_in_threadpool(predictor.predict, data)
        except ImageError as exc:
            LOG.info("prediction_rejected request_id=%s code=%s", request_id, exc.code)
            return problem(exc.status, exc.code, str(exc), request_id)
        except (RuntimeError, OSError):
            LOG.exception("prediction_failed request_id=%s", request_id)
            return problem(500, "inference_failed", "Image processing failed. Try another photo.", request_id)
        finally:
            await image.close()
        LOG.info(
            "prediction_complete request_id=%s model_version=%s latency_ms=%.1f uncertain=%s",
            request_id, result["model_version"], (time.perf_counter() - started) * 1000,
            result["uncertain"],
        )
        return result

    app.include_router(research)
    return app


app = create_app()

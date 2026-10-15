import hashlib
import hmac
import json
import logging
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.access import AccessControl
from app.bulk_work import bulk_router
from app.config import ROOT, Settings, settings
from app.copilot import CopilotError, CopilotRequest, CopilotService
from app.deadlines import deadline_router
from app.domain import Evidence, ExtractionResult
from app.export import export_csv_zip, export_xlsx
from app.integrations.a2a import attach_a2a
from app.json_limits import JsonBodyLimit
from app.legal_workspace import workspace_router
from app.mail import MailConfigurationError, MailService, check_smtp, validate_mail_config
from app.model_client import ModelClient
from app.participants import participant_router
from app.pdf_reader import render_page
from app.pipeline import Worker
from app.recoveries import recovery_router
from app.runtime_keys import runtime_key
from app.source_index import source_router
from app.store import RevisionConflict, Store
from app.validation import validate_result, validate_value
from app.work_items import WorkService, work_router

log = logging.getLogger(__name__)


class Correction(BaseModel):
    revision: int = Field(ge=0, le=9223372036854775807)
    updates: dict[str, Any] = Field(default_factory=dict)
    reviewed: bool = False


class MailResolution(BaseModel):
    received: bool
    note: str = Field(min_length=3, max_length=2000)


class SendRequest(BaseModel):
    document_ids: list[str] | None = None
    include_demo: bool = False


def create_app(config: Settings = settings, run_worker: bool = True) -> FastAPI:
    store = Store(config.runtime_dir)
    mail = MailService(store, config)
    worker = Worker(store, config, mail)
    model_client = ModelClient(config)
    copilot = CopilotService(store, config)
    delegation_key = runtime_key(config.runtime_dir / "keys", "delegation")
    model_check: dict = {}
    access = AccessControl(config.access_enabled, config.access_users_file)
    work = WorkService(
        store,
        {name for name, account in access.accounts.items() if account.role in ("lawyer", "admin")}
        if access.enabled
        else None,
    )
    app_work_router = workspace_router(work)

    @asynccontextmanager
    async def lifespan(app):
        if run_worker:
            mail.start()
            worker.start()
            mail.start_dispatcher()
        yield
        if run_worker:
            worker.stop()
            mail.stop()

    app = FastAPI(title="ЭнергоДело", version="0.1.0", lifespan=lifespan)
    app.include_router(app_work_router)
    app.include_router(recovery_router(work))
    app.include_router(deadline_router())
    app.include_router(bulk_router(work))
    app.include_router(participant_router(store))
    app.add_middleware(JsonBodyLimit, paths=("/a2a", "/api/copilot/ask"), max_bytes=128 * 1024, concurrent=4)
    app.state.store, app.state.mail = store, mail
    app.state.copilot = copilot

    @app.middleware("http")
    async def local_only(request, call_next):
        origin = request.headers.get("origin", "")
        from urllib.parse import urlparse

        try:
            host = urlparse("//" + request.headers.get("host", "")).hostname
        except ValueError:
            host = None
        if host not in {"localhost", "127.0.0.1", "::1"}:
            return JSONResponse({"detail": "Недопустимый Host."}, status_code=400)
        try:
            origin_host = urlparse(origin).hostname
        except ValueError:
            origin_host = None
        if origin and origin_host not in {"localhost", "127.0.0.1", "[::1]", "::1"}:
            return JSONResponse({"detail": "Доступ разрешён из локального интерфейса."}, status_code=403)
        if access.enabled and request.url.path == "/a2a":
            return JSONResponse(
                {"detail": "A2A требует отдельного назначения сервисных ролей."}, status_code=403
            )
        if request.url.path == "/a2a" and not hmac.compare_digest(
            request.headers.get("authorization", "").encode(), ("Bearer " + delegation_key).encode()
        ):
            return JSONResponse(
                {"detail": "Для A2A требуется сервисный ключ."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state.actor, request.state.role = "local", "admin"
        if request.url.path.startswith("/api/") and request.url.path != "/api/health":
            identity = access.identity(request.headers.get("authorization", ""))
            if identity is None:
                return JSONResponse(
                    {"detail": "Требуется авторизация."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
            request.state.actor, request.state.role = identity
            if not access.permitted(identity[1], request.method, request.url.path):
                return JSONResponse({"detail": "Недостаточно прав."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith(("/api/", "/a2a", "/.well-known/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    def get_document(doc_id):
        row = store.get(doc_id)
        if row is None:
            raise HTTPException(404, "Документ не найден")
        return row

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "ocr_available": bool(shutil.which("tesseract")),
            "version": "0.1.0",
            "worker_processes": config.worker_processes,
        }

    @app.get("/api/copilot/capabilities")
    def copilot_capabilities():
        return copilot.capabilities()

    @app.get("/api/copilot/history")
    def copilot_history():
        return copilot.recent()

    @app.post("/api/copilot/ask")
    def ask_copilot(payload: CopilotRequest):
        try:
            return copilot.ask(payload)
        except CopilotError as error:
            raise HTTPException(error.status, error.message) from None

    @app.get("/api/overview")
    def overview():
        return {
            **store.overview_counts(),
            "model": {
                "provider": config.model_provider,
                "name": "Tesseract + правила и морфология"
                if config.model_provider == "local"
                else config.model_name,
                "available": bool(shutil.which("tesseract")) if config.model_provider == "local" else None,
                "profile": config.model_profile,
                "configured": model_client.configured,
                "check": model_check or None,
            },
            "mail_mode": config.mail_mode,
        }

    @app.get("/api/settings")
    def public_settings():
        mail_error = None
        try:
            validate_mail_config(config)
        except MailConfigurationError as exc:
            mail_error = str(exc)
        return {
            "model_provider": config.model_provider,
            "model_name": config.model_name,
            "model_profile": config.model_profile,
            "model_base_url": config.model_base_url,
            "model_response_format": config.model_response_format,
            "model_reasoning_effort": config.model_reasoning_effort,
            "model_timeout_seconds": config.model_timeout,
            "mail_mode": config.mail_mode,
            "mail_to": config.mail_to,
            "mail_from": config.mail_from,
            "mail_configuration_error": mail_error,
            "auto_mail": config.auto_mail,
            "max_file_mb": config.max_file_bytes // (1024 * 1024),
            "ocr": "Tesseract rus+eng / 300 dpi",
            "local_only": config.model_provider == "local" and config.mail_mode == "local",
            "max_pages": 150,
            "model_configured": model_client.configured,
            "worker_processes": config.worker_processes,
        }

    @app.post("/api/models/check")
    def check_model():
        # No startup probe or automatic billing: called only by the explicit UI action.
        model_check.clear()
        model_check.update(model_client.check())
        return model_check

    @app.get("/api/documents")
    def documents(
        page: int | None = Query(default=None, ge=1, le=2147483647),
        page_size: int = Query(default=20, ge=1, le=100),
        query: str = Query(default="", max_length=240),
        status: str = "all",
        document_type: str = "all",
    ):
        return store.list_documents(page, page_size, query, status, document_type)

    app.include_router(source_router(store, config.cache_dir))

    @app.get("/api/documents/{doc_id}")
    def document(doc_id: str):
        row = get_document(doc_id)
        summary = store.document_summary(doc_id)
        return summary | {
            "result": (
                row["result"]
                | {"pages": [{k: v for k, v in p.items() if k != "words"} for p in row["result"]["pages"]]}
            )
            if row["result"]
            else None,
            "audit": row["audit"],
            "reviewed": bool(row["reviewed"]),
            "error": row["error"],
        }

    @app.get("/api/documents/{doc_id}/file")
    def original(doc_id: str):
        row = get_document(doc_id)
        if not Path(row["path"]).is_file():
            raise HTTPException(404, "Оригинал документа недоступен")
        is_pdf = Path(row["path"]).suffix.lower() == ".pdf"
        return FileResponse(
            row["path"],
            media_type="application/pdf" if is_pdf else "application/xml",
            filename=Path(row["filename"]).name,
            content_disposition_type="inline" if is_pdf else "attachment",
            headers={} if is_pdf else {"Content-Security-Policy": "default-src 'none'; sandbox"},
        )

    @app.get("/api/documents/{doc_id}/pages/{number}")
    def page(doc_id: str, number: int):
        row = get_document(doc_id)
        if not Path(row["path"]).is_file():
            raise HTTPException(404, "Оригинал документа недоступен")
        if Path(row["path"]).suffix.lower() != ".pdf":
            raise HTTPException(400, "Просмотр страниц доступен для PDF")
        try:
            return Response(render_page(Path(row["path"]), number), media_type="image/png")
        except (ValueError, RuntimeError):
            raise HTTPException(404, "Страница недоступна") from None

    @app.patch("/api/documents/{doc_id}")
    def correct(doc_id: str, payload: Correction):
        row = get_document(doc_id)
        if payload.revision != row["revision"]:
            raise HTTPException(409, "Документ уже изменён. Обновите карточку и повторите правки.")
        if not row["result"]:
            raise HTTPException(409, "Сначала завершите обработку документа")
        result = ExtractionResult.model_validate(row["result"])
        changes = {}
        for key, value in payload.updates.items():
            if key not in result.fields or key in (
                "Файл",
                "FileName",
                "тип документа",
                "DocType",
                "DocType2",
            ):
                raise HTTPException(422, f"Поле «{key}» не допускает изменения")
            if isinstance(value, (dict, list, bool)) or len(str(value)) > 4000:
                raise HTTPException(422, "Некорректное значение поля")
            try:
                value = validate_value(key, value)
            except ValueError as exc:
                raise HTTPException(422, f"{key}: {exc}") from None
            field = result.fields[key]
            changes[key] = {"before": field.model_dump(), "after": value}
            field.value, field.status, field.confidence = (
                value,
                ("corrected" if value is not None else "missing"),
                (1.0 if value is not None else 0.0),
            )
            field.evidence = Evidence(
                method="human", quote="Исправлено оператором; исходные данные сохранены в журнале."
            )
        result.issues = [
            issue
            for issue in result.issues
            if issue.code not in ("invalid_value", "reversed_period", "uncertain_fields")
        ]
        result = validate_result(result)
        if payload.reviewed and any(
            issue.code in ("invalid_value", "reversed_period") for issue in result.issues
        ):
            raise HTTPException(422, "Проверьте форматы и порядок дат перед подтверждением")
        try:
            store.update(doc_id, result, changes, payload.reviewed, payload.revision)
        except RevisionConflict:
            raise HTTPException(409, "Документ уже изменён. Обновите карточку и повторите правки.") from None
        return document(doc_id)

    @app.get("/api/batches")
    def batches():
        return store.batches()

    @app.post("/api/documents/{doc_id}/retry", status_code=202)
    def retry(doc_id: str):
        row = get_document(doc_id)
        if row["status"] != "error":
            raise HTTPException(409, "Повторная обработка доступна для документов с ошибкой")
        if row["result"] or row["revision"]:
            raise HTTPException(
                409, "У документа уже есть результат или правки. Повтор не должен их заменять."
            )
        if not store.retry_failed(doc_id):
            raise HTTPException(409, "Документ уже изменён. Обновите карточку и повторите действие.")
        worker.wake_event.set()
        return {"id": doc_id, "status": "queued"}

    @app.post("/api/batches/demo", status_code=202)
    def demo():
        base = ROOT / "data/raw/courts_anonymized"
        paths = (
            sorted(base.rglob("*.pdf"))
            + sorted(base.rglob("*.xml"))
            + sorted((ROOT / "data/legal_acts").glob("*.pdf"))
        )
        if not paths:
            raise HTTPException(404, "Учебные данные не установлены; см. README")
        documents = []
        for path in paths:
            relative = str(path.relative_to(base)) if path.is_relative_to(base) else f"legal_acts/{path.name}"
            documents.append((relative, path.resolve(), hashlib.sha256(path.read_bytes()).hexdigest()))
        batch_id, duplicates = store.add_batch(documents)
        worker.wake_event.set()
        return {
            "id": batch_id,
            "total": len(paths),
            "added": len(paths) - len(duplicates),
            "duplicates": len(duplicates),
        }

    @app.post("/api/batches", status_code=202)
    async def upload(files: list[UploadFile] = File(...)):
        if not 1 <= len(files) <= 100:
            raise HTTPException(422, "Пакет должен содержать от 1 до 100 файлов")
        staged = []
        total = 0
        directory = config.runtime_dir / "uploads" / uuid.uuid4().hex
        directory.mkdir(parents=True)
        try:
            for item in files:
                name = re.sub(
                    r"[\x00-\x1f\x7f]", " ", Path((item.filename or "document").replace("\\", "/")).name
                )[:240]
                extension = Path(name).suffix.lower()
                if extension not in (".pdf", ".xml"):
                    raise HTTPException(415, f"{name}: поддерживаются только PDF и XML")
                body = await item.read(config.max_file_bytes + 1)
                total += len(body)
                if len(body) > config.max_file_bytes or total > 200 * 1024 * 1024:
                    raise HTTPException(413, "Превышен размер файла (30 МБ) или пакета (200 МБ)")
                if not body:
                    raise HTTPException(422, f"{name}: пустой файл")
                path = directory / f"{uuid.uuid4().hex}{extension}"
                path.write_bytes(body)
                staged.append((name, path, hashlib.sha256(body).hexdigest()))
            batch_id, duplicates = store.add_batch(staged)
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        # Once registered, originals must survive even if cleanup of a duplicate fails.
        for path in duplicates:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("Could not remove a staged duplicate from batch %s", batch_id)
        if len(duplicates) == len(staged):
            shutil.rmtree(directory, ignore_errors=True)
        worker.wake_event.set()
        return {
            "id": batch_id,
            "total": len(files),
            "added": len(files) - len(duplicates),
            "duplicates": len(duplicates),
        }

    @app.get("/api/export")
    def export(format: str = "xlsx"):
        rows = store.export_rows()
        if format == "xlsx":
            body, mime, name = (
                export_xlsx(rows),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "energo-delo.xlsx",
            )
        elif format == "csv":
            body, mime, name = export_csv_zip(rows), "application/zip", "energo-delo-csv.zip"
        else:
            raise HTTPException(422, "Формат должен быть xlsx или csv")
        return Response(
            body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )

    @app.get("/api/outbox")
    def outbox():
        return [{k: v for k, v in row.items() if k != "path"} for row in store.list_outbox()]

    @app.post("/api/outbox/send")
    def send(payload: SendRequest):
        return mail.send(payload.document_ids, include_demo=payload.include_demo)

    @app.get("/api/mail/jobs")
    def mail_jobs():
        return mail.queue.jobs()

    @app.post("/api/mail/jobs/{document_id}/resolve")
    def mail_resolve(document_id: str, payload: MailResolution, request: Request):
        if not mail.queue.resolve(document_id, payload.received, payload.note, request.state.actor):
            raise HTTPException(409, "Попытка недоступна для разбора или находится в работе")
        return {"resolved": True}

    @app.post("/api/mail/check")
    def mail_check():
        return check_smtp(config)

    @app.get("/api/outbox/{mail_id}/file")
    def mail_file(mail_id: str):
        row = next((r for r in store.list_outbox() if r["id"] == mail_id), None)
        if row is None:
            raise HTTPException(404, "Письмо не найдено")
        if not Path(row["path"]).is_file():
            raise HTTPException(404, "Файл письма недоступен")
        return FileResponse(row["path"], media_type="message/rfc822", filename=f"{mail_id}.eml")

    @app.get("/api/evaluation")
    def evaluation(
        profile: Literal[
            "baseline", "proxy-gpt-oss", "proxy-qwen", "proxy-qwen-122b", "proxy-qwen-397b"
        ] = "baseline",
    ):
        filename = {
            "baseline": "evaluation.json",
            "proxy-gpt-oss": "evaluation-gpt-oss.json",
            "proxy-qwen": "evaluation-qwen.json",
            "proxy-qwen-122b": "evaluation-qwen-122b.json",
            "proxy-qwen-397b": "evaluation-qwen-397b.json",
        }[profile]
        path = ROOT / "artifacts" / filename
        return json.loads(path.read_text()) if path.exists() else {"available": False}

    app.include_router(work_router(work))
    attach_a2a(app, copilot)
    frontend = ROOT / "frontend/dist"
    if frontend.exists():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()

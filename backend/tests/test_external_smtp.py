"""Real TLS/authenticated SMTP transport and safe configuration failures."""

import hashlib
import smtplib
import socket
import ssl
import subprocess
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult
from app.config import Settings
from app.domain import ExtractionResult, MarkerMatch
from app.mail import MailService, check_smtp
from app.main import create_app
from app.store import Store
from fastapi.testclient import TestClient


@pytest.fixture
def tls_smtp(tmp_path, monkeypatch):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert, key)
    client_context = ssl.create_default_context(cafile=str(cert))
    monkeypatch.setattr(
        "app.mail.ssl",
        SimpleNamespace(
            create_default_context=lambda: client_context,
            SSLError=ssl.SSLError,
        ),
    )
    messages, authentication = [], []
    controllers = []

    class Receiver:
        async def handle_DATA(self, server, session, envelope):
            messages.append(envelope.content)
            return "250 Accepted"

    def authenticate(server, session, envelope, mechanism, credentials):
        authentication.append(bool(session.ssl) or server.transport.get_extra_info("ssl_object") is not None)
        valid = credentials.login == b"assistant" and credentials.password == b"test-app-password"
        return AuthResult(success=valid, handled=False)

    def start(implicit):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        options = (
            {"ssl_context": server_context}
            if implicit
            else {
                "tls_context": server_context,
                "require_starttls": True,
            }
        )
        controller = Controller(
            Receiver(),
            hostname="127.0.0.1",
            port=port,
            authenticator=authenticate,
            auth_required=True,
            auth_require_tls=not implicit,
            **options,
        )
        controller.start()
        controllers.append(controller)
        return Settings(
            _env_file=None,
            mail_mode="smtp",
            smtp_host="127.0.0.1",
            smtp_port=port,
            mail_from="assistant@example.org",
            mail_to="lawyer@example.org",
            smtp_tls=implicit,
            smtp_starttls=not implicit,
            smtp_user="assistant",
            smtp_password="test-app-password",
            smtp_timeout=3,
            runtime_dir=tmp_path / "runtime",
            cache_dir=tmp_path / "cache",
        )

    yield start, messages, authentication, ssl
    for controller in controllers:
        controller.stop()


def legal_mail(config, tmp_path):
    store = Store(config.runtime_dir)
    source = tmp_path / "Учебный акт.pdf"
    source.write_bytes(b"%PDF-1.4\nsynthetic legal attachment\n%%EOF")
    doc_id, _ = store.add_document(
        source.name, source, hashlib.sha256(source.read_bytes()).hexdigest(), store.create_batch()
    )
    store.finish(
        doc_id,
        ExtractionResult(
            document_type="legal_act",
            table="legal",
            needs_lawyer=True,
            markers=[MarkerMatch(marker_id=6, phrase="в иске отказать", quote="в иске отказать", page=1)],
        ),
    )
    return MailService(store, config), source


@pytest.mark.parametrize("implicit", [False, True], ids=["starttls", "implicit-tls"])
@pytest.mark.filterwarnings("ignore:Requiring AUTH while not requiring TLS:UserWarning")
def test_authenticated_tls_smtp_original_attachment_and_no_duplicate(tls_smtp, tmp_path, implicit):
    start, messages, authentication, _ = tls_smtp
    config = start(implicit)
    preflight = check_smtp(config)
    assert preflight == {
        "ok": True,
        "mode": "smtp",
        "transport": "tls" if implicit else "starttls",
        "authenticated": True,
        "message_sent": False,
    }
    assert not messages
    mail, source = legal_mail(config, tmp_path)
    assert mail.send() == {"sent": 1, "skipped": 0, "errors": []}
    assert mail.send() == {"sent": 0, "skipped": 1, "errors": []}
    assert len(messages) == 1 and authentication and all(authentication)
    message = BytesParser(policy=policy.default).parsebytes(messages[0])
    assert message["To"] == config.mail_to
    assert message["From"] == config.mail_from
    assert "@example.org>" in message["Message-ID"]
    assert "в иске отказать" in message.get_body(preferencelist=("plain",)).get_content()
    attachment = next(message.iter_attachments())
    assert attachment.get_filename() == source.name
    assert attachment.get_payload(decode=True) == source.read_bytes()
    assert mail.store.list_outbox()[0]["status"] == "sent"


def test_wrong_smtp_password_never_sends_an_attachment(tls_smtp, tmp_path):
    start, messages, _, _ = tls_smtp
    config = start(False)
    config.smtp_password = "wrong-secret"
    result = check_smtp(config)
    assert not result["ok"] and "авторизацию" in result["error"]
    assert "wrong-secret" not in str(result)
    mail, _ = legal_mail(config, tmp_path)
    assert mail.send()["sent"] == 0 and not messages
    assert mail.store.list_outbox()[0]["status"] == "failed"


@pytest.mark.filterwarnings("ignore:Requiring AUTH while not requiring TLS:UserWarning")
def test_untrusted_certificate_rejected_before_authentication(tls_smtp, monkeypatch):
    start, messages, authentication, native_ssl = tls_smtp
    config = start(True)
    monkeypatch.setattr("app.mail.ssl", native_ssl)
    result = check_smtp(config)
    assert not result["ok"] and "защищённое" in result["error"]
    assert not authentication and not messages


def test_password_file_authenticates_without_serializing_secret(tls_smtp, tmp_path):
    start, _, _, _ = tls_smtp
    config = start(False)
    path = tmp_path / "password.local.txt"
    path.write_text("test-app-password\n")
    path.chmod(0o600)
    config.smtp_password = ""
    config.smtp_password_file = path
    assert check_smtp(config)["ok"]
    assert "test-app-password" not in repr(config)
    assert "smtp_password_file" not in config.model_dump()


@pytest.mark.parametrize(
    "overrides",
    [
        {"smtp_starttls": False},
        {"smtp_tls": True},
        {"mail_from": "malformed"},
        {"mail_to": "lawyer@demo.local"},
        {"smtp_host": "smtp://mail.example.org"},
        {"smtp_password": ""},
        {"smtp_password_file": "missing-password.local.txt", "smtp_password": ""},
    ],
)
def test_bad_external_configuration_fails_before_network_or_outbox(tmp_path, monkeypatch, overrides):
    config = Settings(
        _env_file=None,
        **(
            {
                "mail_mode": "smtp",
                "mail_from": "assistant@example.org",
                "mail_to": "lawyer@example.org",
                "smtp_host": "smtp.example.org",
                "smtp_starttls": True,
                "smtp_user": "assistant",
                "smtp_password": "test-app-password",
                "runtime_dir": tmp_path / "runtime",
            }
            | overrides
        ),
    )

    def unexpected_network(*args, **kwargs):
        raise AssertionError("Invalid configuration must fail before a connection")

    monkeypatch.setattr("app.mail.smtplib.SMTP", unexpected_network)
    monkeypatch.setattr("app.mail.smtplib.SMTP_SSL", unexpected_network)
    assert not check_smtp(config)["ok"]
    mail, _ = legal_mail(config, tmp_path)
    assert mail.send()["errors"] and not mail.store.list_outbox()


def test_server_without_starttls_does_not_receive_credentials(tmp_path, monkeypatch):
    calls = []

    class PlainServer:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, **kwargs):
            raise smtplib.SMTPNotSupportedError

        def login(self, *args):
            calls.append("login")

    monkeypatch.setattr("app.mail.smtplib.SMTP", lambda *args, **kw: PlainServer())
    config = Settings(
        _env_file=None,
        mail_mode="smtp",
        smtp_starttls=True,
        smtp_user="assistant",
        smtp_password="secret",
        mail_from="assistant@example.org",
        mail_to="lawyer@example.org",
    )
    assert not check_smtp(config)["ok"] and not calls


def test_demo_delivery_requires_explicit_document_selection_for_external_send(tls_smtp, tmp_path):
    start, messages, _, _ = tls_smtp
    external = start(False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        local_port = sock.getsockname()[1]
    local = external.model_copy(update={"mail_mode": "local", "smtp_port": local_port})
    mail, _ = legal_mail(local, tmp_path)
    mail.start()
    try:
        assert mail.send()["sent"] == 1
    finally:
        mail.stop()
    receipt = mail.store.list_outbox()[0]
    old_eml = Path(receipt["path"]).read_bytes()
    mail.config = external
    doc_id = receipt["document_id"]
    assert mail.send()["skipped"] == 1 and not messages
    assert mail.send(include_demo=True)["errors"] and not messages
    assert mail.send([doc_id], include_demo=True)["sent"] == 1
    assert mail.send([doc_id], include_demo=True)["skipped"] == 1 and len(messages) == 1
    assert Path(receipt["path"]).read_bytes() == old_eml
    audit = mail.store.get(doc_id)["audit"]
    assert any(row["action"] == "mail_external_requested" for row in audit)


def test_api_smtp_check_does_not_send_mail_or_expose_credentials(tls_smtp):
    start, messages, _, _ = tls_smtp
    config = start(False)
    app = create_app(config, run_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post("/api/mail/check")
        assert response.status_code == 200 and response.json()["ok"]
        settings = client.get("/api/settings")
        assert settings.json()["mail_configuration_error"] is None
        assert config.smtp_password not in response.text + settings.text
        assert not client.get("/api/outbox").json() and not messages

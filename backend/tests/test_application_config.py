from pathlib import Path

import pytest
from app.application_config import load_application
from app.config import ROOT, Settings


def test_toml_app_settings_and_password_path_are_used(tmp_path):
    path = tmp_path / "app.local.toml"
    path.write_text("""version = 1
[server]
http_port = 8877
worker_processes = 3
runtime_dir = "data/custom-runtime"
[mail]
mode = "smtp"
recipient = "lawyer@example.org"
sender = "assistant@example.org"
auto_send = false
host = "smtp.example.org"
port = 465
tls = true
username = "assistant"
password_file = "smtp-password.local.txt"
""")
    config = Settings.from_model_config(ROOT / "config/models.example.toml", "local", app_path=path)
    assert config.public_base_url == "http://127.0.0.1:8877"
    assert config.worker_processes == 3
    assert config.runtime_dir == ROOT / "data/custom-runtime"
    assert config.privacy_key_file == config.runtime_dir / "keys/privacy.token"
    assert config.mail_mode == "smtp" and not config.auto_mail
    assert config.smtp_tls and not config.smtp_starttls and config.smtp_port == 465
    assert config.smtp_password_file == path.parent / "smtp-password.local.txt"


def test_environment_cannot_override_app_or_secrets(monkeypatch):
    monkeypatch.setenv("ENERGO_MAIL_TO", "attacker@example.org")
    monkeypatch.setenv("ENERGO_SMTP_PASSWORD", "environment-secret")
    monkeypatch.setenv("ENERGO_WORKER_PROCESSES", "4")
    config = Settings.from_model_config(
        ROOT / "config/models.example.toml", "local", app_path=ROOT / "config/app.example.toml"
    )
    assert config.mail_to == "lawyer@demo.local" and not config.smtp_password
    assert config.worker_processes == 2
    assert "environment-secret" not in repr(config)


@pytest.mark.parametrize(
    "text",
    [
        "version = 2",
        'version = 1\n[mail]\npassword = "synthetic-secret"',
        "version = 1\n[server]\nworker_processes = 5",
        "version = 1\n[server]\nhttp_port = 0",
        'version = 1\n[mail]\nmode = "typo"',
        'version = "unterminated synthetic-secret',
    ],
)
def test_invalid_toml_fails_without_echoing_input(tmp_path, text):
    path = tmp_path / "app.toml"
    path.write_text(text)
    with pytest.raises(ValueError) as error:
        load_application(path)
    assert "synthetic-secret" not in str(error.value)


def test_missing_config_fails_explicitly(tmp_path):
    with pytest.raises(ValueError):
        load_application(Path(tmp_path / "absent.toml"))


def test_explicit_runtime_override_also_sets_private_key_location(tmp_path):
    config = Settings.from_model_config(
        ROOT / "config/models.example.toml",
        "local",
        app_path=ROOT / "config/app.example.toml",
        runtime_dir=tmp_path,
    )
    assert config.privacy_key_file == tmp_path / "keys/privacy.token"

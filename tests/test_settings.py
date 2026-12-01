import json
import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from loxskoda.app import create_app
from loxskoda.config import Config

VIN = "TMBJB9NY5RF999999"


@pytest.fixture
def settings_client(tmp_path, monkeypatch):
    monkeypatch.delenv("SKODA_API_KEY", raising=False)
    monkeypatch.delenv("LOXSKODA_BRIDGE_TOKEN", raising=False)
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {"api_key": "private-key", "vins": [VIN], "bridge_token": "private-token", "port": 8082}
        )
    )
    config = Config.load(str(path))
    with TestClient(create_app(config, polling=False)) as client:
        yield client, path, config


def headers(**extra):
    return {"X-Bridge-Token": "private-token", "X-LoxSkoda-Settings": "1", **extra}


def test_settings_page_is_public_but_config_is_protected(settings_client):
    client, _, _ = settings_client
    page = client.get("/settings")
    assert page.status_code == 200 and "LoxSkoda settings" in page.text
    assert "private-key" not in page.text and "private-token" not in page.text
    assert client.get("/settings/config").status_code == 401
    response = client.get("/settings/config", headers=headers())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "private-key" not in response.text and "private-token" not in response.text
    assert response.json()["settings"]["port"] == 8082
    assert "source_path" not in response.text
    assert response.json()["api_key_configured"]


def test_save_preserves_secrets_and_requires_restart(settings_client):
    client, path, config = settings_client
    response = client.put(
        "/settings/config",
        headers=headers(),
        json={
            "api_key": "",
            "bridge_token": "",
            "poll_interval_seconds": 600,
            "snapshot_file": "data/history.xlsx",
        },
    )
    assert response.status_code == 200
    assert response.json()["restart_required"]
    data = json.loads(path.read_text())
    assert data["api_key"] == "private-key" and data["bridge_token"] == "private-token"
    assert data["poll_interval_seconds"] == 600
    assert data["snapshot_file"] == "data/history.xlsx"
    assert config.poll_interval_seconds == 300
    assert Config.load(str(path)).poll_interval_seconds == 600
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


def test_replace_secret_and_explicitly_remove_token(settings_client):
    client, path, _ = settings_client
    response = client.put(
        "/settings/config",
        headers=headers(),
        json={"api_key": "replacement", "clear_bridge_token": True},
    )
    assert response.status_code == 200 and "replacement" not in response.text
    saved = json.loads(path.read_text())
    assert saved["api_key"] == "replacement" and saved["bridge_token"] == ""
    # Runtime still requires the old token until the package is restarted.
    assert client.get("/settings/config").status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"port": 0},
        {"vins": ["bad"]},
        {"snapshot_file": 12},
        {"log_level": 1},
        {"unknown": True},
        {"api_key": 123},
        {"clear_bridge_token": "true"},
        [],
    ],
)
def test_invalid_settings_preserve_original_file(settings_client, changes):
    client, path, _ = settings_client
    before = path.read_bytes()
    response = client.put("/settings/config", headers=headers(), json=changes)
    assert response.status_code == 422
    assert path.read_bytes() == before


def test_cross_origin_and_missing_custom_header_rejected(settings_client):
    client, path, _ = settings_client
    before = path.read_bytes()
    assert (
        client.put(
            "/settings/config", headers=headers(Origin="http://other-site"), json={"port": 9000}
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/settings/config", headers={"X-Bridge-Token": "private-token"}, json={"port": 9000}
        ).status_code
        == 403
    )
    assert path.read_bytes() == before


def test_atomic_write_failure_keeps_configuration(settings_client):
    client, path, _ = settings_client
    before = path.read_bytes()
    with patch("loxskoda.settings.os.replace", side_effect=PermissionError):
        response = client.put("/settings/config", headers=headers(), json={"port": 9000})
    assert response.status_code == 500
    assert path.read_bytes() == before
    assert not list(path.parent.glob(".config-*"))


def test_environment_credentials_are_never_saved(settings_client, monkeypatch):
    client, path, _ = settings_client
    monkeypatch.setenv("SKODA_API_KEY", "env-secret")
    response = client.get("/settings/config", headers=headers())
    assert response.json()["environment_managed"] == ["api_key"]
    assert "env-secret" not in response.text
    assert (
        client.put("/settings/config", headers=headers(), json={"api_key": "other"}).status_code
        == 422
    )
    assert client.put("/settings/config", headers=headers(), json={"port": 9000}).status_code == 200
    assert "env-secret" not in path.read_text()


def test_demo_cannot_write_configuration():
    config = Config(api_key="demo", vins=[VIN])
    with TestClient(create_app(config, polling=False)) as client:
        assert client.get("/settings/config").status_code == 409

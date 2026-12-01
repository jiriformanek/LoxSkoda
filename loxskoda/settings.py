"""Masked, validated settings persisted atomically; changes take effect after restart."""

import json
import os
import tempfile
from dataclasses import fields
from pathlib import Path

from .api import BridgeError
from .config import Config

SECRETS = {"api_key", "bridge_token"}
ENVIRONMENT = {"api_key": "SKODA_API_KEY", "bridge_token": "LOXSKODA_BRIDGE_TOKEN"}
NAMES = {item.name for item in fields(Config) if item.init}


def read_settings(config: Config) -> tuple[Path, dict]:
    if config.source_path is None:
        raise BridgeError(409, "Settings are unavailable in demo mode; start with --config")
    try:
        raw = json.loads(config.source_path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Expected an object")
        return config.source_path, raw
    except (OSError, ValueError) as exc:
        raise BridgeError(500, "Cannot read the configuration file") from exc


def public_settings(config: Config) -> dict:
    _, raw = read_settings(config)
    saved = Config(**raw)
    return {
        "settings": {name: getattr(saved, name) for name in sorted(NAMES - SECRETS)},
        "api_key_configured": bool(os.environ.get("SKODA_API_KEY") or raw.get("api_key")),
        "bridge_token_configured": bool(
            os.environ.get("LOXSKODA_BRIDGE_TOKEN") or raw.get("bridge_token")
        ),
        "environment_managed": [name for name, env in ENVIRONMENT.items() if os.environ.get(env)],
        "restart_required": True,
    }


def save_settings(config: Config, changes: dict) -> None:
    path, raw = read_settings(config)
    if not isinstance(changes, dict) or set(changes) - NAMES - {"clear_bridge_token"}:
        raise BridgeError(422, "Unknown configuration field")
    for name in SECRETS:
        value = changes.get(name, "")
        if not isinstance(value, str):
            raise BridgeError(422, name + " must be a string")
        if name in changes and value:
            if os.environ.get(ENVIRONMENT[name]):
                raise BridgeError(422, name + " is managed by an environment variable")
            raw[name] = value
    clear = changes.get("clear_bridge_token", False)
    if type(clear) is not bool:
        raise BridgeError(422, "clear_bridge_token must be true or false")
    if clear:
        if os.environ.get("LOXSKODA_BRIDGE_TOKEN"):
            raise BridgeError(422, "bridge_token is managed by an environment variable")
        raw["bridge_token"] = ""
    raw.update({name: value for name, value in changes.items() if name in NAMES - SECRETS})
    effective = dict(raw)
    for name, env in ENVIRONMENT.items():
        if os.environ.get(env):
            effective[name] = os.environ[env]
    try:
        Config(**effective).validate()
    except (ValueError, TypeError, AttributeError) as exc:
        # Do not echo submitted data or credentials in validation errors.
        message = str(exc) if isinstance(exc, ValueError) else "Invalid configuration field type"
        raise BridgeError(422, message) from exc
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(raw, output, indent=2, allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        # mkstemp uses private permissions; the service account owns the new file.
        os.replace(temporary, path)
    except OSError as exc:
        raise BridgeError(
            500, "Cannot save configuration; check package-user directory permissions"
        ) from exc
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)

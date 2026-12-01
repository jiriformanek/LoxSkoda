"""Configuration shared by the standalone service and DSM package."""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

VIN_PATTERN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


@dataclass
class Config:
    api_key: str = field(default="", repr=False)
    vins: list[str] = field(default_factory=list)
    host: str = "0.0.0.0"
    port: int = 8080
    poll_interval_seconds: float = 300
    cache_ttl_seconds: float = 300
    max_requests_per_hour: int = 20
    command_reserve: int = 4
    request_timeout_seconds: float = 30
    failure_backoff_seconds: float = 60
    snapshot_file: str = "data/car_snapshots.xlsx"
    legacy_json_strings: bool = True
    bridge_token: str = field(default="", repr=False)
    log_level: str = "INFO"
    source_path: Optional[Path] = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def load(cls, filename: Optional[str] = None) -> "Config":
        path = Path(filename or os.environ.get("LOXSKODA_CONFIG", "config.json")).resolve()
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if os.environ.get("SKODA_API_KEY"):
            raw["api_key"] = os.environ["SKODA_API_KEY"]
        if os.environ.get("LOXSKODA_BRIDGE_TOKEN"):
            raw["bridge_token"] = os.environ["LOXSKODA_BRIDGE_TOKEN"]
        cfg = cls(**raw)
        cfg.validate()
        cfg.snapshot_file = str((path.parent / cfg.snapshot_file).resolve())
        cfg.source_path = path
        return cfg

    def validate(self) -> None:
        if not isinstance(self.api_key, str) or not self.api_key.strip():
            raise ValueError("Set api_key in config.json or SKODA_API_KEY in the environment")
        if not isinstance(self.vins, list) or not self.vins:
            raise ValueError("Configure at least one VIN")
        self.vins = list(dict.fromkeys(str(vin).strip().upper() for vin in self.vins))
        if any(not VIN_PATTERN.fullmatch(vin) for vin in self.vins):
            raise ValueError("Every configured VIN must have 17 valid VIN characters")
        for key in (
            "poll_interval_seconds",
            "cache_ttl_seconds",
            "request_timeout_seconds",
            "failure_backoff_seconds",
        ):
            value = getattr(self, key)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 < value < 86401
            ):
                raise ValueError(key + " must be between 0 and 86400 seconds")
        if type(self.max_requests_per_hour) is not int or self.max_requests_per_hour < 1:
            raise ValueError("max_requests_per_hour must be a positive integer")
        if (
            type(self.command_reserve) is not int
            or not 0 <= self.command_reserve < self.max_requests_per_hour
        ):
            raise ValueError("command_reserve must be below max_requests_per_hour")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if type(self.legacy_json_strings) is not bool:
            raise ValueError("legacy_json_strings must be true or false")
        if not isinstance(self.bridge_token, str) or not isinstance(self.host, str):
            raise ValueError("host and bridge_token must be strings")
        if not self.host.strip():
            raise ValueError("host must not be empty")
        if not isinstance(self.snapshot_file, str) or not self.snapshot_file.strip():
            raise ValueError("snapshot_file must be a non-empty path")
        if not isinstance(self.log_level, str):
            raise ValueError("log_level must be a string")
        if self.log_level.upper() not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise ValueError("Invalid log_level")

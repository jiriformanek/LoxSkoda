"""HTTP transport and shared per-VIN read/command quotas. No automatic command retries."""

import asyncio
import json
import math
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import Config

BASE_URL = "https://public.api.connect.skoda-auto.cz/api/v1/vehicles"


class BridgeError(Exception):
    def __init__(self, status: int, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class Transport:
    def __init__(self, config: Config):
        self.config = config

    def request(self, method: str, path: str, body: Optional[dict]) -> tuple:
        headers = {"X-API-Key": self.config.api_key, "Accept": "application/json"}
        encoded = None
        if body is not None:
            encoded = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(BASE_URL + path, data=encoded, method=method, headers=headers)
        try:
            with urlopen(request, timeout=self.config.request_timeout_seconds) as response:
                return response.status, dict(response.headers), response.read()
        except HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()
        except (URLError, TimeoutError, OSError) as exc:
            raise BridgeError(502, "Skoda API connection failed") from exc


def header_seconds(value: Optional[str], default: float = 60) -> float:
    if value is None:
        return default
    try:
        return max(0, float(value))
    except ValueError:
        try:
            return max(
                0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
            )
        except (TypeError, ValueError, OverflowError):
            return default


class SkodaAPI:
    def __init__(self, config: Config, transport=None, clock=time.monotonic):
        self.config = config
        self.transport = transport or Transport(config)
        self.clock = clock
        self.calls: dict[str, Any] = defaultdict(deque)
        self.locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.blocked_until: dict[str, float] = defaultdict(float)
        self.remote: dict[str, dict] = {}
        self.requests = 0
        self.failures = 0
        self.api_key_expires_at = None

    def _prune(self, vin: str) -> None:
        while self.calls[vin] and self.calls[vin][0] <= self.clock() - 3600:
            self.calls[vin].popleft()

    def stats(self, vin: str) -> dict:
        self._prune(vin)
        return {
            "requests_last_hour": len(self.calls[vin]),
            "max_requests_per_hour": self.config.max_requests_per_hour,
            "command_reserve": self.config.command_reserve,
            "retry_after_seconds": max(0, math.ceil(self.blocked_until[vin] - self.clock())),
            "remote_quota": self.remote.get(vin, {}),
        }

    async def request(self, vin: str, method="GET", suffix="", body=None) -> dict:
        async with self.locks[vin]:
            now = self.clock()
            self._prune(vin)
            if now < self.blocked_until[vin]:
                raise BridgeError(
                    429, "Skoda API is in backoff", math.ceil(self.blocked_until[vin] - now)
                )
            budget = self.config.max_requests_per_hour
            remote = self.remote.get(vin, {})
            if method == "GET":
                budget -= self.config.command_reserve
                if (
                    remote.get("remaining", self.config.command_reserve + 1)
                    <= self.config.command_reserve
                ):
                    reset_at = remote.get("reset_at", now)
                    if reset_at > now:
                        raise BridgeError(
                            429,
                            "Remaining Skoda quota is reserved for commands",
                            math.ceil(reset_at - now),
                        )
            if len(self.calls[vin]) >= budget:
                retry = math.ceil(self.calls[vin][0] + 3600 - now)
                raise BridgeError(
                    429, "Configured hourly Skoda request budget exhausted", max(1, retry)
                )
            self.calls[vin].append(now)
            self.requests += 1
            try:
                status, headers, raw = await asyncio.to_thread(
                    self.transport.request, method, "/" + vin + suffix, body
                )
            except BridgeError:
                self.failures += 1
                self.blocked_until[vin] = self.clock() + self.config.failure_backoff_seconds
                raise
            headers = {key.lower(): value for key, value in headers.items()}
            self.api_key_expires_at = headers.get("x-api-key-expires-at", self.api_key_expires_at)
            quota = {}
            for name in ("limit", "remaining"):
                try:
                    quota[name] = int(headers["ratelimit-" + name])
                except (KeyError, ValueError):
                    pass
            if "ratelimit-reset" in headers:
                quota["reset_at"] = self.clock() + header_seconds(headers["ratelimit-reset"])
                quota["reset_seconds"] = header_seconds(headers["ratelimit-reset"])
            if quota:
                self.remote[vin] = quota
            if quota.get("remaining") == 0:
                self.blocked_until[vin] = max(
                    self.blocked_until[vin], quota.get("reset_at", self.clock() + 60)
                )
            if status >= 400:
                self.failures += 1
                retry = None
                if status == 429:
                    retry = math.ceil(header_seconds(headers.get("retry-after")))
                    self.blocked_until[vin] = max(self.blocked_until[vin], self.clock() + retry)
                elif status >= 500 or status in (401, 403):
                    self.blocked_until[vin] = max(
                        self.blocked_until[vin], self.clock() + self.config.failure_backoff_seconds
                    )
                # Do not expose upstream messages which may contain personal data.
                messages = {
                    401: "Skoda API key is invalid or expired",
                    403: "Skoda API key or operation is not authorized",
                    422: "Skoda operation is unsupported, disabled, or parameters were rejected",
                    429: "Skoda request limit reached",
                }
                raise BridgeError(
                    status if status < 500 else 502,
                    messages.get(status, "Skoda API request failed"),
                    retry,
                )
            if not raw:
                return {}
            try:
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError("Expected an object")
                return result
            except (ValueError, UnicodeDecodeError) as exc:
                self.failures += 1
                self.blocked_until[vin] = self.clock() + self.config.failure_backoff_seconds
                raise BridgeError(502, "Skoda returned an invalid response") from exc

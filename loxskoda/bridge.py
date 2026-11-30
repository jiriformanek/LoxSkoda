"""Cache, background polling, snapshots, and operational statistics."""

import asyncio
import logging
import time
from datetime import datetime, timezone

from .api import BridgeError, SkodaAPI
from .config import Config
from .mapping import map_vehicle
from .snapshots import SnapshotManager

LOG = logging.getLogger(__name__)


class Bridge:
    def __init__(self, config: Config, api=None, clock=time.monotonic):
        self.config = config
        self.clock = clock
        self.api = api or SkodaAPI(config, clock=clock)
        self.snapshots = SnapshotManager(config.snapshot_file)
        self.cache: dict[str, dict] = {}
        self.updated: dict[str, float] = {}
        # Python 3.9 binds locks to the current loop at construction time.
        # Construct them inside refresh, after uvicorn has started its loop.
        self.locks: dict[str, asyncio.Lock] = {}
        self.last_errors: dict[str, str] = {}
        self.snapshot_error = None
        self.snapshot_count = 0
        self.cache_hits = 0
        self.started = clock()
        self.next_poll = {vin: 0.0 for vin in config.vins}

    def check_vin(self, vin: str) -> None:
        if vin not in self.config.vins:
            raise BridgeError(404, "VIN is not configured in this bridge")

    async def save(self, data: dict) -> None:
        try:
            await asyncio.to_thread(self.snapshots.save_snapshot, data)
            self.snapshot_count += 1
            self.snapshot_error = None
        except Exception:
            self.snapshot_error = "Excel snapshot write failed; check file permissions and workbook"
            LOG.exception("Excel snapshot write failed")
            raise BridgeError(500, self.snapshot_error)

    async def refresh(self, vin: str, force=False) -> dict:
        self.check_vin(vin)
        lock = self.locks.setdefault(vin, asyncio.Lock())
        async with lock:
            if (
                not force
                and vin in self.cache
                and self.clock() - self.updated[vin] < self.config.cache_ttl_seconds
            ):
                self.cache_hits += 1
                return self.cached(vin)
            try:
                payload = await self.api.request(vin)
                vehicle = payload.get("vehicle")
                if not isinstance(vehicle, dict) or vehicle.get("vin") != vin:
                    raise BridgeError(502, "Skoda response has a missing or mismatched VIN")
                data = map_vehicle(vehicle)
                # Do not merge omitted fields with old observations or invent zero values.
                data["last_update"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                data["fetched_at"] = datetime.now(timezone.utc).isoformat()
                data["source_timestamps"] = {
                    key: part["carCapturedTimestamp"]
                    for key, part in vehicle.items()
                    if isinstance(part, dict) and part.get("carCapturedTimestamp")
                }
                data["api_errors"] = payload.get("errors", [])
                self.cache[vin] = data
                self.updated[vin] = self.clock()
                self.last_errors.pop(vin, None)
            except BridgeError as exc:
                self.last_errors[vin] = str(exc)
                if vin not in self.cache or force:
                    raise
                LOG.warning("Serving stale vehicle cache: %s", exc)
                return self.cached(vin)
            try:
                await self.save(data)
            except BridgeError:
                pass  # Excel failures remain visible in /stats; vehicle reads still work.
            return self.cached(vin)

    def cached(self, vin: str) -> dict:
        result = dict(self.cache[vin])
        age = max(0, int(self.clock() - self.updated[vin]))
        result.update(
            last_update_seconds=age,
            stale=bool(vin in self.last_errors or age >= self.config.cache_ttl_seconds),
        )
        if vin in self.last_errors:
            result["last_error"] = self.last_errors[vin]
        return result

    async def command(self, vin: str, method: str, suffix: str, body=None) -> dict:
        self.check_vin(vin)
        await self.api.request(vin, method, suffix, body)
        # Accepted commands do not prove the vehicle has reached the requested state.
        return {"ok": 1, "accepted": True}

    async def poll(self) -> None:
        while True:
            for vin in self.config.vins:
                if self.clock() < self.next_poll[vin]:
                    continue
                try:
                    await self.refresh(vin, force=True)
                except BridgeError as exc:
                    LOG.warning("Background poll failed: %s", exc)
                    self.next_poll[vin] = self.clock() + max(
                        self.config.poll_interval_seconds,
                        exc.retry_after or self.config.failure_backoff_seconds,
                    )
                except Exception:
                    LOG.exception("Unexpected polling error")
                    self.next_poll[vin] = self.clock() + self.config.failure_backoff_seconds
                else:
                    self.next_poll[vin] = self.clock() + self.config.poll_interval_seconds
            await asyncio.sleep(1)

    def stats(self) -> dict:
        return {
            "uptime_seconds": int(self.clock() - self.started),
            "api_requests": self.api.requests,
            "api_failures": self.api.failures,
            "cache_hits": self.cache_hits,
            "snapshots_written": self.snapshot_count,
            "snapshot_error": self.snapshot_error,
            "api_key_expires_at": self.api.api_key_expires_at,
            "poll_interval_seconds": self.config.poll_interval_seconds,
            "cache_ttl_seconds": self.config.cache_ttl_seconds,
            "vehicles": {
                vin: dict(
                    self.api.stats(vin),
                    cache_age_seconds=int(self.clock() - self.updated[vin])
                    if vin in self.updated
                    else None,
                    last_error=self.last_errors.get(vin),
                    api_errors=self.cache.get(vin, {}).get("api_errors", []),
                )
                for vin in self.config.vins
            },
        }

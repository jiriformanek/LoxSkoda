"""Legacy-compatible Loxone HTTP routes and new health/statistics endpoints."""

import asyncio
import hmac
import json
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import BridgeError
from .bridge import Bridge
from .config import Config
from .settings import public_settings, save_settings


def create_app(config: Optional[Config] = None, bridge: Optional[Bridge] = None, polling=True):
    @asynccontextmanager
    async def lifespan(app):
        app.state.config = config or Config.load()
        app.state.bridge = bridge or Bridge(app.state.config)
        task = asyncio.create_task(app.state.bridge.poll()) if polling else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    async def authorize(request: Request, x_bridge_token: Optional[str] = Header(default=None)):
        # The HTML contains no configuration; it lets users enter their token.
        if request.method == "GET" and request.url.path == "/settings":
            return
        expected = request.app.state.config.bridge_token
        if expected and not hmac.compare_digest(x_bridge_token or "", expected):
            raise BridgeError(401, "Invalid or missing X-Bridge-Token")

    app = FastAPI(
        title="LoxSkoda", version=__version__, lifespan=lifespan, dependencies=[Depends(authorize)]
    )

    def reply(request, value):
        # Original FastAPI routes returned json.dumps(dict), producing a JSON string.
        return json.dumps(value) if request.app.state.config.legacy_json_strings else value

    @app.exception_handler(BridgeError)
    async def bridge_error(request, exc):
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else {}
        return JSONResponse({"ok": 0, "error": str(exc)}, status_code=exc.status, headers=headers)

    @app.get("/")
    async def home(request: Request):
        return reply(request, {"version": __version__})

    @app.get("/health")
    async def health(request: Request):
        b = request.app.state.bridge
        stats = b.stats()
        ready = all(vin in b.cache and not b.cached(vin)["stale"] for vin in b.config.vins)
        return {
            "ok": 1,
            "ready": ready,
            "snapshot_error": stats["snapshot_error"],
            "demo": getattr(b.api.transport, "demo", False),
        }

    @app.get("/stats")
    async def stats(request: Request):
        return request.app.state.bridge.stats()

    @app.get("/settings", include_in_schema=False)
    async def settings_page():
        return FileResponse(
            Path(__file__).parent / "web" / "settings.html",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )

    @app.get("/settings/config")
    async def get_settings(request: Request):
        return JSONResponse(
            public_settings(request.app.state.config), headers={"Cache-Control": "no-store"}
        )

    @app.put("/settings/config")
    async def put_settings(request: Request):
        # Custom header and JSON prevent cross-site HTML forms from changing settings.
        if request.headers.get("x-loxskoda-settings") != "1":
            raise BridgeError(403, "Settings requests require X-LoxSkoda-Settings: 1")
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            raise BridgeError(403, "Cross-origin settings changes are not allowed")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise BridgeError(415, "Settings must be sent as application/json")
        if len(await request.body()) > 32768:
            raise BridgeError(413, "Settings payload is too large")
        try:
            changes = await request.json()
        except ValueError as exc:
            raise BridgeError(422, "Invalid settings JSON") from exc
        save_settings(request.app.state.config, changes)
        return {
            "ok": 1,
            "restart_required": True,
            "message": "Configuration saved. Restart LoxSkoda from DSM Package Center to apply changes.",
        }

    @app.get("/car_data/{vin}")
    async def car_data(request: Request, vin: str):
        return reply(request, await request.app.state.bridge.refresh(vin))

    @app.get("/car_refresh/{vin}")
    async def car_refresh(request: Request, vin: str):
        await request.app.state.bridge.refresh(vin, force=True)
        return reply(request, {"ok": 1})

    @app.get("/set_charging_limit/{vin}/{limit}")
    async def set_charging_limit(request: Request, vin: str, limit: int):
        if not 1 <= limit <= 100:
            raise BridgeError(422, "Charging limit must be between 1 and 100")
        result = await request.app.state.bridge.command(
            vin, "PUT", "/charging/limit", {"targetStateOfChargeInPercent": limit}
        )
        return reply(request, result)

    @app.get("/start_air_condition/{vin}/{temperature}")
    async def start_air_condition(request: Request, vin: str, temperature: float):
        if not 16 <= temperature <= 30:
            raise BridgeError(422, "Target temperature must be between 16 and 30 Celsius")
        result = await request.app.state.bridge.command(
            vin,
            "POST",
            "/air-conditioning/start",
            {"targetTemperature": {"value": temperature, "unit": "CELSIUS"}},
        )
        return reply(request, result)

    @app.get("/stop_air_condition/{vin}")
    async def stop_air_condition(request: Request, vin: str):
        return reply(
            request, await request.app.state.bridge.command(vin, "POST", "/air-conditioning/stop")
        )

    @app.get("/set_target_temperature/{vin}/{temperature}")
    async def set_target_temperature(request: Request, vin: str, temperature: float):
        request.app.state.bridge.check_vin(vin)
        raise BridgeError(
            501,
            "Public API has no standalone temperature setter; use /start_air_condition/{vin}/{temperature}",
        )

    @app.get("/start_charging/{vin}")
    async def start_charging(request: Request, vin: str):
        return reply(
            request, await request.app.state.bridge.command(vin, "POST", "/charging/start")
        )

    @app.get("/stop_charging/{vin}")
    async def stop_charging(request: Request, vin: str):
        return reply(request, await request.app.state.bridge.command(vin, "POST", "/charging/stop"))

    @app.get("/create_snapshot/{vin}")
    async def create_snapshot(request: Request, vin: str):
        b = request.app.state.bridge
        previous = b.snapshot_count
        data = await b.refresh(vin)
        if data["stale"]:
            raise BridgeError(503, "Cannot create a snapshot from stale cached data")
        if b.snapshot_count == previous:
            await b.save(data)
        return reply(request, {"ok": 1, "message": "Snapshot created successfully"})

    @app.get("/snapshots/{vin}")
    async def snapshots(request: Request, vin: str, limit: int = Query(100, ge=1, le=100000)):
        b = request.app.state.bridge
        b.check_vin(vin)
        rows = await asyncio.to_thread(b.snapshots.get_snapshots_for_vin, vin, limit)
        return reply(request, {"ok": 1, "snapshots": rows})

    @app.get("/latest_snapshot/{vin}")
    async def latest_snapshot(request: Request, vin: str):
        b = request.app.state.bridge
        b.check_vin(vin)
        row = await asyncio.to_thread(b.snapshots.get_latest_snapshot, vin)
        return reply(
            request,
            {"ok": 1, "snapshot": row}
            if row
            else {"ok": 0, "message": "No snapshots found for this VIN"},
        )

    @app.get("/mileage_timeseries/{vin}")
    async def mileage(request: Request, vin: str, limit: int = Query(10000, ge=1, le=100000)):
        b = request.app.state.bridge
        b.check_vin(vin)
        rows = await asyncio.to_thread(b.snapshots.get_snapshots_for_vin, vin, limit)
        keys = (
            "timestamp",
            "total_kilometers",
            "soc",
            "range",
            "charging_power",
            "heating_temperature",
            "outside_temperature",
        )
        return {
            "ok": 1,
            "timeseries": [{key: row.get(key) for key in keys} for row in reversed(rows)],
        }

    static = Path(__file__).resolve().parent.parent / "static"
    if static.is_dir():
        app.mount("/static", StaticFiles(directory=str(static)), name="static")
    return app

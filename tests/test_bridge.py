import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from loxskoda.api import BridgeError, SkodaAPI, Transport, header_seconds
from loxskoda.app import create_app
from loxskoda.bridge import Bridge
from loxskoda.config import Config
from loxskoda.mapping import map_vehicle
from loxskoda.snapshots import COLUMNS, SnapshotManager

VIN = "TMBJB9NY5RF999999"


def vehicle():
    return {
        "vehicle": {
            "vin": VIN,
            "charging": {
                "status": {
                    "state": "CHARGING",
                    "chargePowerInKw": 7.2,
                    "remainingTimeToFullyChargedInMinutes": 50,
                    "chargingRateInKilometersPerHour": 42,
                    "battery": {
                        "stateOfChargeInPercent": 60,
                        "remainingCruisingRangeInMeters": 240000,
                    },
                },
                "settings": {"targetStateOfChargeInPercent": 80},
            },
            "status": {
                "overall": {"doorsLocked": "YES", "doors": "CLOSED", "windows": "OPEN"},
                "carCapturedTimestamp": "2026-11-30T10:00:00Z",
            },
            "odometer": {"mileageInKm": 12345},
            "airConditioning": {
                "state": "HEATING",
                "targetTemperature": {"value": 22.5, "unit": "CELSIUS"},
            },
        },
        "errors": [],
    }


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.responses = []

    def request(self, method, path, body):
        self.calls.append((method, path, body))
        if self.responses:
            result = self.responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return (200, {}, json.dumps(vehicle()).encode()) if method == "GET" else (202, {}, b"")


@pytest.fixture
def setup(tmp_path):
    cfg = Config(api_key="secret", vins=[VIN], snapshot_file=str(tmp_path / "history.xlsx"))
    clock = [1000.0]
    transport = FakeTransport()
    api = SkodaAPI(cfg, transport, clock=lambda: clock[0])
    bridge = Bridge(cfg, api, clock=lambda: clock[0])
    return cfg, clock, transport, api, bridge


def run(awaitable):
    return asyncio.run(awaitable)


def test_legacy_fields():
    data = map_vehicle(vehicle()["vehicle"])
    assert data["soc"] == 60
    assert data["range"] == 240
    assert data["charging_state"] == 3
    assert data["doors_locked"] == 1
    assert data["doors_closed"] == 1
    assert data["windows_closed"] == 0
    assert data["heating"] == 1
    assert data["total_kilometers"] == 12345
    assert data["outside_temperature"] is None


@pytest.mark.parametrize(
    "state,expected",
    [
        ("READY_FOR_CHARGING", 0),
        ("CONNECT_CABLE", 1),
        ("CONSERVING", 2),
        ("CHARGING", 3),
        ("CHARGING_INTERRUPTED", 4),
        ("CHARGING_ERROR", 5),
        ("DISCHARGING", 6),
        ("FUTURE_STATE", None),
        (None, None),
    ],
)
def test_charging_state_codes(state, expected):
    assert (
        map_vehicle({"vin": VIN, "charging": {"status": {"state": state}}})["charging_state"]
        == expected
    )


def test_unknown_values_never_become_zero():
    data = map_vehicle(
        {"vin": VIN, "status": {"overall": {"windows": "UNSUPPORTED", "doorsLocked": "UNKNOWN"}}}
    )
    assert all(value is None for key, value in data.items() if key != "vin")


def test_fahrenheit():
    data = map_vehicle(
        {
            "vin": VIN,
            "airConditioning": {
                "state": "COOLING",
                "targetTemperature": {"value": 77, "unit": "FAHRENHEIT"},
            },
        }
    )
    assert data["heating_temperature"] == 25
    assert data["heating"] == 1


def test_cache_coalesces_concurrent_reads(setup):
    cfg, clock, transport, api, bridge = setup

    async def reads():
        return await asyncio.gather(*(bridge.refresh(VIN) for _ in range(10)))

    values = run(reads())
    assert len(transport.calls) == 1
    assert bridge.snapshot_count == 1
    assert all(row["soc"] == 60 for row in values)
    clock[0] += 301
    run(bridge.refresh(VIN))
    assert len(transport.calls) == 2
    assert len(bridge.snapshots.get_snapshots_for_vin(VIN)) == 2


def test_partial_response_replaces_previous_fields(setup):
    _, clock, transport, _, bridge = setup
    run(bridge.refresh(VIN))
    clock[0] += 301
    transport.responses.append(
        (
            200,
            {},
            json.dumps(
                {"vehicle": {"vin": VIN}, "errors": [{"type": "CHARGING_UNAVAILABLE"}]}
            ).encode(),
        )
    )
    data = run(bridge.refresh(VIN))
    assert data["soc"] is None
    assert data["api_errors"][0]["type"] == "CHARGING_UNAVAILABLE"
    assert not data["stale"]


def test_stale_fallback_and_forced_refresh_error(setup):
    _, clock, transport, _, bridge = setup
    run(bridge.refresh(VIN))
    clock[0] += 301
    transport.responses.append((503, {}, b""))
    data = run(bridge.refresh(VIN))
    assert data["stale"] and data["last_update_seconds"] == 301
    assert data["soc"] == 60
    with pytest.raises(BridgeError):
        run(bridge.refresh(VIN, force=True))
    assert bridge.snapshot_count == 1


def test_local_quota_reserves_commands(setup):
    cfg, clock, transport, api, _ = setup
    cfg.max_requests_per_hour = 3
    cfg.command_reserve = 1
    run(api.request(VIN))
    run(api.request(VIN))
    with pytest.raises(BridgeError) as error:
        run(api.request(VIN))
    assert error.value.status == 429
    run(api.request(VIN, "POST", "/charging/start"))
    with pytest.raises(BridgeError):
        run(api.request(VIN, "POST", "/charging/start"))
    assert len(transport.calls) == 3
    clock[0] += 3601
    run(api.request(VIN))
    assert len(transport.calls) == 4


def test_remote_quota_and_retry_after(setup):
    _, clock, transport, api, _ = setup
    transport.responses.append(
        (429, {"Retry-After": "120", "RateLimit-Remaining": "0", "RateLimit-Reset": "180"}, b"{}")
    )
    with pytest.raises(BridgeError) as error:
        run(api.request(VIN))
    assert error.value.retry_after == 120
    clock[0] += 121
    with pytest.raises(BridgeError):
        run(api.request(VIN, "POST", "/charging/start"))
    assert len(transport.calls) == 1
    clock[0] += 60
    run(api.request(VIN))
    assert len(transport.calls) == 2


def test_remote_command_reserve(setup):
    _, clock, transport, api, _ = setup
    transport.responses.append(
        (200, {"RateLimit-Remaining": "4", "RateLimit-Reset": "60"}, json.dumps(vehicle()).encode())
    )
    run(api.request(VIN))
    with pytest.raises(BridgeError):
        run(api.request(VIN))
    run(api.request(VIN, "POST", "/charging/start"))
    clock[0] += 61
    run(api.request(VIN))


@pytest.mark.parametrize("status", [401, 403, 422, 500])
def test_upstream_errors_are_not_success(setup, status):
    _, _, transport, api, _ = setup
    transport.responses.append((status, {}, b'{"detail":"sensitive value"}'))
    with pytest.raises(BridgeError) as error:
        run(api.request(VIN, "POST", "/charging/start"))
    assert "sensitive" not in str(error.value)
    assert len(transport.calls) == 1


def test_bad_json_backoff(setup):
    _, _, transport, api, _ = setup
    transport.responses.append((200, {}, b"not json"))
    with pytest.raises(BridgeError):
        run(api.request(VIN))
    with pytest.raises(BridgeError):
        run(api.request(VIN))
    assert len(transport.calls) == 1


def test_expiry_header_in_stats(setup):
    _, _, transport, _, bridge = setup
    transport.responses.append(
        (200, {"X-API-Key-Expires-At": "2027-01-01T00:00:00Z"}, json.dumps(vehicle()).encode())
    )
    run(bridge.refresh(VIN))
    assert bridge.stats()["api_key_expires_at"] == "2027-01-01T00:00:00Z"
    assert "secret" not in json.dumps(bridge.stats())


def test_legacy_http_contract_and_browser_docs(setup):
    cfg, _, transport, _, bridge = setup
    with TestClient(create_app(cfg, bridge, polling=False)) as client:
        assert client.get("/docs").status_code == 200
        assert "/car_data/{vin}" in client.get("/openapi.json").json()["paths"]
        assert isinstance(client.get("/").json(), str)
        data = json.loads(client.get("/car_data/" + VIN).json())
        assert data["charging_state"] == 3
        assert client.get("/stats").json()["api_requests"] == 1
        assert client.get("/health").json()["ready"]
        assert client.get("/set_charging_limit/" + VIN + "/80").status_code == 200
        assert transport.calls[-1] == (
            "PUT",
            "/" + VIN + "/charging/limit",
            {"targetStateOfChargeInPercent": 80},
        )
        client.get("/start_air_condition/" + VIN + "/22.5")
        assert transport.calls[-1][2] == {"targetTemperature": {"value": 22.5, "unit": "CELSIUS"}}
        assert client.get("/set_target_temperature/" + VIN + "/22").status_code == 501
        assert client.get("/car_data/OTHER").status_code == 404
        assert client.get("/set_charging_limit/" + VIN + "/101").status_code == 422
        assert client.get("/snapshots/" + VIN + "?limit=0").status_code == 422
        assert client.get("/mileage_timeseries/" + VIN).json()["timeseries"][0]["soc"] == 60
        assert client.get("/create_snapshot/" + VIN).status_code == 200
        assert bridge.snapshot_count == 2


def test_auth_and_normal_json(setup):
    cfg, _, transport, _, bridge = setup
    cfg.legacy_json_strings = False
    cfg.bridge_token = "local-token"
    with TestClient(create_app(cfg, bridge, polling=False)) as client:
        assert client.get("/car_data/" + VIN).status_code == 401
        assert not transport.calls
        response = client.get("/car_data/" + VIN, headers={"X-Bridge-Token": "local-token"})
        assert response.json()["soc"] == 60


def test_http_command_failure(setup):
    cfg, _, transport, _, bridge = setup
    transport.responses.append((422, {}, b"{}"))
    with TestClient(create_app(cfg, bridge, polling=False)) as client:
        response = client.get("/stop_air_condition/" + VIN)
        assert response.status_code == 422
        assert response.json()["ok"] == 0


def test_excel_latest_preserves_history_and_missing_values(tmp_path):
    path = tmp_path / "snapshots.xlsx"
    store = SnapshotManager(str(path))
    for timestamp, soc in [("old", 0), ("new", None)]:
        store.save_snapshot({"vin": VIN, "last_update": timestamp, "soc": soc})
    assert store.get_latest_snapshot(VIN)["timestamp"] == "new"
    assert store.get_latest_snapshot(VIN)["soc"] is None
    assert [row["timestamp"] for row in store.get_snapshots_for_vin(VIN)] == ["new", "old"]
    reloaded = SnapshotManager(str(path))
    assert len(reloaded.get_snapshots_for_vin(VIN)) == 2
    book = load_workbook(path)
    assert [cell.value for cell in book["Snapshots"][1]] == [header for header, _ in COLUMNS]
    book.close()


def test_corrupt_workbook_is_not_overwritten(tmp_path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"corrupt original")
    with pytest.raises(Exception):
        SnapshotManager(str(path)).save_snapshot({"vin": VIN, "last_update": "now"})
    assert path.read_bytes() == b"corrupt original"


def test_atomic_save_failure_preserves_workbook(tmp_path):
    path = tmp_path / "snapshots.xlsx"
    store = SnapshotManager(str(path))
    store.save_snapshot({"vin": VIN, "last_update": "old"})
    before = path.read_bytes()
    with patch("loxskoda.snapshots.os.replace", side_effect=PermissionError):
        with pytest.raises(PermissionError):
            store.save_snapshot({"vin": VIN, "last_update": "new"})
    assert path.read_bytes() == before
    assert len(list(tmp_path.iterdir())) == 1


def test_snapshot_failure_keeps_vehicle_available(setup):
    _, _, _, _, bridge = setup
    with patch.object(bridge.snapshots, "save_snapshot", side_effect=PermissionError):
        assert run(bridge.refresh(VIN))["soc"] == 60
    assert bridge.stats()["snapshot_error"]


def test_config_relative_paths_and_environment(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_key": "", "vins": [VIN.lower(), VIN]}))
    monkeypatch.setenv("SKODA_API_KEY", "from-env")
    cfg = Config.load(str(path))
    assert cfg.vins == [VIN]
    assert cfg.api_key == "from-env"
    assert Path(cfg.snapshot_file) == tmp_path / "data/car_snapshots.xlsx"
    assert "from-env" not in repr(cfg)


@pytest.mark.parametrize(
    "changes",
    [
        {"api_key": ""},
        {"vins": []},
        {"vins": ["bad"]},
        {"poll_interval_seconds": 0},
        {"cache_ttl_seconds": float("nan")},
        {"command_reserve": 20},
        {"port": 0},
        {"legacy_json_strings": "false"},
    ],
)
def test_invalid_config(changes):
    cfg = Config(**dict({"api_key": "test", "vins": [VIN]}, **changes))
    with pytest.raises(ValueError):
        cfg.validate()


def test_transport_uses_public_api_key_header(setup):
    cfg = setup[0]
    response = type(
        "Response",
        (),
        {
            "status": 202,
            "headers": {},
            "read": lambda s: b"",
            "__enter__": lambda s: s,
            "__exit__": lambda *args: None,
        },
    )()
    with patch("loxskoda.api.urlopen", return_value=response) as mocked:
        Transport(cfg).request(
            "PUT", "/" + VIN + "/charging/limit", {"targetStateOfChargeInPercent": 80}
        )
    request = mocked.call_args.args[0]
    assert request.get_header("X-api-key") == "secret"
    assert (
        request.full_url
        == "https://public.api.connect.skoda-auto.cz/api/v1/vehicles/" + VIN + "/charging/limit"
    )
    assert json.loads(request.data)["targetStateOfChargeInPercent"] == 80


def test_retry_after_http_date():
    assert header_seconds("Thu, 01 Jan 2000 00:00:00 GMT") == 0
    assert header_seconds("bad", 90) == 90


def test_background_poll_collects_without_loxone(setup):
    _, _, transport, _, bridge = setup

    async def cancel_after_iteration(*args):
        raise asyncio.CancelledError

    with patch("loxskoda.bridge.asyncio.sleep", side_effect=cancel_after_iteration):
        with pytest.raises(asyncio.CancelledError):
            run(bridge.poll())
    assert len(transport.calls) == 1
    assert bridge.cache[VIN]["soc"] == 60
    assert bridge.snapshot_count == 1


def test_demo_commands_are_local(setup):
    from loxskoda.demo import DEMO_VIN, DemoTransport

    cfg, _, _, _, _ = setup
    api = SkodaAPI(cfg, DemoTransport())
    bridge = Bridge(cfg, api)
    with TestClient(create_app(cfg, bridge, polling=False)) as client:
        assert client.get("/health").json()["demo"]
        client.get("/set_charging_limit/" + DEMO_VIN + "/90")
        client.get("/start_air_condition/" + DEMO_VIN + "/23.5")
        client.get("/car_refresh/" + DEMO_VIN)
        row = json.loads(client.get("/car_data/" + DEMO_VIN).json())
        assert row["charging_limit"] == 90
        assert row["heating_temperature"] == 23.5
        assert row["heating"] == 1

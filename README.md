# LoxSkoda

Python **3.9** bridge between the official [MySkoda Public API](https://public.api.connect.skoda-auto.cz/docs)
and Loxone. It replaces the old `myskoda` library and username/password login with an API key,
shares a per-vehicle cache between callers, polls in the background, and appends Excel history.

Source: [jiriformanek/LoxSkoda](https://github.com/jiriformanek/LoxSkoda).
The original project at `../myskoda` is left untouched. No credentials or existing vehicle history
are included in this repository. Contract checked against public API **1.2.0** on 2026-11-30.

## Quick start

Create an API key in the MySkoda mobile app, authorizing the desired vehicles. Copy
`config.example.json` to `config.json`, then enter the key and VIN(s).

```sh
python3.9 -m venv venv
SKIP_CYTHON=1 venv/bin/python -m pip install --no-binary=pydantic -r requirements.lock
venv/bin/python -m loxskoda --config config.json --check-config
venv/bin/python -m loxskoda --config config.json
```

On Windows, use `venv\Scripts\python.exe` and ordinary `pip install -r requirements.lock`.
There is no dependency on `myskoda`, MQTT, an account password, Docker, or Loxone for testing.

## Test from Chrome

Run the safe local sample without any credentials:

```sh
venv/bin/python -m loxskoda --demo
```

Open these URLs in Chrome:

- [Interactive REST API](http://127.0.0.1:8081/docs): expand an endpoint, select **Try it out**, fill its parameters, and **Execute**.
- [Sample vehicle data](http://127.0.0.1:8081/car_data/TMBJB9NY5RF999999).
- [Health](http://127.0.0.1:8081/health) and [statistics](http://127.0.0.1:8081/stats).
- [Original mileage chart](http://127.0.0.1:8081/static/mileage_chart.html).

The demo listens on loopback port 8081, returns regular JSON, stores only `data/demo_snapshots.xlsx`,
and simulates commands locally. Refresh `/car_refresh/TMBJB9NY5RF999999` after a demo command to
see its new state. It uses the same cache and quota logic as real mode.

In real mode use `http://NAS_ADDRESS:8080/docs` or `/car_data/YOUR_VIN`, `/health`, and `/stats`.
The successful legacy responses are JSON strings by default; Chrome will display escaped quotes.
Set `legacy_json_strings` to `false` for JSON objects if your Loxone parsing permits it.
The original mileage chart needs internet access to its Chart.js CDN dependencies.

## Configuration

Open **LoxSkoda** from the DSM main menu or Package Center's **Open** button to launch
the settings page. The launcher uses the configured service port when available; you can also
enter it manually. The NAS address can also be edited. Direct QuickConnect names that embed a
local IPv4 address default to that LAN address; custom-port access requires LAN or VPN connectivity.
From any browser, open `http://NAS_ADDRESS:PORT/settings` directly.
The package must be running and listening on a LAN interface.

The settings page can edit VINs, API key, polling/cache intervals, request limits, timeouts,
listen address/port, Excel path, log level, response format, and bridge authentication.
Existing secrets are never returned to the browser. Leave replacement password fields empty
to keep their values. If a bridge token is enabled, enter the **current bridge token** before
loading settings. Environment-managed credentials cannot be changed through the page.
Saving validates and atomically updates the existing configuration file; **restart the package
from DSM Package Center** to apply changes. Until restart, the old token and settings remain active.
If the port changes, use the new port after restarting. The UI does not create a replacement
configuration in demo mode.

The DSM shortcut is shown to DSM administrators; direct bridge access still uses the configured
bridge token, not DSM login. With an empty bridge token, network clients can read and modify
configuration. Use the same trusted-LAN access rules as the vehicle command API.

All paths in the configuration are relative to the **configuration file**, regardless of the
service working directory. Restart the service after editing configuration.

| Setting | Default | Meaning |
| --- | --- | --- |
| `api_key` | empty | Public API key from the MySkoda app; `SKODA_API_KEY` overrides it |
| `vins` | placeholder | Explicit list of permitted vehicle VINs; public API has no garage-list endpoint |
| `host`, `port` | `0.0.0.0`, `8080` | Listen on the NAS LAN interface and port |
| `poll_interval_seconds` | `300` | Background polling interval, separately for each VIN |
| `cache_ttl_seconds` | `300` | How long `/car_data` can reuse a successful fetch |
| `max_requests_per_hour` | `20` | Shared local rolling-hour ceiling per VIN for reads **and** commands |
| `command_reserve` | `4` | Keep this many local and reported remote requests available for commands |
| `request_timeout_seconds` | `30` | Timeout for one upstream request |
| `failure_backoff_seconds` | `60` | Delay after transport, authentication, and server failures |
| `snapshot_file` | `data/car_snapshots.xlsx` | Existing or new Excel workbook |
| `legacy_json_strings` | `true` | Preserve the old FastAPI `json.dumps()` response behavior |
| `bridge_token` | empty | Optional local `X-Bridge-Token` header; `LOXSKODA_BRIDGE_TOKEN` overrides it |
| `log_level` | `INFO` | Standard logging level |

The public API documents **20 requests/hour/VIN** at present. The server headers are authoritative.
The bridge observes `RateLimit-Remaining`, `RateLimit-Reset`, and `Retry-After`, including quotas
on failed responses. Raising the local limit does not raise Skoda's limit. Default polling uses
about 12 requests/hour/VIN, leaving room for commands and manual refreshes. A shorter cache TTL
allows frequent callers to consume the read budget sooner. Concurrent normal reads are coalesced;
`/car_refresh` forces a read but cannot bypass a quota or backoff. Commands are never retried
automatically. Local quotas and counters are in memory and reset on process restart; Skoda's quota
continues across restarts. Other integrations using the same vehicle also consume remote quota.

`X-API-Key-Expires-At` is available in `/stats`; renew keys in the mobile app before expiry.
Use **one process/worker** so the cache, rate limiter, and Excel lock are shared.
The service is intended for a trusted LAN. Legacy GET routes perform vehicle commands, so anyone
with access can use them. Restrict NAS access accordingly; set `bridge_token` if Loxone can send
the header. With a token, `/docs` still opens and each **Try it out** operation accepts the header.

## Loxone compatibility

All original routes are retained, using GET as before:

| Route | Behavior |
| --- | --- |
| `/` | Version |
| `/car_data/{vin}` | Cache read; fetch when expired; stale fallback on upstream failure |
| `/car_refresh/{vin}` | Forced fetch within the shared limits |
| `/set_charging_limit/{vin}/{limit}` | Public API PUT; 1..100, vehicle may require steps of 10 |
| `/start_air_condition/{vin}/{temperature}` | Public API POST with target Celsius, 16..30 |
| `/stop_air_condition/{vin}` | Public API POST |
| `/set_target_temperature/{vin}/{temperature}` | HTTP 501: no standalone equivalent in public API |
| `/create_snapshot/{vin}` | Save a fresh/cached observation; reject stale cache |
| `/snapshots/{vin}?limit=100` | Most recent rows first |
| `/latest_snapshot/{vin}` | Latest row, correcting the old oldest-row bug |
| `/mileage_timeseries/{vin}?limit=10000` | Most recent N rows, returned in chronological order |

New routes: `/start_charging/{vin}`, `/stop_charging/{vin}`, `/health`, `/stats`, `/docs`, `/openapi.json`.
`/mileage_timeseries`, `/health`, and `/stats` return ordinary objects, as documented in OpenAPI.
Command success includes `ok: 1` and `accepted: true`; this confirms acceptance, not completed vehicle action.
Wait for subsequent polling to observe the new state. Failures return a non-200 HTTP status and an
ordinary JSON object with `ok: 0` and `error`; rate limits include `Retry-After` when known.
Unlike the old bridge, rejected commands never return false success.

Existing car fields are preserved: `vin`, `last_update`, `soc`, `range`, `charging_state`,
`remaining_minutes`, `charging_limit`, `charging_power`, `charging_km_rate`, `doors_locked`,
`doors_closed`, `windows_closed`, `last_update_seconds`, `total_kilometers`, `heating`,
`heating_temperature`, `outside_temperature`.

`charging_state` codes: 0 ready, 1 connect cable, 2 conserving, 3 charging, 4 interrupted,
5 charging error, 6 discharging (new). Missing/unrecognized states are `null`.
Doors/windows/climate retain 0/1 when known. Active cooling and ventilation count as `heating: 1`
because the field represents the original climate-active indicator.
`outside_temperature` is always `null`: public API 1.2.0 does not expose it.
Other missing or unsupported values are also `null`, never manufactured zeros or previous values.
Loxone logic that depends on unavailable fields needs adjustment.

Additional data fields: `stale`, `last_error` on failed refreshes, `api_errors` for omitted API parts,
`fetched_at` (UTC), and `source_timestamps` (timestamps reported by the vehicle).
`last_update_seconds` measures age since the bridge fetched the response; a vehicle's source data
can be older. A successful partial fetch is not a complete vehicle observation; inspect `api_errors`.

## Excel migration

Stop the old and new services. Back up `car_snapshots.xlsx`, copy it to the desired destination,
and point `snapshot_file` at it. The 15 original `Snapshots` headers and column order are unchanged.
The old workbook is never copied into Git or overwritten automatically.

One snapshot is appended after each successful upstream fetch, even a partial one. Cached reads
do not append duplicate rows. Missing values are empty Excel cells. Manual snapshots may repeat
a recent cached observation and retain its original timestamp. Writes use a thread lock and
temporary-file replacement; a corrupt or incompatible workbook is never replaced with an empty
one. Write failures are logged and surfaced in `/stats` and `/health` while vehicle reads continue.
Do not run two bridge processes against the same workbook or edit it in Excel during writes.
For large logs, archive periodically: each append currently loads/saves the full workbook.

## Synology DSM: scripts

Install a Python 3.9 runtime on the NAS. Locate its executable; one common package path is
`/var/packages/Python3.9/target/usr/local/bin/python3.9`, but verify it on your NAS.
Copy/extract this repository to a staging directory and run as a dedicated service user:

```sh
chmod +x scripts/*.sh
PYTHON=/path/to/python3.9 sh scripts/deploy.sh /volume1/services/loxskoda
# Edit /volume1/services/loxskoda/config.json with your API key and VINs.
/volume1/services/loxskoda/scripts/service.sh start
/volume1/services/loxskoda/scripts/status.sh
/volume1/services/loxskoda/scripts/stats.sh --url http://127.0.0.1:8080
/volume1/services/loxskoda/scripts/service.sh log
/volume1/services/loxskoda/scripts/service.sh restart
/volume1/services/loxskoda/scripts/service.sh stop
```

The user must own the deployment directory and be able to write its configuration/data directory.
The setup script builds Pydantic v1 in pure Python, avoiding a native Rust or C dependency.
Internet access to PyPI is required unless an offline `wheels/` directory is supplied.

For a boot service, use **DSM Control Panel > Task Scheduler > Create > Triggered Task > User-defined script**,
select **Boot-up**, choose the service user, and enter the absolute `scripts/service.sh start` command.
For automatic recovery, add a scheduled task every minute running the absolute `scripts/watchdog.sh`
as the **same user**. Stop/disable the watchdog before intentionally stopping/upgrading the service.
Logs are at `data/loxskoda.log`; use NAS log rotation or archive them periodically.
`service.sh run` runs in the foreground for another supervisor. The old systemd unit is not
required for this installation method.

`LOXSKODA_CONFIG`, `LOXSKODA_PYTHON`, and `LOXSKODA_STATE_DIR` override paths in service scripts.
For token-protected statistics, set `LOXSKODA_BRIDGE_TOKEN` in the script's environment.

## Synology DSM: package

A **DSM 7 unsigned package** is included. It runs under a package account using
`conf/privilege`, following the [Synology package layout](https://help.synology.com/developer-guide/synology_package/introduction.html).
Build on any machine with Python:

```sh
python scripts/build_spk.py
```

Output: `dist/LoxSkoda-0.2.1.spk`. Install through **Package Center > Manual Install**.
This is a local package scaffold, not Synology-signed or tested on a physical NAS. Installation,
runtime paths, package-user filesystem permissions, start/stop, and upgrade must be verified
on the target DSM version before replacing the current service.

After installation and **before starting**:

1. For the first installation, edit `/var/packages/LoxSkoda/var/config.json`: API key and VIN(s).
   Once the service is running, further changes can be made from its DSM settings page.
2. Check `/var/packages/LoxSkoda/var/python.path`: installation detects `python3.9` and falls
   back to `/usr/local/bin/python3.9`. Set it to your actual Python 3.9 executable if needed.
3. Ensure these files are readable by the `LoxSkoda` package user; keep the API key private.
4. Start from Package Center. The first start creates a virtual environment and installs dependencies;
   online mode needs PyPI access. Check `var/data/setup.log` if initialization fails.

To upgrade an existing installation, back up `var/config.json` and the workbook, then select
the newer `.spk` using **Manual Install** without uninstalling the old package. Existing
configuration, Python path, and history are retained. The DSM main menu gains a LoxSkoda shortcut.
Startup validation errors are now captured in `var/data/loxskoda.log` as well.

Config, virtual environment, logs, and workbook live under the package's persistent `var` directory;
payload upgrades keep this directory. Back it up before upgrades or uninstalling. A runtime package
is **not** bundled or declared as a hard dependency because the Python provider/name/path varies.
An optional **pure Python** wheelhouse can be bundled with
`python scripts/build_spk.py --wheels /path/to/wheels`. Native/platform-specific wheels are rejected.
To reproduce the offline package using Python 3.9 on your build machine:

```sh
python3.9 -m pip install 'pip<26' wheel
python3.9 scripts/build_wheels.py
python3.9 scripts/build_spk.py --wheels dist/wheels
```

The locally delivered `.spk` was built with these offline wheels; Python 3.9 itself must still
be installed separately on the NAS. The default source-only build needs PyPI at first start.
Do not run the script deployment and DSM package simultaneously on the same port/workbook.

## Development

```sh
python3.9 -m venv .venv
.venv/bin/python -m pip install -e '.[test]'
.venv/bin/python -m pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

Tests mock the public API; they do not need credentials or send vehicle commands. CI runs Python 3.9,
lint, formatting, tests, shell syntax checks, and package creation. Dependency versions for deployment
are pinned in `requirements.lock`; test/development extras are declared in `pyproject.toml`.
The mileage chart is carried over from the original bridge; its original MIT notice is retained
in `LICENSE.original`.

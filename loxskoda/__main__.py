"""Run one service worker, sharing its cache and quota across all requests."""

import argparse
import logging

import uvicorn

from .app import create_app
from .api import SkodaAPI
from .bridge import Bridge
from .config import Config
from .demo import DEMO_VIN, DemoTransport


def main():
    parser = argparse.ArgumentParser(description="Skoda Public API to Loxone bridge")
    parser.add_argument("--config", default=None, help="JSON config path (default: config.json)")
    parser.add_argument(
        "--check-config", action="store_true", help="Validate config without API calls"
    )
    parser.add_argument(
        "--demo", action="store_true", help="Use a sample vehicle on localhost:8081; no Skoda calls"
    )
    args = parser.parse_args()
    cfg = (
        Config(
            api_key="demo",
            vins=[DEMO_VIN],
            host="127.0.0.1",
            port=8081,
            snapshot_file="data/demo_snapshots.xlsx",
            legacy_json_strings=False,
        )
        if args.demo
        else Config.load(args.config)
    )
    if args.check_config:
        print("Configuration valid")
        return
    logging.basicConfig(
        level=cfg.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    bridge = Bridge(cfg, SkodaAPI(cfg, DemoTransport())) if args.demo else None
    uvicorn.run(
        create_app(cfg, bridge),
        host=cfg.host,
        port=cfg.port,
        log_level=cfg.log_level.lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()

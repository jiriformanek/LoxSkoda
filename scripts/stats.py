"""Read service health/statistics without Loxone or additional Python dependencies."""

import argparse
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--health", action="store_true")
    args = parser.parse_args()
    headers = {}
    if os.environ.get("LOXSKODA_BRIDGE_TOKEN"):
        headers["X-Bridge-Token"] = os.environ["LOXSKODA_BRIDGE_TOKEN"]
    request = Request(
        args.url.rstrip("/") + ("/health" if args.health else "/stats"), headers=headers
    )
    try:
        with urlopen(request, timeout=10) as response:
            print(json.dumps(json.load(response), indent=2))
    except (HTTPError, URLError, TimeoutError) as exc:
        parser.exit(1, "Cannot read bridge status: " + str(exc) + "\n")


if __name__ == "__main__":
    main()

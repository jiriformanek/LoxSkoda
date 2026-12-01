"""Expose only the configured port to the DSM launcher; never copy credentials."""

import json
import sys
from pathlib import Path


def main():
    config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    port = config.get("port", 8080)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid bridge port")
    destination = Path(sys.argv[2]) / "connection.json"
    destination.write_text(json.dumps({"port": port}) + "\n", encoding="utf-8")
    destination.chmod(0o644)


if __name__ == "__main__":
    main()

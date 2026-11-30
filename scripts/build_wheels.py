"""Build the pure Python offline dependency wheelhouse for the DSM package."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/wheels")
    args = parser.parse_args()
    env = dict(os.environ, SKIP_CYTHON="1")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-binary=pydantic",
            "-r",
            str(ROOT / "requirements.lock"),
            "--wheel-dir",
            str(args.output),
        ],
        env=env,
        check=True,
    )


if __name__ == "__main__":
    main()

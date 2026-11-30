"""Build an unsigned DSM 7 package. Optional offline wheelhouse must be pure Python."""

import argparse
import io
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def add(archive, path, name):
    if path.is_dir():
        for child in sorted(path.iterdir()):
            if child.name != "__pycache__":
                add(archive, child, name + "/" + child.name)
        return
    raw = path.read_bytes()
    executable = path.suffix == ".sh" or (name.startswith("scripts/") and not path.suffix)
    if executable:
        raw = raw.replace(b"\r\n", b"\n")
    info = tarfile.TarInfo(name)
    info.mode = 0o755 if executable else 0o644
    info.size = len(raw)
    archive.addfile(info, io.BytesIO(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, help="Optional directory of py3-none-any wheels")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/LoxSkoda-0.1.0.spk")
    args = parser.parse_args()
    if args.wheels:
        wheels = list(args.wheels.glob("*.whl"))
        if not wheels:
            parser.error("The wheelhouse is empty")
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as zipped:
                if any(name.endswith((".so", ".pyd", ".dll")) for name in zipped.namelist()):
                    parser.error("noarch package requires pure Python wheels: " + wheel.name)
            if not wheel.name.endswith("-none-any.whl"):
                parser.error("Platform-specific wheel: " + wheel.name)
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as archive:
        for name in (
            "loxskoda",
            "static",
            "scripts",
            "config.example.json",
            "requirements.txt",
            "requirements.lock",
            "skoda_service.py",
            "README.md",
            "LICENSE.original",
        ):
            path = ROOT / name
            if path.exists():
                add(archive, path, name)
        if args.wheels:
            add(archive, args.wheels, "wheels")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(args.output, "w") as archive:
        add(archive, ROOT / "packaging/dsm/INFO", "INFO")
        add(archive, ROOT / "packaging/dsm/conf", "conf")
        add(archive, ROOT / "packaging/dsm/scripts", "scripts")
        raw = payload.getvalue()
        info = tarfile.TarInfo("package.tgz")
        info.size = len(raw)
        info.mode = 0o644
        archive.addfile(info, io.BytesIO(raw))
    print(args.output)


if __name__ == "__main__":
    main()

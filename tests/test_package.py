import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_dsm_package_layout_and_private_data_exclusion(tmp_path):
    output = tmp_path / "test.spk"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/build_spk.py"), "--output", str(output)], check=True
    )
    with tarfile.open(output) as package:
        names = package.getnames()
        assert "INFO" in names and "conf/privilege" in names
        for script in (
            "preinst",
            "postinst",
            "preuninst",
            "postuninst",
            "preupgrade",
            "postupgrade",
            "start-stop-status",
        ):
            member = package.getmember("scripts/" + script)
            assert member.mode == 0o755
            assert b"\r" not in package.extractfile(member).read()
        assert json.load(package.extractfile("conf/privilege"))["defaults"]["run-as"] == "package"
        with tarfile.open(
            fileobj=io.BytesIO(package.extractfile("package.tgz").read()), mode="r:gz"
        ) as payload:
            names = payload.getnames()
            assert "loxskoda/app.py" in names
            assert "requirements.lock" in names
            assert "static/mileage_chart.html" in names
            assert not any(name.endswith((".xlsx", ".pyc", ".log")) for name in names)
            assert "config.json" not in names
            assert payload.getmember("scripts/service.sh").mode == 0o755

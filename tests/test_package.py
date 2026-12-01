import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import urljoin

import pytest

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
            assert "loxskoda/web/settings.html" in names
            assert "ui/config" in names and "ui/index.html" in names
            ui = json.load(payload.extractfile("ui/config"))[".url"]["com.loxskoda.Settings"]
            assert (
                urljoin("https://nas.example:5001/", ui["url"])
                == "https://nas.example:5001/webman/3rdparty/LoxSkoda/index.html"
            )
            assert (
                urljoin("https://nas.example:5001/webman/index.cgi", ui["url"])
                == "https://nas.example:5001/webman/3rdparty/LoxSkoda/index.html"
            )
            assert "ui/launcher.js" in names
            assert not ui["allUsers"]
            assert payload.extractfile("ui/images/loxskoda_64.png").read().startswith(b"\x89PNG")
            assert "requirements.lock" in names
            assert "static/mileage_chart.html" in names
            assert not any(name.endswith((".xlsx", ".pyc", ".log")) for name in names)
            assert "config.json" not in names
            assert payload.getmember("scripts/service.sh").mode == 0o755


def test_dsm_launcher_exposes_only_port(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"api_key": "private-key", "vins": ["private-vin"], "port": 8082}))
    ui = tmp_path / "ui"
    ui.mkdir()
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/update_dsm_ui.py"), str(config), str(ui)], check=True
    )
    assert json.loads((ui / "connection.json").read_text()) == {"port": 8082}


@pytest.mark.skipif(os.name == "nt", reason="POSIX service lifecycle is exercised by Linux CI")
def test_startup_validation_error_is_logged(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"api_key": "", "vins": []}))
    state = tmp_path / "data"
    env = dict(
        os.environ,
        LOXSKODA_CONFIG=str(config),
        LOXSKODA_STATE_DIR=str(state),
        LOXSKODA_PYTHON=sys.executable,
    )
    env.pop("SKODA_API_KEY", None)
    result = subprocess.run(
        ["sh", str(ROOT / "scripts/service.sh"), "start"], env=env, capture_output=True
    )
    assert result.returncode != 0
    assert "Set api_key" in (state / "loxskoda.log").read_text()
    assert not (state / "start.lock").exists()

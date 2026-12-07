from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_active_render_manifest_matches_existing_disk_and_manual_deployment():
    services = yaml.safe_load((ROOT / "render.yaml").read_text())["services"]
    by_name = {service["name"]: service for service in services}
    paper = by_name["trendforge-core"]
    assert paper["plan"] == "starter"
    assert paper["disk"] == {"name": "disk", "mountPath": "/var/data", "sizeGB": 2}
    assert paper["numInstances"] == 1
    assert paper["autoDeployTrigger"] == "off"
    research = by_name["trendforge-research"]
    assert research["type"] == "pserv" and research["plan"] == "1c-2g"
    assert research["numInstances"] == 1 and research["disk"]["sizeGB"] == 2
    assert research["autoDeployTrigger"] == "off"


def test_opt_in_persistent_template_uses_paid_disk_and_sqlite_path():
    text = (ROOT / "deploy" / "render-persistent-disk.yaml").read_text(encoding="utf-8")
    assert "plan: 0.5c-512mb" in text
    assert "requirements-production.lock" in text
    assert "healthCheckPath: /livez" in text
    assert "DATABASE_PATH" in text
    assert "/var/data/trendforge.db" in text
    assert "TRENDFORGE_PERSISTENT_MOUNT" in text
    assert "value: /var/data" in text
    assert "mountPath: /var/data" in text
    assert "sizeGB: 1" in text
    assert "TRENDFORGE_ADMIN_API_KEY" in text
    assert "FUNDAMENTALS_BOOTSTRAP_SHA256" in text

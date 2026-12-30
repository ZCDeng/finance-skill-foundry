"""The local trial has isolated credentials and data, including on repeat starts and shutdown."""
import json
from pathlib import Path

from cryptography.fernet import Fernet
import pytest
import yaml

from deploy import start


def test_trial_keeps_private_configuration_and_reuses_existing_credentials(tmp_path):
    settings = tmp_path / "trial.json"
    first = start.provision(settings)
    assert first == start.provision(settings)
    assert settings.stat().st_mode & 0o077 == 0
    members = json.loads(first["FOUNDRY_ACCOUNTS"])
    assert {user["role"] for user in members.values()} == {"admin", "manager", "analyst", "viewer"}
    assert all(len(secret) >= 32 for secret in members)
    assert first["POSTGRES_PASSWORD"] != first["FOUNDRY_DB_PASSWORD"]
    Fernet(first["FOUNDRY_PROFILE_KEY"].encode())
    settings.chmod(0o644)
    with pytest.raises(SystemExit):
        start.provision(settings)


def test_stop_does_not_drop_volumes_or_inherit_external_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", "must-not-be-used")
    monkeypatch.setenv("FOUNDRY_DELIVERY_ENABLED", "1")
    monkeypatch.setattr(start.sys, "argv", ["start.py", "--team", "--stop"])
    calls = []
    monkeypatch.setattr(start.subprocess, "run", lambda command, **options: calls.append((command,options)))
    start.main()
    (command, options), = calls
    assert command[-1] == "down" and "-v" not in command and "--volumes" not in command
    assert "foundry-trial-team" in command
    assert not {"FOUNDRY_DELIVERY_ENABLED", "FOUNDRY_DATABASE_URL"} & options["env"].keys()
    assert "FOUNDRY_ACCOUNTS" in options["env"]


def test_deployment_has_one_external_ingress_and_no_render_network():
    files = Path(__file__).resolve().parents[1] / "deploy"
    config = yaml.safe_load((files / "compose.single.yml").read_text())
    services = config["services"]
    assert [k for k,v in services.items() if v.get("ports")] == ["web"]
    assert services["web"]["ports"][0].startswith("127.0.0.1:")
    assert services["render"]["network_mode"] == "none"
    assert services["api"]["environment"]["FOUNDRY_LOCAL"] == "0"

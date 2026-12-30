"""The local trial has isolated credentials and data, including on repeat starts and shutdown."""
import json
from pathlib import Path

from cryptography.fernet import Fernet
import pytest
import yaml

from deploy import start
from deploy.sandbox import verify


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


@pytest.mark.parametrize("apparmor", [True, False])
def test_worker_check_keeps_isolation_and_reports_start_failure(monkeypatch, apparmor):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        if "up" in command:
            raise verify.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(verify.subprocess, "run", run)
    monkeypatch.setattr(verify.sys, "argv", ["verify.py", *(["--apparmor"] if apparmor else [])])
    with pytest.raises(verify.subprocess.CalledProcessError):
        verify.main()
    (up, _), (logs, options), (down, _) = calls[1:]
    assert "deploy/compose.sandbox.yml" in up
    assert ("deploy/sandbox/apparmor.yml" in up) == apparmor
    assert logs[-3:] == ["logs", "--no-color", "script"] and not options["check"]
    assert down[-4:] == ["down", "--volumes", "--rmi", "local"]
    assert up[:4] == logs[:4] == down[:4]


def test_apparmor_overlay_only_selects_the_script_worker_profile():
    folder = Path(__file__).resolve().parents[1] / "deploy" / "sandbox"
    overlay = yaml.safe_load((folder / "apparmor.yml").read_text())
    assert overlay == {"services": {"script": {"security_opt": ["apparmor=fa-foundry-worker"]}}}
    assert "profile fa-foundry-worker " in (folder / "worker.apparmor").read_text()

"""Exercise the shipped Linux worker in a disposable, networkless Compose project."""
from pathlib import Path
import os
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def main():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "FOUNDRY_"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    subprocess.run([sys.executable, "deploy/sandbox/prepare.py"], cwd=ROOT, check=True)
    command = ["docker", "compose", "-p", "foundry-check-" + secrets.token_hex(6),
               "-f", "deploy/compose.single.yml", "-f", "deploy/compose.sandbox.yml", "-f", "deploy/sandbox/test.yml"]

    def compose(*args):
        subprocess.run([*command, *args], cwd=ROOT, env=env, check=True)

    try:
        compose("up", "--build", "--wait", "-d", "script")
        compose("run", "--build", "--rm", "--no-deps", "verify")
    finally:
        compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()

"""Exercise the shipped Linux worker in a disposable, networkless Compose project."""
import argparse
from pathlib import Path
import os
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apparmor", action="store_true", help="use the preloaded fa-foundry-worker profile")
    options = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "FOUNDRY_"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    subprocess.run([sys.executable, "deploy/sandbox/prepare.py"], cwd=ROOT, check=True)
    command = ["docker", "compose", "-p", "foundry-check-" + secrets.token_hex(6),
               "-f", "deploy/compose.single.yml", "-f", "deploy/compose.sandbox.yml", "-f", "deploy/sandbox/test.yml"]

    if options.apparmor:
        command.extend(["-f", "deploy/sandbox/apparmor.yml"])

    def compose(*args, check=True):
        subprocess.run([*command, *args], cwd=ROOT, env=env, check=check)

    try:
        compose("up", "--build", "--wait", "-d", "script")
        compose("run", "--build", "--rm", "--no-deps", "verify")
    except subprocess.CalledProcessError:
        # The worker runs its kernel self-test before exposing a socket.
        compose("logs", "--no-color", "script", check=False)
        raise
    finally:
        compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()

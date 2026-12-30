"""Start an isolated loopback evaluation instance, keeping credentials out of Git and terminal logs."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys


def provision(settings: Path):
    settings.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not settings.exists():
        accounts = {secrets.token_urlsafe(36): {"id": role, "workspace": "trial", "role": role}
                    for role in ("admin", "manager", "analyst", "viewer")}
        values = {"FOUNDRY_ACCOUNTS": json.dumps(accounts, separators=(",", ":")),
                  "FOUNDRY_TRANSFER_KEY": secrets.token_urlsafe(36),
                  "FOUNDRY_PROFILE_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                  "POSTGRES_PASSWORD": secrets.token_hex(24),
                  "FOUNDRY_DB_PASSWORD": secrets.token_hex(24)}
        with os.fdopen(os.open(settings, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w") as handle:
            json.dump(values, handle, indent=2)
    if settings.is_symlink() or settings.stat().st_mode & 0o077:
        raise SystemExit("请使用只有当前用户可读的本地配置文件")
    return json.loads(settings.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", action="store_true", help="use separate PostgreSQL and Redis volumes")
    parser.add_argument("--sandbox", action=argparse.BooleanOptionalAction,
                        help="start the isolated Linux script worker (default on for team)")
    parser.add_argument("--port", type=int, default=5273)
    parser.add_argument("--stop", action="store_true", help="stop containers without deleting volumes")
    parser.add_argument("--credential", choices=("admin","manager","analyst","viewer"),
                        help="show one trial login in your terminal")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("使用 1024 至 65535 的端口")
    root = Path(__file__).resolve().parent
    project = "foundry-trial-team" if args.team else "foundry-trial"
    settings = Path.home() / ".config" / "fa-foundry" / (project + ".json")
    config = provision(settings)
    if args.credential:
        if not sys.stdout.isatty():
            raise SystemExit("请在自己的交互式终端查看试用凭证")
        print(next(key for key, user in json.loads(config["FOUNDRY_ACCOUNTS"]).items()
                   if user["role"] == args.credential))
        return
    command = ["docker", "compose", "-p", project, "-f", str(root / "compose.single.yml")]
    if args.team:
        command += ["-f", str(root / "compose.team.yml")]
    if args.stop or (args.team if args.sandbox is None else args.sandbox):
        if not args.stop:
            subprocess.run([sys.executable, str(root / "sandbox/prepare.py")], check=True)
        command += ["-f", str(root / "compose.sandbox.yml")]
    command += ["down"] if args.stop else ["up", "-d", "--build", "--wait"]
    # Do not inherit production endpoints for a local trial.
    env = {k:v for k,v in os.environ.items() if not k.startswith("FOUNDRY_")}
    env.update(config, FOUNDRY_PORT=str(args.port), COMPOSE_DISABLE_ENV_FILE="1")
    subprocess.run(command, check=True, env=env)
    if not args.stop:
        print(f"本机入口 http://127.0.0.1:{args.port}")
        print("查看经理凭证  python3 deploy/start.py " + ("--team " if args.team else "") + "--credential manager")


if __name__ == "__main__":
    main()

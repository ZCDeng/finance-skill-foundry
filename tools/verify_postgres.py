"""Run a backend test shard against an isolated PostgreSQL database with RLS."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]


def run(selected, junit=None):
    # Each shard gets a new database. The admin password is passed to the
    # container only; the test process always uses the restricted application role.
    name = "foundry-pg-test-" + secrets.token_hex(6)
    env = {k: v for k, v in os.environ.items() if not k.startswith("FOUNDRY_")}
    password = secrets.token_hex(32)
    docker_env = {**env, "POSTGRES_PASSWORD": secrets.token_hex(32), "FOUNDRY_DB_PASSWORD": password}

    def docker(*args):
        return subprocess.check_output(["docker", *args], cwd=ROOT, text=True, env=docker_env).strip()

    docker("run", "-d", "--rm", "--name", name, "-e", "POSTGRES_DB=foundry", "-e", "POSTGRES_PASSWORD",
           "-e", "FOUNDRY_DB_PASSWORD", "-p", "127.0.0.1::5432", "-v", f"{ROOT}/migrations:/migrations:ro",
           "-v", f"{ROOT}/deploy/init-db.sh:/docker-entrypoint-initdb.d/001-foundry.sh:ro", "postgres:17-alpine")
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                docker("exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "foundry")
                break
            except subprocess.CalledProcessError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
        port = int(docker("port", name, "5432/tcp").rsplit(":", 1)[1])
        url = f"postgresql://foundry_app:{password}@127.0.0.1:{port}/foundry"
        env.update(FOUNDRY_DATABASE_URL=url, FOUNDRY_TEST_DATABASE_URL=url)
        with TemporaryDirectory(prefix="foundry-pg-test-") as tmp:
            # Native pytest temporary directories now form the same hierarchy
            # as production: workspaces/<case>/var. Explicit file-only roots
            # and tests of historical storage still exercise the file backend.
            cmd = [sys.executable, "-m", "pytest", "-q", "-rfEs", "--durations=12", "--tb=short",
                   "--basetemp", str(Path(tmp) / "workspaces"), "-o", f"cache_dir={tmp}/cache"]
            if junit:
                cmd.append("--junitxml=" + str(junit))
            status = subprocess.run([*cmd, *selected], cwd=ROOT, env=env).returncode
        stats = docker("exec", name, "psql", "-U", "postgres", "-d", "foundry", "-Atc",
                       """SELECT json_build_object('workspaces',count(distinct workspace),
                           'records',count(*),'tasks',count(*) FILTER(WHERE collection='tasks'),
                           'runs',count(*) FILTER(WHERE collection='runs')) FROM foundry_records""")
        print(json.dumps(json.loads(stats)), flush=True)
        return status
    finally:
        docker("stop", name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--junit", type=Path)
    parser.add_argument("tests", nargs="*")
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards:
        parser.error("shard index must be between 0 and shards - 1")
    if args.junit and args.junit.exists():
        parser.error("use a new report path")
    suite = args.tests or sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests").rglob("test_*.py")
                                 if p.name != "test_app.py")
    selected = suite[args.shard::args.shards]
    if not selected:
        parser.error("empty test shard")
    return run(selected, args.junit.resolve() if args.junit else None)


if __name__ == "__main__":
    sys.exit(main())

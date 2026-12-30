"""Run two disposable Web/API pairs against one synthetic PostgreSQL + Redis workspace."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools.verify_web import verify  # noqa: E402


@contextmanager
def cluster(folder):
    project = "foundry-collab-" + secrets.token_hex(5)
    names = {"admin": "wu", "manager": "lin", "analyst": "mei", "viewer": "chen"}
    keys = {role: secrets.token_urlsafe(32) for role in names}
    accounts = {keys[role]: dict(id=user, role=role, workspace="demo") for role, user in names.items()}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "FOUNDRY_"))}
    env.update(COMPOSE_DISABLE_ENV_FILE="1", POSTGRES_PASSWORD=secrets.token_hex(24),
               FOUNDRY_DB_PASSWORD=secrets.token_hex(24), FOUNDRY_ACCOUNTS=json.dumps(accounts),
               FOUNDRY_TRANSFER_KEY=secrets.token_hex(32))
    base = ["docker", "compose", "-p", project]
    files = ["-f", "deploy/compose.single.yml", "-f", "deploy/compose.team.yml"]
    config = json.loads(subprocess.check_output([*base, *files, "config", "--format", "json"], env=env, cwd=ROOT))
    services = config["services"]
    nginx = folder / "peer.conf"
    nginx.write_text((ROOT / "deploy/web.conf").read_text().replace("http://api:8000", "http://peer:8000"))
    for name in ("api", "web", "render"):
        services[name]["image"] = project + "-" + name
    services["web"]["ports"] = ["127.0.0.1::8080"]
    services["peer"] = {k: v for k, v in services["api"].items() if k != "build"}
    services["second"] = dict(image=services["web"]["image"], ports=["127.0.0.1::8080"],
                              depends_on={"peer": {"condition": "service_healthy"}},
                              volumes=[str(nginx) + ":/etc/nginx/conf.d/default.conf:ro"])

    def compose(*args, capture=False):
        return subprocess.run([*base, "-f", "-", *args], cwd=ROOT, env=env, input=json.dumps(config),
                              text=True, stdout=subprocess.PIPE if capture else sys.stderr, check=True).stdout

    try:
        compose("build", "api", "web", "render")
        # Docker assigns a different ephemeral port after stop/start. Keep
        # the browser's origin stable through the simulated outage.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            services["second"]["ports"] = [f"127.0.0.1:{listener.getsockname()[1]}:8080"]
        compose("up", "--wait", "-d", "--no-build")
        urls = ["http://" + compose("port", service, "8080", capture=True).strip() for service in ("web", "second")]
        assert all(url.startswith("http://127.0.0.1:") for url in urls)
        verify(urls[0], keys["manager"])
        yield urls, keys, compose
    finally:
        compose("down", "--volumes", "--remove-orphans")
        for image in ("api", "web", "render"):
            subprocess.run(["docker", "image", "rm", project + "-" + image], stdout=subprocess.DEVNULL, check=False)


def session(stack, origin, credential):
    client = stack.enter_context(httpx.Client(base_url=origin, timeout=60, trust_env=False))
    data = client.get("/api/session", headers={"Authorization": "Bearer " + credential}).raise_for_status().json()
    client.headers["X-CSRF-Token"] = data["csrfToken"]
    return client


def verify_stream(client, peer, tid):
    def receive(response):
        frames = []
        number = None
        for line in response.raise_for_status().iter_lines():
            if line.startswith("id:"):
                number = int(line[3:])
            elif line.startswith("data:"):
                payload = json.loads(line[5:])
                assert payload["sessionId"] == sid and number is not None
                frames.append((number, payload["event"]["type"]))
                if frames[-1][1] == "end":
                    return frames
        raise AssertionError("stream ended before the turn")

    sid = client.post("/api/bridge/agentResume", json={"args": [tid]}).raise_for_status().json()["sessionId"]
    path = "/api/children?sessionId=" + sid
    # Subscribe via the second API and send via the first. This viewer query
    # uses only approved figures and never calls a model or external provider.
    with client.stream("GET", peer + path) as response:
        response.raise_for_status()
        started = time.monotonic()
        turn = {"text": "查询已认可的看板", "requestId": secrets.token_hex(8)}
        client.post("/api/bridge/agentSend", json={"args": [sid, turn]}).raise_for_status()
        live = receive(response)
        elapsed = round((time.monotonic() - started) * 1000)
    assert [kind for _, kind in live] == ["start", "user", "text", "end"]
    assert [n for n, _ in live] == sorted({n for n, _ in live})
    with client.stream("GET", path, headers={"Last-Event-ID": str(live[1][0])}) as response:
        assert receive(response) == live[2:]
    return {"viewer_turn_ms": elapsed, "frames": len(live), "resumed_frames": 2}


def run(urls, keys, compose, stack):
    manager = session(stack, urls[0], keys["manager"])
    analyst = session(stack, urls[1], keys["analyst"])
    admin = session(stack, urls[0], keys["admin"])
    assert manager.get(urls[1] + "/api/session").raise_for_status().json()["csrfToken"] == manager.headers["X-CSRF-Token"]
    tid = next(t["id"] for t in manager.get("/api/tasks").raise_for_status().json() if t.get("sample") == "reference")
    base = "/api/tasks/" + tid
    stream = verify_stream(session(stack, urls[0], keys["viewer"]), urls[1], tid)
    cards = base + "/cards"
    board = manager.get(cards).raise_for_status().json()
    first, second = board["cards"][:2]
    assert first["state"] == second["state"] == "accepted"

    def modify(client, **data):
        return client.post(cards, json=data).raise_for_status().json()

    def draft(card):
        return {k: card[k] for k in ("title", "kind", "select", "run_id", "template")}

    for item in (first, second):
        board = modify(manager, action="remove", card_id=item["id"], version=board["versions"][item["id"]])
    board = modify(analyst, action="pin", card=draft(first))
    target = board["cards"][-1]["id"]
    approve = dict(action="accept", card_id=target, version=board["versions"][target])
    assert analyst.post(cards, json=approve).status_code == 403
    with ThreadPoolExecutor(max_workers=2) as pool:
        accepted = pool.submit(modify, manager, **approve)
        pinned = pool.submit(modify, analyst, action="pin", card=draft(second))
        accepted.result()
        pinned.result()
    assert manager.post(cards, json=approve).status_code == 409
    board = analyst.get(cards).raise_for_status().json()
    a, b = board["cards"][-2:]
    assert a["accepted"]["by"] == "lin" and b["state"] == "pinned" and b["proposed_by"] == "mei"
    board = modify(manager, action="accept", card_id=b["id"], version=board["versions"][b["id"]])
    board = modify(manager, action="order", order=[c["id"] for c in board["cards"][-2:] + board["cards"][:-2]],
                   version=board["id"])
    private = analyst.post(base + "/threads", json={"shared": False}).raise_for_status().json()
    assert all(t["sessionId"] != private["sessionId"] for t in manager.get(base + "/threads").raise_for_status().json())

    def reorder():
        nonlocal board
        ids = [c["id"] for c in board["cards"]]
        ids[0], ids[1] = ids[1], ids[0]
        board = modify(manager, action="order", order=ids, version=board["id"])
        return board["cards"][0]["title"]

    pw = stack.enter_context(sync_playwright())
    browser = pw.chromium.launch()
    stack.callback(browser.close)
    pages, errors, streams = {}, [], {"viewer": 0, "analyst": 0}

    def observe(response, role):
        route = response.url.split("?")[0]
        if route.endswith("/events") and response.ok:
            streams[role] += 1
        if response.status >= 400 and not (route.endswith("/session") and response.status == 401):
            errors.append((role, route.rsplit("/", 1)[-1], response.status))

    for role in ("analyst", "viewer"):
        page = pages[role] = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda exc: errors.append(str(exc)[:120]))
        page.on("response", lambda r, role=role: observe(r, role))
        page.goto(urls[1] + "/w/demo/p/2026-08/reports?version=0")
        page.locator("#credential").fill(keys[role])
        page.locator("button[type=submit]").click()
        page.locator(".dashboard-card__title").first.wait_for(timeout=45000)
        expected = [c["title"] for c in board["cards"] if role == "analyst" or c["state"] == "accepted"]
        assert page.locator(".dashboard-card__title").all_text_contents() == expected
    assert min(streams.values()) == 1

    def visible(title):
        for page in pages.values():
            page.wait_for_function("name => document.querySelector('.dashboard-card__title')?.textContent === name",
                                   arg=title, timeout=15000)

    times = []
    for _ in range(20):
        started = time.monotonic()
        visible(reorder())
        times.append(round((time.monotonic() - started) * 1000))
    assert not errors, errors
    previous = streams.copy()
    compose("stop", "-t", "1", "second")
    offline_change = reorder()
    started = time.monotonic()
    compose("start", "second")
    assert "http://" + compose("port", "second", "8080", capture=True).strip() == urls[1]
    visible(offline_change)
    recovered = round((time.monotonic() - started) * 1000)
    assert all(streams[role] > previous[role] for role in pages), streams
    admin.post("/api/admin/members/mei", json={"role": "viewer", "organizations": ["上海"]}).raise_for_status()
    assert analyst.get("/api/tasks").status_code == 401
    reorder()
    pages["analyst"].locator("#credential").wait_for(timeout=20000)
    assert pages["analyst"].locator(".dashboard-card__title").count() == 0
    audit = manager.get("/api/admin/audit").raise_for_status().json()
    assert audit["chain"] and {"lin", "mei", "wu"} <= {r["user_id"] for r in audit["rows"]}
    return {"replicas": 2, "chat": stream, "clients": list(pages), "samples_ms": times,
            "p95_ms": sorted(times)[math.ceil(.95 * len(times)) - 1], "reconnect_ms": recovered,
            "subscriptions": streams, "different_cards_committed": True, "stale_write": 409,
            "unauthorized_approval": 403, "revoked_session": 401, "private_thread_isolated": True,
            "audit_verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("provide a new output path")
    with tempfile.TemporaryDirectory() as directory, cluster(Path(directory)) as setup, ExitStack() as stack:
        evidence = run(*setup, stack)
    report = json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with args.output.open("x") as f:
            f.write(report)
    print(report)
    return int(evidence["p95_ms"] > 1000)


if __name__ == "__main__":
    raise SystemExit(main())

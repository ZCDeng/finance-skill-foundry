"""Serve real TestClient responses to the WebApp test without a network listener."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))
from test_period_view import approve_card, create_workspace, ok, sign, statement


with TemporaryDirectory() as root:
    workspace = create_workspace(Path(root))
    users, _ = workspace
    client = users["viewer"]
    urls = ["/api/period-results", "/api/tasks", "/api/session"]
    for revenue in (100, 180):
        w, finance, run = statement(workspace, revenue)
        label = "营业利润" + ("初稿" if revenue == 100 else "调整后")
        approve_card(finance, run, label)
        report = sign(finance, run, label)
        urls.extend(f"/api/period-results/{w['id']}/{suffix}" for suffix in ("view", "publications", "basis"))
        urls.append(f"/api/tasks/{w['task_id']}/reports/{report['id']}/published")
    print(json.dumps({url: ok(client.get(url)) for url in urls}))

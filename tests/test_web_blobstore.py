import hashlib
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from foundry.analysis import AnalysisStore
from foundry.analysis_jobs import JobStore
from foundry.context import resolve_context
from foundry.runner import runner_capabilities
from foundry.task import TaskStore
from web_helpers import call, client, create


def signed(c, method, name):
    response = c.post("/api/blobs/presign", params={"method": method, "name": name})
    assert response.status_code == 200, response.text
    return response.json()["url"]


def test_presigned_workspace_upload_permissions_expiry_and_download(tmp_path, monkeypatch):
    c = client(tmp_path)
    url = signed(c, "PUT", "应收.csv")
    assert c.put(url, content=b"").status_code == 422
    assert c.get(url).status_code == 403
    assert c.put(url + "&name=other.csv", content=b"a").status_code == 403
    assert c.put(url, content="业主姓名,电话\n甲,123".encode()).status_code == 422
    source = b"item,amount\na,10.20\n"
    response = c.put(url, content=source)
    assert response.status_code == 200, response.text
    handle = response.json()
    assert handle["sha256"] == hashlib.sha256(source).hexdigest()
    tid = create(c)
    assert call(c, "analysisAddFiles", tid, [handle["path"]]).status_code == 200
    assert c.post("/api/blobs/presign", params={"method": "PUT", "name": "../x"}).status_code == 422
    export = call(c, "templatesExport").json()
    get = signed(c, "GET", export["path"])
    assert c.get(get).content.startswith(b"PK")
    expires = int(parse_qs(urlsplit(get).query)["expires"][0])
    monkeypatch.setattr(time, "time", lambda: expires)
    assert c.get(get).status_code == 403


@pytest.mark.skipif(not runner_capabilities()["available"], reason="requires actual sandbox")
def test_aging_job_to_archived_signed_download(tmp_path):
    c = client(tmp_path)
    task = TaskStore(tmp_path).get(create(c))
    path = tmp_path / "ledger.csv"
    path.write_text("due,amount\n2026-08-21,12.50\n2026-07-31,3.25\n")
    data = AnalysisStore(task).add_dataset(path, name="到期日")
    task.record_session("parent", role="analysis")
    ctx = resolve_context(tmp_path, session_id="parent")
    code = """
from datetime import date
from decimal import Decimal
import json, os
from pathlib import Path
rows = json.loads((Path(os.environ["FOUNDRY_INPUTS"])/"ar.json").read_text())["rows"]
amount = sum(Decimal(row["amount"]) for row in rows
             if (date(2026, 8, 31)-date.fromisoformat(row["due"])).days > 30)
Path("aging.csv").write_text(f"over30\\n{amount:.2f}\\n")
"""
    jobs = JobStore(task)
    row = jobs.create(ctx, "script", {"code": code, "bindings": {"ar": data["id"]}, "result_file": "aging.csv"})
    deadline = time.monotonic() + 20
    while row["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.05)
        row = jobs.refresh(row["id"])
    assert row["status"] == "completed", row
    run = row["result"]["run_id"]
    output = call(c, "analysisOpenOutput", task.id, run, "aging.csv")
    assert output.status_code == 200, output.text
    response = c.get(signed(c, "GET", output.json()["path"]))
    assert response.content == b"over30\n3.25\n"

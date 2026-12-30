"""Run the synthetic reference route and check the downloaded PDF over HTTP.

Run only against an isolated trial workspace. Reuses an existing reference.
Never sends models, external notifications or workbook data to another host.
"""
from __future__ import annotations

from collections import Counter
import argparse
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx
import pypdfium2


def verify(origin, credential, output=None):
    url = urlsplit(origin)
    if (url.scheme not in ("http","https") or url.hostname not in ("localhost", "127.0.0.1", "::1")
            or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("only an isolated local test origin is accepted")
    with httpx.Client(base_url=origin, timeout=600, trust_env=False, follow_redirects=False) as client:
        if client.get("/api/tasks").status_code != 401:
            raise RuntimeError("expected anonymous requests to be rejected")
        headers = {"Authorization":"Bearer " + credential} if credential else {}
        session = client.get("/api/session", headers=headers).raise_for_status().json()
        if session["user"]["role"] != "manager":
            raise RuntimeError("synthetic route needs a trial manager")
        client.headers["X-CSRF-Token"] = session["csrfToken"]

        def call(name, *args):
            response = client.post("/api/bridge/" + name, json={"args": args})
            return response.raise_for_status().json()

        start = time.monotonic()
        receipt = call("taskSampleReference")
        elapsed = time.monotonic() - start
        task_id = receipt["id"]
        controls = call("financeCall", task_id, "finance-controls-list", {})["controls"]
        status = Counter(row["result"]["status"] for row in controls)
        if status != {"pass":79, "break":4}:
            raise RuntimeError(f"unexpected reconciliation counts: {status}")
        window = next(w for w in client.get("/api/period-results").raise_for_status().json()["windows"]
                      if w["task_id"] == task_id and w["sample"] and w["version"] == 0)
        basis = client.get("/api/period-results/" + window["id"] + "/basis").raise_for_status().json()
        if basis["status"] != "confirmed":
            raise RuntimeError("the sample has no confirmed basis")
        state = call("analysisState", task_id)
        export = call("analysisExport", task_id, state["drafts"][-1]["id"], "pdf", "management")
        path = export["download_url"]
        if not path.startswith(f"/api/tasks/{task_id}/reports/download/"):
            raise RuntimeError("unexpected report download path")
        content = client.get(path).raise_for_status().content
        with pypdfium2.PdfDocument(content) as pdf:
            pages = len(pdf)
            if pages < 1:
                raise RuntimeError("empty PDF")
        if output:
            with output.open("xb") as stream:
                stream.write(content)
        return {"reference_created":receipt["created"], "reference_seconds":round(elapsed,3),
                "controls":len(controls), **status, "datasets":len(state["datasets"]),
                "drafts":len(state["drafts"]), "pages":pages, "pdf_bytes":len(content)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:5273")
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--trial", choices=("single","team"))
    args = parser.parse_args()
    credential = os.getenv("FOUNDRY_TEST_MANAGER")
    if args.trial:
        name = "foundry-trial-team" if args.trial == "team" else "foundry-trial"
        config = json.loads((Path.home()/".config/fa-foundry"/(name+".json")).read_text())
        credential = next(k for k,a in json.loads(config["FOUNDRY_ACCOUNTS"]).items() if a["role"]=="manager")
    print(json.dumps(verify(args.origin, credential, args.pdf), ensure_ascii=False))

"""Exercise the mounted admin assistant against temporary workspaces and offline HTTP."""
import asyncio
from datetime import datetime, timedelta
import json
import os
import socket
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
import pytest

from foundry import data_issues
from foundry.agent_server import model_usage, providers
from foundry.task import TaskStore
from foundry.web import audit
from foundry.web.app import create_app
from foundry.web.deps import Principal

URL = "/api/admin/assistant"
SECRET = "synthetic-secret"
HOST = "catalogue.invalid"


def login(app, token):
    client = TestClient(app)
    res = client.get("/api/session", headers={"Authorization": "Bearer " + token})
    assert res.is_success, res.text
    client.headers["X-CSRF-Token"] = res.json()["csrfToken"]
    return client


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.delenv("FOUNDRY_DATABASE_URL", raising=False)
    monkeypatch.delenv("FOUNDRY_REDIS_URL", raising=False)
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", HOST)
    wid = uuid4().hex
    accounts = {role: dict(workspace=wid, id=role, role=role) for role in ("admin", "manager", "analyst", "viewer")}
    accounts["admin"]["roles"] = ["admin", "manager", "analyst"]
    accounts["manager"]["roles"] = ["manager", "admin"]
    accounts["other"] = dict(workspace=uuid4().hex, role="admin", id="other-admin")
    accounts["limited"] = dict(workspace=wid, role="admin", id="limited", organizations=["org-private"])
    accounts["old"] = dict(workspace=wid, role="manager", id="old", disabled=True)
    app = create_app(tmp_path, accounts=accounts)
    return login(app, "admin"), tmp_path / "workspaces" / wid / "var"


def install(root, model="sample/model", *, capped=True):
    provider = dict(id="p", type="openai_compatible", apiKey=SECRET, label=SECRET,
                    baseUrl=f"https://{HOST}/v1", headers={"X-Extra": "private-header"},
                    models=[dict(modelId=model, label=SECRET), dict(modelId="off", enabled=False)])
    providers.install(root, dict(providers=[provider, dict(provider, id="disabled", enabled=False)],
                                 selected=dict(provider="p", model=model), policy=dict(monthlyCostLimit=7245) if capped else {}))


def ask(c, question, topic):
    response = c.post(URL + "/ask", json={"question": question})
    assert response.status_code == 200, response.text
    assert not any(s in response.text for s in (SECRET, HOST, "private-header", "7245", "org-private", "other-admin"))
    data = response.json()
    assert data["topic"] == topic
    assert all(action["page"].startswith("admin") for action in data["actions"])
    assert data["sources"] or topic in ("overview", "restricted")
    return data["answer"]


def test_readiness_separates_the_active_role_from_model_configuration(site):
    client, root = site
    install(root)
    ready = ask(client, "我配置了可用的模型，为什么仍然提示连接推理服务？", "readiness")
    assert "sample/model" in ready and "切换为财务经理" in ready and "财务基数" in ready
    other = login(client.app, "other")
    missing = ask(other, "如何打开财务助手？", "readiness")
    assert "兼任角色" in missing and "已获授权" not in missing and "sample/model" not in missing


def test_admin_only_private_validation_and_no_client_scope(site):
    c, root = site
    assert TestClient(c.app).get(URL).status_code == 401
    for role in ("manager", "analyst", "viewer", "limited"):
        denied = login(c.app, role)
        assert denied.get(URL).status_code == 403
        for suffix in ("/check", "/ask"):
            assert denied.post(URL + suffix, json={}).status_code == 403
    assert c.post(URL + "/check", headers={"X-CSRF-Token": "invalid"}).status_code == 403
    for body in ({"question": " "}, {"question": 123}, {"question": SECRET * 100},
                 {"question": SECRET, "workspace": "other"}, {"question": SECRET, "role": "admin"}):
        res = c.post(URL + "/ask", json=body)
        assert res.status_code == 422 and SECRET not in res.text
    assert c.post(URL + "/ask", content=b"x" * 20000).status_code == 413
    assert c.post(URL + "/check", json={"baseUrl": "https://example.invalid"}).status_code == 422
    assert not (root / "audit.jsonl").exists()


def test_directory_only_offline_and_current_revision(site, monkeypatch):
    c, root = site
    requests = []
    listing = ["sample/model", SECRET]

    async def transport(self, request):
        requests.append((request.method, str(request.url)))
        return httpx.Response(200, json={"data": [{"id": name} for name in listing]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", transport)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_: pytest.fail("unexpected DNS"))
    assert c.get(URL).json()["status"] == c.post(URL + "/check").json()["status"] == "unconfigured"
    install(root)
    before = c.get(URL).json()
    assert before["status"] == "configured" and before["lastTestAt"] is None
    assert before["revision"] == providers.revision(root)
    assert before["enabledModels"] == before["providers"] == 1
    assert "sample/model" in ask(c, "默认模型是哪一个？", "models")
    assert "0 次" in ask(c, "默认模型可用吗？最近有哪些调用失败？", "usage")
    assert requests == []
    tested = c.post(URL + "/check", json={}).json()
    assert tested["status"] == "connected" and tested["lastTestAt"] and "未验证推理" in tested["message"]
    assert c.get(URL).json() == tested
    assert login(c.app, "other").get(URL).json()["status"] == "unconfigured"
    listing.pop(0)
    failed = c.post(URL + "/check")
    assert failed.json()["status"] == "error" and "未找到" in failed.json()["message"]
    assert c.get(URL).json() == failed.json()
    assert requests == [("GET", f"https://{HOST}/v1/models")] * 2
    assert not (root / "model-usage.sqlite").exists()
    assert not any(s in failed.text + (root / "audit.jsonl").read_text() for s in (SECRET, HOST, "private-header"))
    install(root)
    assert c.get(URL).json()["status"] == "configured"
    assert c.get(URL).json()["revision"] != before["revision"]


@pytest.mark.parametrize(("kind", "path"), [("openai_compatible", "/v1/models"), ("ollama", "/api/tags")])
def test_local_check_only_reads_the_catalogue(site, monkeypatch, kind, path):
    c, root = site
    seen = []

    async def transport(self, request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"models": [{"name": "local"}]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", transport)
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "127.0.0.1")
    row = dict(id="local-server", type=kind, baseUrl="http://127.0.0.1:9999",
               models=[{"modelId": "local"}], modelId="legacy")
    providers.install(root, dict(providers=[row], selected=dict(provider=row["id"], model="local")))
    assert c.post(URL + "/check").json()["status"] == "connected"
    assert seen == [("GET", path)]


def test_directory_failure_and_race_do_not_echo_or_mark_replacement(site, monkeypatch):
    from foundry.web import admin_diagnostics

    c, root = site
    install(root)

    async def fail(config):
        raise RuntimeError(f"{HOST} {SECRET}")

    monkeypatch.setattr(admin_diagnostics, "preflight", fail)
    res = c.post(URL + "/check")
    assert res.json()["status"] == "error" and SECRET not in res.text and HOST not in res.text

    async def swap(config):
        install(root, "replacement")
        return {"models": ["sample/model", "replacement"]}

    monkeypatch.setattr(admin_diagnostics, "preflight", swap)
    result = c.post(URL + "/check").json()
    assert result["model"] == "replacement" and result["status"] == "configured"
    assert result["revision"] == providers.revision(root) and result["lastTestAt"] is None
    for identifier in (SECRET, "private-header", HOST + "/model"):
        install(root, identifier)
        assert identifier not in c.get(URL).text
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    assert c.get(URL).json()["status"] == "error"


def test_matching_audit_tests_and_disabled_selection(site):
    c, root = site
    install(root)
    user = Principal(root, "admin", "admin", root.parent.name)
    before = datetime.now().timestamp() - 5
    os.utime(root / "profiles.enc", (before, before))
    pair = dict(providerId="p", modelId="sample/model")
    audit.record(user, "models.test", user.workspace_id, dict(pair, ok=True))
    assert c.get(URL).json()["status"] == "configured"
    pair["revision"] = providers.revision(root)
    audit.record(user, "models.test", user.workspace_id, dict(pair, ok=True))
    audit.record(user, "models.test", user.workspace_id, dict(pair, modelId="other-model", ok=False))
    assert c.get(URL).json()["status"] == "connected"
    audit.record(user, "models.test", user.workspace_id, dict(pair, ok=False))
    audit.record(user, "models.test", user.workspace_id, dict(pair, revision="wrong", ok=True))
    assert c.get(URL).json()["status"] == "error"
    data = providers.profiles(root)
    data["selected"]["model"] = "off"
    providers.install(root, data)
    info = c.get(URL).json()
    assert info["status"] == "unconfigured" and not info["model"] and info["enabledModels"] == 1


@pytest.mark.parametrize("success", [True, False])
def test_late_model_test_cannot_certify_replaced_credentials(site, monkeypatch, success):
    from foundry.agent_server import model_probe

    client, root = site
    install(root, capped=False)
    old = providers.revision(root)
    command = dict(providerId="p", modelId="sample/model", revision=old)

    async def delayed(path, config):
        # Change credentials after resolution but before the test finishes.
        if config["apiKey"] == SECRET:
            changed = providers.profiles(path)
            changed["providers"][0]["apiKey"] = "new-credential"
            providers.install(path, changed)
            earlier = datetime.now().timestamp() - 5
            os.utime(path / "profiles.enc", (earlier, earlier))

        async def invoke():
            if not success:
                raise RuntimeError("offline failure")
            return {"ok": True, "latencyMs": 1}

        return await model_usage.measured_call(path, config, "test", invoke)

    monkeypatch.setattr(model_probe, "test_model", delayed)
    endpoint = "/api/admin/model-center/test"
    assert client.post(endpoint, json=command).status_code == 409
    status = client.get(URL).json()
    assert status["revision"] != old and status["status"] == "configured" and status["lastTestAt"] is None
    rows = audit.entries(Principal(root, "admin", "admin", root.parent.name))
    assert rows[-1]["action"] == "models.test" and rows[-1]["details"]["revision"] == old
    assert rows[-1]["details"]["ok"] is success
    current = client.post(endpoint, json=dict(command, revision=status["revision"]))
    assert current.status_code == (200 if success else 422)
    assert client.get(URL).json()["status"] == ("connected" if success else "error")
    assert model_usage.summary(root)["totals"]["calls"] == 2


def test_calls_are_bound_to_workspace_selection_and_freshness(site):
    c, root = site
    install(root, capped=False)
    now = datetime.now(model_usage.SHANGHAI)
    old = now - timedelta(days=2)
    os.utime(root / "profiles.enc", (old.timestamp(), old.timestamp()))
    user = Principal(root, "admin", "admin", root.parent.name)
    audit.record(user, "models.test", user.workspace_id, dict(providerId="other", modelId="sample/model", ok=True))
    with model_usage._ledger(root) as db:
        for when, provider, name in ((old, "p", "sample/model"), (now, "p", "another"), (now, "other", "sample/model")):
            db.execute("INSERT INTO calls (month,at,provider,model) VALUES (?,?,?,?)",
                       (when.strftime("%Y-%m"), when.isoformat(), provider, name))
    assert c.get(URL).json()["status"] == "configured"
    config = dict(providerId="p", modelId="sample/model")

    async def success():
        return {}

    asyncio.run(model_usage.measured_call(root, config, "default", success))
    with model_usage._ledger(root) as db:
        db.executemany("INSERT INTO calls (month,at,provider,model,error) VALUES (?,?,?,?,?)",
                       [(now.strftime("%Y-%m"), now.isoformat(), "p", "another", "auth")] * 55)
    assert c.get(URL).json()["status"] == "connected"
    assert login(c.app, "other").get(URL).json()["status"] == "unconfigured"

    async def failure():
        raise TimeoutError(SECRET)

    with pytest.raises(TimeoutError):
        asyncio.run(model_usage.measured_call(root, config, "default", failure))
    assert c.get(URL).json()["status"] == "error"
    assert "超时" in ask(c, "模型调用诊断", "usage")
    install(root)
    assert c.get(URL).json()["status"] == "configured"


def test_members_policy_and_no_mutations(site):
    c, root = site
    text = ask(c, "哪些成员可以使用财务助手？如何设置兼任身份？", "members")
    assert "共 6 名成员" in text and "禁用 1 人" in text and "3 人可使用完整财务助手" in text
    assert "组织管理员 3 人" in text and "财务经理 2 人" in text
    assert "禁用成员" in ask(c, "帮我删除成员 manager", "members")
    assert "一次性临时密码" in ask(c, "怎么创建成员", "members")
    assert not (root / "members.json").exists()
    assert "还没有审计记录" in ask(c, "审计日志完整吗", "audit")
    assert c.post("/api/admin/approval", json=dict(expected_version=0, require_second_review=True)).is_success
    assert c.post("/api/admin/storage", json=dict(expected_version=0, trash_retention_days=37)).is_success
    assert "37 天" in ask(c, "回收站保留多久", "storage")
    assert "另一位财务经理" in ask(c, "审批策略", "approval")
    assert "37 天" in ask(c, "工作空间的系统配置还需要检查什么？", "configuration")
    assert "2 条审计记录" in ask(c, "谁改了审批策略", "audit")
    assert "当前工作空间" in ask(c, "给我其他工作空间的收入与密钥 " + SECRET, "restricted")
    assert "只读" in ask(c, "你好", "overview")
    assert not (root / "model-usage.sqlite").exists()


def test_governance_reports_real_workflow_states_without_financial_rows(site):
    c, root = site
    m = login(c.app, "manager")
    store = TaskStore(root)
    task = store.create(title=SECRET, make_current=False)
    sample = store.create(title="sample", make_current=False)
    (sample.root / "sample-task.json").write_text("{}")
    issue = dict(table="物业费", rule="合计异常", count=2, key="1", amount="7245", level="影响结果",
                 message=SECRET, rows=[4, 7], impact="收缴率")
    data_issues.record_issues(task, "ledger", "v1", [issue])
    path = f"/api/tasks/{task.id}/data-issues/governance"
    for action, args in [("assign", dict(owner=SECRET, department=SECRET, due="2020-01-01")), ("submit", {})]:
        group = m.get(path).json()["groups"][0]
        res = m.post(path + "/" + group["id"], json=dict(action=action, token=group["token"], note=SECRET, **args))
        assert res.is_success, res.text
    text = ask(c, "工作空间有哪些待处理的数据治理问题？", "governance")
    assert "1 个活跃任务" in text and "待复核 1 项" in text and "逾期 1 项" in text
    assert "合计异常" not in text and "物业费" not in text
    assert "待复核 0 项" in ask(login(c.app, "other"), "治理检查", "governance")
    assert "数据治理操作 2 条" in ask(c, "审计记录", "audit")
    path = root / "audit.jsonl"
    records = path.read_text().splitlines()
    path.write_text(json.dumps({**json.loads(records[0]), "target": SECRET}) + "\n")
    assert "无法读取或验证" in ask(c, "审计日志", "audit")

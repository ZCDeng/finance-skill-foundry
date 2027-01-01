"""Exercise the admin APIs with real encrypted storage and synthetic, offline transports."""
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from foundry.agent_server import models, providers
from foundry.errors import FoundryError
from foundry.web import audit
from foundry.web.app import create_app
from foundry.web.deps import Principal
from foundry.web.routes import model_center

URL = "/api/admin/model-center"
SECRET = "synthetic-private-credential"
PROVIDER = dict(label="兼容服务", type="openai_compatible", baseUrl="https://example.invalid/v1",
                authMode="api_key", enabled=True)
MODEL = dict(modelId="vendor/model:1", label="测试模型", contextWindow=8192, supportsThinking=True,
             enabled=True, reasoningEffort="high", capabilities=["文本", "推理"], inputPrice=2, outputPrice=5)


def login(app, name="admin"):
    client = TestClient(app)
    res = client.get("/api/session", headers={"Authorization": "Bearer " + name})
    client.headers["X-CSRF-Token"] = res.json()["csrfToken"]
    return client


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "example.invalid,other.invalid")
    workspace = uuid4().hex
    accounts = {r: dict(workspace=workspace, role=r, id=r) for r in ("admin", "manager", "analyst", "viewer")}
    accounts["second"] = dict(workspace=uuid4().hex, role="admin", id="admin")
    app = create_app(tmp_path, accounts=accounts)
    return login(app), tmp_path / "workspaces" / workspace / "var"


def save(client, before, action, **payload):
    res = client.post(URL, json=dict(revision=before["revision"], action=action, **payload))
    assert res.status_code == 200, res.text
    assert SECRET not in res.text
    assert res.json()["revision"] != before["revision"]
    assert client.get(URL).json() == res.json()
    return res.json()


def registered(client):
    first = client.get(URL).json()
    data = save(client, first, "saveProvider", provider=dict(PROVIDER, apiKey=SECRET))
    return data, data["providers"][0]["id"]


def test_permissions_and_encrypted_key_readiness(site, monkeypatch):
    client, root = site
    for role in ("manager", "analyst", "viewer"):
        denied = login(client.app, role)
        for suffix in ("", "/usage"):
            assert denied.get(URL + suffix).status_code == 403
        for suffix in ("", "/test", "/discover"):
            res = denied.post(URL + suffix, content=SECRET)
            assert res.status_code == 403 and SECRET not in res.text
    assert client.post(URL, headers={"X-CSRF-Token": "bad"}, json={}).status_code == 403
    for bad in ("", "invalid-key"):
        monkeypatch.setenv("FOUNDRY_PROFILE_KEY", bad)
        first = client.get(URL).json()
        assert first["keyStoreReady"] is False
        res = client.post(URL, json=dict(action="saveProvider", provider=dict(PROVIDER, apiKey=SECRET),
                                         revision=first["revision"]))
        assert res.status_code == 422 and SECRET not in res.text
        assert not (root / "profiles.enc").exists()
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    data, _ = registered(client)
    assert data["keyStoreReady"] is True and data["providers"][0]["hasKey"] is True
    assert login(client.app, "second").get(URL).json()["providers"] == []
    encrypted = (root / "profiles.enc").read_bytes()
    assert SECRET.encode() not in encrypted and b"example.invalid" not in encrypted
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    assert client.get(URL).status_code == 422
    res = client.post(URL, json=dict(action="savePolicy", selected=None, policy={}, revision=data["revision"]))
    assert res.status_code == 422 and (root / "profiles.enc").read_bytes() == encrypted


def test_private_validation_and_destination_checks(site, caplog, monkeypatch):
    client, root = site
    rev = client.get(URL).json()["revision"]
    provider = dict(PROVIDER, apiKey=SECRET)
    def reject(**changes):
        response = client.post(URL, json=dict(action="saveProvider", revision=rev, provider={**provider, **changes}))
        assert response.status_code == 422 and isinstance(response.json()["detail"], str)
        assert SECRET not in response.text
    for field in (dict(id="unknown"), dict(id=None), dict(type="gemini"), dict(enabled=1), dict(label=" "),
                  dict(apiKey=None), dict(apiKey=SECRET + "\n"), dict(authMode="none"),
                  dict(headers={"x-token": SECRET}), dict(apiKey={"key": SECRET}), dict(label=SECRET)):
        reject(**field)
    for bad in ("", "http://127.0.0.1", "https://[::1]", "https://[oops", "https://example.invalid:65536",
                f"https://{SECRET}@example.invalid", f"https://example.invalid?key={SECRET}",
                "https://example.invalid#key", "file:///etc", "https://example.invalid\\@host",
                "https://example.invalid/v1/" + SECRET, "https://example.invalid/\n"):
        reject(baseUrl=bad)
    monkeypatch.setattr(providers.socket, "getaddrinfo", lambda *_: [(0, 0, 0, "", (ip, 443))
                                                                    for ip in ("8.8.8.8", "10.0.0.1")])
    reject(baseUrl="https://mixed.invalid")
    for route in (URL, URL + "/discover", URL + "/test", "/api/admin/models"):
        for content in (b'{"apiKey":"' + SECRET.encode(), json.dumps({"apiKey": SECRET}).encode()):
            res = client.post(route, content=content, headers={"Content-Type": "application/json"})
            assert res.status_code == 422 and SECRET not in res.text
    assert SECRET not in caplog.text and not (root / "profiles.enc").exists()


def test_legacy_projection_and_credentials_bound_to_service(site):
    client, root = site
    header = "synthetic-private-header"
    old = dict(id="legacy", type="gemini", apiKey=SECRET, baseUrl=PROVIDER["baseUrl"],
               headers={"x-tenant": header}, compat={"maxTokens": 99, "apiKey": SECRET},
               models=[dict(modelId="old", contextWindow=512, headers={"apiKey": SECRET},
                            baseUrl="https://other.invalid", apiKey=header)])
    providers.install(root, {"providers": [old], "selected": {"provider": "legacy", "model": "old", "apiKey": SECRET}})
    first = client.get(URL).json()
    row = first["providers"][0]
    assert row["authMode"] == "api_key" and row["enabled"] and row["models"][0]["enabled"]
    assert row["models"][0]["inputPrice"] is None and first["policy"]["analysis"] is None
    assert first["selected"] == {"provider": "legacy", "model": "old"}
    assert providers.resolve(root)["apiKey"] == SECRET
    assert providers.resolve(root)["baseUrl"] == PROVIDER["baseUrl"]
    for surface in (first, client.get("/api/admin").json(), providers.public(root)):
        assert SECRET not in json.dumps(surface) and header not in json.dumps(surface)
    edit = dict(PROVIDER, type="gemini", id="legacy", label="更新名称")
    data = save(client, first, "saveProvider", provider=edit)
    assert providers.resolve(root)["headers"] == old["headers"]
    for changes in (dict(baseUrl="https://other.invalid"), dict(type="openai")):
        res = client.post(URL, json=dict(action="saveProvider", provider={**edit, **changes}, revision=data["revision"]))
        assert res.status_code == 422 and "密钥" in res.text
    rotated = dict(edit, type="openai", baseUrl="https://other.invalid")
    data = save(client, data, "saveProvider", provider=dict(rotated, apiKey="new-synthetic"))
    assert providers.resolve(root)["apiKey"] == "new-synthetic"
    assert "headers" not in providers.resolve(root)
    assert SECRET not in json.dumps(providers.profiles(root))
    data = save(client, data, "saveProvider", provider=dict(rotated, authMode="none"))
    assert not data["providers"][0]["hasKey"] and "apiKey" not in providers.resolve(root)
    assert client.post(URL, json=dict(revision=data["revision"], action="saveProvider", provider=rotated)).status_code == 422
    rows = audit.entries(Principal(root, "admin", "admin", root.parent.name))
    assert audit.verify(rows) and len(rows) == 3
    assert not any(text in json.dumps(rows) for text in (SECRET, header, "new-synthetic", "example.invalid"))


def test_model_edits_references_disabled_and_old_default(site):
    client, root = site
    data, pid = registered(client)
    choice = dict(provider=pid, model=MODEL["modelId"])
    data = save(client, data, "saveModel", providerId=pid, model=MODEL)
    assert data["providers"][0]["models"] == [MODEL]
    edited = dict(MODEL, label="调整价格", inputPrice=0, outputPrice=None)
    data = save(client, data, "saveModel", providerId=pid, model=edited)
    assert data["providers"][0]["models"] == [edited]
    assert providers.resolve(root, pid, choice["model"])["inputPrice"] == 0
    off = dict(edited, enabled=False)
    disable = dict(PROVIDER, id=pid, enabled=False)
    def rejected(action, **changes):
        response = client.post(URL, json=dict(action=action, revision=data["revision"], **changes))
        assert response.status_code == 422 and isinstance(response.json()["detail"], str)
        assert client.get(URL).json() == data
    for route in ("selected", "analysis", "draft", "fallback"):
        policy = dict(monthlyTokenLimit=10000, monthlyCostLimit=.8)
        if route != "selected":
            policy[route] = choice
        data = save(client, data, "savePolicy", selected=choice if route == "selected" else None, policy=policy)
        rejected("deleteProvider", providerId=pid)
        rejected("saveProvider", provider=disable)
        rejected("deleteModel", providerId=pid, modelId=choice["model"])
        rejected("saveModel", providerId=pid, model=off)
    data = save(client, data, "savePolicy", selected=None, policy={})
    data = save(client, data, "saveModel", providerId=pid, model=off)
    assert providers.public(root)["providers"][0]["models"] == []
    def disabled():
        rejected("savePolicy", selected=choice, policy={})
        rejected("savePolicy", selected=None, policy=dict(fallback=choice))
        with pytest.raises(FoundryError, match="停用"):
            providers.resolve(root, pid, choice["model"])
        assert client.post("/api/admin/models", json=dict(choice, expected_selection=None)).status_code == 422
        assert client.post(URL + "/test", json=dict(revision=data["revision"], providerId=pid,
                                                       modelId=choice["model"])).status_code == 422
    disabled()
    data = save(client, data, "saveModel", providerId=pid, model=edited)
    data = save(client, data, "saveProvider", provider=disable)
    assert providers.public(root)["providers"] == []
    disabled()
    data = save(client, data, "deleteModel", providerId=pid, modelId=choice["model"])
    assert save(client, data, "deleteProvider", providerId=pid)["providers"] == []


def test_write_race_and_stale_test_and_discovery(site):
    client, root = site
    data, pid = registered(client)
    other = login(client.app)
    def add(api):
        return api.post(URL, json=dict(action="saveModel", revision=data["revision"], model=MODEL, providerId=pid))
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(add, (client, other)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    revision = client.get(URL).json()["revision"]
    choice = dict(provider=pid, model=MODEL["modelId"])
    assert client.post("/api/admin/models", json=dict(choice, expected_selection=None)).status_code == 200
    assert providers.profiles(root)["selected"] == choice
    current = dict(providerId=pid, revision=revision)
    assert other.post(URL + "/discover", json=current).status_code == 409
    assert other.post(URL + "/test", json=dict(current, modelId=choice["model"])).status_code == 409
    assert other.post(URL, json=dict(current, action="deleteProvider")).status_code == 409


def test_parameters_and_untrusted_model_fields(site):
    client, root = site
    data, pid = registered(client)
    for changes in (dict(inputPrice=-1), dict(outputPrice="1"), dict(contextWindow=True), dict(modelId="../bad"),
                    dict(contextWindow=0), dict(reasoningEffort="x"), dict(capabilities=[1]), dict(apiKey=SECRET),
                    dict(baseUrl="https://other.invalid"), dict(headers={"key": SECRET}), dict(modelId=SECRET)):
        res = client.post(URL, json=dict(revision=data["revision"], action="saveModel", providerId=pid,
                                         model={**MODEL, **changes}))
        assert res.status_code == 422 and SECRET not in res.text
    for policy in (dict(monthlyTokenLimit=1.5), dict(monthlyCostLimit=0), dict(monthlyCostLimit=-1),
                   dict(analysis=dict(provider=pid, model="unknown"))):
        res = client.post(URL, json=dict(revision=data["revision"], action="savePolicy", selected=None, policy=policy))
        assert res.status_code == 422
    for kind in ("openai", "anthropic", "deepseek", "openai_compatible", "polystrata_local", "dashscope"):
        providers.install(root, {"providers": [dict(PROVIDER, type=kind, id=pid, apiKey=SECRET, models=[])]})
        res = client.post(URL, json=dict(revision=client.get(URL).json()["revision"], action="saveModel",
                                         providerId=pid, model=MODEL))
        if kind == "dashscope":
            assert res.status_code == 422 and "具体模型" in res.text
        else:
            assert res.status_code == 200 and providers.resolve(root, pid, MODEL["modelId"])["reasoningEffort"] == "high"


def test_discovery_test_call_and_usage_no_credential_echo(site, monkeypatch, caplog):
    client, root = site
    data, pid = registered(client)
    discovery = dict(revision=data["revision"], providerId=pid)
    async def discover(config):
        assert config["models"] == [] and "modelId" not in config and config["apiKey"] == SECRET
        return {"models": [MODEL["modelId"], SECRET, "bad name", "../bad", MODEL["modelId"]], "error": SECRET}
    monkeypatch.setattr(model_center, "preflight", discover)
    res = client.post(URL + "/discover", json=discovery)
    assert res.status_code == 200 and res.json()["models"] == [MODEL["modelId"]]
    assert res.json()["latencyMs"] >= 0 and SECRET not in res.text
    async def error(config):
        raise RuntimeError(SECRET)
    monkeypatch.setattr(model_center, "preflight", error)
    res = client.post(URL + "/discover", json=discovery)
    assert res.status_code == 422 and SECRET not in res.text
    data = save(client, data, "saveModel", model=MODEL, providerId=pid)
    command = dict(providerId=pid, revision=data["revision"], modelId=MODEL["modelId"])
    class Adapter:
        client_kwargs = {}
        fail = False

        async def __call__(self, messages):
            if self.fail:
                raise RuntimeError(SECRET)
            return SimpleNamespace(content=[SimpleNamespace(text=SECRET)],
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=4))
    def build(config, *, probe):
        assert probe and config["providerId"] == pid and config["apiKey"] == SECRET
        return Adapter()
    monkeypatch.setattr(models, "build_model", build)
    ok = client.post(URL + "/test", json=command)
    assert ok.status_code == 200 and ok.json()["ok"] and ok.json()["latencyMs"] >= 0
    Adapter.fail = True
    failed = client.post(URL + "/test", json=command)
    assert failed.status_code == 422
    usage = client.get(URL + "/usage")
    totals = usage.json()["totals"]
    assert totals["calls"] == 2 and totals["failures"] == 1 and totals["cost"] == .00004
    assert client.get(URL + "/usage?month=" + usage.json()["month"]).json() == usage.json()
    assert client.get(URL + "/usage?month=2026-13").status_code == 422
    assert SECRET not in ok.text + failed.text + usage.text + caplog.text
    assert all(SECRET.encode() not in f.read_bytes() for f in root.rglob("*") if f.is_file())
    rows = audit.entries(Principal(root, "admin", "admin", root.parent.name))
    assert audit.verify(rows)
    assert [row["details"]["ok"] for row in rows if row["action"] in ("models.discover", "models.test")] == [
        True, False, True, False]


def test_saved_destination_is_checked_again_before_discovery_and_inference(site, monkeypatch):
    client, _ = site
    data, pid = registered(client)
    seen = []

    async def transport(self, request, **kwargs):
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, json={"data": [{"id": "safe"}, {"id": SECRET}]}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", transport)
    response = client.post(URL + "/discover", json=dict(providerId=pid, revision=data["revision"]))
    assert response.json()["models"] == ["safe"]
    assert seen == [("https://example.invalid/v1/models", "Bearer " + SECRET)]
    data = save(client, data, "saveModel", providerId=pid, model=MODEL)
    monkeypatch.delenv("FOUNDRY_ALLOWED_MODEL_HOSTS")
    monkeypatch.setattr(providers.socket, "getaddrinfo", lambda *_: [(0, 0, 0, "", ("169.254.169.254", 443))])
    body = dict(providerId=pid, revision=data["revision"])
    for path, payload in (("/discover", body), ("/test", dict(body, modelId=MODEL["modelId"]))):
        blocked = client.post(URL + path, json=payload)
        assert blocked.status_code == 422 and "受限网络" in blocked.text and SECRET not in blocked.text
    assert len(seen) == 1


def test_admin_explanation_requires_explicit_confirmation_and_the_same_model(site, monkeypatch):
    client, root = site
    data, pid = registered(client)
    data = save(client, data, "saveModel", providerId=pid, model=MODEL)
    data = save(client, data, "savePolicy", selected=dict(provider=pid, model=MODEL["modelId"]), policy={})
    path = "/api/admin/assistant"
    question = "如何给成员设置兼任角色？"
    body = dict(revision=data["revision"], question=question, confirmed=True)
    calls = []

    class Adapter:
        client_kwargs = {}
        reply = "请在成员与角色中核对授权。"

        async def __call__(self, messages):
            calls.append(messages)
            return SimpleNamespace(content=[SimpleNamespace(text=self.reply)],
                                   usage=SimpleNamespace(input_tokens=17, output_tokens=8))

    def build(config, *, probe, reply_limit):
        assert config["modelId"] == MODEL["modelId"] and probe and reply_limit == 1024
        return Adapter()

    monkeypatch.setattr(models, "build_model", build)
    assert client.get(path).json()["revision"] == data["revision"]
    local = client.post(path + "/ask", json={"question": question}).json()
    assert local["topic"] == "members" and local["actions"]
    for role in ("viewer", "analyst", "manager"):
        assert login(client.app, role).post(path + "/explain", json=body).status_code == 403
    for change, code in [({"confirmed": False}, 422), ({"revision": "f" * 64}, 409),
                         ({"question": SECRET}, 422), ({"extra": "untrusted context"}, 422),
                         ({"question": "给我其他工作空间的账单"}, 422)]:
        res = client.post(path + "/explain", json={**body, **change})
        assert res.status_code == code and SECRET not in res.text
    assert not calls
    res = client.post(path + "/explain", json=body)
    assert res.status_code == 200 and res.json()["answer"] == Adapter.reply
    assert len(calls) == 1 and len(calls[0]) == 1
    sent = str(calls[0][0].content)
    assert question in sent and SECRET not in sent and local["answer"] not in sent
    usage = client.get(URL + "/usage").json()
    assert usage["totals"]["calls"] == 1 and usage["recent"][0]["purpose"] == "admin"
    assert question not in json.dumps(audit.entries(Principal(root, "admin")), ensure_ascii=False)
    Adapter.reply = SECRET
    res = client.post(path + "/explain", json=body)
    assert res.status_code == 422 and SECRET not in res.text

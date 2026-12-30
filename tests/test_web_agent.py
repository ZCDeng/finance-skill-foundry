import asyncio
import json

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

from foundry.agent_server import providers
from foundry.errors import FoundryError
from foundry.web.app import create_app
from foundry.web.routes.agent import Stream
from web_helpers import call, create, client


def test_profiles_are_server_owned(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    providers.install(tmp_path, {"providers": [{"id": "test", "type": "openai_compatible",
                        "apiKey": "server-only-secret", "baseUrl": "https://169.254.169.254",
                        "models": [{"modelId": "test-model", "contextWindow": 8192}]}],
                        "selected": {"provider": "test", "model": "test-model"}})
    assert b"server-only-secret" not in (tmp_path / "profiles.enc").read_bytes()
    c = client(tmp_path)
    assert "server-only-secret" not in call(c, "providersList").text
    with pytest.raises(FoundryError, match="受限网络"):
        providers.resolve(tmp_path)
    for url in ("http://127.0.0.1", "https://[::1]", "https://10.0.0.1"):
        with pytest.raises(FoundryError):
            providers.validate_destination(url)
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "169.254.169.254")
    assert providers.resolve(tmp_path)["apiKey"] == "server-only-secret"


def test_chat_privacy_and_shared_threads(tmp_path):
    accounts = {key: {"id": key, "workspace": "city", "role": "manager"} for key in ("a", "b")}
    app = create_app(tmp_path, accounts=accounts)
    first, second = TestClient(app), TestClient(app)
    for c, name in [(first, "a"), (second, "b")]:
        response = c.get("/api/session", headers={"Authorization": "Bearer " + name})
        c.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    tid = create(first)
    private = call(first, "agentResume", tid).json()["sessionId"]
    assert call(first, "agentResume", tid).json()["sessionId"] == private
    assert call(first, "agentHistory", private).json()["events"] == []
    assert call(second, "agentHistory", private).status_code == 404
    assert second.get("/api/children", params={"sessionId": private}).status_code == 404
    shared = first.post(f"/api/tasks/{tid}/threads", json={"shared": True}).json()
    assert second.get(f"/api/tasks/{tid}/threads").json() == [shared]
    assert call(second, "agentHistory", shared["sessionId"]).status_code == 200
    assert call(first, "agentSend", private, {"text": "查询", "apiKey": "untrusted"}).status_code == 422


def test_resume_cursor_never_reads_another_stream():
    async def verify():
        first, second = Stream(), Stream()
        first.emit({"type": "start"})
        second.emit({"type": "text", "text": "private"})
        first.emit({"type": "end"})
        stream = first.listen("one", 1)
        frame = await anext(stream)
        assert frame.startswith("id: 2\n")
        assert json.loads(frame.split("data: ")[1]) == {"sessionId": "one", "event": {"type": "end"}}
        await stream.aclose()
    asyncio.run(verify())

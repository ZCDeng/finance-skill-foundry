"""Exercise real Authlib discovery, PKCE, token exchange and JWKS over loopback TLS."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import secrets
import ssl
from threading import Thread
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
import httpx
import pytest

from foundry.web.app import create_app


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def tls(tmp_path, key):
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().issuer_name(name).subject_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    ca, private = tmp_path / "tls.crt", tmp_path / "tls.key"
    ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(ca, private)
    return ca, context


@pytest.fixture
def provider(tmp_path, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca, context = tls(tmp_path, key)
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    secret = secrets.token_urlsafe(32)
    grants = {}
    settings = {"subject": "east-01"}
    origin = "https://finance.example.org"
    callback = origin + "/api/auth/callback"

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data):
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/.well-known/openid-configuration":
                self.reply({"issuer": settings.get("issuer", issuer), "authorization_endpoint": issuer + "/authorize",
                            "token_endpoint": issuer + "/token", "jwks_uri": issuer + "/keys",
                            "id_token_signing_alg_values_supported": ["RS256"]})
            elif url.path == "/keys":
                n = key.public_key().public_numbers().n
                self.reply({"keys": [{"kid": "test", "kty": "RSA", "alg": "RS256", "use": "sig",
                                       "n": b64(n.to_bytes(256, "big")), "e": "AQAB"}]})
            elif url.path == "/authorize":
                params = parse_qs(url.query)
                assert params["redirect_uri"] == [callback] and params["code_challenge_method"] == ["S256"]
                assert params["response_type"] == ["code"] and params["client_id"] == ["foundry"]
                code = secrets.token_urlsafe(16)
                grants[code] = params
                self.send_response(302)
                self.send_header("Location", callback + "?" + urlencode({"code": code, "state": params["state"][0]}))
                self.end_headers()
            else:
                self.send_error(404)

        def do_POST(self):
            assert self.path == "/token"
            body = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            assert self.headers["Authorization"] == "Basic " + base64.b64encode(("foundry:" + secret).encode()).decode()
            assert body["grant_type"] == ["authorization_code"] and body["redirect_uri"] == [callback]
            params = grants.pop(body["code"][0])
            assert b64(hashlib.sha256(body["code_verifier"][0].encode()).digest()) == params["code_challenge"][0]
            claims = {"sub": settings["subject"], "iss": issuer, "aud": "foundry", "exp": int(time.time()) + 300,
                      "iat": int(time.time()), "nonce": params["nonce"][0]}
            token = {"token_type": "Bearer", "access_token": secrets.token_urlsafe(24)}
            if settings.get("no_id"):
                token["userinfo"] = claims
            else:
                header = b64(json.dumps({"alg": "RS256", "kid": "test"}).encode())
                raw = header + "." + b64(json.dumps(claims).encode())
                signature = key.sign(raw.encode(), padding.PKCS1v15(), hashes.SHA256())
                token["id_token"] = raw + "." + b64(signature)
            self.reply(token)

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        issuer = "https://127.0.0.1:" + str(server.server_port)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        for name, value in dict(OIDC_ISSUER=issuer, OIDC_CLIENT_ID="foundry", OIDC_CLIENT_SECRET=secret,
                                PUBLIC_ORIGIN=origin, SESSION_KEY=secrets.token_urlsafe(32)).items():
            monkeypatch.setenv("FOUNDRY_" + name, value)
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        accounts = {"staff": {"id": "mei", "subject": "east-01", "workspace": "east", "role": "analyst"}}
        try:
            with TestClient(create_app(tmp_path / "var", accounts=accounts), base_url=origin, follow_redirects=False) as client:
                yield client, settings, ssl.create_default_context(cafile=str(ca))
        finally:
            server.shutdown()
            thread.join()


def authenticate(provider):
    client, _, ca = provider
    login = client.get("/api/auth/login")
    assert login.status_code == 302
    auth = httpx.get(login.headers["location"], verify=ca, trust_env=False)
    assert auth.status_code == 302
    return client.get(auth.headers["location"], headers={"Sec-Fetch-Site": "cross-site"})


def test_oidc_authorization_code_and_logout(provider):
    client, _, _ = provider
    assert client.get("/api/session", headers={"Authorization": "Bearer staff"}).status_code == 401
    response = authenticate(provider)
    assert response.status_code == 303 and response.headers["location"] == "/"
    receipt = client.get("/api/session").json()
    assert receipt["workspaceId"] == "east"
    assert receipt["user"] == {"id": "mei", "role": "analyst", "roles": ["analyst"], "organizations": []}
    assert client.delete("/api/session", headers={"X-CSRF-Token": receipt["csrfToken"]}).is_success
    assert client.get("/api/session").status_code == 401


def test_oidc_member_switches_only_configured_roles(provider):
    client, _, _ = provider
    client.app.state.accounts["staff"]["roles"] = ["manager", "analyst"]
    assert authenticate(provider).status_code == 303
    session = client.get("/api/session").json()
    assert session["user"]["roles"] == ["analyst", "manager"]
    response = client.post("/api/account/role", json={"role": "manager"},
                           headers={"X-CSRF-Token": session["csrfToken"]})
    assert response.is_success and response.json()["user"]["role"] == "manager"
    assert response.json()["user"]["id"] == "mei" and not response.json()["passwordEnabled"]
    assert client.post("/api/account/role", json={"role": "admin"},
                       headers={"X-CSRF-Token": response.json()["csrfToken"]}).status_code == 403


def test_oidc_unregistered_subject(provider):
    client, settings, _ = provider
    settings["subject"] = "not-registered"
    assert authenticate(provider).status_code == 403
    assert client.get("/api/session").status_code == 401


def test_oidc_requires_verified_id_token(provider):
    client, settings, _ = provider
    settings["no_id"] = True
    assert authenticate(provider).status_code == 403
    assert client.get("/api/session").status_code == 401


def test_oidc_invalid_state_is_handled(provider):
    client, _, _ = provider
    assert client.get("/api/auth/callback?code=expired&state=old").status_code == 400
    assert client.get("/api/session").status_code == 401


def test_oidc_rejects_mismatched_provider_discovery(provider):
    client, settings, _ = provider
    settings["issuer"] = "https://wrong.example.org"
    assert client.get("/api/auth/login").status_code == 503
    assert client.get("/api/session").status_code == 401

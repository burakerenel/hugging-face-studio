import json
import os
import stat
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from hugging_face_studio import auth
from hugging_face_studio.auth import ChatGPT, LoginError


def browser(**answer):
    """Stands in for the web browser: 'approves' by following the redirect with the given parameters."""
    seen = {}

    def open_url(*args):
        url = args[-1]
        seen.update({k: v[0] for k, v in parse_qs(urlsplit(url).query).items()})
        target = seen.get("redirect_uri") or seen["callback_url"]
        params = {"state": seen["state"], "code": "the-code"} | answer
        threading.Thread(target=real_get, args=(target,), kwargs={"params": params}, daemon=True).start()

    open_url.seen = seen
    return open_url


real_get = httpx.get


@pytest.fixture
def openai(monkeypatch):
    """Fake OpenAI identity server that signs real RS256 tokens."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())) | {"kid": "k1", "alg": "RS256"}

    class Server:
        browser = browser(client_id="oaiapp_1")
        posts = []
        subject = "user-1"
        claims = {}
        scope = ChatGPT.SCOPE
        error = None

        def post(self, url, data=None, **kwargs):
            self.posts.append((url, data))
            request = httpx.Request("POST", url)
            if url == ChatGPT.REVOKE:
                return httpx.Response(200, request=request)
            if self.error:
                return httpx.Response(400, json={"error": self.error}, request=request)
            body = {"access_token": f"a{len(self.posts)}", "refresh_token": f"r{len(self.posts)}", "expires_in": 3600}
            if data["grant_type"] == "authorization_code":
                claims = {
                    "iss": ChatGPT.ISSUER, "aud": data["client_id"], "sub": self.subject, "email": "me@example.com",
                    "exp": time.time() + 600, "nonce": self.browser.seen["nonce"],
                } | self.claims
                body["id_token"] = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})
                body["scope"] = self.scope
            return httpx.Response(200, json=body, request=request)

    server = Server()
    server.posts = []
    monkeypatch.setattr(auth.httpx, "post", server.post)
    monkeypatch.setattr(
        auth.httpx, "get",
        lambda url, **kw: httpx.Response(200, json={"keys": [public]}, request=httpx.Request("GET", url)),
    )
    server.sign_in = lambda **kw: ChatGPT().sign_in(threading.Event(), open_url=server.browser, **kw)
    return server


def test_first_sign_in_registers_the_app(openai):
    assert openai.sign_in() is True
    sent = openai.browser.seen
    assert (sent["client_id"], sent["agent_name_hint"]) == ("dynamic_agent_client", "Hugging Face Studio")
    assert sent["ext_agent_host_id"].startswith("urn:uuid:")
    assert sent["redirect_uri"].startswith("http://127.0.0.1:")
    exchange = openai.posts[0][1]
    assert (exchange["client_id"], exchange["redirect_uri"]) == ("oaiapp_1", sent["redirect_uri"])
    assert ChatGPT().access_token() == "a1"
    if os.name == "posix":
        assert stat.S_IMODE((auth.folder() / "chatgpt.json").stat().st_mode) == 0o600


def test_next_sign_in_reuses_the_registration_and_host(openai):
    openai.sign_in()
    host = openai.browser.seen["ext_agent_host_id"]
    assert ChatGPT().sign_out() is True
    assert not ChatGPT().signed_in()
    openai.browser = browser()  # the callback may omit client_id this time
    assert openai.sign_in() is False
    sent = openai.browser.seen
    assert (sent["client_id"], sent["ext_agent_host_id"]) == ("oaiapp_1", host)
    assert "agent_name_hint" not in sent


@pytest.mark.parametrize(
    "change",
    [
        {"claims": {"nonce": "other"}},
        {"claims": {"aud": "someone-else"}},
        {"claims": {"exp": 1}},
        {"scope": "openid profile email"},
        {"browser": browser(client_id="oaiapp_1", state="forged")},
        {"browser": browser(error="access_denied")},
        {"browser": browser()},
    ],
    ids=["nonce", "audience", "expired", "no-plan-scope", "state", "denied", "no-client-id"],
)
def test_bad_sign_ins_store_nothing(openai, change):
    for name, value in change.items():
        setattr(openai, name, value)
    with pytest.raises(LoginError):
        openai.sign_in()
    assert ChatGPT().account() == {}


def test_another_account_cannot_silently_replace_the_saved_one(openai):
    openai.sign_in()
    openai.subject = "user-2"
    with pytest.raises(LoginError, match="different"):
        openai.sign_in()
    assert ChatGPT().account()["subject"] == "user-1"
    openai.sign_in(another_account=True)
    assert ChatGPT().account()["subject"] == "user-2"
    assert ChatGPT.REVOKE in [url for url, _ in openai.posts]


def test_expired_access_token_is_renewed_and_rotated(openai):
    openai.sign_in()
    path = auth.folder() / "chatgpt.json"
    auth._save(path, ChatGPT().account() | {"expires_at": 0})
    assert ChatGPT().access_token() == "a2"
    assert ChatGPT().account()["refresh_token"] == "r2"
    assert openai.posts[1][1]["refresh_token"] == "r1"
    auth._save(path, ChatGPT().account() | {"expires_at": 0})
    openai.error = "refresh_token_reused"
    with pytest.raises(auth.SignedOut):
        ChatGPT().access_token()
    assert ChatGPT().account()["client_id"] == "oaiapp_1"
    assert not ChatGPT().signed_in()


def test_cancel_stops_waiting_for_the_browser():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(auth.LoginCancelled):
        auth.browser_round_trip("127.0.0.1", "/x", lambda url: url, cancel, lambda url: None)


def test_openrouter_exchanges_the_code_for_a_key(monkeypatch):
    posts = []

    def post(url, json=None, **kwargs):
        posts.append(json)
        return httpx.Response(200, json={"key": "sk-or-1"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(auth.httpx, "post", post)
    fake = browser()
    assert auth.openrouter_sign_in(threading.Event(), fake) == "sk-or-1"
    assert posts[0]["code"] == "the-code"
    assert fake.seen["code_challenge_method"] == "S256"


@pytest.mark.skipif(os.name == "nt", reason="uses a script in place of the ant binary")
def test_claude_sign_in_is_isolated_and_needs_no_terminal(monkeypatch, tmp_path):
    tool = tmp_path / "ant"
    tool.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib\n"
        "assert 'ANTHROPIC_API_KEY' not in os.environ\n"
        "print('  https://platform.claude.com/oauth/authorize?x=1', flush=True)\n"
        "path = pathlib.Path(os.environ['ANTHROPIC_CONFIG_DIR'], 'credentials'); path.mkdir()\n"
        "(path / 'default.json').write_text('{}')\n"
    )
    tool.chmod(0o755)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    console = auth.ClaudeConsole()
    monkeypatch.setattr(console, "tool", lambda: tool)
    opened = []
    console.sign_in(threading.Event(), opened.append)
    assert opened == ["https://platform.claude.com/oauth/authorize?x=1"]
    assert console.signed_in()
    assert console.config_dir().parent == auth.folder()


def test_a_tampered_download_is_rejected(monkeypatch):
    monkeypatch.setattr(auth.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(auth.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(
        auth.httpx, "get", lambda url, **kw: httpx.Response(200, content=b"x", request=httpx.Request("GET", url))
    )
    with pytest.raises(LoginError, match="integrity"):
        auth.ClaudeConsole().tool()

"""Browser sign-in for the smart model providers.

- ChatGPT plan: OpenAI's "Sign in with ChatGPT" for open-source and local apps
  (developers.openai.com/siwc). Requests count against the user's ChatGPT plan.
- Claude: sign-in to the Claude Console with Anthropic's own `ant` tool, kept in a folder of this app
  so that it never touches Claude Code's login. Anthropic does not allow other apps to sign in to
  claude.ai or to use a Claude subscription directly, so this app does not try.
- OpenRouter: OAuth that returns an API key for Claude, GPT and Gemini models.

Credentials are never stored in the project folder.
"""

import base64
import hashlib
import io
import json
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import zipfile
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

APP_NAME = "Hugging Face Studio"
TIMEOUT = 300

PAGE = """<!doctype html><meta charset="utf-8"><title>Hugging Face Studio</title>
<body style="font:17px system-ui;text-align:center;margin-top:20vh">%s</body>"""


class LoginError(RuntimeError):
    pass


class LoginCancelled(Exception):
    pass


class SignedOut(LoginError):
    """The saved sign-in is missing, expired or revoked."""


# --- storage ---
def folder() -> Path:
    if env := os.environ.get("HUGGING_FACE_STUDIO_AUTH_DIR"):
        path = Path(env)
    elif sys.platform == "win32":
        path = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Hugging Face Studio"
    else:
        path = Path.home() / ".config" / "hugging-face-studio"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _save(path: Path, data: dict) -> None:
    """Atomic write, readable only by the owner (mkstemp creates files with mode 0600)."""
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# --- shared OAuth pieces ---
def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def browser_round_trip(
    host: str, path: str, make_url: Callable[[str], str], cancel: threading.Event,
    open_url: Callable[[str], object] = webbrowser.open, timeout: float = TIMEOUT,
) -> tuple[dict[str, str], str]:
    """Open the browser and wait for the redirect. Returns (query parameters, redirect URI)."""
    received: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.path != path or received:
                self.send_error(404)
                return
            received.update({k: v[0] for k, v in parse_qs(url.query).items()} or {"error": "empty response"})
            text = "Sign-in was not completed." if "error" in received else "Done. You can close this tab."
            body = (PAGE % text).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # the query holds an authorization code; never log it
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.3
        redirect = f"http://{host}:{server.server_port}{path}"
        open_url(make_url(redirect))
        deadline = time.monotonic() + timeout
        while not received:
            if cancel.is_set():
                raise LoginCancelled
            if time.monotonic() > deadline:
                raise LoginError("No answer from the browser within 5 minutes.")
            server.handle_request()
    if error := received.get("error"):
        raise LoginError(received.get("error_description") or error)
    return received, redirect


def _post(url: str, **kwargs) -> dict:
    try:
        response = httpx.post(url, timeout=30, **kwargs)
        data = response.json() if response.content else {}
    except (httpx.HTTPError, ValueError) as e:
        raise LoginError(f"Could not reach {urlsplit(url).hostname}.") from e
    if response.is_error:
        error = data.get("error") if isinstance(data, dict) else None
        code = error.get("code") if isinstance(error, dict) else error
        raise LoginError(str(code or f"HTTP {response.status_code}"))
    return data


# --- ChatGPT plan ---
class ChatGPT:
    ISSUER = "https://auth.openai.com"
    AUTHORIZE = f"{ISSUER}/api/accounts/authorize"
    TOKEN = f"{ISSUER}/api/accounts/oauth/token"
    REVOKE = f"{ISSUER}/api/accounts/oauth/revoke"
    JWKS = f"{ISSUER}/.well-known/jwks.json"
    RESOURCE = "https://api.openai.com/v1"
    PLAN_SCOPE = "chatgpt.tokens.use.direct"
    SCOPE = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
    USAGE_URL = "https://chatgpt.com/settings/usage"
    DEAD_TOKEN = {
        "invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
        "refresh_token_invalidated", "refresh_token_reused",
    }
    _lock = threading.Lock()  # refresh tokens rotate, so two refreshes must never race

    @property
    def _file(self) -> Path:
        return folder() / "chatgpt.json"

    def account(self) -> dict:
        return _load(self._file)

    def signed_in(self) -> bool:
        return bool(self.account().get("refresh_token"))

    @staticmethod
    def host_id() -> str:
        """Stable, opaque id of this installation, required by OpenAI."""
        path = folder() / "host.json"
        if not (value := _load(path).get("id")):
            value = f"urn:uuid:{uuid.uuid4()}"
            _save(path, {"id": value})
        return value

    def sign_in(self, cancel: threading.Event, another_account: bool = False, open_url=webbrowser.open) -> bool:
        """Returns True on the first sign-in of an account."""
        saved = {} if another_account else self.account()
        client_id = saved.get("client_id")
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier, challenge = pkce()

        def make_url(redirect: str) -> str:
            query = {
                "client_id": client_id or "dynamic_agent_client",
                "ext_agent_host_id": self.host_id(),
                "response_type": "code",
                "redirect_uri": redirect,
                "scope": self.SCOPE,
                "resource": self.RESOURCE,
                "state": state,
                "nonce": nonce,
                "code_challenge_method": "S256",
                "code_challenge": challenge,
            }
            if not client_id:
                query["agent_name_hint"] = APP_NAME
            elif saved.get("email"):
                query["login_hint"] = saved["email"]
            return f"{self.AUTHORIZE}?{urlencode(query)}"

        answer, redirect = browser_round_trip("127.0.0.1", "/auth/callback", make_url, cancel, open_url)
        if not secrets.compare_digest(answer.get("state", ""), state):
            raise LoginError("The browser answer does not belong to this sign-in.")
        issued = answer.get("client_id") or client_id
        if not issued or not answer.get("code") or (client_id and issued != client_id):
            raise LoginError("OpenAI returned an incomplete registration.")
        tokens = _post(self.TOKEN, data={
            "grant_type": "authorization_code", "client_id": issued, "code": answer["code"],
            "code_verifier": verifier, "redirect_uri": redirect, "resource": self.RESOURCE,
        })
        claims = self._verify(tokens.get("id_token", ""), issued, nonce)
        if saved.get("subject") and saved["subject"] != claims["sub"]:
            raise LoginError("That is a different ChatGPT account. Choose “Use another account” instead.")
        if self.PLAN_SCOPE not in tokens.get("scope", "").split() or not tokens.get("refresh_token"):
            raise LoginError("Permission to use your ChatGPT plan was not granted.")
        if another_account:
            self.sign_out()
        self._store({"client_id": issued, "subject": claims["sub"], "email": claims.get("email", "")}, tokens)
        return not client_id

    def _verify(self, id_token: str, client_id: str, nonce: str) -> dict:
        import jwt

        try:
            keys = jwt.PyJWKSet.from_dict(httpx.get(self.JWKS, timeout=30).raise_for_status().json())
            key = keys[jwt.get_unverified_header(id_token)["kid"]]
            claims = jwt.decode(
                id_token, key, algorithms=["RS256"], audience=client_id, issuer=self.ISSUER, leeway=60,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (httpx.HTTPError, jwt.PyJWTError, KeyError, ValueError) as e:
            raise LoginError("OpenAI's identity token could not be verified.") from e
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise LoginError("OpenAI's identity token does not belong to this sign-in.")
        return claims

    def _store(self, account: dict, tokens: dict) -> None:
        account |= {k: tokens[k] for k in ("access_token", "refresh_token", "id_token", "scope") if tokens.get(k)}
        account["expires_at"] = time.time() + float(tokens.get("expires_in", 3600))
        _save(self._file, account)

    def access_token(self) -> str:
        with self._lock:
            account = self.account()
            if not account.get("refresh_token"):
                raise SignedOut("Sign in with ChatGPT first.")
            if account.get("expires_at", 0) > time.time() + 300:
                return account["access_token"]
            try:
                tokens = _post(self.TOKEN, data={
                    "grant_type": "refresh_token", "client_id": account["client_id"],
                    "refresh_token": account["refresh_token"], "resource": self.RESOURCE,
                })
            except LoginError as e:
                if str(e) in self.DEAD_TOKEN:
                    self._forget_tokens(account)
                    raise SignedOut("The ChatGPT sign-in has ended.") from e
                raise
            self._store(account, tokens)
            return account["access_token"]

    def _forget_tokens(self, account: dict) -> None:
        """Keep the registration, which is reused when the same account signs in again."""
        _save(self._file, {k: account[k] for k in ("client_id", "subject", "email") if k in account})

    def sign_out(self) -> bool:
        """Returns whether OpenAI confirmed that the session has ended."""
        account, confirmed = self.account(), True
        if token := account.get("refresh_token"):
            data = {"token": token, "token_type_hint": "refresh_token", "client_id": account["client_id"]}
            confirmed = False
            for attempt in range(3):
                try:
                    if httpx.post(self.REVOKE, data=data, timeout=10).status_code == 200:
                        confirmed = True
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.5 * 2**attempt)
        if account:
            self._forget_tokens(account)
        return confirmed


# --- Claude Console ---
class ClaudeConsole:
    VERSION = "2.19.0"
    RELEASES = "https://github.com/anthropics/anthropic-cli/releases/download"
    # (system, machine) -> release asset and its SHA-256
    ASSETS = {
        ("Darwin", "arm64"): ("macos_arm64.zip", "a3aa523d5a4a5bee0b474dae4875971c8e21cdf706c985bcc446680d1b5afb26"),
        ("Darwin", "amd64"): ("macos_amd64.zip", "e2b58127a33f20edee83b0ed492f9c31dcea90df9ef501d8247dbb0d1b2437d3"),
        ("Windows", "amd64"): ("windows_amd64.zip", "b2319c2025603a76608e9db69f5e57b0bd42adafb41141997d0e8ba3e6db3368"),
        ("Windows", "arm64"): ("windows_arm64.zip", "76dc4516d644123282cbb094826afbbd0a805038081783abb7ffa117e016705d"),
    }

    @staticmethod
    def config_dir() -> Path:
        return folder() / "anthropic"

    def signed_in(self) -> bool:
        return (self.config_dir() / "credentials" / "default.json").is_file()

    def _environment(self) -> dict[str, str]:
        clean = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        return clean | {"ANTHROPIC_CONFIG_DIR": str(self.config_dir())}

    def tool(self) -> Path:
        """Anthropic's sign-in tool, downloaded once from its official release and checked."""
        name = "ant.exe" if sys.platform == "win32" else "ant"
        path = folder() / "bin" / self.VERSION / name
        if path.is_file():
            return path
        machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
        if (platform.system(), machine) not in self.ASSETS:
            raise LoginError("Claude sign-in is not available on this system. Use an API key.")
        asset, digest = self.ASSETS[platform.system(), machine]
        try:
            url = f"{self.RELEASES}/v{self.VERSION}/ant_{self.VERSION}_{asset}"
            data = httpx.get(url, follow_redirects=True, timeout=120).raise_for_status().content
        except httpx.HTTPError as e:
            raise LoginError("Could not download Anthropic's sign-in tool.") from e
        if hashlib.sha256(data).hexdigest() != digest:
            raise LoginError("Anthropic's sign-in tool failed its integrity check.")
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".part")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            temporary.write_bytes(archive.read(name))
        temporary.chmod(0o755)
        os.replace(temporary, path)
        return path

    def _start(self, *args: str) -> subprocess.Popen:
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        return subprocess.Popen(
            [str(self.tool()), *args], env=self._environment(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **flags,
        )

    def sign_in(self, cancel: threading.Event, open_url=webbrowser.open) -> None:
        self.config_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        process = self._start("auth", "login", "--no-browser", "--callback-port", str(port))
        lines: list[str] = []

        def read() -> None:
            opened = False
            for line in process.stdout:
                lines.append(line.strip())
                if not opened and (match := re.search(r"https://platform\.claude\.com/\S+", line)):
                    opened = True
                    open_url(match[0])

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        deadline = time.monotonic() + TIMEOUT + 10
        while process.poll() is None:
            if cancel.wait(0.2) or time.monotonic() > deadline:
                process.kill()
                process.wait()
                if cancel.is_set():
                    raise LoginCancelled
                raise LoginError("No answer from the browser within 5 minutes.")
        reader.join(5)
        if process.returncode or not self.signed_in():
            raise LoginError(next((x for x in reversed(lines) if x), "Claude sign-in failed."))

    def sign_out(self) -> bool:
        process = self._start("auth", "logout")
        try:
            process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
        (self.config_dir() / "credentials" / "default.json").unlink(missing_ok=True)
        return process.returncode == 0

    def credentials(self):
        """Token source for the Anthropic SDK, which also renews the tokens."""
        from anthropic.lib.credentials import CredentialsFile

        if not self.signed_in():
            raise SignedOut("Sign in to Claude first.")
        os.environ["ANTHROPIC_CONFIG_DIR"] = str(self.config_dir())  # the only way to relocate the profile
        return CredentialsFile("default")


# --- OpenRouter ---
def openrouter_sign_in(cancel: threading.Event, open_url=webbrowser.open) -> str:
    """Returns an API key that belongs to the user's OpenRouter account."""
    state = secrets.token_urlsafe(32)
    verifier, challenge = pkce()

    def make_url(redirect: str) -> str:
        return "https://openrouter.ai/auth?" + urlencode({
            "callback_url": redirect, "code_challenge": challenge, "code_challenge_method": "S256",
            "key_label": APP_NAME, "state": state,
        })

    answer, _ = browser_round_trip("localhost", "/callback", make_url, cancel, open_url)
    if not secrets.compare_digest(answer.get("state", ""), state):
        raise LoginError("The browser answer does not belong to this sign-in.")
    data = _post("https://openrouter.ai/api/v1/auth/keys", json={
        "code": answer.get("code", ""), "code_verifier": verifier, "code_challenge_method": "S256",
    })
    if not data.get("key"):
        raise LoginError("OpenRouter returned no key.")
    return data["key"]


chatgpt = ChatGPT()
claude_console = ClaudeConsole()

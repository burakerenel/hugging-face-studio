"""Preferences in settings.json; API keys in the operating system's credential store."""

import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field, fields

import keyring
from keyring.errors import KeyringError

from . import auth, identity, paths
from .providers import PROVIDERS, add_service

SERVICE = "hugging-face-studio"


@dataclass
class Settings:
    language: str = ""  # en | tr | "" for the system language
    provider: str = "openai"
    models: dict[str, str] = field(default_factory=dict)  # connection -> chosen smart model
    methods: dict[str, str] = field(default_factory=dict)  # provider -> login | key, the last one connected
    services: dict[str, dict] = field(default_factory=dict)  # added by the user: id -> name, url, env, page, local
    min_params_b: float = 0.0
    max_params_b: float = 0.0  # 0: derive from the hardware
    check_result: bool = False  # let the smart model look at every result and improve it
    share_previews: bool = True  # send small pictures of files and results to the smart model
    speed: str = "balanced"  # fast | balanced | best
    theme: str = ""  # light | dark | "" for the system's
    knowledge: str = ""  # id of the knowledge base in use
    standards: dict[str, str] = field(default_factory=dict)  # job -> local model the user prefers for it
    community: str = ""  # GitHub repository owner/name with the community list
    notify: bool = True
    share_computer: bool = False  # help other computers on the local network
    preview: bool = True  # show who does what before the steps start, when other computers are connected
    rent: bool = False  # answer users with a key from the internet
    address: str = ""  # under which this computer is reached from there
    advanced: bool = False  # show technical pages and details
    mcp: bool = False  # let Claude on this computer use the app
    learn: bool = True  # use a plan again when the same request comes back
    updates: bool = True  # look for a newer release on GitHub
    auto_prune: bool = False
    prune_days: int = 30
    prune_max_gb: int = 0  # 0: no size cap

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(paths.settings_file().read_text(encoding="utf-8"))
            known = {f.name: f.type for f in fields(cls)}
            # Whoever used the app before there was a choice keeps seeing everything.
            settings = cls(**{"advanced": True} | {k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, AttributeError):
            return cls()
        for key, service in settings.services.items():
            try:
                add_service(key, **service)
            except TypeError:
                continue
        if settings.provider not in PROVIDERS:
            settings.provider = "openai"
        return settings

    @property
    def method(self) -> str:
        return self.methods.get(self.provider, "key")

    @property
    def uses_chatgpt_plan(self) -> bool:
        return self.provider == "openai" and self.method == "login"

    @property
    def model(self) -> str:
        return self.models.get(self._slot, PROVIDERS[self.provider].model)

    @model.setter
    def model(self, name: str) -> None:
        self.models[self._slot] = name

    @property
    def _slot(self) -> str:
        """A ChatGPT plan offers other models than the API, so each remembers its own choice."""
        return "chatgpt-plan" if self.uses_chatgpt_plan else self.provider

    def connected(self, provider: str = "") -> bool:
        provider = provider or self.provider
        if PROVIDERS[provider].local:
            return self.methods.get(provider) == "local"
        if self.methods.get(provider, "key") == "login" and provider in ("openai", "claude"):
            return (auth.chatgpt if provider == "openai" else auth.claude_console).signed_in()
        return bool(get_key(provider))

    def save(self) -> None:
        paths.settings_file().write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


# What the Python that saved the keys does for the app in its own bundle (see identity.py): to the macOS Keychain the
# two are different programs, and it would ask for the password of the user.
KEYCHAIN = """
import sys, keyring
action, service, name = sys.argv[1:]
if action == "get":
    sys.stdout.write(keyring.get_password(service, name) or "")
elif action == "set":
    keyring.set_password(service, name, sys.stdin.read())
elif keyring.get_password(service, name):
    keyring.delete_password(service, name)
"""
_known: dict[str, str] = {}


def _keychain(action: str, provider: str, key: str = "") -> str:
    try:
        return subprocess.run([sys.executable, "-I", "-c", KEYCHAIN, action, SERVICE, provider], input=key, text=True,
                              capture_output=True, check=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise KeyringError("The Keychain did not answer") from e


def _saved(provider: str) -> str | None:
    if not identity.inside:
        return keyring.get_password(SERVICE, provider)
    if provider not in _known:
        _known[provider] = _keychain("get", provider)
    return _known[provider]


def get_key(provider: str) -> str | None:
    """Saved key, else the provider's environment variable."""
    try:
        if key := _saved(provider):
            return key
    except KeyringError:
        pass
    env = PROVIDERS[provider].env
    return os.environ.get(env) if env else None


HUB = "hub-token"  # the name the token for Hugging Face is saved under; "huggingface" can be a smart model's service


def hub_token() -> str:
    """The token for downloads from Hugging Face, or "" to download without an account."""
    try:
        if token := _saved(HUB):
            return token
    except KeyringError:
        pass
    return os.environ.get("HF_TOKEN", "")


def set_key(provider: str, key: str) -> None:
    if identity.inside:
        _keychain("set" if key else "delete", provider, key)
        _known[provider] = key
    elif key:
        keyring.set_password(SERVICE, provider, key)
    else:
        try:
            keyring.delete_password(SERVICE, provider)
        except keyring.errors.PasswordDeleteError:
            pass

"""Preferences in settings.json; API keys in the operating system's credential store."""

import json
import os
from dataclasses import asdict, dataclass, field, fields

import keyring
from keyring.errors import KeyringError

from . import auth, paths
from .providers import PROVIDERS

SERVICE = "hugging-face-studio"


@dataclass
class Settings:
    language: str = ""  # en | tr | "" for the system language
    provider: str = "openai"
    models: dict[str, str] = field(default_factory=dict)  # connection -> chosen smart model
    methods: dict[str, str] = field(default_factory=dict)  # provider -> login | key, the last one connected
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
    advanced: bool = False  # show technical pages and details
    mcp: bool = False  # let Claude on this computer use the app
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
        if self.methods.get(provider, "key") == "login" and provider in ("openai", "claude"):
            return (auth.chatgpt if provider == "openai" else auth.claude_console).signed_in()
        return bool(get_key(provider))

    def save(self) -> None:
        paths.settings_file().write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


def get_key(provider: str) -> str | None:
    """Saved key, else the provider's environment variable."""
    try:
        if key := keyring.get_password(SERVICE, provider):
            return key
    except KeyringError:
        pass
    return os.environ.get(PROVIDERS[provider].env) or None


def set_key(provider: str, key: str) -> None:
    if key:
        keyring.set_password(SERVICE, provider, key)
    else:
        try:
            keyring.delete_password(SERVICE, provider)
        except keyring.errors.PasswordDeleteError:
            pass

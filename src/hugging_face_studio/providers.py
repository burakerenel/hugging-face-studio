"""The smart models behind one small interface. Claude, GPT and Gemini are here, all others in compatible.py."""

import base64
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from . import auth, usage

T = TypeVar("T", bound=BaseModel)
MAX_TOKENS = 32_000  # thinking included
# Whoever wants to follow a request sets this; it is called with "thinking" or "writing" and the new piece of text.
listener: ContextVar[Callable[[str, str], None] | None] = ContextVar("listener", default=None)
# How hard the smart model thinks: low | medium | high. Follows the speed the user chose.
effort: ContextVar[str] = ContextVar("effort", default="medium")
EFFORTS = {"fast": "low", "balanced": "medium", "best": "high"}


def _tell(kind: str, text: str) -> None:
    if (listen := listener.get()) and text:
        listen(kind, text)


class ProviderError(RuntimeError):
    pass


class MissingCredentials(ProviderError):
    pass


class UsageLimit(ProviderError):
    """The ChatGPT plan, or this app's share of it, is used up."""


class Provider(Protocol):
    def list_models(self) -> list[str]: ...

    def ask(self, model: str, system: str, text: str, images: list[Path], schema: type[T]) -> T: ...


def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


class Claude:
    # Models that accept server-side refusal fallbacks with "default" routing.
    FALLBACK_MODELS = {
        "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5",
    }
    OLD = re.compile(r"claude-(\d|(haiku|sonnet|opus)-4(-[0-5])?(-\d{8})?$)")  # neither adaptive thinking nor effort

    def __init__(self, api_key: str | None = None, base_url: str | None = None, credentials=None):
        import anthropic

        self.sdk = anthropic
        self.client = anthropic.Anthropic(**_given(api_key=api_key, base_url=base_url, credentials=credentials))

    def list_models(self) -> list[str]:
        return self._guard(lambda: [m.id for m in self.client.models.list(limit=100)])

    def ask(self, model, system, text, images, schema):
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(p)}}
            for p in images
        ] + [{"type": "text", "text": text}]
        extra = {}
        if model in self.FALLBACK_MODELS:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        if not self.OLD.match(model):
            extra |= {"thinking": {"type": "adaptive", "display": "summarized"},
                      "output_config": {"effort": effort.get()}}

        def follow():
            with self.client.beta.messages.stream(
                model=model, max_tokens=MAX_TOKENS,
                # The instructions and the list of models repeat in every round; reading them again costs a fraction.
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}], output_format=schema, **extra,
            ) as stream:
                for event in stream:
                    if event.type == "thinking":
                        _tell("thinking", event.thinking)
                    elif event.type == "text":
                        _tell("writing", event.text)
                return stream.get_final_message()

        try:
            response = self._guard(follow)
        except ValidationError as e:
            raise ProviderError("Claude returned an incomplete answer.") from e
        used = response.usage
        details = used.output_tokens_details
        usage.record("claude", response.model or model, used.input_tokens, used.output_tokens,
                     used.cache_read_input_tokens or 0, used.cache_creation_input_tokens or 0,
                     (details.thinking_tokens if details else 0) or 0)
        if response.stop_reason == "refusal":
            raise ProviderError("Claude declined this request.")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ProviderError("Claude returned an incomplete answer.")
        return response.parsed_output

    def _guard(self, call):
        try:
            return call()
        except self.sdk.AuthenticationError as e:
            raise ProviderError("Anthropic rejected the credentials.") from e
        except self.sdk.RateLimitError as e:
            raise ProviderError("Anthropic rate limit reached. Try again shortly.") from e
        except self.sdk.CredentialsError as e:
            raise MissingCredentials("The Claude sign-in has ended.") from e
        except self.sdk.APIStatusError as e:
            raise ProviderError(f"Anthropic error {e.status_code}: {e.message}") from e
        except self.sdk.APIConnectionError as e:
            raise ProviderError("Could not reach Anthropic.") from e
        except self.sdk.AnthropicError as e:
            raise ProviderError(f"Anthropic: {e}") from e


class OpenAI:
    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        import openai

        self.sdk = openai
        try:
            self.client = openai.OpenAI(**_given(api_key=api_key, base_url=base_url))
        except openai.OpenAIError as e:
            raise MissingCredentials("OpenAI needs an API key.") from e

    def list_models(self) -> list[str]:
        skip = ("audio", "image", "live", "realtime", "transcribe", "tts", "embedding", "moderation", "search")
        models = sorted(self._guard(lambda: list(self.client.models.list())), key=lambda m: -m.created)
        return [m.id for m in models if m.id.startswith("gpt-") and not any(s in m.id for s in skip)]

    def ask(self, model, system, text, images, schema):
        content = [{"type": "input_text", "text": text}] + [
            {"type": "input_image", "image_url": f"data:image/jpeg;base64,{_b64(p)}"} for p in images
        ]
        response = self._guard(lambda: _responses(
            self.sdk, self.client, model=model, instructions=system, input=[{"role": "user", "content": content}],
            text_format=schema, max_output_tokens=MAX_TOKENS, store=False,
        ))
        if response is None:
            raise ProviderError("OpenAI returned an incomplete answer.")
        _record_openai("openai", model, response.usage)
        if response.output_parsed is None:
            raise ProviderError("OpenAI declined the request or returned an incomplete answer.")
        return response.output_parsed

    def _guard(self, call):
        try:
            return call()
        except self.sdk.AuthenticationError as e:
            raise ProviderError("OpenAI rejected the API key.") from e
        except self.sdk.RateLimitError as e:
            raise ProviderError("OpenAI rate limit or quota reached.") from e
        except self.sdk.APIStatusError as e:
            raise ProviderError(f"OpenAI error {e.status_code}: {e.message}") from e
        except self.sdk.APIConnectionError as e:
            raise ProviderError("Could not reach OpenAI.") from e


class ChatGPTPlan:
    """GPT models billed to the user's ChatGPT plan. Only streamed, unstored requests are accepted."""

    def __init__(self, base_url: str | None = None):
        import openai

        self.sdk = openai
        self.base_url = base_url or auth.ChatGPT.RESOURCE

    @staticmethod
    def _token() -> str:
        try:
            return auth.chatgpt.access_token()
        except auth.SignedOut as e:
            raise MissingCredentials(str(e)) from e
        except auth.LoginError as e:
            raise ProviderError(f"ChatGPT sign-in: {e}") from e

    def list_models(self) -> list[str]:
        try:
            response = httpx.get(
                f"{self.base_url}/models", headers={"Authorization": f"Bearer {self._token()}"}, timeout=30
            )
            response.raise_for_status()
            return [m["slug"] for m in response.json()["models"] if m.get("visibility") == "list"]
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise ProviderError(f"Could not load the models of your ChatGPT plan: {e}") from e

    def ask(self, model, system, text, images, schema):
        content = [{"type": "input_text", "text": text}] + [
            {"type": "input_image", "image_url": f"data:image/jpeg;base64,{_b64(p)}"} for p in images
        ]
        client = self.sdk.OpenAI(api_key=self._token(), base_url=self.base_url, max_retries=0)
        try:
            final = _responses(
                self.sdk, client, self._fail, model=model, instructions=system,
                input=[{"role": "user", "content": content}], text_format=schema, store=False,
            )
            if final is None:
                raise ProviderError("ChatGPT returned an incomplete answer.")
            _record_openai("openai", model, final.usage)
            parsed = final.output_parsed
        except self.sdk.APIStatusError as e:
            self._fail(e.code or "", f"ChatGPT error {e.status_code}: {e.message}")
        except self.sdk.APIError as e:
            raise ProviderError(f"Could not reach ChatGPT: {e}") from e
        if parsed is None:
            raise ProviderError("ChatGPT declined the request.")
        return parsed

    @staticmethod
    def _fail(code: str, message: str):
        if code == "subscription_sharing_usage_limit_exceeded":
            raise UsageLimit("ChatGPT usage limit reached.")
        if code == "subscription_sharing_user_not_eligible":
            raise ProviderError("This ChatGPT account cannot use its plan in other apps.")
        raise ProviderError(message)


class OpenRouter:
    """Models of many companies through one OpenRouter account."""

    URL = "https://openrouter.ai/api/v1"
    VENDORS = ("anthropic/", "openai/", "google/", "x-ai/", "z-ai/")  # shown first

    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        import openai

        if not api_key:
            raise MissingCredentials("Connect OpenRouter first.")
        self.sdk = openai
        self.url = base_url or self.URL
        self.client = openai.OpenAI(api_key=api_key, base_url=self.url)

    def list_models(self) -> list[str]:
        try:
            models = httpx.get(f"{self.url}/models", timeout=30).raise_for_status().json()["data"]
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise ProviderError(f"Could not load the OpenRouter models: {e}") from e
        found = [
            m["id"] for m in models
            if "structured_outputs" in (m.get("supported_parameters") or [])
            and "image" in (m.get("architecture") or {}).get("input_modalities", [])
        ]
        return sorted(found, key=lambda name: not name.startswith(self.VENDORS))

    def ask(self, model, system, text, images, schema):
        content = [{"type": "text", "text": text}] + [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(p)}"}} for p in images
        ]
        try:
            response = self.client.chat.completions.parse(
                model=model, response_format=schema, max_tokens=MAX_TOKENS,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                extra_body={"provider": {"require_parameters": True}},
            )
        except self.sdk.AuthenticationError as e:
            raise MissingCredentials("OpenRouter no longer accepts the saved key.") from e
        except self.sdk.APIStatusError as e:
            message = "OpenRouter has no credits left." if e.status_code == 402 else e.message
            raise ProviderError(f"OpenRouter error {e.status_code}: {message}") from e
        except (self.sdk.LengthFinishReasonError, self.sdk.ContentFilterFinishReasonError, ValueError) as e:
            raise ProviderError("The model returned an incomplete answer.") from e
        except self.sdk.APIError as e:
            raise ProviderError("Could not reach OpenRouter.") from e
        _record_openai("openrouter", model, response.usage)
        if not response.choices or response.choices[0].message.parsed is None:
            raise ProviderError("The model declined the request or returned an empty answer.")
        return response.choices[0].message.parsed


class Gemini:
    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        from google import genai

        try:
            self.client = genai.Client(
                **_given(api_key=api_key, http_options={"base_url": base_url} if base_url else None)
            )
        except ValueError as e:
            raise MissingCredentials("Gemini needs an API key.") from e

    def list_models(self) -> list[str]:
        skip = ("image", "tts", "live", "audio", "embedding", "transcribe", "nano-banana", "omni", "robotics")
        names = [(m.name or "").removeprefix("models/") for m in self._guard(lambda: list(self.client.models.list()))]
        return [n for n in names if n.startswith("gemini-") and not any(s in n for s in skip)]

    def ask(self, model, system, text, images, schema):
        content = [{"type": "text", "text": text}] + [
            {"type": "image", "data": _b64(p), "mime_type": "image/jpeg"} for p in images
        ]
        response = self._guard(
            lambda: self.client.interactions.create(
                model=model, system_instruction=system, input=content, store=False,
                response_format={
                    "type": "text", "mime_type": "application/json", "schema": schema.model_json_schema(),
                },
            )
        )
        if used := response.usage:
            cached = used.total_cached_tokens or 0
            usage.record("gemini", model, (used.total_input_tokens or 0) - cached,
                         (used.total_output_tokens or 0) + (used.total_thought_tokens or 0), cached,
                         thinking=used.total_thought_tokens or 0)
        if not response.output_text:
            raise ProviderError("Gemini declined the request or returned an empty answer.")
        try:
            return schema.model_validate_json(response.output_text)
        except ValueError as e:
            raise ProviderError("Gemini returned an incomplete answer.") from e

    def draw(self, prompt: str, path: Path) -> str:
        """Save a picture made by the newest Gemini Flash image model. Returns the model's name."""
        names = [(m.name or "").removeprefix("models/") for m in self._guard(lambda: list(self.client.models.list()))]
        flash = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash-image(-preview)?", n)), reverse=True)
        if not flash:
            raise ProviderError("This Gemini account offers no Flash image model.")
        response = self._guard(lambda: self.client.models.generate_content(
            model=flash[0], contents=prompt,
            config={"response_modalities": ["IMAGE"], "image_config": {"aspect_ratio": "16:9"}},
        ))
        if used := response.usage_metadata:
            usage.record("gemini", flash[0], used.prompt_token_count or 0, used.candidates_token_count or 0)
        for part in response.parts or []:
            if part.inline_data and part.inline_data.data:
                path.write_bytes(part.inline_data.data)
                return flash[0]
        raise ProviderError("Gemini returned no picture.")

    def _guard(self, call):
        try:
            return call()
        except Exception as e:  # models.* and interactions.* raise unrelated exception families
            code = getattr(e, "code", None) or getattr(e, "status_code", None)
            raise ProviderError(f"Gemini error {code or ''}: {e}") from e


def _responses(sdk, client, fail=None, **request):
    """Stream an answer of OpenAI's and report what the model thinks meanwhile. None when it was cut off."""
    following = {"reasoning": {"effort": effort.get(), "summary": "auto"}}
    for extra in (following, {}):  # not every model and account offers summaries of the reasoning
        try:
            with client.responses.stream(**request, **extra) as stream:
                for event in stream:
                    if event.type == "response.reasoning_summary_text.delta":
                        _tell("thinking", event.delta)
                    elif event.type == "response.reasoning_summary_part.done":
                        _tell("thinking", "\n\n")
                    elif event.type == "response.output_text.delta":
                        _tell("writing", event.delta)
                    elif event.type == "response.completed":
                        return stream.get_final_response()
                    elif event.type == "response.failed":
                        error = event.response.error
                        if fail:
                            fail(error.code, error.message)
                        raise ProviderError(f"OpenAI: {error.message}")
                    elif event.type in ("response.incomplete", "error"):
                        return None
                return stream.get_final_response()
        except sdk.BadRequestError:
            if not extra:
                raise


def _record_openai(provider: str, model: str, used) -> None:
    """Both OpenAI interfaces count cached tokens as part of the input."""
    if not used:
        return
    if hasattr(used, "prompt_tokens"):
        inward, outward, details = used.prompt_tokens, used.completion_tokens, used.prompt_tokens_details
    else:
        inward, outward, details = used.input_tokens, used.output_tokens, used.input_tokens_details
    cached = getattr(details, "cached_tokens", 0) or 0
    spent = getattr(used, "completion_tokens_details", None) or getattr(used, "output_tokens_details", None)
    usage.record(provider, model, (inward or 0) - cached, outward, cached,
                 thinking=getattr(spent, "reasoning_tokens", 0) or 0)


def _given(**kwargs) -> dict:
    return {k: v for k, v in kwargs.items() if v}


@dataclass(frozen=True)
class Info:
    name: str
    model: str  # default smart model
    env: str
    key_url: str = ""
    key_pattern: str = ""  # recognises a freshly copied key on the clipboard
    login: str = ""  # text id of the sign-in button; empty when the provider offers no sign-in to apps
    url: str = ""  # address of a service that compatible.py talks to
    local: bool = False  # a program on the user's own computers; needs no key


PROVIDERS = {
    "openai": Info(
        "ChatGPT (OpenAI)", "gpt-6.3-astra", "OPENAI_API_KEY", "https://platform.openai.com/api-keys",
        r"sk-(?!ant-|or-)[\w-]{20,}", "login_openai",
    ),
    "claude": Info(
        "Claude (Anthropic)", "claude-opus-5-5", "ANTHROPIC_API_KEY", "https://platform.claude.com/keys/api-keys",
        r"sk-ant-api[\w-]{20,}", "login_claude",
    ),
    "gemini": Info(
        "Gemini (Google)", "gemini-4-carbon", "GEMINI_API_KEY", "https://aistudio.google.com/apikey",
        r"AIza[\w-]{35}|AQ\.[\w.-]{20,}",
    ),
    "openrouter": Info(
        "OpenRouter", "anthropic/claude-opus-5.5", "OPENROUTER_API_KEY", login="login_openrouter",
    ),
    "xai": Info("Grok (xAI)", "", "XAI_API_KEY", "https://console.x.ai", r"xai-[\w-]{20,}", url="https://api.x.ai/v1"),
    "zai": Info("Z.ai (GLM)", "", "ZAI_API_KEY", "https://z.ai/manage-apikey/apikey-list",
                r"[0-9a-f]{32}\.\w{16}", url="https://api.z.ai/api/paas/v4"),
    "ollama": Info("Ollama", "", "", login="connect_local", url="http://127.0.0.1:11434/v1", local=True),
    "lmstudio": Info("LM Studio", "", "", login="connect_local", url="http://127.0.0.1:1234/v1", local=True),
}


def add_service(key: str, name: str, url: str, env: str = "", page: str = "", local: bool = False) -> None:
    """Make a service from the catalog, or one the user typed in, available like the built-in ones."""
    if key not in PROVIDERS or PROVIDERS[key].url:
        PROVIDERS[key] = Info(name, "", env, page, url=url, local=local, login="connect_local" if local else "")


def connect(provider: str, method: str, key: str | None) -> Provider:
    """Client for a provider. `method` is 'login' or 'key'; OpenRouter's login is stored as a key."""
    if method == "login" and provider == "openai":
        return ChatGPTPlan()
    if method == "login" and provider == "claude":
        try:
            return Claude(credentials=auth.claude_console.credentials())
        except auth.SignedOut as e:
            raise MissingCredentials(str(e)) from e
    info = PROVIDERS[provider]
    if not key and not info.local:
        raise MissingCredentials(f"{info.name} is not connected.")
    if info.url:
        from . import compatible

        return compatible.open_service(provider, info.name, info.url, key)
    return {"claude": Claude, "openai": OpenAI, "gemini": Gemini, "openrouter": OpenRouter}[provider](key)

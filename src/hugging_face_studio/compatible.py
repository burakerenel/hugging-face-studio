"""Smart models beyond the big three: local ones through Ollama or LM Studio, and every service that speaks OpenAI's
chat interface. The list of services is the open catalog that OpenCode uses, https://models.dev.
"""

import ipaddress
import json
import re
import time
from urllib.parse import urlsplit

import httpx
from openai.lib._pydantic import to_strict_json_schema
from pydantic import BaseModel, ValidationError

from . import paths, usage
from .i18n import tr
from .providers import MAX_TOKENS, MissingCredentials, ProviderError, _b64, _record_openai, _tell

CATALOG = "https://models.dev/api.json"
FRESH = 24 * 3600
OLLAMA_PORT = 11434
# Services the catalog names without an address, because OpenCode has its own code for them.
ADDRESSES = {
    "xai": "https://api.x.ai/v1", "groq": "https://api.groq.com/openai/v1", "mistral": "https://api.mistral.ai/v1",
    "cerebras": "https://api.cerebras.ai/v1", "togetherai": "https://api.together.xyz/v1",
    "deepinfra": "https://api.deepinfra.com/v1/openai", "perplexity": "https://api.perplexity.ai",
    "cohere": "https://api.cohere.ai/compatibility/v1", "vercel": "https://ai-gateway.vercel.sh/v1",
    "venice": "https://api.venice.ai/api/v1", "aihubmix": "https://aihubmix.com/v1",
}
OWN = ("openai", "anthropic", "google", "openrouter", "xai", "zai", "lmstudio")  # in the list from the start
# Subscriptions for coding tools; their terms do not cover an app like this one.
PLANS = re.compile(r"(coding|token|step|code)-plan|copilot")
NOT_CHAT = re.compile(r"embed|rerank|whisper|tts|speech|image|video|audio|moderation|guard|transcri|ocr", re.I)


# --- The catalog ---
def _shorten(data: dict) -> dict:
    """Only what this app needs, from 7 MB."""
    found = {}
    for key, item in data.items():
        url = item.get("api") or ADDRESSES.get(key, "")
        if not isinstance(url, str) or not valid_url(url) or PLANS.search(key) or "anthropic" in item.get("npm", ""):
            continue
        models = {}
        for name, m in item.get("models", {}).items():
            sides = m.get("modalities") or {}
            if "text" in sides.get("output", []):
                models[name] = {"sees": "image" in sides.get("input", []), "date": m.get("release_date", ""),
                                "most": (m.get("limit") or {}).get("output") or 0}
        found[key] = {"name": str(item.get("name") or key)[:60], "url": url.rstrip("/"),
                      "env": (item.get("env") or [""])[0], "doc": str(item.get("doc") or ""), "models": models}
    found.get("xai", {})["name"] = "Grok (xAI)"
    return found


def catalog(download: bool = True) -> dict[str, dict]:
    """Services by id. From the last download when there is no connection."""
    file = paths.home() / "services.json"
    known = {}
    try:
        known = json.loads(file.read_text(encoding="utf-8"))
        if not download or time.time() - file.stat().st_mtime < FRESH:
            return known
    except (OSError, ValueError):
        if not download:
            return {}
    try:
        answer = httpx.get(CATALOG, timeout=30, headers={"User-Agent": "hugging-face-studio"}).raise_for_status()
        known = _shorten(answer.json())
        file.write_text(json.dumps(known), encoding="utf-8")
    except (httpx.HTTPError, ValueError, AttributeError, TypeError) as e:
        if not known:
            raise ProviderError(f"Could not load the list of services: {e}") from e
    return known


def near(host: str) -> bool:
    """This computer, the local network or Tailscale."""
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")


def valid_url(url: str) -> bool:
    """A key may only travel encrypted, except to a computer nearby."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return bool(re.fullmatch(r"[\w.:-]+", host)) and "@" not in parts.netloc and (
            parts.scheme == "https" or (parts.scheme == "http" and near(host)))
    except ValueError:
        return False


# --- Answers ---
def read_answer(text: str, schema: type[BaseModel]) -> BaseModel:
    """The JSON in an answer, also when a model wraps it in thoughts or in a code block."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    if block := re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S):
        text = block[1]
    elif not text.startswith("{") and "{" in text:
        text = text[text.index("{") : text.rindex("}") + 1]
    return schema.model_validate_json(text)


def _with_schema(system: str, schema: type[BaseModel]) -> str:
    return (f"{system}\n\nAnswer with one JSON object and nothing else. Give every field. It follows this schema:\n"
            f"{json.dumps(schema.model_json_schema(), ensure_ascii=False)}")


def _repair(problem: Exception) -> str:
    return f"This was not a valid answer:\n{str(problem)[:1500]}\nReturn the corrected, complete JSON object only."


class Compatible:
    """A service or program with OpenAI's chat interface."""

    def __init__(self, provider: str, name: str, url: str, api_key: str | None):
        import openai

        self.sdk, self.provider, self.name, self.url = openai, provider, name, url
        self.known = catalog(download=False).get(provider, {}).get("models", {})
        self.client = openai.OpenAI(api_key=api_key or "none", base_url=url, timeout=600, max_retries=1)

    def list_models(self) -> list[str]:
        try:
            names = [m.id for m in self._guard(lambda: list(self.client.models.list()))]
        except ProviderError:
            if not self.known:
                raise
            names = list(self.known)  # some services do not list their models
        if self.known and (both := [n for n in names if n in self.known]):
            return sorted(both, key=lambda n: self.known[n]["date"], reverse=True)
        return [n for n in names if not NOT_CHAT.search(n)]

    def ask(self, model, system, text, images, schema):
        facts = self.known.get(model, {})
        if facts and not facts["sees"]:
            images = []
        shape = {"type": "json_schema", "json_schema": {
            "name": schema.__name__, "strict": True, "schema": to_strict_json_schema(schema)}}
        told, limit = _with_schema(system, schema), {}
        if facts.get("most"):
            limit = {"max_tokens": min(MAX_TOKENS, facts["most"])}
        # Services differ in what they understand. Each try asks for less than the one before.
        tries = [(system, images, {"response_format": shape}), (told, images, {"response_format": {
            "type": "json_object"}}), (told, images, {}), *([(told, [], {})] if images else [])]
        refused: Exception | None = None
        for instructions, pictures, extra in tries:
            content = [{"type": "text", "text": text}] + [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(p)}"}} for p in pictures]
            messages = [{"role": "system", "content": instructions},
                        {"role": "user", "content": content if pictures else text}]
            try:
                answer = self._stream(model, messages, limit | extra)
            except (self.sdk.BadRequestError, self.sdk.UnprocessableEntityError) as e:
                refused = e
                continue
            try:
                return read_answer(answer, schema)
            except (ValidationError, ValueError) as e:
                messages += [{"role": "assistant", "content": answer or "{}"}, {"role": "user", "content": _repair(e)}]
                try:
                    return read_answer(self._stream(model, messages, limit | extra), schema)
                except (ValidationError, ValueError) as again:
                    raise ProviderError(f"{model} did not return a usable plan. A larger model may manage.") from again
                except self.sdk.APIStatusError as again:
                    raise ProviderError(f"{self.name} error {again.status_code}: {again.message}") from again
        raise ProviderError(f"{self.name}: {getattr(refused, 'message', refused)}")

    def _stream(self, model: str, messages: list, extra: dict) -> str:
        def follow() -> str:
            parts, used = [], None
            with self.client.chat.completions.create(model=model, messages=messages, stream=True,
                                                     stream_options={"include_usage": True}, **extra) as stream:
                for chunk in stream:
                    used = chunk.usage or used
                    for choice in chunk.choices[:1]:
                        delta = choice.delta
                        _tell("thinking", getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                              or "")
                        if delta.content:
                            parts.append(delta.content)
                            _tell("writing", delta.content)
            _record_openai(self.provider, model, used)
            return "".join(parts)

        return self._guard(follow)

    def _guard(self, call):
        try:
            return call()
        except (self.sdk.BadRequestError, self.sdk.UnprocessableEntityError):
            raise
        except self.sdk.AuthenticationError as e:
            raise MissingCredentials(f"{self.name} rejected the API key.") from e
        except self.sdk.RateLimitError as e:
            raise ProviderError(f"{self.name}: rate limit or credit reached.") from e
        except self.sdk.APIStatusError as e:
            raise ProviderError(f"{self.name} error {e.status_code}: {e.message}") from e
        except self.sdk.APIError as e:
            raise ProviderError(f"Could not reach {self.name}.") from e


class Ollama:
    """Models on this computer or one nearby. Uses Ollama's own interface, because only there the length of the
    context can be set; with the usual one the list of tasks would be cut off without a word."""

    CONTEXT = 24_576

    def __init__(self, provider: str, name: str, url: str, api_key: str | None = None):
        self.provider, self.name = provider, name
        self.client = httpx.Client(base_url=url.removesuffix("/v1"), timeout=httpx.Timeout(900, connect=5),
                                   headers={"Authorization": f"Bearer {api_key}"} if api_key else {})

    def list_models(self) -> list[str]:
        models = self._guard(lambda: self.client.get("/api/tags", timeout=15).raise_for_status().json()["models"])
        return [m["name"] for m in sorted(models, key=lambda m: -m.get("size", 0)) if not NOT_CHAT.search(m["name"])]

    def ask(self, model, system, text, images, schema):
        facts = self._guard(lambda: self.client.post("/api/show", json={"model": model}, timeout=30)
                            .raise_for_status().json())
        skills = facts.get("capabilities") or []
        longest = next((v for k, v in (facts.get("model_info") or {}).items() if k.endswith(".context_length")),
                       self.CONTEXT)
        user = {"role": "user", "content": text}
        if images and "vision" in skills:
            user["images"] = [_b64(p) for p in images]
        request = {"model": model, "stream": True, "format": schema.model_json_schema(),
                   "messages": [{"role": "system", "content": _with_schema(system, schema)}, user],
                   "options": {"num_ctx": min(int(longest), self.CONTEXT), "temperature": 0.3},
                   "keep_alive": 0}  # makes room for the models that do the work
        if "thinking" in skills:
            request["think"] = True
        answer = self._stream(request)
        try:
            return read_answer(answer, schema)
        except (ValidationError, ValueError) as e:
            request["messages"] += [{"role": "assistant", "content": answer or "{}"},
                                    {"role": "user", "content": _repair(e)}]
            try:
                return read_answer(self._stream(request), schema)
            except (ValidationError, ValueError) as again:
                raise ProviderError(f"{model} did not return a usable plan. A larger model may manage.") from again

    def _stream(self, request: dict) -> str:
        def follow() -> str:
            parts = []
            with self.client.stream("POST", "/api/chat", json=request) as answer:
                if answer.is_error:
                    answer.read()
                    answer.raise_for_status()
                for line in answer.iter_lines():
                    data = json.loads(line or "{}")
                    if problem := data.get("error"):
                        raise ProviderError(f"{self.name}: {problem}")
                    message = data.get("message") or {}
                    _tell("thinking", message.get("thinking") or "")
                    if message.get("content"):
                        parts.append(message["content"])
                        _tell("writing", message["content"])
                    if data.get("done"):
                        usage.record(self.provider, request["model"], data.get("prompt_eval_count", 0),
                                     data.get("eval_count", 0))
            return "".join(parts)

        return self._guard(follow)

    def _guard(self, call):
        try:
            return call()
        except httpx.HTTPStatusError as e:
            try:
                problem = e.response.json().get("error", "")
            except (ValueError, AttributeError):
                problem = ""
            raise ProviderError(f"{self.name} error {e.response.status_code}: {problem}") from e
        except httpx.HTTPError as e:
            raise ProviderError(tr("local_closed", self.name)) from e
        except (KeyError, ValueError, TypeError) as e:
            raise ProviderError(f"{self.name} gave an answer that cannot be read.") from e


def open_service(provider: str, name: str, url: str, key: str | None) -> Compatible | Ollama:
    if not valid_url(url):
        raise ProviderError(f"{url} is not a safe address.")
    is_ollama = urlsplit(url).port == OLLAMA_PORT
    return (Ollama if is_ollama else Compatible)(provider, name, url, key)


def read_url(text: str) -> str:
    """What the user typed as an address, completed. Raises ValueError."""
    url = text.strip().rstrip("/")
    if "://" not in url:
        host = url.split("/")[0].split(":")[0]
        url = f"{'http' if near(host) else 'https'}://{url}"
    if not valid_url(url):
        raise ValueError(text)
    if not urlsplit(url).path:
        url += "/v1"
    return url


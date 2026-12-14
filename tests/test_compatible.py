import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_providers import PERSONA

from hugging_face_studio import compatible, providers
from hugging_face_studio.providers import ProviderError
from hugging_face_studio.schema import PersonaDraft
from hugging_face_studio.settings import Settings


@pytest.fixture
def service():
    """Answers with what `reply(path, body)` returns: (status, text)."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.asked.append(body)
            self.answer(*self.server.reply(self.path, body))

        def do_GET(self):
            self.answer(*self.server.reply(self.path, None))

        def answer(self, status, text):
            data = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/event-stream" if text.startswith("data:") else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.asked, server.url = [], f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def chat(text: str) -> str:
    chunks = [{"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m",
               "choices": [{"index": 0, "delta": {"content": part}}]} for part in (text[:9], text[9:])]
    chunks.append({"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": [],
                   "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}})
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def test_a_service_that_knows_schemas(service, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"jpeg")
    service.reply = lambda path, body: (200, chat(json.dumps(PERSONA)))
    told = []
    providers.listener.set(lambda kind, text: told.append(kind))
    client = compatible.Compatible("xai", "Grok", service.url, "k")
    assert client.ask("grok", "sys", "hi", [tmp_path / "a.jpg"], PersonaDraft).name == "Ada"
    providers.listener.set(None)
    body, = service.asked
    assert body["response_format"]["json_schema"]["strict"] and body["messages"][1]["content"][1]["type"] == "image_url"
    assert "writing" in told


def test_a_simple_service_gets_the_schema_in_words(service):
    def reply(path, body):
        if "response_format" in body:
            return 400, json.dumps({"error": {"message": "unknown field response_format"}})
        return 200, chat("<think>hm {</think>```json\n" + json.dumps(PERSONA) + "\n```")

    service.reply = reply
    assert compatible.Compatible("x", "X", service.url, "k").ask("m", "sys", "hi", [], PersonaDraft).name == "Ada"
    assert len(service.asked) == 3 and "sample_line" in service.asked[-1]["messages"][0]["content"]


def test_a_bad_answer_gets_one_more_chance(service):
    answers = iter(["{}", json.dumps(PERSONA), "{}", "nonsense"])
    service.reply = lambda path, body: (200, chat(next(answers)))
    client = compatible.Compatible("x", "X", service.url, "k")
    assert client.ask("m", "sys", "hi", [], PersonaDraft).name == "Ada"
    with pytest.raises(ProviderError, match="usable"):
        client.ask("m", "sys", "hi", [], PersonaDraft)


def test_ollama(service):
    def reply(path, body):
        if path == "/api/tags":
            return 200, json.dumps({"models": [{"name": "small", "size": 1}, {"name": "large", "size": 9},
                                               {"name": "nomic-embed-text", "size": 2}]})
        if path == "/api/show":
            return 200, json.dumps({"capabilities": ["completion"], "model_info": {"qwen3.context_length": 8192}})
        lines = [{"message": {"content": json.dumps(PERSONA)}}, {"done": True, "prompt_eval_count": 3, "eval_count": 4}]
        return 200, "\n".join(map(json.dumps, lines))

    service.reply = reply
    client = compatible.Ollama("ollama", "Ollama", f"{service.url}/v1")
    assert client.list_models() == ["large", "small"]
    assert client.ask("large", "sys", "hi", [], PersonaDraft).name == "Ada"
    body = service.asked[-1]
    assert body["options"]["num_ctx"] == 8192 and body["format"]["type"] == "object" and "think" not in body


def test_ollama_that_is_closed():
    with pytest.raises(ProviderError, match="Ollama"):
        compatible.Ollama("ollama", "Ollama", "http://127.0.0.1:9/v1").list_models()


def test_keys_travel_only_encrypted():
    assert compatible.valid_url("https://api.x.ai/v1") and compatible.valid_url("http://192.168.1.4:11434/v1")
    for url in ("http://api.x.ai/v1", "ftp://192.168.1.4", "https://a@b.c", "file:///etc/passwd", ""):
        assert not compatible.valid_url(url)
    assert compatible.read_url("192.168.1.4:11434") == "http://192.168.1.4:11434/v1"
    assert compatible.read_url("api.example.com/openai/") == "https://api.example.com/openai"


def test_the_catalog_is_shortened():
    model = {"modalities": {"input": ["text", "image"], "output": ["text"]}, "limit": {"output": 10}}
    item = {"name": "A", "api": "https://a.example/v1", "npm": "@ai-sdk/openai-compatible", "env": ["A_KEY"],
            "models": {"m": model, "painter": {"modalities": {"output": ["image"]}}}}
    found = compatible._shorten({"a": item, "b": item | {"api": "http://b.example"}, "a-coding-plan": item,
                                 "c": item | {"npm": "@ai-sdk/anthropic"}, "xai": item | {"api": None}})
    assert set(found) == {"a", "xai"} and list(found["a"]["models"]) == ["m"] and found["xai"]["name"] == "Grok (xAI)"


def test_an_added_service_is_there_after_a_restart(monkeypatch):
    monkeypatch.setattr(providers, "PROVIDERS", dict(providers.PROVIDERS))
    from hugging_face_studio import settings as module

    monkeypatch.setattr(module, "PROVIDERS", providers.PROVIDERS)
    Settings(provider="groq", services={"groq": {"name": "Groq", "url": "https://api.groq.com/openai/v1",
                                                 "env": "GROQ_API_KEY", "page": "", "local": False}}).save()
    loaded = Settings.load()
    assert loaded.provider == "groq" and not loaded.connected() and providers.PROVIDERS["groq"].name == "Groq"
    assert isinstance(providers.connect("groq", "key", "k"), compatible.Compatible)

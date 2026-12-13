"""Drive the real SDKs against a local HTTP server to check requests and response parsing."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hugging_face_studio import auth, usage
from hugging_face_studio.providers import (
    ChatGPTPlan,
    Claude,
    Gemini,
    OpenAI,
    OpenRouter,
    ProviderError,
    UsageLimit,
    effort,
    listener,
)
from hugging_face_studio.schema import PersonaDraft, Plan

PERSONA = {"name": "Ada", "character": "c", "portrait_prompt": "p", "sample_line": "s"}


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.server.body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.request_headers = dict(self.headers)
            streamed = isinstance(self.server.answer, str)
            payload = (self.server.answer if streamed else json.dumps(self.server.answer)).encode()
            self.send_response(self.server.status)
            self.send_header("Content-Type", "text/event-stream" if streamed else "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    instance = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    instance.status = 200
    instance.url = f"http://127.0.0.1:{instance.server_port}"
    threading.Thread(target=instance.serve_forever, daemon=True).start()
    yield instance
    instance.shutdown()
    instance.server_close()


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "f.jpg"
    path.write_bytes(b"jpeg")
    return path


def events(*items):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in items)


def claude_answer(text, stop="end_turn", used=None, thought=""):
    used = used or {"input_tokens": 1, "output_tokens": 1}
    message = {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "stop_reason": None,
               "stop_sequence": None, "content": [], "usage": used}
    blocks = [("thinking", {"thinking": "", "signature": ""}, {"type": "thinking_delta", "thinking": thought})]
    blocks = (blocks if thought else []) + [("text", {"text": ""}, {"type": "text_delta", "text": text})]
    parts = []
    for i, (kind, empty, delta) in enumerate(blocks):
        parts += [{"type": "content_block_start", "index": i, "content_block": {"type": kind} | empty},
                  {"type": "content_block_delta", "index": i, "delta": delta},
                  {"type": "content_block_stop", "index": i}]
    return events({"type": "message_start", "message": message}, *parts,
                  {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": used},
                  {"type": "message_stop"})


def test_claude(server, image):
    server.answer = claude_answer(json.dumps(PERSONA))
    result = Claude("k", server.url).ask("claude-opus-5-5", "sys", "hi", [image], PersonaDraft)
    assert result.name == "Ada"
    assert server.body["fallbacks"] == "default"
    assert server.body["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert "schema" in json.dumps(server.body["output_config"])
    Claude("k", server.url).ask("claude-haiku-5-5", "sys", "hi", [], PersonaDraft)
    assert "fallbacks" not in server.body
    assert server.body["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_every_request_is_counted(server):
    server.answer = claude_answer(json.dumps(PERSONA), used={
        "input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 0,
        "output_tokens_details": {"thinking_tokens": 60}})
    spent = []
    token = usage.context.set({"purpose": "plan", "run": "r1", "title": "Fox", "spent": spent})
    Claude("k", server.url).ask("claude-opus-5-5", "sys", "hi", [], PersonaDraft)
    usage.context.reset(token)
    entry = usage.load()[0]
    assert (entry.input, entry.cached, entry.output, entry.purpose, entry.run) == (1000, 5000, 100, "plan", "r1")
    assert spent == [6100] and entry.thinking == 60
    assert entry.cost == pytest.approx((1000 * 4 + 5000 * 0.2 + 100 * 20) / 1e6)


def test_thinking_can_be_followed_live(server):
    server.answer, heard = claude_answer(json.dumps(PERSONA), thought="A fox needs snow."), []
    token, level = listener.set(lambda kind, text: heard.append((kind, text))), effort.set("low")
    Claude("k", server.url).ask("claude-fable-5-2", "sys", "hi", [], PersonaDraft)
    assert heard[0] == ("thinking", "A fox needs snow.") and heard[-1][0] == "writing"
    assert server.body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert server.body["output_config"]["effort"] == "low" and "format" in server.body["output_config"]
    Claude("k", server.url).ask("claude-haiku-4-5", "sys", "hi", [], PersonaDraft)  # knows neither
    assert "thinking" not in server.body and "effort" not in server.body["output_config"]
    listener.reset(token)
    effort.reset(level)


def test_a_cut_off_answer_is_reported(server):
    server.answer = claude_answer('{"name": "Ad', "max_tokens")
    with pytest.raises(ProviderError, match="incomplete"):
        Claude("k", server.url).ask("claude-opus-5-5", "sys", "hi", [], PersonaDraft)


def test_claude_refusal(server):
    server.answer = claude_answer(json.dumps(PERSONA), "refusal")
    with pytest.raises(ProviderError, match="declined"):
        Claude("k", server.url).ask("claude-opus-5-5", "sys", "hi", [], PersonaDraft)


def test_bad_key(server):
    server.status = 401
    server.answer = {"type": "error", "error": {"type": "authentication_error", "message": "no"}}
    with pytest.raises(ProviderError, match="credentials"):
        Claude("k", server.url).ask("claude-opus-5-5", "sys", "hi", [], PersonaDraft)


def openai_answer(status="completed", **extra):
    return extra | {
        "id": "r", "object": "response", "created_at": 1, "model": "gpt", "status": status,
        "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "output": [{
            "id": "o", "type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": json.dumps(PERSONA), "annotations": []}],
        }],
    }


def openai_stream(*between):
    created = {"type": "response.created", "sequence_number": 0,
               "response": openai_answer("in_progress") | {"output": []}}
    return events(created, *between, {"type": "response.completed", "sequence_number": 9, "response": openai_answer()})


def test_chatgpt_plan_streams_within_the_limits_of_the_preview(server, image, monkeypatch):
    monkeypatch.setattr(auth.chatgpt, "access_token", lambda: "plan-token")
    created = {"type": "response.created", "sequence_number": 0,
               "response": openai_answer("in_progress") | {"output": []}}
    server.answer = events(created, {"type": "response.completed", "sequence_number": 1, "response": openai_answer()})
    assert ChatGPTPlan(server.url).ask("gpt-x", "sys", "hi", [image], PersonaDraft).name == "Ada"
    assert {k.lower(): v for k, v in server.request_headers.items()}["authorization"] == "Bearer plan-token"
    assert (server.body["stream"], server.body["store"]) == (True, False)
    assert not {"max_output_tokens", "temperature", "metadata", "truncation"} & set(server.body)

    error = {"code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}
    failed = openai_answer("failed", error=error) | {"output": []}
    server.answer = events(created, {"type": "response.failed", "sequence_number": 1, "response": failed})
    with pytest.raises(UsageLimit):
        ChatGPTPlan(server.url).ask("gpt-x", "sys", "hi", [], PersonaDraft)
    server.status, server.answer = 429, {"error": error}
    with pytest.raises(UsageLimit):
        ChatGPTPlan(server.url).ask("gpt-x", "sys", "hi", [], PersonaDraft)


def test_openrouter(server, image):
    message = {"role": "assistant", "content": json.dumps(PERSONA)}
    server.answer = {
        "id": "c", "object": "chat.completion", "created": 1, "model": "m",
        "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
    }
    assert OpenRouter("k", server.url).ask("anthropic/claude", "sys", "hi", [image], PersonaDraft).name == "Ada"
    assert server.body["response_format"]["json_schema"]["strict"] is True
    assert server.body["provider"] == {"require_parameters": True}


def test_openai(server, image):
    server.answer, heard = openai_stream({
        "type": "response.reasoning_summary_text.delta", "sequence_number": 1, "item_id": "x", "output_index": 0,
        "summary_index": 0, "delta": "Snow first."}), []
    provider, token = OpenAI("k", server.url), listener.set(lambda *news: heard.append(news))
    assert provider.ask("gpt-6.3-astra", "sys", "hi", [image], PersonaDraft).name == "Ada"
    listener.reset(token)
    assert heard[0] == ("thinking", "Snow first.")
    assert server.body["store"] is False
    assert server.body["input"][0]["content"][1]["image_url"].startswith("data:image/jpeg;base64,")
    with pytest.raises(Exception):  # noqa: B017  the canned answer is not a Plan; only the request matters
        provider.ask("gpt-6.3-astra", "sys", "hi", [], Plan)
    step = server.body["text"]["format"]["schema"]["$defs"]["Step"]
    assert set(step["required"]) == set(step["properties"])  # required by strict mode


def test_gemini(server, image):
    server.answer = {
        "id": "i", "object": "interaction", "model": "gemini", "status": "completed",
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(PERSONA)}]}],
    }
    result = Gemini("k", server.url).ask("gemini-4-carbon", "sys", "hi", [image], PersonaDraft)
    assert result.name == "Ada"
    assert server.body["store"] is False
    assert server.body["response_format"]["schema"]["title"] == "PersonaDraft"

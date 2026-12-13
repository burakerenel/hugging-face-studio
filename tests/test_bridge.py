"""Claude's way into the app: the real MCP server, the real window, only the models are missing."""

import http.client
import json
import threading
import time

import anyio
import pytest
from mcp import Client
from PySide6.QtWidgets import QApplication
from test_gui import window  # noqa: F401  the fixture

from hugging_face_studio import cluster, connect_claude, gui, mcp_server, media, peers, runner, runs
from hugging_face_studio.console import Console, sentence
from hugging_face_studio.schema import Output


@pytest.fixture
def app(window, candidates, monkeypatch, tmp_path):  # noqa: F811
    def run_step(step, candidate, inputs, voice, folder, seed, speed, cancelled, on_event, claim):
        from PIL import Image

        on_event("log", {"text": "drawing <b>now</b>"})
        path = folder / f"{step.id}.png"
        Image.new("RGB", (64, 64), "orange").save(path)
        view = media.preview(media.open_image(path), folder / f"{step.id}-view.jpg")
        return Output(step.id, step.task, "image", path, {}, [view]), {"load": 0.0, "run": 0.1}

    class NoDownloads:
        def __init__(self, *args): pass
        def wait(self, *args): pass
        def stop(self): pass

    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    monkeypatch.setattr(runner.WORKERS, "warm_up", lambda: None)
    monkeypatch.setattr(gui.hardware, "runtime_problem", lambda hw: "")
    monkeypatch.setattr(gui.notify, "send", lambda *args: None)
    main = window(mcp=True, notify=False)
    monkeypatch.setattr(main.models_page, "search", lambda *args: None)
    for c in candidates:
        c.installed = True
    main.candidates = candidates
    return main


def talk(conversation):
    """Run a conversation with the MCP server while the interface keeps going."""
    result, errors = [], []

    def work():
        try:
            async def go():
                async with Client(mcp_server.server) as client:
                    result.append(await conversation(client))
            anyio.run(go)
        except BaseException as e:
            errors.append(e)

    thread = threading.Thread(target=work)
    thread.start()
    end = time.monotonic() + 60
    while thread.is_alive() and time.monotonic() < end:
        QApplication.instance().processEvents()
        time.sleep(0.005)
    assert not thread.is_alive()
    if errors:
        raise errors[0]
    return result[0]


def test_claude_plans_and_the_app_works(app):
    async def conversation(client):
        tools = {t.name for t in (await client.list_tools()).tools}
        menu = json.loads((await client.call_tool("list_models", {})).content[0].text)
        bad = await client.call_tool("run_steps", {"title": "x", "steps": [
            {"id": "a", "task": "text-to-image", "title": "Fox", "model_id": "no/such", "prompt": "fox"}]})
        started = json.loads((await client.call_tool("run_steps", {"title": "Orange", "steps": [
            {"id": "a", "task": "text-to-image", "title": "Fox", "model_id": "org/image", "prompt": "a fox"}]},
        )).content[0].text)
        done = await client.call_tool("get_run", {"run_id": started["run_id"], "wait_seconds": 20, "with_log": True})
        return tools, menu, bad, done

    tools, menu, bad, done = talk(conversation)
    assert {"run_steps", "get_run", "studio_status", "search_hugging_face", "stop_run", "move_step"} <= tools
    assert menu["text-to-image"]["models"] == ["org/image"]
    assert bad.is_error and "not an available" in bad.content[0].text
    state = json.loads(done.content[0].text)
    assert state["state"] == "done" and state["steps"][0]["file"].endswith("a.png")
    assert any("a fox" in line for line in state["log"])
    assert done.content[1].type == "image"
    assert app.runs[0].by == "Claude" and not app.plans


def test_pictures_stay_here_when_the_user_wants_that(app):
    app.settings.share_previews = False

    async def conversation(client):
        started = json.loads((await client.call_tool("run_steps", {"title": "Orange", "steps": [
            {"id": "a", "task": "text-to-image", "title": "Fox", "model_id": "org/image", "prompt": "a fox"}]},
        )).content[0].text)
        return await client.call_tool("get_run", {"run_id": started["run_id"], "wait_seconds": 20})

    assert len(talk(conversation).content) == 1


def test_only_who_knows_the_key_gets_in(app):
    place = cluster.read_json("bridge.json", {})
    for headers in ({}, {"Authorization": "Bearer guess"},
                    {"Authorization": f"Bearer {place['token']}", "Origin": "https://example.com"},
                    {"Authorization": f"Bearer {place['token']}", "Host": "example.com"}):
        connection = http.client.HTTPConnection("127.0.0.1", place["port"], timeout=5)
        connection.request("POST", "/", json.dumps({"tool": "status"}), headers)
        assert connection.getresponse().status == 403
        connection.close()
    assert (cluster.folder() / "bridge.json").stat().st_mode & 0o077 == 0 or gui.sys.platform == "win32"
    app.open_bridge(False)
    assert not (cluster.folder() / "bridge.json").exists()
    with pytest.raises(mcp_server.ToolError, match="not open"):
        mcp_server.ask("status")


def test_the_connection_is_off_at_first(window):  # noqa: F811
    assert window().bridge is None


def test_adding_to_claude_desktop_keeps_everything_else(tmp_path, monkeypatch):
    file = tmp_path / "claude_desktop_config.json"
    monkeypatch.setattr(connect_claude, "desktop_file", lambda: file)
    before = {"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}
    file.write_text(json.dumps(before))
    copy = connect_claude.add_to_desktop()
    after = json.loads(file.read_text())
    assert after["theme"] == "dark" and set(after["mcpServers"]) == {"other", "hugging-face-studio"}
    assert json.loads(copy.read_text()) == before and connect_claude.in_desktop()
    file.write_text("{ broken")
    with pytest.raises(ValueError):
        connect_claude.add_to_desktop()
    assert file.read_text() == "{ broken"


def test_the_console_folds_long_entries_and_hides_technical_ones(window):  # noqa: F811
    window()
    journal = [{"time": 1.0, "kind": "thinking", "who": "smart", "step": "t", "text": "<i>snow</i> first",
                "seconds": 4.0},
               {"time": 2.0, "kind": "log", "who": "here", "step": "a", "text": "loading weights"}]
    console = Console(False)
    console.show_journal(journal)
    assert "4 s" in console.toPlainText() and "snow" not in console.toPlainText()
    assert "loading weights" not in console.toPlainText()
    console._toggle(gui.QUrl("#1.000000"))
    assert "<i>snow</i> first" in console.toPlainText()  # shown as text, not as markup
    console.set_advanced(True)
    assert "loading weights" in console.toPlainText()
    assert sentence({"kind": "tokens", "text": "nonsense"}) == "nonsense"


def test_the_simple_view_hides_technical_pages(window):  # noqa: F811
    main = window()
    assert main.nav["models"].isHidden() and not main.nav["explore"].isHidden()
    main.set_advanced(True)
    assert not main.nav["models"].isHidden()
    main.go("models", fade=False)
    main.set_advanced(False)
    assert main.stack.currentWidget() is main.create_page


def test_the_map_shows_who_does_what(window, candidates, monkeypatch):  # noqa: F811
    main = window(advanced=True)
    main.candidates = candidates
    page = main.computers_page
    peer = peers.Peer("p", "DESKTOP", "192.168.1.5", 1, "", "", "Titan")
    peers._keep(lambda known: [peer])
    state = {"busy": True, "cpu": 50.0, "ram": 40.0, "free_gb": 90.0,
             "hardware": {"gpu": "GTX 1650", "cpu": "x", "vram_gb": 4.0, "ram_gb": 16.0},
             "models": [{"task": "text-to-image", "model_id": "org/image", "missing_gb": 2.0, "peak_gb": 3.1}],
             "jobs": [{"task": "text-to-image", "model_id": "org/image", "title": "Fox", "prompt": "a fox",
                       "state": "downloading", "progress": 0.4, "detail": "0.8 / 2.0 GB", "began": time.time(),
                       "for": "Mac", "yours": True}]}
    page.states, page.known = [(peer, state)], True
    page.map.current = "p"
    page.show_map()
    machines = page.machines()
    assert [m.name for m in machines] == [cluster.identity()["name"], "Titan"]
    assert machines[1].jobs[0]["detail"] == "0.8 / 2.0 GB"
    cells = {page.matrix.item(y, 0).text(): page.matrix.item(y, 2).text() for y in range(page.matrix.rowCount())}
    assert cells["org/image"] == "↓  3.1 GB" and cells["org/video"] == "–"
    page.name.setText("Ofis")
    page._rename()
    assert peers.load()[0].title == "Ofis"
    page.map.resize(900, 380)
    assert page.map.rect().contains(page.map.box("p").toRect())
    main.resize(1200, 800)
    page.map.grab()


def test_the_journal_survives_a_restart(app):
    run = runs.create("a fox", [], "fast", "m")
    run.journal.append({"time": 1.0, "kind": "thinking", "who": "smart", "step": "t", "text": "snow"})
    run.journal.append({"time": 2.0, "kind": "log", "who": "here", "step": "t", "text": "x"})
    run.save()
    assert [e["kind"] for e in runs.load_all()[0].journal] == ["thinking"]

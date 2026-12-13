import http.client
import json
import ssl
import threading
import time

import pytest

from hugging_face_studio import cluster, peers, runner, runs
from hugging_face_studio.planner import Plan
from hugging_face_studio.schema import Output


@pytest.fixture
def node(mac, candidates, tmp_path, monkeypatch):
    """A real server on this computer. Both sides share one folder, but have different ids."""
    ids = iter(["helper", *["guest"] * 50])
    monkeypatch.setattr(cluster, "identity", lambda: {"id": next(ids), "name": "Büro PC"})
    monkeypatch.setattr(cluster.time, "sleep", lambda seconds: threading.Event().wait(min(seconds, 0.02)))
    node = cluster.Node(mac, lambda: candidates, port=0)
    node.start()
    yield node
    node.stop()


def join(node) -> peers.Peer:
    return peers.connect("127.0.0.1", node.port, node.code)


class NoDownloads:
    def __init__(self, *args): pass
    def wait(self, *args): pass
    def stop(self): pass


@pytest.fixture
def fake_work(monkeypatch):
    """Steps that only copy their input, and remember where they ran."""
    calls = []

    def run_step(step, candidate, inputs, voice, folder, seed, speed, cancelled, on_event, claim):
        calls.append((step.id, folder))
        on_event("progress", {"done": 1, "total": 2})
        path, view = folder / f"{step.id}.png", folder / f"{step.id}-view.jpg"
        path.write_bytes(b"made from " + b"".join(p.read_bytes() for p in inputs) + step.prompt.encode())
        view.write_bytes(b"small")
        return Output(step.id, step.task, "image", path, {"x": 1}, [view]), {"load": 1.0, "run": 2.0}

    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    monkeypatch.setattr(runner.WORKERS, "warm_up", lambda: None)
    return calls


def test_connecting_needs_the_code_and_it_works_once(node):
    code = node.code
    with pytest.raises(peers.WrongCode):
        peers.connect("127.0.0.1", node.port, "AAAA-AAAA")
    peer = peers.connect("127.0.0.1", node.port, code.lower().replace("-", " "))
    assert peers.load() == [peer] and peer.name == "Büro PC"
    assert node.code != code
    with pytest.raises(peers.WrongCode):
        peers.connect("127.0.0.1", node.port, code)
    assert peers.look(peer)["hardware"]["gpu"] == "Apple M3"
    assert peer.token not in (cluster.folder() / "guests.json").read_text()


def test_the_code_changes_after_five_wrong_tries(node):
    code = node.code
    for _ in range(5):
        with pytest.raises(peers.WrongCode):
            peers.connect("127.0.0.1", node.port, "AAAA-AAAA")
    assert node.code != code


def test_strangers_and_impostors_are_refused(node):
    peer = join(node)
    for token in ("", "guess"):
        with pytest.raises(peers.Refused) as error:
            peers.ask(peers.replace(peer, token=token), "GET", "/status")
        assert error.value.status == 401
    with pytest.raises(peers.Lost):  # another certificate: the token is not even sent
        peers.ask(peers.replace(peer, fingerprint="0" * 64), "GET", "/status")
    node.forget(next(iter(node.guests)))
    assert peers.look(peer) is None


def test_only_the_local_network_is_answered():
    assert all(map(cluster.is_local, ("192.168.1.4", "10.0.0.2", "172.16.3.1", "127.0.0.1")))
    assert not any(map(cluster.is_local, ("8.8.8.8", "100.64.1.2", "example.com", "")))


def test_files_arrive_whole_and_stay_in_their_folder(node, tmp_path):
    peer, arrived = join(node), []
    node.arrived = lambda sender, path: arrived.append(path)
    source = tmp_path / "Ürün fotoğrafı.bin"
    source.write_bytes(bytes(range(256)) * 12_000)
    peers.send_file(peer, source)
    peers.send_file(peer, source)
    assert [p.name for p in arrived] == ["Ürün fotoğrafı.bin", "Ürün fotoğrafı (2).bin"]
    assert arrived[1].read_bytes() == source.read_bytes()
    with pytest.raises((peers.Refused, peers.Lost)):  # refused before the file was read to its end
        peers._put(peer, "/inbox/..%2F..%2Fsettings.json/x", source)
    peers._put(peer, "/inbox/..%2F..%2Fsettings.json", source)
    assert arrived[2].parent == tmp_path / "received"
    assert not (tmp_path / "settings.json").exists()


def test_a_damaged_file_is_thrown_away(node, tmp_path):
    peer = join(node)
    context = ssl._create_unverified_context()
    connection = http.client.HTTPSConnection("127.0.0.1", node.port, context=context)
    connection.request("PUT", "/inbox/a.txt", b"hello", {"Authorization": f"Bearer {peer.token}", "X-SHA256": "0" * 64})
    assert connection.getresponse().status == 400
    assert not list((tmp_path / "received").iterdir())


def test_names_are_made_safe():
    assert cluster.safe_name("../../a:b.txt") == "_.._a_b.txt"
    assert cluster.safe_name("CON.txt") == "_CON.txt"
    assert cluster.safe_name("...") == "file"


def test_a_step_runs_on_the_helper(node, fake_work, make_step, tmp_path):
    peer, events = join(node), []
    picture, folder = tmp_path / "fotoğraf 1.PNG", tmp_path / "run"
    picture.write_bytes(b"pixels ")
    folder.mkdir()
    output, times = peers.run_step(peer, make_step(inputs=["file1"], prompt="blue"), [picture], None, folder, 7,
                                   "balanced", threading.Event(), lambda kind, data: events.append((kind, data)))
    assert output.path == folder / "s1.png" and output.path.read_bytes() == b"made from pixels blue"
    assert output.previews == [folder / "s1-view.jpg"] and output.data == {"x": 1} and times["run"] == 2.0
    assert ("progress", {"done": 1, "total": 2}) in events
    assert not node.jobs and not list(node.place.iterdir())  # nothing stays behind


@pytest.mark.parametrize("change", [{"id": "../../x"}, {"task": "camera-move", "model_id": ""}, {"task": "rm"}])
def test_bad_jobs_are_refused(node, make_step, change):
    peer = join(node)
    job = {"step": make_step().model_dump() | change, "inputs": [], "seed": 1, "speed": "fast"}
    with pytest.raises(peers.Refused):
        peers.ask(peer, "POST", "/jobs", job)
    with pytest.raises(peers.Refused):
        peers.ask(peer, "POST", "/jobs", job | {"step": make_step().model_dump(), "inputs": ["../a"]})


def test_a_model_the_helper_does_not_offer(node, fake_work, make_step, tmp_path):
    peer = join(node)
    with pytest.raises(runner.StepFailed, match="does not offer"):
        peers.run_step(peer, make_step(model_id="evil/model"), [], None, tmp_path, 1, "fast", threading.Event(),
                       lambda *args: None)


def test_steps_are_spread_by_who_finishes_first(make_step, candidates, mac):
    steps = [make_step("a"), make_step("b"), make_step("c", inputs=["a", "b"]), make_step("d", "camera-move", "")]
    chosen = {i: candidates[0] for i in "abc"}
    for c in candidates:
        c.installed = True
    peer = peers.Peer("p", "PC", "127.0.0.1", 1, "", "")
    state = {"busy": False, "hardware": {"backend": "mps"},
             "models": [{"task": "text-to-image", "model_id": "org/image", "missing_gb": 0}]}
    where = peers.place(steps, chosen, lambda s: 30.0, "mps", [(peer, state)])
    assert set(where) == {"b"}
    fast = state | {"hardware": {"backend": "cuda"}}
    assert set(peers.place(steps, chosen, lambda s: 30.0, "mps", [(peer, fast)])) >= {"a", "c"}
    assert "d" not in peers.place(steps, chosen, lambda s: 30.0, "mps", [(peer, fast)])
    assert not peers.place(steps, chosen, lambda s: 30.0, "mps", [(peer, state | {"models": []})])


class Planner:
    def __init__(self, plan): self.result = plan


def director(monkeypatch, steps, candidates, helpers):
    plan = Plan(title="t", steps=steps, follow_up="", answer="ok")
    monkeypatch.setattr(runs.planner, "next_plan", lambda *args: plan)
    run = runs.create("two foxes", [], "fast", "m")
    return run, runs.Director(run, lambda: None, helpers)


def test_a_run_uses_both_computers(node, fake_work, make_step, candidates, mac, monkeypatch):
    peer = join(node)
    steps = [make_step("a", prompt="1"), make_step("b", prompt="2"), make_step("c", inputs=["a", "b"], prompt="3")]
    for c in candidates:
        c.installed = True
    monkeypatch.setattr(runs.planner, "check", lambda *args: {i: candidates[0] for i in "abc"})
    run, work = director(monkeypatch, steps, candidates, peers.online)
    work.direct(None, mac, candidates, False, False)
    assert run.state == "done" and len(fake_work) == 3
    assert {n.id: n.place for n in run.nodes if n.step}["b"] == peer.name
    assert {folder == run.folder for _, folder in fake_work} == {True, False}
    made = (run.folder / "c.png").read_bytes()
    assert made == b"made from made from 1made from 23"


def test_when_a_helper_disappears_the_step_runs_here(node, fake_work, make_step, candidates, mac, monkeypatch):
    peer = join(node)
    state = peers.look(peer)
    state["hardware"]["backend"] = "cuda"
    node.stop()
    for c in candidates:
        c.installed = True
    monkeypatch.setattr(runs.planner, "check", lambda *args: {"a": candidates[0]})
    run, work = director(monkeypatch, [make_step("a")], candidates, lambda: [(peer, state)])
    work.direct(None, mac, candidates, False, False)
    assert run.state == "done" and fake_work == [("a", run.folder)]
    assert run.node("a").place == ""


def test_cancelling_stops_the_helper(node, make_step, monkeypatch, tmp_path):
    began, stopped = threading.Event(), threading.Event()

    def run_step(step, candidate, inputs, voice, folder, seed, speed, cancelled, on_event, claim):
        began.set()
        cancelled.wait(10)
        stopped.set()
        raise runner.Cancelled

    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    peer, cancelled, caught = join(node), threading.Event(), []

    def go():
        try:
            peers.run_step(peer, make_step(), [], None, tmp_path, 1, "fast", cancelled, lambda *args: None)
        except BaseException as e:
            caught.append(e)

    thread = threading.Thread(target=go)
    thread.start()
    assert began.wait(5)
    cancelled.set()
    began_at = time.monotonic()
    thread.join(20)
    assert isinstance(caught[0], runner.Cancelled) and stopped.wait(2)
    assert time.monotonic() - began_at < 3
    assert json.dumps(list(node.jobs)) == "[]"


def test_roles_and_names_decide_where_steps_run(make_step, candidates, mac):
    steps = [make_step("a"), make_step("b", computer="Titan")]
    chosen = {i: candidates[0] for i in "ab"}
    for c in candidates:
        c.installed = True
    models = [{"task": "text-to-image", "model_id": "org/image", "missing_gb": 0}]
    state = {"busy": False, "hardware": {"backend": "cpu"}, "models": models}  # slow: would never be picked
    peer = peers.Peer("p", "DESKTOP-4711", "127.0.0.1", 1, "", "", "Titan")
    helpers = [(peer, state)]
    wanted = peers.wishes(steps, chosen, helpers)
    assert wanted == {"b": "p"}
    assert set(peers.place(steps, chosen, lambda s: 30.0, "mps", helpers, wanted)) == {"b"}
    peers.give_role("image", "p")
    assert peers.wishes(steps, chosen, helpers) == {"a": "p", "b": "p"}
    peers.give_role("image", peers.HERE)
    fast = [(peer, state | {"hardware": {"backend": "cuda"}})]
    assert set(peers.place(steps, chosen, lambda s: 30.0, "mps", fast, peers.wishes(steps, chosen, fast))) == {"b"}
    peers.give_role("image", "")
    assert peers.roles() == {}


def test_a_model_too_large_for_this_computer_goes_to_the_helper(make_step, candidates):
    candidates[0].mode = ""
    peer = peers.Peer("p", "PC", "127.0.0.1", 1, "", "")
    state = {"busy": True, "hardware": {"backend": "cpu"},
             "models": [{"task": "text-to-image", "model_id": "org/image", "missing_gb": 9}]}
    wider = peers.extend(candidates, [(peer, state)])
    assert [c.mode for c in wider] == ["remote", "full"] and candidates[0].mode == ""
    assert set(peers.place([make_step("a")], {"a": wider[0]}, lambda s: 1.0, "mps", [(peer, state)])) == {"a"}


def test_a_helper_keeps_its_name(node):
    peer = join(node)
    peers.rename(peer, "  Titan   PC ")
    assert peers.load()[0].title == "Titan PC"
    assert join(node).title == "Titan PC"  # also after connecting again


def test_a_helper_tells_what_it_is_doing(node, make_step, monkeypatch, tmp_path):
    go, inside = threading.Event(), threading.Event()

    def run_step(step, candidate, inputs, voice, folder, seed, speed, cancelled, on_event, claim):
        on_event("log", {"text": f"reading {cluster.Path.home()}/x"})
        on_event("progress", {"done": 1, "total": 4})
        inside.set()
        go.wait(10)
        raise runner.StepFailed("enough")

    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    peer, heard = join(node), []

    def work():
        with pytest.raises(runner.StepFailed):
            peers.run_step(peer, make_step(prompt="secret fox"), [], None, tmp_path, 1, "fast", threading.Event(),
                           lambda kind, data: heard.append((kind, data)))

    thread = threading.Thread(target=work)
    thread.start()
    assert inside.wait(5)
    job = peers.look(peer)["jobs"][0]
    assert (job["state"], job["progress"], job["prompt"], job["yours"]) == ("running", 0.25, "secret fox", True)
    assert node.status("somebody else")["jobs"][0]["prompt"] == ""
    go.set()
    thread.join(10)
    assert ("log", {"text": "reading ~/x"}) in heard


def test_interrupting_moves_a_step_to_another_computer(node, make_step, candidates, mac, monkeypatch):
    places, started = [], threading.Event()

    def run_step(step, candidate, inputs, voice, folder, seed, speed, cancelled, on_event, claim):
        places.append(folder)
        if len(places) == 1:  # hangs until it is interrupted
            started.set()
            while not cancelled.is_set():
                threading.Event().wait(0.02)
            raise runner.Cancelled
        path = folder / f"{step.id}.png"
        path.write_bytes(b"x")
        return Output(step.id, step.task, "image", path), {"load": 0.0, "run": 1.0}

    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    monkeypatch.setattr(runner.WORKERS, "warm_up", lambda: None)
    peer = join(node)
    for c in candidates:
        c.installed = True
    monkeypatch.setattr(runs.planner, "check", lambda *args: {"a": candidates[0]})
    run, work = director(monkeypatch, [make_step("a")], candidates, peers.online)
    thread = threading.Thread(target=lambda: work.direct(None, mac, candidates, False, False))
    thread.start()
    assert started.wait(10)
    work.interrupt("a", peer.id)
    thread.join(20)
    assert run.state == "done" and run.node("a").place == peer.name
    assert places[0] == run.folder and places[1] != run.folder
    kinds = [e["kind"] for e in run.journal]
    assert kinds.index("moved") > kinds.index("step") and kinds[-1] == "finished"


def test_a_helper_judges_a_found_model_by_itself(node, monkeypatch, candidates):
    from hugging_face_studio import atlas, hub

    asked = []
    monkeypatch.setattr(atlas, "find", lambda repo, tag, hw: asked.append((repo, hw.gpu)) or "found")
    monkeypatch.setattr(atlas, "build", lambda found, hw: candidates[0])
    peers.ask(join(node), "POST", "/models", {"repo": "org/image", "tag": "text-to-image"})
    assert asked == [("org/image", "Apple M3")]
    assert [c.model_id for c in hub.added(node.hw)] == ["org/image"]

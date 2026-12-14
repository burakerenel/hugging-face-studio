import threading
import time
from dataclasses import replace

from test_cluster import director, join

from hugging_face_studio import cluster, favorites, peers, planner, runs


def test_a_small_card_says_what_is_missing(candidates):
    big = replace(candidates[0], components={"unet": 8.8}, peak_gb=8.8)
    state = {"models": [{"task": big.task, "model_id": big.model_id, "missing_gb": 0}],
             "hardware": {"os": "Windows", "arch": "x86", "ram_gb": 17.0, "backend": "cuda", "gpu": "GTX 1650 Ti",
                          "vram_gb": 4.3, "disk_free_gb": 100}}
    assert peers.obstacle(candidates[0], state) is None
    assert peers.obstacle(candidates[0], state | {"models": []})["why"]
    assert peers.obstacle(big, state | {"models": []})["why"] in ("memory", "unknown")


def test_another_address_is_used_when_the_first_is_gone(node, monkeypatch):
    peer = join(node)
    away = peers.replace(peer, host="127.0.0.9", port=node.port, others=("127.0.0.1",))
    peers._keep(lambda known: [away])
    monkeypatch.setattr(peers, "look", lambda p, timeout=3: {"id": p.id, "protocol": 2} if p.host == "127.0.0.1"
                        else None)
    monkeypatch.setattr(peers, "find", lambda seconds: [])
    assert peers.survey()[0][0].host == "127.0.0.1"
    assert peers.load()[0].host == "127.0.0.1" and "127.0.0.9" in peers.load()[0].others


def waiting(work) -> None:
    end = time.monotonic() + 10
    while not work.draft:
        assert time.monotonic() < end
        threading.Event().wait(0.01)


def preview(node, make_step, candidates, mac, monkeypatch):
    peer = join(node)
    for c in candidates:
        c.installed = True
    monkeypatch.setattr(planner, "check", lambda *args: {"a": candidates[0]})
    run, work = director(monkeypatch, [make_step("a", title="Fox")], candidates, peers.online)
    work._ask = True
    thread = threading.Thread(target=work.direct, args=(None, mac, candidates, False, False), daemon=True)
    thread.start()
    waiting(work)
    return peer, run, work, thread


def test_the_plan_waits_and_the_user_picks_the_computer(node, fake_work, make_step, candidates, mac, monkeypatch):
    peer, run, work, thread = preview(node, make_step, candidates, mac, monkeypatch)
    step = work.draft["steps"][0]
    assert [o["id"] for o in step["options"]] == [peers.HERE, peer.id] and not fake_work
    other = peer.id if step["place"] == peers.HERE else peers.HERE
    assert work.propose({"a": other})["steps"][0]["place"] == other
    work.approve({"a": peer.id})
    thread.join(10)
    assert run.state == "done" and run.node("a").place == peer.title and fake_work[0][1] != run.folder


def test_a_plan_can_be_refused(node, fake_work, make_step, candidates, mac, monkeypatch):
    _, run, work, thread = preview(node, make_step, candidates, mac, monkeypatch)
    work.cancel()
    thread.join(10)
    assert run.state == "cancelled" and not fake_work and not work.draft


def test_the_chosen_computer_does_the_work(node, fake_work, make_step, candidates, mac, monkeypatch):
    peer = join(node)
    for c in candidates:
        c.installed = True
    monkeypatch.setattr(planner, "check", lambda *args: {"a": candidates[0]})
    run, work = director(monkeypatch, [make_step("a")], candidates, peers.online)
    run.target = peer.id
    work.direct(None, mac, candidates, False, False)
    assert run.node("a").place == peer.title


def test_a_rented_computer_works_only_when_chosen(make_step, candidates):
    peer = peers.Peer("p", "Server", "203.0.113.5", 1, "", "", rented=True)
    state = {"busy": False, "hardware": {"backend": "cuda"},
             "models": [{"task": "text-to-image", "model_id": "org/image", "missing_gb": 0}]}
    steps, chosen = [make_step("a")], {"a": candidates[0]}
    assert not peers.place(steps, chosen, lambda s: 500.0, "mps", [(peer, state)])
    assert peers.place(steps, chosen, lambda s: 500.0, "mps", [(peer, state)], {"a": "p"})["a"] == peer


def test_a_smaller_model_is_offered_for_a_small_computer(candidates):
    big, small = candidates[0], replace(candidates[0], model_id="org/small")
    peer = peers.Peer("p", "PC", "192.168.1.2", 1, "", "")
    state = {"models": [{"task": small.task, "model_id": "org/small", "missing_gb": 1}]}
    assert peers.reach([big], [big, small], [(peer, state)], "") == [big]
    assert peers.reach([big], [big, small], [(peer, state)], "p") == [big, small]


def test_finished_work_becomes_a_favorite(make_step):
    run = runs.create("a fox", [], "fast", "m")
    run.nodes.append(runs.Node("a", "Fox", "image", "image", "text-to-image", state="done",
                               step=make_step("a").model_dump()))
    favorites.remember(run)
    assert favorites.load_all() == []
    run.state = "done"
    favorites.remember(run)
    favorites.remember(run)
    kept, = favorites.load_all()
    assert kept.times == 2 and kept.tasks == ("text-to-image",) and kept.models == ["image"]
    favorites.forget(kept.id)
    favorites.begin([run])  # only the very first time
    assert favorites.load_all() == []


def test_tailscale_addresses_are_known():
    assert cluster.is_tailscale("100.101.102.103") and not cluster.is_tailscale("192.168.1.4")

import threading
import types

import pytest

from hugging_face_studio import cluster, peers, rent, runner
from hugging_face_studio.schema import Output


def customer(node, credit=1.0) -> peers.Peer:
    token = rent.add_user("Ada", credit)
    return peers.connect_rented(rent.invitation("127.0.0.1", node.port, node.fingerprint, token))


def user_id() -> str:
    return next(iter(rent.users().values()))["id"]


def work(peer, step, folder):
    return peers.run_step(peer, step, [], None, folder, 1, "fast", threading.Event(), lambda *args: None)


def test_a_key_connects_and_is_kept_only_as_a_hash(node):
    peer = customer(node)
    assert peer.rented and peers.load() == [peer]
    assert peer.token not in (cluster.folder() / "tenants.json").read_text()
    state = peers.look(peer)
    assert state["account"]["left"] == rent.MICRO and "addresses" not in state


def test_wrong_keys(node):
    with pytest.raises(peers.WrongCode):
        peers.connect_rented(rent.invitation("127.0.0.1", node.port, node.fingerprint, "guess"))
    token = rent.add_user("Ada", 1)
    with pytest.raises(peers.Lost):  # another computer at this address
        peers.connect_rented(rent.invitation("127.0.0.1", node.port, "0" * 64, token))
    for text in ("", "hfs1_", "hfs1_abc", rent.invitation("bad host/", 1, "0" * 64, "t")):
        with pytest.raises(ValueError):
            rent.read_invitation(text)


def test_a_user_can_only_send_work(node, tmp_path):
    peer = customer(node)
    for method, path, data in (("POST", "/fetch", {}), ("POST", "/models", {}), ("GET", "/jobs/other/events", None)):
        with pytest.raises(peers.Refused) as error:
            peers.ask(peer, method, path, data)
        assert error.value.status == 404
    with pytest.raises((peers.Refused, peers.Lost)):
        peers.send_file(peer, cluster.folder() / "tenants.json")
    assert not (tmp_path / "received").exists()


def test_keys_do_nothing_when_renting_is_off_or_the_user_is_gone(node):
    peer = customer(node)
    node.public = False
    assert peers.look(peer) is None
    node.public = True
    assert peers.look(peer)
    rent.remove_user(user_id())
    assert peers.look(peer) is None


def test_work_is_charged_and_stops_without_credit(node, fake_work, make_step, tmp_path, monkeypatch):
    # One for every second, every disk operation and every token
    rent.Prices(hour=3600, million_io=1_000_000, gigabyte=0, thousand_tokens=1000).save()
    counts = iter([10, 10, 13, 13, 13, 13])
    monkeypatch.setattr(rent, "disk_operations", lambda pid: next(counts))
    process = types.SimpleNamespace(popen=types.SimpleNamespace(pid=1))
    plain = runner.run_step

    def run_step(*args):
        args[-1](process)
        threading.Event().wait(0.05)
        args[-1](None)
        output, times = plain(*args)
        return output, times | {"tokens": 5}

    monkeypatch.setattr(runner, "run_step", run_step)
    peer = customer(node, 8)
    (tmp_path / "run").mkdir()
    output, _ = work(peer, make_step(), tmp_path / "run")
    assert isinstance(output, Output)
    account = rent.Ledger().of(user_id())
    assert (account.steps, account.tokens) == (1, 5) and account.io in (0, 3)
    assert account.spent >= 5 * rent.MICRO and account.per_thousand_tokens >= 1000
    rent.grant(user_id(), -100)
    with pytest.raises(peers.Lost, match="credit"):
        work(peer, make_step(), tmp_path / "run")
    assert len(fake_work) == 1


def test_the_ledger_adds_up():
    ledger = rent.Ledger()
    rent.grant("u", 2)
    assert ledger.of("u").left == 2 * rent.MICRO
    rent.Prices(hour=1, million_io=10, gigabyte=1, thousand_tokens=0).save()
    rent.charge_step("u", "text-generation", "m", 1800, 50_000, 2000)
    rent.charge_traffic("u", 100_000_000)
    account = ledger.of("u")
    assert account.spent == round((0.5 + 0.5 + 0.1) * rent.MICRO) and account.io_cost == rent.MICRO // 2
    assert account.iops == pytest.approx(50_000 / 1800) and account.per_thousand_tokens == pytest.approx(0.5)
    rent.charge_step("u", "t", "m", 10, None, 0)  # disk operations are unknown on macOS
    assert ledger.of("u").iops == pytest.approx(50_000 / 1800)


def test_strangers_do_not_see_the_code(node, monkeypatch):
    monkeypatch.setattr(cluster, "is_local", lambda address: False)
    for method, path in (("GET", "/hello"), ("POST", "/pair"), ("GET", "/status")):
        with pytest.raises(peers.Refused) as error:
            peers._json(("127.0.0.1", node.port, "", ""), method, path)
        assert error.value.status == 401

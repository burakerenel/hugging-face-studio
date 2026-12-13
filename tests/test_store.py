import os
import time

import pytest

from hugging_face_studio import store
from hugging_face_studio.schema import Download

NOW = time.time()


def install(repo, size=1000, days=0.0, complete=True):
    path = store.folder(repo)
    (path / "unet").mkdir(parents=True)
    (path / "unet" / "w.safetensors").write_bytes(b"x" * size)
    download = Download(repo, "r1", {"unet/w.safetensors": size})
    store._write(path, download, download.files, complete)
    stamp = NOW - days * store.DAY
    os.utime(path / store.MARKER, (stamp, stamp))
    return download


def names(models):
    return [m.repo for m in models]


def test_complete_model_needs_no_network_and_counts_as_used():
    download = install("a/b", days=40)
    assert store.is_complete(download)
    assert store.ensure(download).name == "a--b"
    assert NOW - store.list_models()[0].last_used < 60


def test_incomplete_or_damaged_models_are_detected():
    assert not store.is_complete(install("a/partial", complete=False))
    damaged = install("a/damaged")
    (store.folder("a/damaged") / "unet" / "w.safetensors").write_bytes(b"short")
    assert not store.is_complete(damaged)


def test_prune_by_age():
    install("a/old", days=31)
    install("a/new", days=29)
    assert names(store.select_prune(store.list_models(), older_than_days=30)) == ["a/old"]


def test_prune_by_size_removes_least_recently_used_first_but_not_recent_ones():
    for repo, days in (("a/one", 3), ("a/two", 2), ("a/now", 0)):
        install(repo, days=days)
    models = store.list_models()
    each = models[0].size / 1e9
    assert names(store.select_prune(models, max_total_gb=each * 2.1)) == ["a/one"]
    assert names(store.select_prune(models, max_total_gb=0)) == ["a/one", "a/two"]


def test_delete_frees_space_and_leaves_the_rest():
    install("a/old", days=31)
    install("a/new")
    (store.paths.models_dir() / "my-notes").mkdir()
    assert store.delete([store.list_models()[0]]) >= 1000
    assert sorted(p.name for p in store.paths.models_dir().iterdir()) == ["a--new", "my-notes"]


def test_delete_refuses_anything_that_is_not_a_model_folder(tmp_path):
    outside = tmp_path / "documents"
    outside.mkdir()
    (outside / store.MARKER).write_text("{}")
    with pytest.raises(ValueError):
        store.delete([store.StoredModel("x", outside, 1, 0, True)])
    unmarked = store.paths.models_dir() / "unmarked"
    unmarked.mkdir()
    with pytest.raises(ValueError):
        store.delete([store.StoredModel("x", unmarked, 1, 0, True)])
    assert outside.exists()
    assert unmarked.exists()

import subprocess

import pytest

from hugging_face_studio import update


def git(folder, *args):
    subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True,
                   capture_output=True)


@pytest.fixture
def copies(tmp_path):
    """A repository with release v0.2.0, and a copy that has the version before."""
    source, copy = tmp_path / "source", tmp_path / "copy"
    source.mkdir()
    git(source, "init", "-b", "main")
    (source / "pyproject.toml").write_text("one")
    (source / "app.py").write_text("old")
    git(source, "add", ".")
    git(source, "commit", "-m", "one")
    subprocess.run(["git", "clone", "-q", source, copy], check=True)
    (source / "app.py").write_text("new")
    git(source, "commit", "-am", "two")
    git(source, "tag", "v0.2.0")
    return source, copy


def test_versions():
    assert update.number("v0.10.0") > update.number("0.9.9")
    assert not update.number("v1.0") and not update.number("main") and not update.number("v1.0.0; rm")


def test_the_copy_moves_to_the_release(copies, monkeypatch):
    source, copy = copies
    monkeypatch.setattr(update, "install", lambda *args: pytest.fail("nothing new to install"))
    (copy / "outputs").write_text("mine")
    update.switch(copy, "v0.2.0", None, str(source))
    assert (copy / "app.py").read_text() == "new" and (copy / "outputs").read_text() == "mine"


def test_it_goes_back_when_installing_fails(copies, monkeypatch):
    source, copy = copies
    (source / "pyproject.toml").write_text("two")
    git(source, "commit", "-am", "three")
    git(source, "tag", "v0.3.0")

    def fail(*args):
        raise subprocess.CalledProcessError(1, "pip")

    monkeypatch.setattr(update, "install", fail)
    with pytest.raises(subprocess.CalledProcessError):
        update.switch(copy, "v0.3.0", None, str(source))
    assert (copy / "app.py").read_text() == "old" and (copy / "pyproject.toml").read_text() == "one"


def test_own_changes_are_never_touched(copies, tmp_path):
    _, copy = copies
    (copy / "app.py").write_text("mine")
    with pytest.raises(update.UpdateError, match="update_changed"):
        update.check(copy)
    git(copy, "commit", "-am", "mine")
    with pytest.raises(update.UpdateError, match="update_changed"):
        update.check(copy)
    with pytest.raises(update.UpdateError, match="update_by_hand"):
        update.check(tmp_path)

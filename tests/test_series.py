"""Series: every episode starts where the one before it ended."""

from types import SimpleNamespace

import pytest
from test_gui import window  # noqa: F401
from test_scroll import settle

from hugging_face_studio import gui, media, runs, series
from hugging_face_studio.schema import Output, SeriesDraft


def draft(count=3):
    return SeriesDraft(title="Fox", cast="a small red fox with a blue scarf", look="soft watercolor", episodes=[
        {"title": f"Part {i}", "story": f"Event {i}."} for i in range(1, count + 1)])


def clip(path, *colors):
    """One second of every color, one after another."""
    inputs = [a for c in colors for a in ("-f", "lavfi", "-i", f"color={c}:s=64x96:d=1:r=10")]
    media.ffmpeg(*inputs, "-filter_complex", f"concat=n={len(colors)}:v=1:a=0", "-pix_fmt", "yuv420p", path)
    return path


def fill(run, *colors):
    """Give a run the result the engines would have made: a video, and the same with subtitles."""
    clean = clip(run.folder / "s1.mp4", *colors)
    text = clip(run.folder / "s2.mp4", "white")
    step = {"model_id": "org/painter"}
    run.nodes = [
        runs.Node("s1", "Film", task="text-to-video", step=step,
                  output=Output("s1", "text-to-video", "video", clean, {}).to_dict()),
        runs.Node("s2", "Text", task="burn-subtitles", inputs=["s1", "s0"], step={"model_id": ""},
                  output=Output("s2", "burn-subtitles", "video", text, {}).to_dict())]
    run.state, run.answer = "done", "The fox found a door."
    return run


@pytest.fixture
def fox():
    return series.create(draft(), "a fox", 30, True)


def color(path):
    return media.open_image(path).convert("RGB").getpixel((30, 40))


def test_the_next_episode_gets_the_last_frame_and_the_story_so_far(fox):
    assert series.attachments(fox, 0) == []
    run = fill(runs.create("one", [], "fast", ""), "red", "blue")
    assert series.finish(fox, 0, run, "")
    again = series.load(fox.id)
    [frame] = series.attachments(again, 1)
    red, _, blue = color(frame)
    assert blue > 200 and red < 60  # the last second, and from the version without subtitles
    text = series.request(again, 1)
    for part in ("The fox found a door.", "Event 2.", "blue scarf", "soft watercolor", "org/painter", "Part 3"):
        assert part in text
    assert "Event 3" not in text


def test_the_series_keeps_its_videos_when_the_run_is_deleted(fox):
    run = fill(runs.create("one", [], "fast", ""), "red")
    series.finish(fox, 0, run, "")
    runs.delete(run)
    assert series.load(fox.id).ready(0)


def test_a_new_first_episode_makes_the_second_one_stale(fox):
    for number in (0, 1):
        before = fox.episodes[0].made if number else ""
        series.finish(fox, number, fill(runs.create(f"n{number}", [], "fast", ""), "red"), before)
    assert not fox.stale(1) and fox.following() == 2
    old = fox.video(0)
    series.finish(fox, 0, fill(runs.create("new", [], "fast", ""), "green"), "")
    assert fox.stale(1) and not old.exists()


def test_joined_video_has_all_episodes(fox):
    for number in (0, 1):
        series.finish(fox, number, fill(runs.create(f"n{number}", [], "fast", ""), "red"), "")
    assert media.probe(series.whole(fox))["seconds"] == pytest.approx(2, abs=0.3)


def test_a_run_without_a_video_is_not_an_episode(fox):
    assert not series.finish(fox, 0, SimpleNamespace(id="x", nodes=[], answer=""), "")


def test_all_episodes_are_made_one_after_another(window, fox, monkeypatch):  # noqa: F811
    win, asked = window(), []

    def launch(request, files, *args, **kw):
        run = runs.create(request, files, "fast", "")
        asked.append((run, files))
        win.runs.insert(0, run)
        win.active = run
        return run

    monkeypatch.setattr(win, "launch", launch)
    page = win.pages["series"]
    win.go("series")
    page.open(fox.id)
    page.all.click()
    for number in range(3):
        assert len(asked) == number + 1
        run, files = asked[-1]
        assert len(files) == (number > 0)
        win.active = None
        page.ended(fill(run, "red"), *win.episodes.pop(run.id))
    settle()
    assert len(asked) == 3 and not win.marathon
    assert all(map(page.series.ready, range(3))) and not any(map(page.series.stale, range(3)))


def test_a_failed_episode_stops_the_rest(window, fox, monkeypatch):  # noqa: F811
    win = window()
    run = runs.create("x", [], "fast", "")
    win.runs.append(run)
    monkeypatch.setattr(win, "launch", lambda *a, **k: setattr(win, "active", run) or run)
    page = win.pages["series"]
    page.open(fox.id)
    page.all.click()
    assert win.marathon == {fox.id}
    win.active, run.state = None, "failed"
    page.ended(run, *win.episodes.pop(run.id))
    assert not win.marathon and page.series.following() == 0


def test_a_repeated_run_replaces_its_episode(window, fox):  # noqa: F811
    win = window()
    old = fill(runs.create("one", [], "fast", ""), "red")
    series.finish(fox, 0, old, "")
    new = fill(runs.create("one", [], "fast", ""), "green")
    page = win.pages["series"]
    page.repeated(old, new)
    page.ended(new, *win.episodes.pop(new.id))
    assert series.load(fox.id).episodes[0].made == new.id


def test_typed_changes_are_kept(window, fox):  # noqa: F811
    page = window().pages["series"]
    page.open(fox.id)
    page.cast.setPlainText("a grey cat")
    page.close_series()
    assert series.load(fox.id).cast == "a grey cat"


def test_the_page_is_in_the_menu():
    assert any("series" in names for names in gui.SECTIONS)

from dataclasses import replace

import pytest
from test_gui import window  # noqa: F401
from test_scroll import settle

from hugging_face_studio import experience, hub, planner, redo, runs
from hugging_face_studio.schema import Plan


@pytest.fixture
def models(candidates):
    for c in candidates:
        c.installed = True
    return [*candidates, replace(candidates[0], model_id="org/better"), replace(candidates[0], model_id="org/big",
                                                                                mode="")]


@pytest.fixture
def finished(make_step, models, mac, fake_work):
    """Two pictures, and a third that is made from the second."""
    def go(answer="ok"):
        run = runs.create("foxes", [], "fast", "m")
        steps = [make_step("a", prompt="one", inference_steps=4), make_step("b", prompt="two"),
                 make_step("c", task="add-text", model_id="", prompt="Hi", inputs=["b"])]
        run_plan = Plan(title="Foxes", steps=steps, follow_up="", answer=answer)
        runs.Director(run, lambda: None).direct(None, mac, models, False, False, run_plan)
        assert run.state == "done", run.error
        fake_work.clear()
        return run

    return go


@pytest.fixture(autouse=True)
def lenient(monkeypatch, models):
    """Tools and models of any kind pass; only the choice of models matters here."""
    monkeypatch.setattr(planner, "check", lambda plan, found, known, people: {
        s.id: next(c for c in found if c.model_id == s.model_id) for s in plan.steps if s.model_id})


def again(run, swaps, models, mac, remember=True, provider=None):
    todo = redo.build(run, swaps, remember)
    new = runs.create(run.request, [], "fast", "m")
    runs.Director(new, lambda: None).direct(provider, mac, models, False, False, None, None, todo)
    return new, todo


def test_only_what_changes_runs_again(finished, models, mac, fake_work):
    run = finished()
    new, todo = again(run, {"a": models[2]}, models, mac)
    assert new.state == "done" and new.answer == "ok" and [s for s, _ in fake_work] == ["a"]
    assert new.node("a").step["model_id"] == "org/better" and new.node("a").step["inference_steps"] is None
    runs.delete(run)  # the new one has files of its own
    assert all(o.path.parent == new.folder and o.path.is_file() and o.previews[0].is_file() for o in new.outputs)
    assert todo.prefer == {"text-to-image": ("text-to-image", "org/image", "org/better")}


def test_what_builds_on_a_change_runs_again_too(finished, models, mac, fake_work):
    new, _ = again(finished(), {"b": models[2]}, models, mac)
    assert [s for s, _ in fake_work] == ["b", "c"] and len(new.outputs) == 3


def test_a_stopped_run_goes_on_where_it_was(finished, models, mac, fake_work):
    run = finished()
    for node in run.nodes[2:]:
        node.state, node.output = "cancelled", None
    run.state = "cancelled"
    new, _ = again(run, {"b": models[2]}, models, mac)
    assert new.state == "done" and [s for s, _ in fake_work] == ["b", "c"]


def test_steps_the_smart_model_replaced_are_left_out(finished):
    run = finished()
    run.node("a").state, run.node("a").output = "failed", None
    run.nodes += [runs.Node("think1", "", state="done"), runs.Node("d", "", inputs=["think1"], state="done", step={})]
    run.nodes[-1].step = run.node("a").step | {"id": "d"}
    assert [n.id for n in redo.steps_of(run)] == ["b", "c", "d"]


def test_missing_files_are_made_again(finished, models, mac, fake_work):
    run = finished()
    run.outputs[1].path.unlink()
    again(run, {"a": models[2]}, models, mac)
    assert [s for s, _ in fake_work] == ["a", "b", "c"]


def test_the_smart_model_looks_again_when_it_did_before(finished, models, mac, monkeypatch):
    run, asked = finished("It shows a fox"), []
    run.journal.append({"kind": "wants", "text": "the picture", "who": "smart", "step": "think0", "time": 0})

    def next_plan(*args):
        asked.append(args)
        return Plan(title="t", steps=[], follow_up="", answer="It shows a cat")

    monkeypatch.setattr(planner, "next_plan", next_plan)
    new, _ = again(run, {"a": models[2]}, models, mac, provider=object())
    assert len(asked) == 1 and new.answer == "It shows a cat" and new.state == "done"
    new, _ = again(run, {"a": models[2]}, models, mac)
    assert new.state == "done" and new.answer == ""  # better none than one about the old picture


def test_a_drawing_style_gets_its_words_and_is_no_standard(finished, models):
    style = replace(models[0], model_id="org/pixels", components={"unet": 1, "style": 0.1},
                    note="A drawing style; always write 'pixel art' in the prompt")
    todo = redo.build(finished(), {"a": style}, True)
    assert todo.plan.steps[0].prompt == "pixel art, one" and not todo.prefer


def test_known_plans_follow_the_choice(finished, mac):
    run = finished()
    experience.learn(run, mac)
    experience.prefer("text-to-image", "org/image", "org/better")
    assert [s.model_id for s in experience.recall(run).steps] == ["org/better", "org/better", ""]


def test_the_user_changes_a_model_and_it_is_remembered(window, finished, models, monkeypatch):  # noqa: F811
    run = finished()
    main = window(preview=False)
    main.candidates, main.runs = models, [run]
    monkeypatch.setattr(main.models_page, "search", lambda *args: None)
    monkeypatch.setattr(hub, "discover", lambda *args, **kw: models)
    page = main.runs_page
    page.open(run)
    assert page.graph.swappable == {"a", "b"} and page.change.isHidden()
    menu = page._models_for("a")
    names = [x.text() for x in menu.actions() if x.text()]
    assert len(names) == 3 and "org/better" in names[1] and not any("org/big" in n for n in names)
    menu.actions()[1].trigger()
    assert not page.change.isHidden() and page.graph.swaps == {"a": "better"}
    page._redo()
    for _ in range(100):
        settle()
        if not main.busy:
            break
    assert len(main.runs) == 2 and main.runs[0].state == "done" and page.run is main.runs[0]
    assert main.settings.standards == {"text-to-image": "org/better"} and not page.swaps and not main.redos
    assert {c.model_id for c in main.standard if c.task == "text-to-image"} == {"org/better"}
    assert run.node("a").step["model_id"] == "org/image"


def test_repeated_steps_keep_their_place(finished, models, mac):
    new, _ = again(finished(), {"a": models[2]}, models, mac)
    assert [n.id for n in new.nodes] == ["think0", "a", "b", "c"]


def test_bark_is_offered_when_its_maker_is_named(candidates):
    speech = [replace(candidates[0], task="text-to-speech", model_id=m) for m in ("org/standard", "suno/bark")]
    assert hub.offered(speech, speech[:1], "hikayeyi sunoyla oku") == speech
    assert hub.offered(speech, speech[:1], "Bark kullan") == speech
    assert hub.offered(speech, speech[:1], "hikaye oku") == speech[:1]


def test_the_lucky_dialog_can_be_closed(window, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QPushButton

    from hugging_face_studio import hubpage

    monkeypatch.setattr(hubpage.atlas, "lucky", lambda *args: None)
    monkeypatch.setattr(hubpage.LuckyDialog, "_show", lambda *args: None)
    dialog = hubpage.LuckyDialog(window())
    dialog.open()
    next(b for b in dialog.findChildren(QPushButton) if b.toolTip() == "Close").click()
    settle()
    assert dialog.isHidden()

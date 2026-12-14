import pytest

from hugging_face_studio import experience, planner, runs, timing
from hugging_face_studio.schema import Plan


def finished(make_step, request="a fox", state="done", steps=(("a", "done", "", {}),)) -> runs.Run:
    run = runs.create(request, [], "fast", "m")
    runs.shutil.rmtree(run.folder)
    run.state, run.title, run.answer = state, "Fox", "Here it is"
    run.nodes = [runs.Node("think0", "", state="done")]
    run.nodes += [runs.Node(i, "Fox", "", "image", "text-to-image", ["think0"], how, error=error,
                            step=make_step(i, **changes).model_dump()) for i, how, error, changes in steps]
    return run


def test_a_plan_is_known_for_the_same_request(make_step, mac):
    run = finished(make_step)
    experience.learn(run, mac)
    plan = experience.recall(finished(make_step, "  A   FOX "))
    assert [s.id for s in plan.steps] == ["a"] and plan.answer == "Here it is"
    assert experience.recall(finished(make_step, "a dog")) is None
    experience.learn(finished(make_step, state="failed"), mac)  # it no longer works
    assert experience.recall(run) is None


def test_plans_from_before_are_taken_over_once(make_step):
    run = finished(make_step)
    experience.begin([run, finished(make_step, "a cat", state="failed")])
    assert experience.recall(run) and len(experience.load()["plans"]) == 1
    experience.forget()
    experience.begin([])
    experience.begin([run])
    assert experience.recall(run) is None


def test_lessons_name_the_problem_and_what_helped(make_step, mac):
    experience.learn(finished(make_step, steps=[
        ("a", "failed", "Out of memory", {"width": 1024}), ("b", "done", "", {"width": 512})]), mac)
    assert experience.advice() == [{"task": "text-to-image", "model_id": "org/image", "error": "Out of memory",
                                    "times": 1, "fix": {"task": "text-to-image", "model_id": "org/image",
                                                        "changed": {"width": 512}}}]


def test_a_mistake_of_the_app_is_not_held_against_a_model(make_step, mac):
    experience.learn(finished(make_step, steps=[
        ("a", "failed", "AttributeError: 'Music' object has no attribute 'tokens'", {}),
        ("b", "done", "", {"model_id": "org/other"})]), mac)
    assert not experience.advice() and "AttributeError" in experience.report(mac)


def test_the_report_tells_nothing_about_the_user(make_step, mac, tmp_path):
    secret = (r"cannot open /Users/ada/Desktop/plan.txt or C:\Users\ada\x.png from 192.168.1.4, ada@example.com, "
              "https://host/x?key=1: 'my very private sentence that is long'")
    experience.learn(finished(make_step, "secret request", steps=[("a", "failed", secret, {}), ("b", "done", "", {})]),
                     mac)
    timing.record("org/image", 1, 2, 1)
    text = experience.report(mac)
    assert "cannot open" in text and "org/image`: 2.00" in text
    for word in ("ada", "192.168", "key=1", "private", "secret", "Fox", str(tmp_path)):
        assert word not in text
    assert len(experience.issue_url(text * 60)) <= 7000


@pytest.fixture
def directed(make_step, candidates, mac, monkeypatch):
    for c in candidates:
        c.installed = True
    monkeypatch.setattr(planner, "check", lambda plan, *args: {s.id: candidates[0] for s in plan.steps})
    asked = []

    def next_plan(*args):
        asked.append(args)
        return Plan(title="t", steps=[], follow_up="", answer="sorry")

    monkeypatch.setattr(planner, "next_plan", next_plan)

    def go(provider=None):
        run = runs.create("a fox", [], "fast", "m")
        plan = Plan(title="Fox", steps=[make_step("a")], follow_up="", answer="ok")
        runs.Director(run, lambda: None).direct(provider, mac, candidates, True, False, None, plan)
        return run, asked

    return go


def test_a_known_plan_needs_no_smart_model(directed, fake_work):
    run, asked = directed()
    assert run.state == "done" and run.answer == "ok" and not asked and len(fake_work) == 1


def test_the_smart_model_helps_when_a_known_plan_fails(directed, fake_work, monkeypatch):
    def fail(*args):
        raise runs.StepFailed("broken")

    monkeypatch.setattr(runs.runner, "run_step", fail)
    run, asked = directed(object())
    assert len(asked) == 1 and "broken" in asked[0][9]
    assert run.state == "failed" and run.error == "broken"  # an answer alone is no result
    assert next(r for r in runs.load_all() if r.id == run.id).state == "failed"

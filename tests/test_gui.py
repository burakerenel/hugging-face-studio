import plistlib
import subprocess
import sys
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from test_store import install

from hugging_face_studio import auth, gui, hub, i18n, notify, runs, store
from hugging_face_studio.providers import ChatGPTPlan, Gemini
from hugging_face_studio.recipes import RECIPES
from hugging_face_studio.schema import Candidate
from hugging_face_studio.settings import Settings, get_key


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    i18n.set_language("en")
    monkeypatch.setattr(gui.hub, "discover", lambda *args, **kw: [])

    def make(**settings):
        window = gui.Window(Settings(**settings))
        windows.append(window)
        return window

    windows = []
    monkeypatch.setattr(gui.brands, "fetch", lambda owners: False)
    yield make
    for item in windows:
        item.close()
    app.processEvents()


def test_every_text_has_both_languages():
    assert all(len(pair) == 2 and all(pair) for pair in i18n.TEXT.values())


def test_storage_selects_old_models_and_deletes_them(window, monkeypatch):
    install("a/old", days=40)
    install("a/new", days=1)
    page = window().storage_page
    assert [m.repo for m in page.checked()] == ["a/old"]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    page.delete_checked()
    assert [m.repo for m in store.list_models()] == ["a/new"]
    page.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    assert page.delete.isEnabled()


def test_automatic_cleanup_is_opt_in(window):
    install("a/old", days=40)
    window()
    assert len(store.list_models()) == 1
    window(auto_prune=True, prune_days=30)
    assert store.list_models() == []


def test_settings_round_trip(window):
    page = window().settings_page
    page.provider.setCurrentIndex(page.provider.findData("gemini"))
    page.model.setCurrentText("gemini-x")
    page.check.setChecked(True)
    loaded = Settings.load()
    assert (loaded.provider, loaded.models, loaded.check_result) == ("gemini", {"gemini": "gemini-x"}, True)


@pytest.fixture
def wait():
    def until(condition, seconds=10):
        deadline = time.time() + seconds
        while not condition():
            assert time.time() < deadline, "timed out"
            QApplication.processEvents()

    return until


def test_creating_without_an_account_opens_settings(window, monkeypatch):
    monkeypatch.setattr(gui.hardware, "runtime_problem", lambda hw: "")
    view = window()
    view.create_page.use(RECIPES[5], True)
    assert view.stack.currentWidget() is view.settings_page
    assert "Connect" in view.settings_page.message.text()
    assert not view.busy


def test_chatgpt_button_signs_in_and_switches_to_the_plan(window, monkeypatch, wait):
    def sign_in(cancel, another_account):
        auth._save(auth.folder() / "chatgpt.json", {"client_id": "c", "refresh_token": "r", "email": "me@example.com"})
        return False

    monkeypatch.setattr(auth.chatgpt, "sign_in", sign_in)
    monkeypatch.setattr(ChatGPTPlan, "list_models", lambda self: ["gpt-plan"])
    view = window()
    page = view.settings_page
    assert page.login.text() == "Continue with ChatGPT"
    page.login.click()
    wait(lambda: page.model.currentText() == "gpt-plan" and not page.job)
    assert "me@example.com" in page.state.text()
    assert view.settings.uses_chatgpt_plan
    assert "Manage usage" in view.create_page.note.text()


def test_a_waiting_sign_in_can_be_cancelled(window, monkeypatch, wait):
    def sign_in(cancel, another_account):
        assert cancel.wait(10)
        raise auth.LoginCancelled

    monkeypatch.setattr(auth.chatgpt, "sign_in", sign_in)
    page = window().settings_page
    page.login.click()
    assert page.cancel_button.isVisibleTo(page)
    page.cancel_button.click()
    wait(lambda: not page.job)
    assert page.login.isVisibleTo(page)
    assert page.message.text() == ""


def test_copied_key_is_saved_on_return_only_while_waiting(window, monkeypatch, wait):
    monkeypatch.setattr(gui.QDesktopServices, "openUrl", lambda url: True)
    monkeypatch.setattr(Gemini, "list_models", lambda self: ["gemini-x"])
    page = window(provider="gemini").settings_page
    key = "AIza" + "x" * 35
    QApplication.clipboard().setText(key)
    page.check_clipboard()
    assert get_key("gemini") is None
    page.get_key.click()
    page.check_clipboard()
    assert get_key("gemini") == key
    wait(lambda: page.model.currentText() == "gemini-x")
    page.disconnect_button.click()
    wait(lambda: not page.job)
    assert get_key("gemini") is None


def test_switching_the_look_keeps_the_page_and_the_text(window, monkeypatch):
    view = window(theme="dark")
    view.create_page.prompt.setPlainText("a fox")
    view.go("explore")
    view.set_look("light")
    assert view.stack.currentWidget() is view.explore_page
    assert view.create_page.prompt.toPlainText() == "a fox"
    assert Settings.load().theme == "light"
    for name in view.pages:
        view.go(name)


def test_model_of_another_connected_account_can_be_chosen_on_the_create_page(window):
    keyring = __import__("keyring")
    keyring.set_password("hugging-face-studio", "gemini", "AIza" + "x" * 35)
    view = window()
    view.linked, view.smart_models = ["gemini"], {"gemini": ["gemini-a", "gemini-b"]}
    page = view.create_page
    page.show_models()
    index = next(i for i in range(page.model.count()) if page.model.itemData(i) == ("gemini", "gemini-b"))
    page.model.setCurrentIndex(index)
    page._pick_model()
    assert (view.settings.provider, view.settings.model) == ("gemini", "gemini-b")
    assert page.model.currentText() == "gemini-b"


def test_window_starts_in_the_middle(window):
    view = window()
    room = view.screen().availableGeometry()
    assert abs(view.geometry().center().x() - room.center().x()) < 120


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_notifications_come_from_an_app_of_our_own(window, tmp_path, monkeypatch):
    place, opened, clicks = tmp_path / "helper", [], []

    def wait(ready):
        end = time.time() + 30
        while not ready() and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.02)
        assert ready()

    window()
    monkeypatch.setattr(notify, "folder", lambda: place)
    monkeypatch.setattr(notify, "_start", opened.append)
    notify.on_click(lambda: clicks.append(1))
    notify.send("Bitti: çizim", "line\ntwo \"quoted\"")
    wait(lambda: opened)
    app = place / "Hugging Face Studio.app"
    assert opened == [["open", "-g", "-n", str(app)]]
    assert (place / "message.txt").read_text(encoding="utf-8") == 'Bitti: çizim\nline two "quoted"\n'
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "local.hugging-face-studio.notifier"
    subprocess.run(["codesign", "--verify", str(app)], check=True)
    assert not clicks
    (place / "clicked").touch()
    wait(lambda: clicks == [1])


@pytest.mark.parametrize("system, own", [("darwin", True), ("win32", True), ("linux", False)])
def test_the_microphone_uses_the_dictation_of_the_system(window, monkeypatch, system, own):
    page, calls = window().create_page, []
    monkeypatch.setattr(gui.sys, "platform", system)
    monkeypatch.setattr(gui.dictation, "start", lambda: calls.append("system") or True)
    monkeypatch.setattr(page, "_record", lambda: calls.append("model"))
    page.mic.click()
    end = time.monotonic() + 2
    while not calls and time.monotonic() < end:
        QApplication.instance().processEvents()
    monkeypatch.undo()
    assert calls == ["system" if own else "model"]


def wide_run(steps=9):
    run = runs.create("long", [], "fast", "")
    run.nodes = [runs.Node(f"s{i}", f"Step {i}", inputs=[f"s{i - 1}"] if i else [], state="done") for i in range(steps)]
    run.state = "done"
    return run


def test_a_long_pipeline_shrinks_to_fit_and_can_be_zoomed(window):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    win = window()
    win.show()
    win.show_run(wide_run())
    QApplication.processEvents()
    board = win.runs_page.graph_area
    assert board.READABLE <= board.graph.scale < 1
    board.fit()
    QApplication.processEvents()
    assert board.graph.minimumWidth() <= board.maximumViewportSize().width() + 1
    # A click finds the right box at every size.
    box = board.graph.boxes["s8"].center() * board.graph.scale
    QTest.mouseClick(board.graph, Qt.MouseButton.LeftButton, pos=QPoint(box.x(), box.y()))
    assert board.graph.current == "s8"
    board.zoom(1.5)
    QApplication.processEvents()
    win.runs_page.update_run()  # news from the run must not undo the chosen size
    assert board.graph.scale == 1.5 and board.horizontalScrollBar().maximum() > 0
    # Hold a place, on a box too, and drag: the view follows the hand.
    bar = board.horizontalScrollBar()
    bar.setValue(bar.maximum() // 2)
    before = bar.value()
    window_ = board.graph.window().windowHandle()
    shown = board.graph.visibleRegion().boundingRect()
    middle = next(board.graph.mapTo(board.viewport(), (b.center() * board.graph.scale))
                  for b in board.graph.boxes.values()
                  if shown.adjusted(110, 0, -110, 0).contains(b.center() * board.graph.scale))  # starts on a box
    spot = lambda x: board.viewport().mapTo(board.graph.window(), QPoint(x, middle.y()))  # noqa: E731
    QTest.mousePress(window_, Qt.MouseButton.LeftButton, pos=spot(middle.x()))
    QTest.mouseMove(window_, spot(middle.x() - 50))
    QTest.mouseMove(window_, spot(middle.x() - 100))
    QTest.mouseRelease(window_, Qt.MouseButton.LeftButton, pos=spot(middle.x() - 100))
    assert bar.value() == before + 100 and board.grip is None
    win.show_run(wide_run(2))
    assert board.graph.scale == 1


def test_models_are_decided_on_the_spot_unless_the_user_picks_one(window, monkeypatch):
    def one(name, task="text-to-image", installed=False):
        return Candidate(name, task, "StableDiffusionPipeline", 1, "mit", 1, {}, [], mode="full", installed=installed)

    found = [one("org/a"), one("org/b", installed=True), one("org/c"), one("org/say", "text-to-speech")]
    free = hub.choices(found, {}, {})
    assert {c.model_id for c in free} == {"org/a", "org/b", "org/c", "org/say"}
    assert hub.choices(found, {"text-to-image": "org/c"}, {})[0].note.startswith("The user prefers")
    fixed = hub.choices(found, {}, {"text-to-image": "org/c"})
    assert [c.model_id for c in fixed] == ["org/c", "org/say"]

    win, asked = window(), []
    win.candidates = found
    picker = win.create_page.models
    assert picker.picked == {} and "on the spot" in picker.knob.text()
    picker.fill()
    assert len(picker.menu.actions()) > 2
    picker._pick("text-to-image", "org/c")
    assert "c" in picker.knob.text() and not picker.drop.isHidden()
    win.create_page.prompt.setPlainText("a cat")
    monkeypatch.setattr(win, "launch", lambda *a, **k: asked.append(k["models"]) or True)
    win.create_page.start()
    assert asked == [{"text-to-image": "org/c"}] and picker.picked == {}  # the next request starts empty again


def test_models_page_filters_by_what_models_make(window):
    page = window().models_page
    image = Candidate("a/picture", "text-to-image", "StableDiffusionPipeline", 1, "mit", 1, {}, [], mode="full")
    speech = Candidate("a/voice", "text-to-speech", "chatterbox", 1, "mit", 1, {}, [], mode="full")
    heard = Candidate("a/ear", "speech-recognition", "whisper", 1, "mit", 1, {}, [], mode="full")
    page.window_.candidates = [image, speech, heard]
    page.found([image, speech, heard])
    page.kinds.buttons["audio"].click()  # what makes sound and what listens to it
    assert [page.table.isRowHidden(i) for i in range(3)] == [True, False, False]
    page.kinds.buttons[""].click()
    assert not page.table.isRowHidden(0)

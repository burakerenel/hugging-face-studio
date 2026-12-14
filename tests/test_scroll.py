import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QScrollArea
from test_gui import window  # noqa: F401

from hugging_face_studio import personas, runs


def settle():
    for _ in range(5):
        QApplication.sendPostedEvents(None, 0)
        QApplication.processEvents()
        QTest.qWait(10)


@pytest.mark.parametrize("start", [0, 900])
def test_deleting_a_run_leaves_the_list_where_it_was(window, monkeypatch, start):  # noqa: F811
    main = window()
    main.resize(1200, 800)
    main.show()
    main.runs = [runs.Run(id=f"r{n}", request=f"run {n}", speed="fast", model="m", state="done") for n in range(40)]
    main.go("runs")
    main.runs_page.reload()
    settle()
    area = main.runs_page.list.parentWidget().parent().parent()
    assert isinstance(area, QScrollArea)
    bar = area.verticalScrollBar()
    bar.setValue(start)
    settle()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    for _ in range(3):
        bins = [b for b in area.widget().findChildren(QPushButton) if b.isVisible()
                and area.viewport().rect().contains(b.mapTo(area.viewport(), QPoint(5, 5)))]
        count = len(main.runs)
        bins[2].setFocus()
        QTest.mouseClick(bins[2], Qt.MouseButton.LeftButton)
        settle()
        assert len(main.runs) == count - 1
        assert bar.value() == start


def test_deleting_a_persona_leaves_the_page_where_it_was(window, monkeypatch):  # noqa: F811
    for n in range(40):
        personas.create(f"persona {n}").save()
    main = window()
    main.resize(1200, 800)
    main.show()
    main.go("personas")
    main.pages["personas"].reload()
    settle()
    area = main.pages["personas"].grid.parentWidget().parent().parent()
    bar = area.verticalScrollBar()
    bar.setValue(700)
    settle()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    bins = [b for b in area.widget().findChildren(QPushButton) if b.toolTip() == "Delete"
            and area.viewport().rect().contains(b.mapTo(area.viewport(), QPoint(5, 5)))]
    QTest.mouseClick(bins[0], Qt.MouseButton.LeftButton)
    settle()
    assert len(personas.load_all()) == 39 and bar.value() == 700

"""메인 화면의 [EPUB 만들기]·[EPUB 보기].

원고가 모두 완료됐으면 묻지 않고 바로 만들고, 완료되지 않은 영상이 있으면 경고 창을 먼저 띄운다.
(검사는 뒤에서 도는 일꾼이 하므로 여기서는 가짜로 바꿔 둔다)
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import app.main_window as mw  # noqa: E402
from core.library import Library  # noqa: E402
from tests.test_epub import DRAFT  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeChecker:
    """검사 일꾼 대신: 시작하면 바로 '모두 통과'를 알린다."""
    def __init__(self, result, parent=None):
        self.result, self.slots = result, []
        self.progress = type("S", (), {"connect": lambda *_: None})()
        self.checked = type("S", (), {"connect": lambda _s, slot: self.slots.append(slot)})()

    def start(self):
        for slot in self.slots:
            slot(self.result, [("구조", True, "")])


@pytest.fixture
def main(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "EpubCheckWorker", FakeChecker)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)        # 결과 알림 창은 띄우지 않는다
    library = Library(str(tmp_path / "library"))
    book = library.create("시험 책")
    for vid in ("AAAAAAAAAAA", "BBBBBBBBBBB"):
        book.videos[vid] = {"title": "영상 " + vid[0], "url": "https://youtu.be/" + vid, "status": "완료"}
        with open(os.path.join(book.folder, "drafts", vid + ".md"), "w", encoding="utf-8") as f:
            f.write(DRAFT.format(title="절 " + vid[0]))
    book.toc = [{"type": "chapter", "title": "제1장", "videos": ["AAAAAAAAAAA", "BBBBBBBBBBB"]}]
    book.save()
    window = mw.MainWindow(library, str(tmp_path / "assets"))
    window.grid.item(0).setSelected(True)
    yield window
    window.close()


def warnings_shown(monkeypatch, answer):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]) or answer)
    return shown


def test_all_drafts_done_builds_without_asking(main, monkeypatch):
    shown = warnings_shown(monkeypatch, QMessageBox.Yes)
    assert main.epub_action.isEnabled() and not main.view_action.isEnabled()
    main.make_epub()
    assert not shown
    book = main.working_book(main.selected_book())
    assert os.path.isfile(book.meta["epub"]["path"]) and main.view_action.isEnabled()


def test_unfinished_drafts_warn_first_then_build(main, monkeypatch):
    book = main.working_book(main.selected_book())
    book.videos["BBBBBBBBBBB"]["status"] = "보류"
    book.save()
    shown = warnings_shown(monkeypatch, QMessageBox.Yes)
    main.make_epub()
    assert len(shown) == 1 and "1편" in shown[0] and "영상 B" in shown[0]
    assert os.path.isfile(main.working_book(main.selected_book()).meta["epub"]["path"])


def test_unfinished_drafts_cancel_builds_nothing(main, monkeypatch):
    book = main.working_book(main.selected_book())
    book.videos["BBBBBBBBBBB"]["status"] = "대기"
    book.save()
    warnings_shown(monkeypatch, QMessageBox.No)
    main.make_epub()
    assert not (main.working_book(main.selected_book()).meta.get("epub") or {}).get("path")


def test_epub_buttons_need_exactly_one_book(main):
    main.grid.clearSelection()
    assert not main.epub_action.isEnabled() and not main.view_action.isEnabled()


def test_loading_window_shows_while_building_and_closes_after(main, monkeypatch):
    seen = []
    original = mw.MainWindow.show_epub_progress
    monkeypatch.setattr(mw.MainWindow, "show_epub_progress",
                        lambda self, text: (original(self, text), seen.append(self.epub_progress.isVisible())))
    main.make_epub()
    assert seen and all(seen) and main.epub_progress is None

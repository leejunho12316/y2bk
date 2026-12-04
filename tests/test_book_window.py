"""목차 편집 확인: 장 추가, 영상을 장 안팎으로 옮기기, 장 옮기기, 규칙 위반 막기, 선택 삭제.

(마우스 끌기 자체는 자동으로 흉내 낼 수 없어, 놓을 때 실제로 부르는 move_items를 직접 부른다)
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.book_window import BookWindow  # noqa: E402
from core.book import Book  # noqa: E402

app = QApplication.instance() or QApplication([])


@pytest.fixture
def window(tmp_path):
    book = Book.create(str(tmp_path / "b"), "책")
    book.add_videos([{"id": c * 11, "title": c.upper()} for c in "abcde"])
    book.save()
    w = BookWindow(book)
    yield w
    w.close()


def saved(window):
    """저장된 book.json을 다시 읽어 [영상 이름 또는 (장 이름, [영상 이름])] 모양으로."""
    out = []
    for entry in Book.load(window.book.folder).toc:
        if entry["type"] == "chapter":
            out.append((entry["title"], [vid[0].upper() for vid in entry["videos"]]))
        else:
            out.append(entry["id"][0].upper())
    return out


def top(window, i):
    return window.tree.topLevelItem(i)


def select(window, *items):
    window.tree.clearSelection()
    for item in items:
        item.setSelected(True)


def put_in_new_chapter(window, *rows):
    """빈 장을 추가하고 고른 영상들을 그 장 안으로 옮긴 뒤, 장을 맨 위로 올린다."""
    videos = [top(window, r) for r in rows]
    window.add_chapter()
    chapter = top(window, window.tree.topLevelItemCount() - 1)
    window.tree.move_items(videos, chapter, 0)
    window.tree.move_items([chapter], None, 0)
    return chapter


def test_add_chapter_adds_empty_chapter_only(window):
    select(window, top(window, 1), top(window, 3))       # 영상을 골라 둬도 영상은 그대로, 빈 장만 맨 끝에
    window.add_chapter()
    assert saved(window) == ["A", "B", "C", "D", "E", ("새 장", [])]
    window.add_chapter()                                 # 이름이 겹치면 번호
    assert saved(window)[-1] == ("새 장 2", [])


def test_move_videos_in_and_out_of_chapter(window):
    chapter = put_in_new_chapter(window, 0)              # [새 장: A], B, C, D, E
    tree = window.tree

    assert tree.move_items([top(window, 3)], chapter, chapter.childCount())     # D를 장 안 끝으로
    assert saved(window) == [("새 장", ["A", "D"]), "B", "C", "E"]

    assert tree.move_items([chapter.child(0)], None, 3)                         # A를 장 밖, C 뒤로
    assert saved(window) == [("새 장", ["D"]), "B", "C", "A", "E"]

    assert tree.move_items([top(window, 4)], None, 0)                           # E를 맨 위로
    assert saved(window) == ["E", ("새 장", ["D"]), "B", "C", "A"]


def test_move_chapter_carries_its_videos(window):
    chapter = put_in_new_chapter(window, 4)
    window.tree.move_items([chapter], None, 4)           # A, B, C, D, [새 장: E]
    select(window, chapter, chapter.child(0))            # 장과 그 안 영상을 함께 골라도 장째로 한 번만 옮긴다
    assert window.tree.move_items(window.tree.moving_items(), None, 1)
    assert saved(window) == ["A", ("새 장", ["E"]), "B", "C", "D"]


def test_rules_block_bad_moves(window):
    put_in_new_chapter(window, 1)
    put_in_new_chapter(window, 1)                        # [새 장 2: A], [새 장: B], C, D, E
    before = saved(window)
    tree = window.tree
    assert not tree.move_items([top(window, 1)], top(window, 0), 0)    # 장 안에 장 X
    assert not tree.move_items([top(window, 2)], top(window, 3), 0)    # 영상 안에 영상 X
    assert saved(window) == before


def test_remove_selected_keeps_chapter_videos(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    chapter = put_in_new_chapter(window, 1, 2)
    window.tree.move_items([chapter], None, 2)           # A 다음 자리로 → A, [새 장: B, C], D, E
    select(window, top(window, 1), top(window, 3))       # 장과 E를 골라 삭제
    window.remove_selected()
    assert saved(window) == ["A", "B", "C", "D"]
    assert "e" * 11 not in Book.load(window.book.folder).videos


def test_rename_chapter_saves(window):
    window.add_chapter()
    chapter = top(window, window.tree.topLevelItemCount() - 1)
    window.tree.closePersistentEditor(chapter, 0)
    chapter.setText(0, "1장 시작")
    assert saved(window)[-1] == ("1장 시작", [])

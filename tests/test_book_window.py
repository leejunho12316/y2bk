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


# ---------------------------------------------------------------- 줄마다 [원고 생성]
class FakeRunner:
    """Claude를 부르지 않는 가짜 실행기. 시작된 것을 기록해 두고, finish()로 끝낸다."""
    started = []

    def __init__(self, folder, title, jobs, concurrency, model, parent=None, section_minutes=5):
        self.jobs, self.stopped, self.thread = jobs, False, None
        self.on_status, self.on_finished = [], []
        self.status_changed = _Hook(self.on_status)
        self.finished = _Hook(self.on_finished)

    def start(self):
        FakeRunner.started.append(self.jobs[0][0])

    def stop(self):
        self.stopped = True

    def finish(self, status="완료"):
        for slot in self.on_status:
            slot(self.jobs[0][0], status, "")
        for slot in self.on_finished:
            slot()


class _Hook:
    def __init__(self, slots):
        self.slots = slots

    def connect(self, slot):
        self.slots.append(slot)


@pytest.fixture
def runner_window(window, monkeypatch):
    import app.book_window as bw
    FakeRunner.started = []
    monkeypatch.setattr(bw, "PipelineRunner", FakeRunner)
    monkeypatch.setattr(bw, "book_settings", lambda book: {"model": "claude-sonnet-5-5", "concurrency": 2,
                                                           "section_minutes": 5})
    yield window
    window.runners, window.waiting = {}, []      # 닫을 때 '원고를 만드는 중' 확인 창이 뜨지 않게


def row_button(window, item):
    from app.book_window import DRAFT_COLUMN
    return window.tree.itemWidget(item, DRAFT_COLUMN)


def test_every_video_row_has_draft_button_but_chapters_do_not(window):
    chapter = put_in_new_chapter(window, 0)
    assert row_button(window, chapter) is None
    for item in window.video_items():
        assert row_button(window, item).text() == "원고 생성"
    window.book.videos["bbbbbbbbbbb"]["status"] = "완료"
    window.refresh_tree()
    texts = {i.data(0, 0x0101): row_button(window, i).text() for i in window.video_items()}
    assert texts["bbbbbbbbbbb"] == "다시 만들기" and texts["ccccccccccc"] == "원고 생성"


def test_button_starts_only_that_video_with_its_chapter(runner_window):
    w = runner_window
    put_in_new_chapter(w, 1)                 # 장 안에 B
    w.on_draft_button("bbbbbbbbbbb")
    assert FakeRunner.started == ["bbbbbbbbbbb"]
    runner = w.runners["bbbbbbbbbbb"]
    assert runner.jobs[0][2] == "새 장" and len(runner.jobs) == 1
    assert row_button(w, w.find_video_item("bbbbbbbbbbb")).text() == "진행 중"
    runner.finish()
    assert not w.runners and w.book.videos["bbbbbbbbbbb"]["status"] == "완료"
    assert row_button(w, w.find_video_item("bbbbbbbbbbb")).text() == "다시 만들기"


def test_third_video_waits_until_one_finishes(runner_window):
    w = runner_window
    for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"):
        w.on_draft_button(vid)
    assert FakeRunner.started == ["aaaaaaaaaaa", "bbbbbbbbbbb"] and w.waiting == ["ccccccccccc"]
    assert row_button(w, w.find_video_item("ccccccccccc")).text() == "대기 중"
    w.runners["aaaaaaaaaaa"].finish()
    assert FakeRunner.started[-1] == "ccccccccccc" and not w.waiting


def test_redo_clears_draft_but_keeps_transcript(runner_window, monkeypatch):
    from core.pipeline import VideoPaths
    w = runner_window
    paths = VideoPaths(w.book.folder, "aaaaaaaaaaa")
    for path in (paths.script, paths.draft, paths.before, paths.review, paths.verify):
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
    w.book.videos["aaaaaaaaaaa"]["status"] = "완료"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w.on_draft_button("aaaaaaaaaaa")
    assert os.path.exists(paths.script)
    assert not any(os.path.exists(p) for p in (paths.draft, paths.before, paths.review, paths.verify))
    assert FakeRunner.started == ["aaaaaaaaaaa"]


def test_redo_cancel_keeps_files(runner_window, monkeypatch):
    from core.pipeline import VideoPaths
    w = runner_window
    paths = VideoPaths(w.book.folder, "aaaaaaaaaaa")
    with open(paths.draft, "w", encoding="utf-8") as f:
        f.write("x")
    w.book.videos["aaaaaaaaaaa"]["status"] = "완료"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    w.on_draft_button("aaaaaaaaaaa")
    assert os.path.exists(paths.draft) and not FakeRunner.started


def test_buttons_survive_moving_rows(window):
    window.tree.move_items([top(window, 4)], None, 0)
    assert all(row_button(window, item) is not None for item in window.video_items())


def test_stop_holds_waiting_and_stops_running(runner_window):
    w = runner_window
    for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"):
        w.on_draft_button(vid)
    running = list(w.runners.values())
    w.stop_pipeline()
    assert all(r.stopped for r in running) and not w.waiting
    assert w.book.videos["ccccccccccc"]["status"] == "보류"


# ---------------------------------------------------------------- 끌어오자마자 '불러오는 중' 줄
class FakeFetcher:
    """유튜브에 묻지 않는 가짜 가져오기. 시작해도 아무것도 하지 않고, 테스트가 신호를 직접 보낸다."""
    last = None

    def __init__(self, targets, parent=None):
        self.targets = targets
        self.slots = {name: [] for name in ("progress", "fetched", "failed", "target_done", "finished")}
        for name, slots in self.slots.items():
            setattr(self, name, _Hook(slots))
        FakeFetcher.last = self

    def start(self):
        pass

    def emit(self, name, *args):
        for slot in self.slots[name]:
            slot(*args)


def test_dropped_link_shows_loading_row_until_info_arrives(window, monkeypatch):
    import app.book_window as bw
    monkeypatch.setattr(bw, "VideoFetcher", FakeFetcher)
    window.add_from_text("https://www.youtube.com/watch?v=zvYS5XtKD_c")

    # 1. 받기 전: 맨 끝에 '불러오는 중' 줄이 있고, 책(book.json)에는 들어가지 않는다
    last = top(window, window.tree.topLevelItemCount() - 1)
    assert last.text(0).startswith("불러오는 중") and row_button(window, last) is None
    assert saved(window) == ["A", "B", "C", "D", "E"]
    window.tree.move_items([top(window, 4)], None, 0)          # 받는 중에 옮겨도 그 줄은 저장되지 않는다
    assert saved(window) == ["E", "A", "B", "C", "D"]

    # 2. 받은 뒤: 그 줄이 실제 영상 줄로 바뀐다
    fetcher = FakeFetcher.last
    fetcher.emit("fetched", [{"id": "zvYS5XtKD_c", "title": "장생", "url": "u"}])
    fetcher.emit("target_done", "video", "zvYS5XtKD_c")
    texts = [top(window, i).text(0) for i in range(window.tree.topLevelItemCount())]
    assert texts[-1] == "장생" and not any(t.startswith("불러오는 중") for t in texts)


def test_failed_link_removes_loading_row(window, monkeypatch):
    import app.book_window as bw
    monkeypatch.setattr(bw, "VideoFetcher", FakeFetcher)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)
    window.add_from_text("https://youtu.be/zvYS5XtKD_c")
    FakeFetcher.last.emit("failed", "zvYS5XtKD_c", "비공개 영상")
    FakeFetcher.last.emit("target_done", "video", "zvYS5XtKD_c")
    assert window.tree.topLevelItemCount() == 5 and saved(window) == ["A", "B", "C", "D", "E"]

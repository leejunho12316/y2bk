"""원고 만들기를 화면 뒤에서 여러 편 동시에 돌린다. 결과는 신호로 화면(주 스레드)에 알린다.

book.json 저장은 화면 쪽(주 스레드)에서만 한다. 여기서는 신호만 보낸다.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal

from core.pipeline import DEFAULT_CONCURRENCY, SECTION_MINUTES, process_video


class PipelineRunner(QObject):
    """jobs: [(영상ID, 영상 정보, 장 이름), ...]를 concurrency편씩 동시에 처리한다.

    status_changed(영상ID, 상태, 설명) : 단계가 바뀔 때와 끝났을 때
    finished()                         : 모두 끝났거나 중지된 뒤
    """
    status_changed = Signal(str, str, str)
    finished = Signal()

    def __init__(self, book_folder, book_title, jobs, concurrency=DEFAULT_CONCURRENCY, model=None, parent=None,
                 section_minutes=SECTION_MINUTES):
        super().__init__(parent)
        self.book_folder = book_folder
        self.book_title = book_title
        self.jobs = list(jobs)
        self.concurrency = concurrency
        self.model = model
        self.section_minutes = section_minutes
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.run_all, daemon=True)
        self.thread.start()

    def stop(self):
        """실행 중인 claude를 끝내고, 아직 시작하지 않은 영상은 시작하지 않는다."""
        self.stop_event.set()

    def is_running(self):
        return self.thread is not None and self.thread.is_alive()

    def run_all(self):
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            for video_id, info, chapter in self.jobs:
                pool.submit(self.run_one, video_id, info, chapter)
        self.finished.emit()

    def run_one(self, video_id, info, chapter):
        if self.stop_event.is_set():
            self.status_changed.emit(video_id, "보류", "중지됨")
            return
        report = lambda status, note: self.status_changed.emit(video_id, status, note)  # noqa: E731
        status, note = process_video(self.book_folder, video_id, info, self.book_title, chapter, report,
                                     self.stop_event, self.model,
                                     self.section_minutes)
        self.status_changed.emit(video_id, status, note)

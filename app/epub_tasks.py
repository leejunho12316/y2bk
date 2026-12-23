"""메인 화면의 [EPUB 만들기]·[EPUB 보기]에서 쓰는 것들.

EPUB은 코드로만 만든다(AI 없음). 만든 뒤 검사는 뒤에서 하고, 처음 한 번은 표준 검사 도구(epubcheck·Java)를 받는다.
"""
import os

from PySide6.QtCore import QThread, Signal

from core.epub_builder import check_epub
from core.epubcheck_tool import prepare_epubcheck


def latest_epub(book):
    """마지막으로 만든 EPUB 파일 경로. 없거나 지워졌으면 None. (book.json에는 책 폴더 기준 위치로 저장돼 있다)"""
    path = (book.meta.get("epub") or {}).get("path")
    if not path:
        return None
    path = os.path.join(book.folder, path)
    return path if os.path.isfile(path) else None


def unfinished_videos(book):
    """목차에 있는데 원고가 완료되지 않은 영상들 [(영상ID, 제목, 상태)] (목차 순서)."""
    result = []
    for entry in book.toc:
        for video_id in (entry["videos"] if entry["type"] == "chapter" else [entry["id"]]):
            info = book.videos.get(video_id, {})
            if info.get("status") != "완료":
                result.append((video_id, info.get("title", video_id), info.get("status", "대기")))
    return result


class EpubCheckWorker(QThread):
    """만든 EPUB을 뒤에서 검사한다. 표준 검사 도구(epubcheck·Java)가 없으면 처음 한 번 받는다."""
    progress = Signal(str)
    checked = Signal(object, object)       # (만들기 결과, [(항목, 통과, 설명)])

    def __init__(self, result, parent=None):
        super().__init__(parent)
        self.result = result

    def run(self):
        java, jar, note = prepare_epubcheck(self.progress.emit)
        checks = check_epub(self.result["path"], self.result["sections"], java, jar)
        if note:                                   # 받기에 실패했으면 이유를 표준 검사 줄에 붙인다
            checks = [(n, ok, "%s (%s)" % (d, note) if n == "epubcheck" else d) for n, ok, d in checks]
        self.checked.emit(self.result, checks)

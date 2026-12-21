"""유튜브 정보 가져오기를 화면이 멈추지 않게 뒤에서 돌린다."""
from PySide6.QtCore import QThread, Signal

from core.youtube import fetch_videos


class VideoFetcher(QThread):
    """주소 목록 [(종류, ID), ...]을 하나씩 읽는다.

    progress(지금 번호, 전체 개수, 설명) : 하나 시작할 때마다
    fetched(영상 정보 목록)            : 하나 끝날 때마다(재생목록이면 그 안의 영상 전부)
    failed(주소, 오류 설명)            : 하나가 실패하면(나머지는 계속 읽는다)
    target_done(종류, ID)              : 하나가 끝나면(성공·실패 모두). 화면의 '불러오는 중' 줄을 지울 때 쓴다
    """
    progress = Signal(int, int, str)
    fetched = Signal(list)
    failed = Signal(str, str)
    target_done = Signal(str, str)

    def __init__(self, targets, parent=None):
        super().__init__(parent)
        self.targets = list(targets)

    def run(self):
        for number, (kind, item_id) in enumerate(self.targets, 1):
            if self.isInterruptionRequested():
                break
            self.progress.emit(number, len(self.targets), "%s %s" % ("재생목록" if kind == "playlist" else "영상", item_id))
            try:
                self.fetched.emit(fetch_videos(kind, item_id))
            except Exception as error:    # 네트워크·비공개 등 어떤 오류든 그 주소만 실패로 알리고 계속한다
                message = str(error).replace("ERROR: ", "").strip().splitlines()[0] if str(error) else type(error).__name__
                self.failed.emit(item_id, message[:200])
            self.target_done.emit(kind, item_id)

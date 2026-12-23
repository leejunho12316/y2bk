"""메인 화면의 [표지 생성]: 표지 기록 창, 화면 뒤에서 표지를 만드는 일꾼(결과는 신호로 화면에 알린다)."""
import threading

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from core.web_cover import CoverError, make_web_cover

THUMB_SIZE = QSize(160, 240)     # 기록 창의 표지 크기(2:3)


class CoverWorker(QThread):
    """progress(글)    : 지금 하는 일
    done(그림, 출처)  : 표지 JPEG 바이트와 그림 출처(dict)
    failed(사유)      : 만들지 못함("중지됨"이면 취소)
    """
    progress = Signal(str)
    done = Signal(bytes, dict)
    failed = Signal(str)

    def __init__(self, book_folder, meta, contents, model, parent=None):
        super().__init__(parent)
        self.book_folder = book_folder
        self.meta = meta
        self.contents = contents
        self.model = model          # 그 책의 설정에서 고른 모델
        self.stop_event = threading.Event()

    def stop(self):
        """실행 중인 claude를 끝내고 더 진행하지 않는다."""
        self.stop_event.set()

    def run(self):
        try:
            data, credit = make_web_cover(self.book_folder, self.meta, self.contents, self.progress.emit,
                                          self.stop_event, self.model)
        except CoverError as error:
            self.failed.emit("중지됨" if self.stop_event.is_set() else str(error))
            return
        except Exception as error:      # 뜻밖의 오류도 화면에 알린다(cmd 창이 없어서 그냥 사라지면 모른다)
            self.failed.emit("뜻밖의 오류: %s" % error)
            return
        if self.stop_event.is_set():
            self.failed.emit("중지됨")
        else:
            self.done.emit(data, credit)


class CoverHistoryDialog(QDialog):
    """[표지 생성]을 누르면 뜨는 창. 지금까지 만든 표지를 좌우로 넘겨 보고, 골라 쓰거나 새로 만든다.

    닫은 뒤 choice: "generate"(새로 만들기), "stop"(만드는 중인 것 멈추기), "use"(고른 표지 쓰기, chosen에 항목), None
    """

    def __init__(self, title, entries, current_file, generating, parent=None):
        super().__init__(parent)
        self.setWindowTitle("표지 생성 - %s" % title)
        self.choice, self.chosen = None, None
        self.current_file = current_file

        # 1. 만든 표지들을 가로로 늘어놓는다(최근 것이 왼쪽). 지금 쓰는 표지에는 '사용 중'
        self.strip = QListWidget()
        self.strip.setViewMode(QListView.IconMode)
        self.strip.setFlow(QListView.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Static)
        self.strip.setIconSize(THUMB_SIZE)
        self.strip.setSpacing(10)
        self.strip.setFixedHeight(THUMB_SIZE.height() + 70)
        self.strip.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        for entry in reversed(entries):
            made = entry.get("made", "")[:16].replace("T", " ")
            label = made + ("\n사용 중" if entry["file"] == current_file else "")
            item = QListWidgetItem(QIcon(QPixmap(entry["path"])), label)
            item.setData(Qt.UserRole, entry)
            credit = entry.get("credit") or {}
            item.setToolTip("\n".join(x for x in (credit.get("author"), credit.get("page_url")) if x) or made)
            self.strip.addItem(item)
            if entry["file"] == current_file:
                self.strip.setCurrentItem(item)
        self.strip.itemSelectionChanged.connect(self.update_buttons)
        self.strip.itemDoubleClicked.connect(lambda _item: self.use_selected())
        empty = QLabel("아직 만든 표지가 없습니다. [생성]을 누르면 인터넷에서 그림을 찾아 표지를 만듭니다.")
        empty.setVisible(not entries)

        # 2. 아래 버튼: 이 표지 사용 / 생성(만드는 중이면 생성 중지) / 취소
        self.use_button = QPushButton("이 표지 사용", clicked=self.use_selected)
        self.generate_button = QPushButton("생성 중지" if generating else "생성", clicked=self.generate_or_stop)
        self.generate_button.setToolTip("만드는 중입니다. 누르면 멈춥니다" if generating else
                                        "Claude가 인터넷에서 그림을 찾아 새 표지를 만듭니다(몇 분 걸립니다)")
        self.generating = generating
        cancel = QPushButton("취소", clicked=self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(QLabel("더블 클릭하거나 [이 표지 사용]을 누르면 그 표지로 바꿉니다."))
        buttons.addStretch()
        for button in (self.use_button, self.generate_button, cancel):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(empty if not entries else self.strip)
        layout.addLayout(buttons)
        self.resize(820, 0)
        self.update_buttons()

    def selected_entry(self):
        items = self.strip.selectedItems()
        return items[0].data(Qt.UserRole) if items else None

    def update_buttons(self):
        entry = self.selected_entry()
        self.use_button.setEnabled(entry is not None and entry["file"] != self.current_file)

    def use_selected(self):
        entry = self.selected_entry()
        if entry is not None and entry["file"] != self.current_file:
            self.choice, self.chosen = "use", entry
            self.accept()

    def generate_or_stop(self):
        self.choice = "stop" if self.generating else "generate"
        self.accept()

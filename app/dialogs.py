"""작은 팝업 창들: 새로 만들기·메타데이터 수정(같은 입력 칸 + 오른쪽 표지 올리기), 영상 주소 입력."""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout)

from core.cover import IMAGE_EXTENSIONS
from core.settings import MAX_CONCURRENCY, MIN_CONCURRENCY, MODELS, load_settings, save_settings

COVER_PREVIEW = (180, 270)      # 표지 미리보기 크기(2:3)
KEEP_COVER = object()           # 표지를 건드리지 않음

# 메타데이터 칸: (book.json 키, 화면에 보일 이름)
META_FIELDS = (("title", "제목"), ("author", "저자"), ("publisher", "출판사"), ("language", "언어"))


class AddUrlsDialog(QDialog):
    """영상·재생목록 주소를 여러 줄로 받는다. 확인을 누르면 text()로 꺼낸다."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("영상 추가")
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText(
            "유튜브 영상 또는 재생목록 주소를 한 줄에 하나씩 붙여 넣으세요.\n\n"
            "예시)\nhttps://www.youtube.com/watch?v=zvYS5XtKD_c\n"
            "https://www.youtube.com/playlist?list=PLQHZl1lKSrD07JP2QkmErGVJ3fNKBPP33")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("추가")
        buttons.button(QDialogButtonBox.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text_edit)
        layout.addWidget(buttons)
        self.resize(560, 300)

    def text(self):
        return self.text_edit.toPlainText()


class CoverPreview(QLabel):
    """표지 미리보기. 그림 파일을 끌어다 놓으면 file_dropped(경로)를 알린다."""
    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(*COVER_PREVIEW)
        self.setAlignment(Qt.AlignCenter)
        self.setAcceptDrops(True)
        self.setStyleSheet("QLabel { border: 1px dashed #c3c8cf; border-radius: 4px; background: #f6f7f9; color: #8a9099; }")

    def show_image(self, path):
        if path:
            self.setPixmap(QPixmap(path).scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.setPixmap(QPixmap())
            self.setText("표지 없음\n\n그림을 끌어다 놓거나\n아래 버튼으로 고르세요")

    @staticmethod
    def image_path(mime):
        for url in mime.urls() if mime.hasUrls() else []:
            path = url.toLocalFile()
            if path.lower().endswith(IMAGE_EXTENSIONS):
                return path
        return None

    def dragEnterEvent(self, event):
        if self.image_path(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.file_dropped.emit(self.image_path(event.mimeData()))
        event.acceptProposedAction()


class MetadataDialog(QDialog):
    """책의 메타데이터(제목·저자·출판사·언어·설명)를 입력하거나 고친다. 확인을 누르면 values()로 꺼낸다.
    제목만 필수이고 나머지는 비워 둬도 된다."""

    def __init__(self, meta, parent=None, window_title="메타데이터 수정", cover_path=None):
        super().__init__(parent)
        self.setWindowTitle(window_title)
        self.current_cover = cover_path
        self.cover_choice = KEEP_COVER      # KEEP_COVER: 그대로, 경로: 새 그림, None: 표지 빼기

        # 1. 한 줄 칸들
        form = QFormLayout()
        self.edits = {}
        for key, label in META_FIELDS:
            edit = QLineEdit(meta.get(key, ""))
            self.edits[key] = edit
            form.addRow(label, edit)

        # 2. 여러 줄 설명 칸
        self.description_edit = QPlainTextEdit(meta.get("description", ""))
        self.description_edit.setFixedHeight(110)
        form.addRow("설명", self.description_edit)

        # 3. 확인/취소
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("확인")
        buttons.button(QDialogButtonBox.Cancel).setText("취소")
        buttons.accepted.connect(self.accept_if_valid)
        buttons.rejected.connect(self.reject)
        # 4. 오른쪽 표지: 미리보기 + 고르기/빼기
        self.cover_preview = CoverPreview()
        self.cover_preview.file_dropped.connect(self.choose_cover)
        self.cover_preview.show_image(cover_path)
        pick = QPushButton("표지 올리기", clicked=self.pick_cover)
        self.clear_cover_button = QPushButton("표지 빼기", clicked=lambda: self.choose_cover(None))
        self.clear_cover_button.setEnabled(bool(cover_path))
        cover_buttons = QHBoxLayout()
        cover_buttons.addWidget(pick)
        cover_buttons.addWidget(self.clear_cover_button)
        cover_column = QVBoxLayout()
        cover_column.addWidget(QLabel("표지"))
        cover_column.addWidget(self.cover_preview)
        cover_column.addLayout(cover_buttons)
        cover_column.addStretch()

        body = QHBoxLayout()
        body.addLayout(form, 1)
        body.addSpacing(16)
        body.addLayout(cover_column)
        layout = QVBoxLayout(self)
        layout.addLayout(body)
        layout.addWidget(buttons)
        self.edits["title"].setPlaceholderText("필수")
        for key in ("author", "publisher"):
            self.edits[key].setPlaceholderText("선택")
        self.description_edit.setPlaceholderText("선택")
        self.edits["title"].setFocus()
        self.resize(720, 0)

    def pick_cover(self):
        pattern = " ".join("*" + ext for ext in IMAGE_EXTENSIONS)
        path, _ = QFileDialog.getOpenFileName(self, "표지 그림 고르기", "", "그림 파일 (%s)" % pattern)
        if path:
            self.choose_cover(path)

    def choose_cover(self, path):
        """표지를 고르거나(path) 뺀다(None). 실제 저장은 확인을 눌렀을 때 한다."""
        if path and QPixmap(path).isNull():
            QMessageBox.warning(self, self.windowTitle(), "그림을 읽을 수 없습니다:\n%s" % os.path.basename(path))
            return
        self.cover_choice = path
        self.cover_preview.show_image(path)
        self.clear_cover_button.setEnabled(bool(path))

    def accept_if_valid(self):
        if not self.edits["title"].text().strip():
            QMessageBox.warning(self, self.windowTitle(), "제목을 입력하세요.")
            self.edits["title"].setFocus()
            return
        self.accept()

    def values(self):
        result = {key: edit.text().strip() for key, edit in self.edits.items()}
        result["description"] = self.description_edit.toPlainText().strip()
        result["language"] = result["language"] or "ko"
        return result


class NewBookDialog(MetadataDialog):
    """새로 만들기: 메타데이터 수정과 같은 칸을 빈 채로 보여 준다. 제목만 입력해도 만들 수 있다."""

    def __init__(self, parent=None):
        super().__init__({"language": "ko"}, parent, window_title="새로 만들기")

    def title(self):
        return self.values()["title"]


class SettingsDialog(QDialog):
    """설정: 원고 생성 모델, 동시에 처리할 편수, (선택) epubcheck 검사용 java·jar 위치."""

    def __init__(self, parent=None, path=None):
        super().__init__(parent)
        self.setWindowTitle("설정")
        self.path = path
        values = load_settings(path) if path else load_settings()

        # 1. 원고 생성
        self.model_box = QComboBox()
        for model_id, label in MODELS:
            self.model_box.addItem(label, model_id)
        self.model_box.setCurrentIndex(max(0, self.model_box.findData(values["model"])))
        self.concurrency_box = QSpinBox(minimum=MIN_CONCURRENCY, maximum=MAX_CONCURRENCY, value=values["concurrency"])
        self.concurrency_box.setSuffix("편")

        # 2. EPUB 검사(선택)
        self.java_edit = QLineEdit(values["java_path"], placeholderText="비워 두면 PATH의 java 사용")
        self.jar_edit = QLineEdit(values["epubcheck_jar"], placeholderText="비워 두면 epubcheck 검사를 건너뜀")

        form = QFormLayout()
        form.addRow(QLabel("<b>원고 생성</b>"))
        form.addRow("모델", self.model_box)
        form.addRow("동시에 처리", self.concurrency_box)
        form.addRow(QLabel('<span style="color:#7a8089;">원고 작성과 검수에 여기서 고른 모델을 씁니다.</span>'))
        form.addRow(QLabel("<b>EPUB 검사 (선택)</b>"))
        form.addRow("java", self.path_row(self.java_edit, "java 실행 파일", "java (java.exe java)"))
        form.addRow("epubcheck.jar", self.path_row(self.jar_edit, "epubcheck.jar", "jar 파일 (*.jar)"))

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("저장")
        buttons.button(QDialogButtonBox.Cancel).setText("취소")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.resize(560, 0)

    def path_row(self, edit, title, pattern):
        row = QHBoxLayout()
        row.addWidget(edit)
        pick = QPushButton("찾기")
        pick.clicked.connect(lambda: self.pick_file(edit, title, pattern))
        row.addWidget(pick)
        return row

    def pick_file(self, edit, title, pattern):
        path, _ = QFileDialog.getOpenFileName(self, title, "", pattern)
        if path:
            edit.setText(path)

    def values(self):
        return {"model": self.model_box.currentData(), "concurrency": self.concurrency_box.value(),
                "java_path": self.java_edit.text().strip(), "epubcheck_jar": self.jar_edit.text().strip()}

    def save(self):
        try:
            save_settings(self.values(), self.path) if self.path else save_settings(self.values())
        except OSError as error:
            QMessageBox.warning(self, "설정", "설정을 저장하지 못했습니다.\n\n%s" % error)
            return
        self.accept()

"""책 작업 창(메인과 별도 창).

영상 목록이 곧 목차다. 한 목록 안에서 모두 편집한다. 책으로 만들면 장은 책의 장, 영상 한 편은 그 장의 절이 된다.
    - 영상을 끌어서 위아래로 옮기면 책에 실리는 순서가 바뀐다
    - [장 추가]로 장을 만들고, 영상을 장 위에 놓으면 그 장에 들어간다(장 밖으로 꺼낼 수도 있다)
    - 장 이름은 더블 클릭(또는 F2)으로 고친다
    - [원고 일괄 생성]: 완료되지 않은 영상 전부를 목차 순서대로 만든다(동시 실행 수만큼씩)
    - [원고 폴더]: 작성된 원고(md 파일)가 있는 drafts 폴더를 탐색기로 연다
    - [영상 추가] 또는 브라우저에서 유튜브 링크를 끌어다 놓아 영상을 넣는다
    - [선택 삭제]: 영상은 책에서 빼고, 장은 지우되 안의 영상은 그 자리에 남긴다
    - 영상 줄 오른쪽 [원고 생성]으로 그 영상 한 편의 원고를 만든다(끝난 영상은 [다시 만들기])
    - 목록 왼쪽 여백에서 위아래로 끌면 그 사이 줄을 한꺼번에 고른다(줄 위에서 끌면 옮기기)
    - 영상 제목을 더블 클릭하면 절 이름을 고친다(EPUB의 절 제목이 된다. 비우면 원고의 제목으로 돌아간다)
    - 채널명을 더블 클릭하면 그 영상 페이지를, 상태의 '완료'를 더블 클릭하면 그 원고(md 파일)를 연다
"""
import os

from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMessageBox, QPlainTextEdit, QSplitter, QPushButton, QToolButton,
                               QRubberBand, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from app.dialogs import AddUrlsDialog, SettingsDialog
from app.pipeline_runner import PipelineRunner
from core.book import now_text
from core.pipeline import VideoPaths
from app.video_fetcher import VideoFetcher
from core.settings import MODELS, book_settings
from core.youtube import find_youtube_urls, format_duration

KIND_ROLE = Qt.UserRole          # "chapter" 또는 "video"
VIDEO_ID_ROLE = Qt.UserRole + 1
STATUS_COLUMN = 2
DRAFT_COLUMN = 3                 # 줄마다 [원고 생성] 버튼
# 상태별 글자색: 진행 중은 파랑, 완료는 초록, 보류는 빨강, 대기는 회색
STATUS_COLORS = {"대기": "#9aa0a8", "대본": "#2f6fdc", "원고": "#2f6fdc", "검수": "#2f6fdc", "확인": "#2f6fdc",
                 "완료": "#1f8a4c", "보류": "#c9372c"}

# 상태 도움말(? 버튼을 누르면 말풍선으로 보인다)
STATUS_HELP = [("대기", "아직 시작하지 않았거나 차례를 기다리는 중"),
               ("대본", "유튜브에서 자막을 받는 중"),
               ("원고", "Claude가 자막을 읽고 원고(절)를 쓰는 중"),
               ("검수", "Claude가 원고를 자막과 대조해 검수하고 고치는 중"),
               ("확인", "검수에서 고친 내용이 원고에 들어갔는지 프로그램이 확인하는 중"),
               ("완료", "원고가 끝났습니다. EPUB에 이 절이 들어갑니다"),
               ("보류", "멈췄습니다. 상태에 마우스를 올리면 사유가 보입니다. "
                        "줄의 [원고 생성]을 다시 누르면 멈춘 단계부터 이어서 합니다")]

STYLE = """
QMainWindow, QWidget#panel { background: #ffffff; }
QLabel#panelTitle { font-size: 15px; font-weight: bold; color: #1f2329; padding: 2px 0; }
QLabel#dropHint { color: #8a9099; padding: 2px 0 6px 0; }
QPushButton { padding: 5px 12px; border: 1px solid #d5d9de; border-radius: 6px; background: #fafbfc; }
QPushButton:hover { background: #f0f3f6; }
QPushButton:disabled { color: #b5bac1; border-color: #eceef1; }
QTreeWidget { border: 1px solid #e3e6ea; border-radius: 8px; padding: 4px 4px 4px 16px; background: #ffffff; }
QTreeWidget::item { padding: 5px 2px; }
QTreeWidget::item:selected { background: #e8f1fe; color: #111; }
QTreeWidget[dropping="true"] { border: 2px dashed #4a8df8; background: #f5f9ff; }
QToolButton#helpButton { border: 1px solid #c3c8cf; border-radius: 10px; background: #ffffff; color: #5f6670;
                         font-weight: bold; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }
QToolButton#draftButton { padding: 2px 8px; border: 1px solid #d5d9de; border-radius: 5px; background: #fafbfc;
                          color: #2b3038; }
QToolButton#draftButton:hover { background: #eef3fb; border-color: #4a8df8; color: #2f6fdc; }
QToolButton#draftButton:disabled { color: #9aa0a8; border-color: #eceef1; background: #ffffff; }
QToolButton#helpButton:hover { background: #eef3fb; border-color: #4a8df8; color: #2f6fdc; }
"""


class HelpBubble(QFrame):
    """? 버튼 위에 뜨는 말풍선. 바깥을 누르면 닫힌다."""

    def __init__(self, html_text, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #c9ced6; border-radius: 8px; }"
                           "QLabel { border: none; color: #2b3038; }")
        label = QLabel(html_text)
        label.setWordWrap(True)
        label.setTextFormat(Qt.RichText)
        label.setFixedWidth(380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.addWidget(label)

    def show_above(self, widget):
        """버튼 바로 위에 띄운다. 화면 위쪽을 넘으면 화면 안으로 내린다."""
        self.adjustSize()
        top_left = widget.mapToGlobal(QPoint(0, -self.height() - 6))
        screen = widget.screen().availableGeometry()
        top_left.setY(max(screen.top(), top_left.y()))
        top_left.setX(min(max(screen.left(), top_left.x()), screen.right() - self.width()))
        self.move(top_left)
        self.show()


def status_help_html():
    rows = "".join('<tr><td style="padding:3px 10px 3px 0; color:%s; white-space:nowrap;"><b>%s</b></td>'
                   '<td style="padding:3px 0;">%s</td></tr>' % (STATUS_COLORS[name], name, text)
                   for name, text in STATUS_HELP)
    return '<b>절 상태</b><table style="margin-top:6px;">%s</table>' % rows


def youtube_text_from_mime(mime):
    """끌어다 놓은 데이터에서 주소가 들어 있을 만한 글자를 모두 모은다(링크, 일반 글자, HTML 속 링크)."""
    chapters = [url.toString() for url in mime.urls()] if mime.hasUrls() else []
    if mime.hasText():
        chapters.append(mime.text())
    if mime.hasHtml():
        chapters.append(mime.html())
    return "\n".join(chapters)


MIN_COLUMN_WIDTH = 40
START_WIDTHS = {1: 150, STATUS_COLUMN: 56, DRAFT_COLUMN: 96}     # 제목 칸은 남는 폭을 모두 쓴다


class PinHeader(QHeaderView):
    """목차 목록 위의 가는 줄. 글자 없이, 제목|채널, 채널|상태 사이에만 작은 핀을 그린다(버튼 칸은 폭 고정)."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setFixedHeight(14)
        self.setSectionsClickable(False)
        self.setHighlightSections(False)

    def paintSection(self, painter, rect, logical_index):
        painter.save()
        painter.fillRect(rect, QColor("#ffffff"))
        if logical_index < STATUS_COLUMN:                     # 상태 칸 오른쪽(버튼 앞)부터는 핀이 없다
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#dde0e4"))       # 옅은 회색
            painter.drawRoundedRect(QRectF(rect.right() - 2, rect.center().y() - 5, 4, 10), 2, 2)
        painter.restore()


class FirstColumnEditDelegate(QStyledItemDelegate):
    """제목 칸(첫 칸)만 고칠 수 있게 한다. 채널·상태 칸을 더블 클릭하면 고치기 대신 링크·원고를 연다."""

    def createEditor(self, parent, option, index):
        if index.column() != 0:
            return None
        return super().createEditor(parent, option, index)


class TocTree(QTreeWidget):
    """영상과 장을 한 목록에서 끌어 옮기는 목차.

    규칙: 장 안에는 영상만 들어간다(장 안에 장 X, 영상 안에 무엇도 X).
    안에서 옮기면 order_changed, 브라우저에서 유튜브 주소를 놓으면 urls_dropped(글자)를 알린다.
    """
    order_changed = Signal()
    urls_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(4)        # 제목 | 채널 · 길이 | 상태 | [원고 생성]
        # 목록 위 가는 줄: 칸 사이 핀을 끌어 칸 폭을 바꾼다(핀 왼쪽 칸이 커지면 오른쪽 칸이 그만큼 작아진다)
        self.setHeader(PinHeader(self))
        self.setHeaderHidden(False)
        self.fitting = False
        header = self.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(MIN_COLUMN_WIDTH)
        for column in range(STATUS_COLUMN):
            header.setSectionResizeMode(column, QHeaderView.Interactive)
        header.setSectionResizeMode(STATUS_COLUMN, QHeaderView.Fixed)     # 상태 칸 폭은 채널|상태 핀으로만
        header.setSectionResizeMode(DRAFT_COLUMN, QHeaderView.Fixed)      # 버튼 칸은 폭 고정
        for column, width in START_WIDTHS.items():
            header.resizeSection(column, width)
        header.sectionResized.connect(self.on_column_resized)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 왼쪽 여백에서 끌 때 보이는 사각형. 목록 전체(여백 포함) 위에 그려야 여백 쪽이 잘리지 않는다
        self.band = QRubberBand(QRubberBand.Rectangle, self)
        self.band_start = None
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDrop)        # 안에서 옮기기 + 브라우저에서 놓기
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.setItemDelegate(FirstColumnEditDelegate(self))     # 이름 고치기는 제목 칸에서만
        self.setAnimated(True)
        self.setIndentation(22)
        self.invisibleRootItem().setFlags(self.invisibleRootItem().flags() | Qt.ItemIsDropEnabled)

    # ---------------------------------------------------------------- 칸 폭
    def on_column_resized(self, column, old, new):
        """핀을 끌면 그 핀 오른쪽 칸이 반대로 줄거나 늘어, 전체 폭은 목록 폭 그대로다."""
        if self.fitting or column >= STATUS_COLUMN:
            return
        self.fitting = True
        header = self.header()
        right = header.sectionSize(column + 1)
        delta = min(new - old, right - MIN_COLUMN_WIDTH)        # 오른쪽 칸은 최소 폭까지만 줄인다
        header.resizeSection(column, old + delta)
        header.resizeSection(column + 1, right - delta)
        self.fitting = False

    def resizeEvent(self, event):
        """창 크기가 바뀌면 늘거나 준 폭은 제목 칸이 맡는다."""
        super().resizeEvent(event)
        self.fitting = True
        header = self.header()
        others = sum(header.sectionSize(c) for c in range(1, DRAFT_COLUMN + 1))
        header.resizeSection(0, max(MIN_COLUMN_WIDTH, self.viewport().width() - others))
        self.fitting = False

    # ---------------------------------------------------------------- 왼쪽 여백에서 끌어 고르기
    def event(self, event):
        """목록 왼쪽 여백(줄 바깥)에서 누르고 위아래로 끌면 그 사이 줄을 한꺼번에 고른다.
        줄 위에서 끌면 줄이 옮겨지므로, 여러 줄을 고를 때는 여백에서 끈다. Ctrl을 누르면 지금 고른 것에 더한다."""
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            point = self.viewport().mapFromGlobal(event.globalPosition().toPoint())
            if not self.viewport().rect().contains(point):          # 줄이 아닌 자리(여백)를 눌렀다
                self.band_start = point
                self.band_adding = bool(event.modifiers() & Qt.ControlModifier)
                self.select_band(point)
                self.band.show()
                self.band.raise_()
                return True
        elif kind == QEvent.MouseMove and self.band_start is not None:
            self.select_band(self.viewport().mapFromGlobal(event.globalPosition().toPoint()))
            return True
        elif kind == QEvent.MouseButtonRelease and self.band_start is not None:
            self.band.hide()
            self.band_start = None
            return True
        return super().event(event)

    def select_band(self, point):
        """누른 곳부터 지금 마우스 자리까지 사각형을 그리고, 그 사각형에 걸친 줄을 고른다."""
        area = QRect(self.band_start, point).normalized()
        self.show_band(area)
        # 고를 범위는 줄이 있는 곳 안으로 당긴다. 모서리가 줄 밖에 있으면 Qt가 마지막 줄까지 전부 고르기 때문
        flags = QItemSelectionModel.Select if self.band_adding else QItemSelectionModel.ClearAndSelect
        rows_bottom = self.rows_bottom()
        top, bottom = max(0, area.top()), min(area.bottom(), rows_bottom, self.viewport().height() - 1)
        if top > bottom:                                    # 줄이 없는 곳(마지막 줄 아래)만 덮었다
            if not self.band_adding:
                self.clearSelection()
            return
        left, right = max(0, area.left()), min(area.right(), self.viewport().width() - 1)
        self.setSelection(QRect(QPoint(left, top), QPoint(max(left, right), bottom)), flags | QItemSelectionModel.Rows)

    def rows_bottom(self):
        """보이는 마지막 줄의 아래 끝(줄 영역 기준). 줄이 없으면 -1."""
        count = self.topLevelItemCount()
        if not count:
            return -1
        last = self.topLevelItem(count - 1)
        if last.isExpanded() and last.childCount():
            last = last.child(last.childCount() - 1)
        return self.visualItemRect(last).bottom()

    def show_band(self, area):
        """줄 영역 기준 사각형(area)을 목록 전체 기준으로 옮겨 그린다. 위로는 핀 줄 아래, 아래로는 목록 끝에서 멈춘다."""
        rect = area.translated(self.viewport().geometry().topLeft())
        floor = self.header().geometry().bottom() + 1 if self.header().isVisible() else self.viewport().geometry().top()
        rect.setTop(max(rect.top(), floor))
        rect.setBottom(min(rect.bottom(), self.viewport().geometry().bottom()))
        self.band.setGeometry(rect)

    # ---------------------------------------------------------------- 놓는 자리 계산
    def drop_target(self, event):
        """지금 놓으면 들어갈 자리 (부모 장 또는 None=맨 바깥, 그 안의 몇 번째)."""
        target = self.itemAt(event.position().toPoint())
        position = self.dropIndicatorPosition()
        if target is None or position == QAbstractItemView.OnViewport:
            return None, self.topLevelItemCount()
        parent = target.parent()
        siblings_index = (parent.indexOfChild(target) if parent else self.indexOfTopLevelItem(target))
        if position == QAbstractItemView.OnItem:
            return target, target.childCount()
        if position == QAbstractItemView.AboveItem:
            return parent, siblings_index
        # 펼친 장의 바로 아래 선에 놓으면 그 장의 첫 영상 자리로 본다(화면에서 그 자리로 보이므로)
        if target.data(0, KIND_ROLE) == "chapter" and target.isExpanded() and target.childCount():
            return target, 0
        return parent, siblings_index + 1

    def moving_items(self):
        """옮길 줄들(화면 순서). 장을 골랐으면 그 장 안의 영상은 장과 함께 가므로 따로 넣지 않는다."""
        chosen = self.selectedItems()
        chosen = [item for item in chosen if item.parent() is None or item.parent() not in chosen]
        return sorted(chosen, key=lambda item: self.visualItemRect(item).top())

    def move_allowed(self, items, parent):
        """장은 맨 바깥에만, 영상은 맨 바깥이나 장 안에만 놓을 수 있다."""
        if parent is None:
            return True
        if parent.data(0, KIND_ROLE) != "chapter" or parent in items:
            return False
        return all(item.data(0, KIND_ROLE) == "video" for item in items)

    def move_items(self, items, parent, row):
        """줄들을 parent(None=맨 바깥)의 row 자리로 옮긴다. 옮겼으면 True."""
        # 1. 같은 부모 안에서 앞쪽 줄이 빠지면 들어갈 자리가 그만큼 당겨진다
        if not items or not self.move_allowed(items, parent):
            return False
        root = self.invisibleRootItem()
        destination = parent or root
        for item in items:
            if (item.parent() or root) is destination and destination.indexOfChild(item) < row:
                row -= 1

        # 2. 빼서 차례로 끼운다(펼침 상태는 유지)
        expanded = {id(item): item.isExpanded() for item in items}
        for item in items:
            (item.parent() or root).removeChild(item)
        for offset, item in enumerate(items):
            destination.insertChild(row + offset, item)
            item.setExpanded(expanded[id(item)])
        if parent is not None:
            parent.setExpanded(True)

        # 3. 옮긴 줄을 다시 골라 둔다
        self.clearSelection()
        for item in items:
            item.setSelected(True)
        self.order_changed.emit()
        return True

    @staticmethod
    def from_outside(event):
        return event.source() is None and bool(find_youtube_urls(youtube_text_from_mime(event.mimeData())))

    def set_dropping(self, on):
        self.setProperty("dropping", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    # ---------------------------------------------------------------- 끌어다 놓기
    def dragEnterEvent(self, event):
        if self.from_outside(event):
            self.set_dropping(True)
            event.acceptProposedAction()
        elif event.source() is self:
            super().dragEnterEvent(event)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self.from_outside(event):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)        # 놓을 자리 표시선을 그린다
        if event.isAccepted() and not self.move_allowed(self.moving_items(), self.drop_target(event)[0]):
            event.ignore()

    def dragLeaveEvent(self, event):
        self.set_dropping(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        """옮기기는 Qt에 맡기지 않고 move_items로 직접 한다(규칙을 지키고, 저장 시점을 확실히 하려고)."""
        self.set_dropping(False)
        if self.from_outside(event):
            self.urls_dropped.emit(youtube_text_from_mime(event.mimeData()))
            event.acceptProposedAction()
            return
        parent, row = self.drop_target(event)
        moved = self.move_items(self.moving_items(), parent, row)
        # 복사로 끝났다고 알려야 Qt가 원래 줄을 한 번 더 지우지 않는다
        event.setDropAction(Qt.CopyAction)
        event.accept() if moved else event.ignore()
        self.viewport().update()


class BookWindow(QMainWindow):
    closed = Signal(str)        # 창이 닫히면 책 ID를 알린다(메인에서 같은 책 창을 두 번 열지 않게)

    def __init__(self, book, parent=None):
        super().__init__(parent)
        self.book = book
        self.fetchers = []      # 진행 중인 가져오기(창을 닫을 때 멈춘다)
        self.pending = []       # 정보를 받는 중인 주소 [(종류, ID)]. 목록 맨 끝에 '불러오는 중' 줄로 보인다
        self.runners = {}       # 원고를 만드는 중인 영상: {영상ID: PipelineRunner}
        self.waiting = []       # 동시 실행 수가 차서 차례를 기다리는 영상ID
        self.filling = False    # 목록을 다시 그리는 중에는 이름 바뀜 알림을 무시한다
        self.setWindowTitle("책 작업 - %s" % book.title)
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)       # 목록 밖(창 아무 곳)에 놓아도 받는다
        self.setCentralWidget(self.build_panel())
        self.refresh_tree()
        self.resize(900, 760)

    # ---------------------------------------------------------------- 화면 만들기
    def build_panel(self):
        panel = QWidget(objectName="panel")
        title = QLabel("목차 편집", objectName="panelTitle")
        hint = QLabel("브라우저에서 링크를 끌어오세요.", objectName="dropHint")
        hint.setWordWrap(True)
        self.add_button = QPushButton("영상 추가", clicked=self.ask_urls)
        self.chapter_button = QPushButton("장 추가", clicked=self.add_chapter)
        self.remove_button = QPushButton("선택 삭제", clicked=self.remove_selected)
        self.settings_button = QPushButton("설정", clicked=self.open_settings)
        self.settings_button.setToolTip("이 책의 원고 생성 설정(모델, 동시에 처리, 이어 쓰기 구간)")
        self.tree = TocTree()
        self.tree.order_changed.connect(self.on_order_changed)
        self.tree.urls_dropped.connect(self.add_from_text)
        self.tree.itemDoubleClicked.connect(self.on_item_double_clicked)
        # 열 수 있는 칸 위에서는 손가락 모양 커서. 마우스 움직임 추적(setMouseTracking)은 켜지 않는다:
        # 켜면 줄 오른쪽 버튼에 마우스를 올리기만 해도 그 줄이 선택돼, [선택 삭제]가 엉뚱한 줄을 지운다
        self.tree.viewport().installEventFilter(self)
        self.tree.itemChanged.connect(self.on_item_renamed)
        self.tree.itemSelectionChanged.connect(self.update_buttons)

        buttons = QHBoxLayout()
        buttons.addWidget(title)
        buttons.addStretch()
        for button in (self.add_button, self.chapter_button, self.remove_button, self.settings_button):
            buttons.addWidget(button)
        # 아래: 원고 버튼들과 진행 기록
        self.stop_button = QPushButton("중지", clicked=self.stop_pipeline)
        self.stop_button.setEnabled(False)
        self.help_button = QToolButton(objectName="helpButton", text="?")
        self.help_button.setToolTip("절 상태 설명")
        self.help_button.setCursor(Qt.PointingHandCursor)
        self.help_button.clicked.connect(self.show_status_help)
        self.all_drafts_button = QPushButton("원고 일괄 생성", clicked=self.make_all_drafts)
        self.all_drafts_button.setToolTip("완료되지 않은 영상의 원고를 목차 순서대로 한 번에 만듭니다")
        self.drafts_button = QPushButton("원고 폴더", clicked=self.open_drafts_folder)
        self.drafts_button.setToolTip("작성된 원고(md 파일)가 있는 drafts 폴더를 엽니다")
        run_bar = QHBoxLayout()
        run_bar.addWidget(QLabel("로그", objectName="dropHint"))
        run_bar.addWidget(self.help_button)
        run_bar.addStretch()
        for button in (self.all_drafts_button, self.stop_button, self.drafts_button):
            run_bar.addWidget(button)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setMaximumBlockCount(2000)

        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addLayout(buttons)
        top_layout.addWidget(hint)
        top_layout.addWidget(self.tree)
        top_layout.addLayout(run_bar)
        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self.log_view)
        splitter.setSizes([600, 140])
        layout = QVBoxLayout(panel)
        layout.addWidget(splitter)
        return panel

    def video_item(self, video_id):
        """영상 한 줄: 절 이름 | 채널 · 길이. 절 이름(첫 칸)만 고칠 수 있고, 안에 무엇도 넣을 수 없다."""
        info = self.book.videos.get(video_id, {})
        detail = " · ".join(x for x in (info.get("channel"), format_duration(info.get("duration"))) if x)
        item = QTreeWidgetItem([info.get("section_title") or info.get("title", video_id), detail, "", ""])
        item.setData(0, KIND_ROLE, "video")
        item.setData(0, VIDEO_ID_ROLE, video_id)
        item.setToolTip(0, "%s\n%s" % (info.get("title", video_id), info.get("url", "")))
        item.setForeground(1, Qt.gray)
        self.show_status(item, info.get("status", "대기"), info.get("note", ""))
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled | Qt.ItemIsEditable)
        return item

    def pending_item(self, kind, item_id):
        """정보를 받는 중인 주소 한 줄(흐린 글자). 고르거나 옮길 수 없고, 책에는 저장되지 않는다."""
        what = "재생목록" if kind == "playlist" else "영상"
        item = QTreeWidgetItem(["불러오는 중… (%s %s)" % (what, item_id), "", "", ""])
        item.setData(0, KIND_ROLE, "pending")
        font = QFont(self.tree.font())
        font.setItalic(True)
        item.setFont(0, font)
        item.setForeground(0, QColor("#9aa0a8"))
        item.setFlags(Qt.ItemIsEnabled)
        return item

    def chapter_item(self, title, expanded=True):
        """장 한 줄: 굵은 이름. 이름을 고칠 수 있고, 영상을 안에 놓을 수 있다."""
        item = QTreeWidgetItem([title, ""])
        item.setData(0, KIND_ROLE, "chapter")
        font = QFont(self.tree.font())
        font.setBold(True)
        item.setFont(0, font)
        item.setForeground(1, Qt.gray)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled
                      | Qt.ItemIsEditable)
        return item

    def refresh_tree(self):
        """book.toc 순서대로 목록을 다시 그린다. 펼침 상태는 그대로 둔다."""
        # 1. 지금 접혀 있는 장을 기억한다
        collapsed = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())
                     if self.tree.topLevelItem(i).data(0, KIND_ROLE) == "chapter"
                     and not self.tree.topLevelItem(i).isExpanded()}

        # 2. 다시 채운다
        self.filling = True
        self.tree.clear()
        for entry in self.book.toc:
            if entry["type"] == "chapter":
                chapter = self.chapter_item(entry["title"])
                chapter.addChildren([self.video_item(vid) for vid in entry["videos"]])
                self.tree.addTopLevelItem(chapter)
                chapter.setExpanded(entry["title"] not in collapsed)
            else:
                self.tree.addTopLevelItem(self.video_item(entry["id"]))
        for kind, item_id in self.pending:
            self.tree.addTopLevelItem(self.pending_item(kind, item_id))
        self.filling = False
        self.attach_row_buttons()
        self.update_buttons()

    def video_items(self):
        """목록의 영상 줄 전부(화면 순서)."""
        items = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for item in [top] + [top.child(j) for j in range(top.childCount())]:
                if item.data(0, KIND_ROLE) == "video":
                    items.append(item)
        return items

    def attach_row_buttons(self):
        """영상 줄마다 오른쪽에 [원고 생성] 버튼을 붙인다(목록을 다시 그리거나 끌어 옮긴 뒤마다)."""
        for item in self.video_items():
            video_id = item.data(0, VIDEO_ID_ROLE)
            button = QToolButton(objectName="draftButton")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, vid=video_id: self.on_draft_button(vid))
            self.tree.setItemWidget(item, DRAFT_COLUMN, button)
            self.update_row_button(item)

    def update_row_button(self, item):
        """상태에 맞게 줄 버튼 글자를 바꾼다: 원고 생성 / 대기 중 / 진행 중 / 다시 만들기."""
        button = self.tree.itemWidget(item, DRAFT_COLUMN)
        if button is None:
            return
        video_id = item.data(0, VIDEO_ID_ROLE)
        if video_id in self.runners:
            text, enabled, tip = "진행 중", False, "원고를 만드는 중입니다"
        elif video_id in self.waiting:
            text, enabled, tip = "대기 중", False, "앞 영상이 끝나면 시작합니다"
        elif self.book.videos.get(video_id, {}).get("status") == "완료":
            text, enabled, tip = "다시 만들기", True, "원고와 검수 기록을 지우고 처음부터 다시 씁니다"
        else:
            text, enabled, tip = "원고 생성", True, "이 영상 한 편의 원고를 만듭니다(멈춘 단계가 있으면 거기부터)"
        button.setText(text)
        button.setEnabled(enabled)
        button.setToolTip(tip)

    def show_status(self, item, status, note):
        """영상 줄 오른쪽에 상태를 색으로 보이고, 마우스를 올리면 사유가 보이게 한다. 줄 버튼도 맞춘다."""
        item.setText(STATUS_COLUMN, status)
        item.setForeground(STATUS_COLUMN, QColor(STATUS_COLORS.get(status, "#555")))
        video_id = item.data(0, VIDEO_ID_ROLE)
        item.setToolTip(STATUS_COLUMN, video_id + ".md" if status == "완료" else (note or status))
        font = item.font(STATUS_COLUMN)
        font.setUnderline(status == "완료")                 # 누를 수 있다는 표시
        item.setFont(STATUS_COLUMN, font)
        self.update_row_button(item)

    def find_video_item(self, video_id):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for item in [top] + [top.child(j) for j in range(top.childCount())]:
                if item.data(0, VIDEO_ID_ROLE) == video_id:
                    return item
        return None

    def is_running(self):
        return bool(self.runners or self.waiting)

    def update_buttons(self):
        running = self.is_running()
        self.remove_button.setEnabled(bool(self.tree.selectedItems()) and not running)
        self.stop_button.setEnabled(running)
        self.all_drafts_button.setEnabled(bool(self.book.videos))

    # ---------------------------------------------------------------- 목록 → book.toc 저장
    def toc_from_tree(self):
        toc = []
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, KIND_ROLE) == "chapter":
                videos = [item.child(j).data(0, VIDEO_ID_ROLE) for j in range(item.childCount())]
                toc.append({"type": "chapter", "title": item.text(0), "videos": videos})
            elif item.data(0, KIND_ROLE) == "video":
                toc.append({"type": "video", "id": item.data(0, VIDEO_ID_ROLE)})
        return toc

    def save_tree(self):
        self.book.toc = self.toc_from_tree()
        self.book.save()

    def on_order_changed(self):
        """끌어 옮기면 저장하고, 옮기며 사라진 줄 버튼을 다시 붙인다."""
        self.save_tree()
        self.attach_row_buttons()

    def on_item_renamed(self, item, column):
        """장 이름·절 이름을 고치면 저장한다. 장 이름을 비우면 원래 이름으로 돌린다."""
        if self.filling or column != 0:
            return
        if item.data(0, KIND_ROLE) == "video":
            self.rename_section(item)
            return
        if item.data(0, KIND_ROLE) != "chapter":
            return
        if not item.text(0).strip():
            self.refresh_tree()
            return
        self.save_tree()

    def rename_section(self, item):
        """절 이름을 book.json의 section_title에 저장한다. EPUB을 만들 때 원고의 제목 대신 이 이름을 쓴다.
        비우면 지정을 지워 원고의 제목으로 돌아간다(목록에는 영상 제목이 보인다). 영상 제목(title)은 그대로 둔다."""
        info = self.book.videos.get(item.data(0, VIDEO_ID_ROLE))
        if info is None:
            return
        name = item.text(0).strip()
        if name and name != (info.get("section_title") or info.get("title")):
            info["section_title"] = name
        elif not name:
            info.pop("section_title", None)
        self.book.save()
        self.filling = True                                 # 아래 글자 바꾸기로 이 알림이 또 오지 않게
        item.setText(0, info.get("section_title") or info.get("title", ""))
        self.filling = False

    # ---------------------------------------------------------------- 장 추가
    def add_chapter(self):
        """빈 장을 목록 맨 끝에 만든다. 영상은 끌어다 장 위에 놓아 따로 넣는다."""
        # 1. 이름: '새 장', 겹치면 번호를 붙인다
        names = {c["title"] for c in self.book.chapters()}
        name, number = "새 장", 2
        while name in names:
            name, number = "새 장 %d" % number, number + 1

        # 2. 맨 끝에 빈 장을 넣는다
        chapter = self.chapter_item(name)
        self.tree.addTopLevelItem(chapter)
        chapter.setExpanded(True)

        # 3. 저장하고 바로 이름을 고칠 수 있게 한다
        self.save_tree()
        self.tree.clearSelection()
        self.tree.setCurrentItem(chapter)
        self.tree.scrollToItem(chapter)
        self.tree.editItem(chapter, 0)

    # ---------------------------------------------------------------- 영상 추가
    def ask_urls(self):
        dialog = AddUrlsDialog(self)
        if dialog.exec() == AddUrlsDialog.Accepted:
            self.add_from_text(dialog.text())

    def add_from_text(self, text):
        """글자에서 유튜브 주소를 찾아 뒤에서 가져온다. 주소가 없으면 알린다."""
        # 1. 주소를 찾는다
        targets = find_youtube_urls(text)
        if not targets:
            QMessageBox.information(self, "영상 추가", "유튜브 영상이나 재생목록 주소를 찾지 못했습니다.")
            return

        # 2. 이미 책에 있는 영상 주소는 다시 가져오지 않는다
        have = set(self.book.all_video_ids())
        targets = [t for t in targets if not (t[0] == "video" and t[1] in have)]
        if not targets:
            self.statusBar().showMessage("이미 목록에 있는 영상입니다.", 5000)
            return

        # 3. 받기 전에 '불러오는 중' 줄부터 목록 맨 끝에 보인다
        targets = [t for t in targets if t not in self.pending]
        if not targets:
            return
        self.book.toc = self.toc_from_tree()       # 끌어 옮긴 순서를 먼저 반영
        self.pending.extend(targets)
        self.refresh_tree()
        self.tree.scrollToBottom()

        # 4. 뒤에서 가져오고, 끝나는 대로 그 줄을 실제 영상으로 바꾼다
        fetcher = VideoFetcher(targets, self)
        fetcher.progress.connect(lambda n, total, what: self.statusBar().showMessage(
            "가져오는 중 (%d/%d) %s" % (n, total, what)))
        fetcher.fetched.connect(self.on_videos_fetched)
        fetcher.target_done.connect(self.on_target_done)
        fetcher.failed.connect(lambda item_id, message: QMessageBox.warning(
            self, "영상 추가", "가져오지 못했습니다: %s\n\n%s" % (item_id, message)))
        fetcher.finished.connect(lambda: self.on_fetch_finished(fetcher))
        self.fetchers.append(fetcher)
        self.add_button.setEnabled(False)
        fetcher.start()

    def on_videos_fetched(self, entries):
        self.book.toc = self.toc_from_tree()       # 끌어 옮긴 순서를 먼저 반영
        added, skipped = self.book.add_videos(entries)
        self.book.save()
        self.refresh_tree()
        self.tree.scrollToBottom()
        message = "%d편 추가" % added + (", 이미 있는 %d편은 건너뜀" % skipped if skipped else "")
        self.statusBar().showMessage(message, 8000)

    def on_target_done(self, kind, item_id):
        """주소 하나를 다 받았으면(실패 포함) 그 '불러오는 중' 줄을 지운다."""
        if (kind, item_id) in self.pending:
            self.pending.remove((kind, item_id))
            self.book.toc = self.toc_from_tree()
            self.refresh_tree()

    def on_fetch_finished(self, fetcher):
        self.fetchers.remove(fetcher)
        self.add_button.setEnabled(not self.fetchers)

    # ---------------------------------------------------------------- 선택 삭제
    def remove_selected(self):
        """영상은 책에서 빼고, 장은 지우되 안의 영상은 장이 있던 자리에 남긴다."""
        # 1. 고른 것을 영상과 장으로 나눈다
        items = self.tree.selectedItems()
        chapters = [i for i in items if i.data(0, KIND_ROLE) == "chapter"]
        video_ids = [i.data(0, VIDEO_ID_ROLE) for i in items if i.data(0, KIND_ROLE) == "video"]
        if not items:
            return
        messages = []
        if video_ids:
            messages.append("영상 %d편을 책에서 빼고" % len(video_ids))
        if chapters:
            messages.append("장 %d개를 지웁니다(장 안의 영상은 남습니다)" % len(chapters))
        answer = QMessageBox.question(self, "선택 삭제", ", ".join(messages) + ".\n계속할까요?",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

        # 2. 장을 풀어 안의 영상을 그 자리에 꺼내 놓는다
        # (이름이 같은 장이 있을 수 있어 이름이 아니라 목록의 줄 자체로 구분한다)
        toc = []
        for i, entry in enumerate(self.toc_from_tree()):
            if self.tree.topLevelItem(i) in chapters:
                toc.extend({"type": "video", "id": vid} for vid in entry["videos"])
            else:
                toc.append(entry)
        self.book.toc = toc

        # 3. 영상을 빼고 저장한다
        self.book.remove_videos(video_ids)
        self.book.save()
        self.refresh_tree()

    # ---------------------------------------------------------------- 창 전체에 놓기 · 닫기
    def dragEnterEvent(self, event):
        if find_youtube_urls(youtube_text_from_mime(event.mimeData())):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add_from_text(youtube_text_from_mime(event.mimeData()))
        event.acceptProposedAction()

    # ---------------------------------------------------------------- 원고 생성(영상 한 편씩)
    def job_for(self, video_id):
        """원고 만들기 일감 (영상ID, 정보, 장 이름). 장 밖의 영상이면 장 이름은 빈칸."""
        chapter = ""
        for entry in self.book.toc:
            if entry["type"] == "chapter" and video_id in entry["videos"]:
                chapter = entry["title"]
        return video_id, dict(self.book.videos.get(video_id, {})), chapter

    def on_draft_button(self, video_id):
        """줄 버튼: 끝난 영상이면 확인 뒤 다시 만들고, 아니면 바로 만든다."""
        info = self.book.videos.get(video_id, {})
        if info.get("status") == "완료":
            answer = QMessageBox.question(
                self, "다시 만들기", "「%s」\n\n이 영상의 원고와 검수 기록을 지우고 처음부터 다시 씁니다. "
                "Claude 사용량을 씁니다. 계속할까요?" % info.get("title", video_id),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
            self.clear_draft_files(video_id)
            self.log("원고를 지우고 다시 만듭니다: %s (EPUB에 반영하려면 메인 화면에서 EPUB을 다시 만드세요)"
                     % info.get("title", video_id)[:40])
        self.make_draft(video_id)

    def make_all_drafts(self):
        """완료되지 않은 영상 전부를 목차 순서대로 원고 생성에 넣는다(동시 실행 수만큼씩 돌고 나머지는 기다린다)."""
        # 1. 할 영상을 고른다: 완료됐거나 이미 돌고·기다리는 영상은 뺀다
        targets = [item.data(0, VIDEO_ID_ROLE) for item in self.video_items()]
        targets = [vid for vid in targets if self.book.videos.get(vid, {}).get("status") != "완료"
                   and vid not in self.runners and vid not in self.waiting]
        if not targets:
            QMessageBox.information(self, "원고 일괄 생성", "새로 만들 원고가 없습니다. 모든 영상이 완료됐거나 진행 중입니다.")
            return

        # 2. 사용량을 쓰니 한 번 묻는다
        answer = QMessageBox.question(
            self, "원고 일괄 생성", "완료되지 않은 영상 %d편의 원고를 목차 순서대로 만듭니다. "
            "멈춘 단계가 있는 영상은 거기부터 이어서 합니다.\n\nClaude 사용량을 씁니다. 계속할까요?" % len(targets),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return

        # 3. 차례로 넣는다(동시 실행 수가 차면 나머지는 '대기'로 줄을 선다)
        self.log("원고 일괄 생성: %d편" % len(targets))
        for video_id in targets:
            self.make_draft(video_id)

    def clear_draft_files(self, video_id):
        """원고·검수·실행 기록을 지운다. 대본은 남겨서 다시 받지 않는다."""
        paths = VideoPaths(self.book.folder, video_id)
        for path in (paths.draft, paths.before, paths.review, paths.verify, paths.writer_log, paths.checker_log):
            if os.path.exists(path):
                os.remove(path)

    def make_draft(self, video_id):
        """영상 한 편의 원고 만들기를 시작한다. 동시 실행 수가 찼으면 차례를 기다리게 한다."""
        if video_id in self.runners or video_id in self.waiting:
            return
        if len(self.runners) >= book_settings(self.book)["concurrency"]:
            self.waiting.append(video_id)
            self.set_video_status(video_id, "대기", "차례를 기다리는 중")
            self.update_buttons()
            return
        self.start_runner(video_id)

    def start_runner(self, video_id):
        settings = book_settings(self.book)
        job = self.job_for(video_id)
        runner = PipelineRunner(self.book.folder, self.book.title, [job], 1, settings["model"], parent=self,
                                section_minutes=settings.get("section_minutes", 5))
        runner.status_changed.connect(self.set_video_status)
        runner.finished.connect(lambda vid=video_id: self.on_runner_finished(vid))
        self.runners[video_id] = runner
        model_name = dict(MODELS).get(settings["model"], settings["model"]).split(" - ")[0]
        self.log("원고 생성 시작: %s (%s)" % (job[1].get("title", video_id)[:40], model_name))
        self.update_row_button_for(video_id)
        self.update_buttons()
        runner.start()

    def on_runner_finished(self, video_id):
        """한 편이 끝나면 결과를 남기고, 기다리던 다음 영상을 시작한다."""
        self.runners.pop(video_id, None)
        info = self.book.videos.get(video_id, {})
        self.log("원고 생성 끝: %s - %s" % (info.get("title", video_id)[:40], info.get("status", "")))
        self.update_row_button_for(video_id)
        if self.waiting:
            self.start_runner(self.waiting.pop(0))
        self.update_buttons()

    def update_row_button_for(self, video_id):
        item = self.find_video_item(video_id)
        if item is not None:
            self.update_row_button(item)

    def stop_pipeline(self):
        """기다리던 영상은 시작하지 않고, 진행 중인 영상은 멈춘다(다시 누르면 멈춘 단계부터)."""
        waiting, self.waiting = self.waiting, []
        for video_id in waiting:
            self.set_video_status(video_id, "보류", "중지됨")
        for runner in self.runners.values():
            runner.stop()
        if self.runners:
            self.log("중지 요청: 진행 중인 작업을 끝내는 중")
            self.stop_button.setEnabled(False)
        else:
            self.update_buttons()

    def set_video_status(self, video_id, status, note):
        """상태를 book.json에 저장하고 목록과 진행 기록에 보인다(주 스레드에서만 불린다)."""
        info = self.book.videos.get(video_id)
        if info is None:            # 진행 중에 목록에서 뺀 영상
            return
        info["status"], info["note"], info["updated"] = status, note, now_text()
        self.book.save()
        item = self.find_video_item(video_id)
        if item is not None:
            self.show_status(item, status, note)
        self.log("[%s] %s - %s%s" % (status, info.get("title", video_id)[:40], note, ""))

    # ---------------------------------------------------------------- 도움말·폴더
    def show_status_help(self):
        self.help_bubble = HelpBubble(status_help_html(), self)
        self.help_bubble.show_above(self.help_button)

    # ---------------------------------------------------------------- 제목·완료 더블 클릭
    def clickable(self, item, column):
        """그 칸을 더블 클릭하면 무엇을 여는지: "video"(영상 페이지), "draft"(원고), None. (제목 칸은 이름 고치기)"""
        if item is None or item.data(0, KIND_ROLE) != "video":
            return None
        if column == 1:
            return "video"
        if column == STATUS_COLUMN and item.text(STATUS_COLUMN) == "완료":
            return "draft"
        return None

    def on_item_double_clicked(self, item, column):
        """채널명 → 영상 페이지, '완료' → 그 원고 md 파일. (제목 칸 더블 클릭은 이름 고치기)"""
        target = self.clickable(item, column)
        video_id = item.data(0, VIDEO_ID_ROLE)
        if target == "video":
            url = self.book.videos.get(video_id, {}).get("url") or "https://www.youtube.com/watch?v=" + video_id
            QDesktopServices.openUrl(QUrl(url))
        elif target == "draft":
            path = VideoPaths(self.book.folder, video_id).draft
            if os.path.exists(path):
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            else:
                QMessageBox.information(self, "원고 열기", "원고 파일이 없습니다.\n%s" % path)

    def eventFilter(self, watched, event):
        """목록 위에서 마우스를 움직이면, 더블 클릭으로 열 수 있는 칸(채널명, 완료)에서만 손가락 모양 커서로 바꾼다."""
        if watched is self.tree.viewport() and event.type() == QEvent.HoverMove:
            pos = event.position().toPoint()
            target = self.clickable(self.tree.itemAt(pos), self.tree.columnAt(pos.x()))
            if target:
                watched.setCursor(Qt.PointingHandCursor)
            else:
                watched.unsetCursor()
        return super().eventFilter(watched, event)

    def open_settings(self):
        """이 책의 설정 창. 저장하면 book.json에 넣는다(다음에 시작하는 원고부터 적용)."""
        dialog = SettingsDialog(book_settings(self.book), self.book.title, self)
        if dialog.exec():
            self.book.settings = dialog.values()
            self.book.save()
            self.log("설정을 저장했습니다(다음에 시작하는 원고부터 적용).")

    def open_drafts_folder(self):
        """원고(drafts/영상ID.md)가 저장되는 폴더를 탐색기로 연다. 아직 없으면 빈 폴더를 만들어 연다."""
        folder = os.path.join(self.book.folder, "drafts")
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def log(self, text):
        self.log_view.appendPlainText("%s  %s" % (now_text()[11:19], text))

    def closeEvent(self, event):
        if self.is_running():
            answer = QMessageBox.question(self, "닫기", "원고를 만드는 중입니다. 중지하고 닫을까요?\n"
                                          "(다음에 줄의 [원고 생성]을 누르면 멈춘 단계부터 이어서 합니다)",
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.waiting = []
            for runner in self.runners.values():
                runner.stop()
            for runner in list(self.runners.values()):
                if runner.thread is not None:
                    runner.thread.join(10)
        for fetcher in list(self.fetchers):
            fetcher.requestInterruption()
            fetcher.wait(3000)
        self.closed.emit(self.book.book_id)
        super().closeEvent(event)

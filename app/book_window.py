"""책 작업 창(메인과 별도 창).

영상 목록이 곧 목차다. 한 목록 안에서 모두 편집한다. 책으로 만들면 장은 책의 장, 영상 한 편은 그 장의 절이 된다.
    - 영상을 끌어서 위아래로 옮기면 책에 실리는 순서가 바뀐다
    - [장 추가]로 장을 만들고, 영상을 장 위에 놓으면 그 장에 들어간다(장 밖으로 꺼낼 수도 있다)
    - 장 이름은 더블 클릭(또는 F2)으로 고친다
    - [영상 추가] 또는 브라우저에서 유튜브 링크를 끌어다 놓아 영상을 넣는다
    - [선택 삭제]: 영상은 책에서 빼고, 장은 지우되 안의 영상은 그 자리에 남긴다
"""
import os

from PySide6.QtCore import QPoint, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMessageBox, QPlainTextEdit, QSplitter, QPushButton, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from app.dialogs import AddUrlsDialog
from app.pipeline_runner import PipelineRunner
from core.book import now_text
from app.video_fetcher import VideoFetcher
from core.cover import book_contents, generate_cover, read_or_generate_cover
from core.epub_builder import BuildError, build_epub, check_epub
from core.epubcheck_tool import prepare_epubcheck
from core.settings import MODELS, load_settings
from core.youtube import find_youtube_urls, format_duration

KIND_ROLE = Qt.UserRole          # "chapter" 또는 "video"
VIDEO_ID_ROLE = Qt.UserRole + 1
STATUS_COLUMN = 2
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
                        "[원고 만들기]를 다시 누르면 멈춘 단계부터 이어서 합니다")]

STYLE = """
QMainWindow, QWidget#panel { background: #ffffff; }
QLabel#panelTitle { font-size: 15px; font-weight: bold; color: #1f2329; padding: 2px 0; }
QLabel#dropHint { color: #8a9099; padding: 2px 0 6px 0; }
QPushButton { padding: 5px 12px; border: 1px solid #d5d9de; border-radius: 6px; background: #fafbfc; }
QPushButton:hover { background: #f0f3f6; }
QPushButton:disabled { color: #b5bac1; border-color: #eceef1; }
QTreeWidget { border: 1px solid #e3e6ea; border-radius: 8px; padding: 4px; background: #ffffff; }
QTreeWidget::item { padding: 5px 2px; }
QTreeWidget::item:selected { background: #e8f1fe; color: #111; }
QTreeWidget[dropping="true"] { border: 2px dashed #4a8df8; background: #f5f9ff; }
QToolButton#helpButton { border: 1px solid #c3c8cf; border-radius: 10px; background: #ffffff; color: #5f6670;
                         font-weight: bold; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }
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
    return ('<b>절 상태</b><table style="margin-top:6px;">%s</table>'
            '<p style="color:#6b717a; margin-top:8px;">[원고 만들기]는 고른 영상이 있으면 그 영상만, '
            '없으면 완료되지 않은 영상 전부를 처리합니다.</p>' % rows)


def youtube_text_from_mime(mime):
    """끌어다 놓은 데이터에서 주소가 들어 있을 만한 글자를 모두 모은다(링크, 일반 글자, HTML 속 링크)."""
    chapters = [url.toString() for url in mime.urls()] if mime.hasUrls() else []
    if mime.hasText():
        chapters.append(mime.text())
    if mime.hasHtml():
        chapters.append(mime.html())
    return "\n".join(chapters)


class TocTree(QTreeWidget):
    """영상과 장을 한 목록에서 끌어 옮기는 목차.

    규칙: 장 안에는 영상만 들어간다(장 안에 장 X, 영상 안에 무엇도 X).
    안에서 옮기면 order_changed, 브라우저에서 유튜브 주소를 놓으면 urls_dropped(글자)를 알린다.
    """
    order_changed = Signal()
    urls_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(3)        # 제목 | 채널 · 길이 | 상태
        self.setHeaderHidden(True)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.header().setSectionResizeMode(STATUS_COLUMN, QHeaderView.ResizeToContents)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDrop)        # 안에서 옮기기 + 브라우저에서 놓기
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.setAnimated(True)
        self.setIndentation(22)
        self.invisibleRootItem().setFlags(self.invisibleRootItem().flags() | Qt.ItemIsDropEnabled)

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
    cover_changed = Signal(str)  # 표지가 바뀌면 책 ID를 알린다(메인 표지 격자를 새로 그리게)

    def __init__(self, book, parent=None):
        super().__init__(parent)
        self.book = book
        self.fetchers = []      # 진행 중인 가져오기(창을 닫을 때 멈춘다)
        self.runner = None      # 진행 중인 원고 만들기
        self.filling = False    # 목록을 다시 그리는 중에는 이름 바뀜 알림을 무시한다
        self.setWindowTitle("책 작업 — %s" % book.title)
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
        self.tree = TocTree()
        self.tree.order_changed.connect(self.save_tree)
        self.tree.urls_dropped.connect(self.add_from_text)
        self.tree.itemChanged.connect(self.on_item_renamed)
        self.tree.itemSelectionChanged.connect(self.update_buttons)

        buttons = QHBoxLayout()
        buttons.addWidget(title)
        buttons.addStretch()
        for button in (self.add_button, self.chapter_button, self.remove_button):
            buttons.addWidget(button)
        # 아래: 원고 만들기 버튼과 진행 기록
        self.make_button = QPushButton("원고 만들기", clicked=self.start_pipeline)
        self.stop_button = QPushButton("중지", clicked=self.stop_pipeline)
        self.stop_button.setEnabled(False)
        self.help_button = QToolButton(objectName="helpButton", text="?")
        self.help_button.setToolTip("절 상태 설명")
        self.help_button.setCursor(Qt.PointingHandCursor)
        self.help_button.clicked.connect(self.show_status_help)
        self.cover_button = QPushButton("표지 생성", clicked=self.make_cover)
        self.epub_button = QPushButton("EPUB 만들기", clicked=self.make_epub)
        self.view_button = QPushButton("EPUB 보기", clicked=self.view_epub)
        run_bar = QHBoxLayout()
        run_bar.addWidget(QLabel("상태 설명", objectName="dropHint"))
        run_bar.addWidget(self.help_button)
        run_bar.addStretch()
        for button in (self.make_button, self.stop_button, self.cover_button, self.epub_button, self.view_button):
            run_bar.addWidget(button)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setPlaceholderText("진행 기록")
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
        """영상 한 줄: 제목 | 채널 · 길이. 이름은 고칠 수 없고, 안에 무엇도 넣을 수 없다."""
        info = self.book.videos.get(video_id, {})
        detail = " · ".join(x for x in (info.get("channel"), format_duration(info.get("duration"))) if x)
        item = QTreeWidgetItem([info.get("title", video_id), detail, ""])
        item.setData(0, KIND_ROLE, "video")
        item.setData(0, VIDEO_ID_ROLE, video_id)
        item.setToolTip(0, "%s\n%s" % (info.get("title", video_id), info.get("url", "")))
        item.setForeground(1, Qt.gray)
        self.show_status(item, info.get("status", "대기"), info.get("note", ""))
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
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
        self.filling = False
        self.update_counts()
        self.update_buttons()

    def update_counts(self):
        """아래 상태 줄의 장·영상 수를 맞춘다."""
        self.statusBar().showMessage("장 %d개 · 영상 %d편" % (len(self.book.chapters()), self.book.video_count()))

    @staticmethod
    def show_status(item, status, note):
        """영상 줄 오른쪽에 상태를 색으로 보이고, 마우스를 올리면 사유가 보이게 한다."""
        item.setText(STATUS_COLUMN, status)
        item.setForeground(STATUS_COLUMN, QColor(STATUS_COLORS.get(status, "#555")))
        item.setToolTip(STATUS_COLUMN, note or status)

    def find_video_item(self, video_id):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for item in [top] + [top.child(j) for j in range(top.childCount())]:
                if item.data(0, VIDEO_ID_ROLE) == video_id:
                    return item
        return None

    def update_buttons(self):
        running = self.runner is not None and self.runner.is_running()
        self.remove_button.setEnabled(bool(self.tree.selectedItems()) and not running)
        self.make_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.cover_button.setEnabled(not running)
        self.epub_button.setEnabled(not running)
        self.view_button.setEnabled(self.latest_epub() is not None)

    # ---------------------------------------------------------------- 목록 → book.toc 저장
    def toc_from_tree(self):
        toc = []
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, KIND_ROLE) == "chapter":
                videos = [item.child(j).data(0, VIDEO_ID_ROLE) for j in range(item.childCount())]
                toc.append({"type": "chapter", "title": item.text(0), "videos": videos})
            else:
                toc.append({"type": "video", "id": item.data(0, VIDEO_ID_ROLE)})
        return toc

    def save_tree(self):
        self.book.toc = self.toc_from_tree()
        self.book.save()
        self.update_counts()

    def on_item_renamed(self, item, column):
        """장 이름을 고치면 저장한다. 비우면 원래 이름으로 돌린다."""
        if self.filling or column != 0 or item.data(0, KIND_ROLE) != "chapter":
            return
        if not item.text(0).strip():
            self.refresh_tree()
            return
        self.save_tree()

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

        # 3. 뒤에서 가져오고, 끝나는 대로 목록 맨 끝에 넣는다
        fetcher = VideoFetcher(targets, self)
        fetcher.progress.connect(lambda n, total, what: self.statusBar().showMessage(
            "가져오는 중 (%d/%d) %s" % (n, total, what)))
        fetcher.fetched.connect(self.on_videos_fetched)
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

    # ---------------------------------------------------------------- 원고 만들기
    def pipeline_jobs(self):
        """처리할 영상들 [(영상ID, 정보, 장 이름)]. 고른 영상이 있으면 그것만, 없으면 완료 아닌 영상 전부(목차 순서)."""
        chosen = {item.data(0, VIDEO_ID_ROLE) for item in self.tree.selectedItems()
                  if item.data(0, KIND_ROLE) == "video"}
        jobs = []
        for entry in self.book.toc:
            chapter = entry["title"] if entry["type"] == "chapter" else ""
            for video_id in (entry["videos"] if entry["type"] == "chapter" else [entry["id"]]):
                info = self.book.videos.get(video_id, {})
                if (video_id in chosen) if chosen else info.get("status") != "완료":
                    jobs.append((video_id, dict(info), chapter))
        return jobs

    def start_pipeline(self):
        # 1. 처리할 영상과 확인
        jobs = self.pipeline_jobs()
        if not jobs:
            QMessageBox.information(self, "원고 만들기", "처리할 영상이 없습니다. 모든 영상이 완료됐습니다.")
            return
        settings = load_settings()
        model_name = dict(MODELS).get(settings["model"], settings["model"]).split(" — ")[0]
        answer = QMessageBox.question(
            self, "원고 만들기", "영상 %d편의 원고를 만듭니다(동시에 %d편씩, 모델: %s).\n\n"
            "편마다 대본 받기 → 원고 작성 → 검수 → 자동 확인 순서로 진행하며, Claude 사용량을 씁니다.\n"
            "이미 끝난 단계는 건너뜁니다. 계속할까요?" % (len(jobs), settings["concurrency"], model_name),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return

        # 2. 뒤에서 돌린다
        for video_id, _info, _chapter in jobs:
            self.set_video_status(video_id, "대기", "차례를 기다리는 중")
        self.runner = PipelineRunner(self.book.folder, self.book.title, jobs, settings["concurrency"],
                                     settings["model"], parent=self)
        self.runner.status_changed.connect(self.set_video_status)
        self.runner.finished.connect(self.on_pipeline_finished)
        self.runner.start()
        self.log("원고 만들기 시작: %d편, 모델 %s" % (len(jobs), settings["model"]))
        self.update_buttons()

    def stop_pipeline(self):
        if self.runner:
            self.runner.stop()
            self.log("중지 요청: 진행 중인 작업을 끝내는 중")
            self.stop_button.setEnabled(False)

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
        self.log("[%s] %s — %s%s" % (status, info.get("title", video_id)[:40], note, ""))

    def on_pipeline_finished(self):
        done = sum(1 for v in self.book.videos.values() if v.get("status") == "완료")
        held = sum(1 for v in self.book.videos.values() if v.get("status") == "보류")
        self.log("원고 만들기 끝: 완료 %d편, 보류 %d편 (보류는 다시 누르면 멈춘 단계부터 이어서 합니다)" % (done, held))
        self.runner = None
        self.update_buttons()

    # ---------------------------------------------------------------- 도움말·표지·EPUB
    def show_status_help(self):
        self.help_bubble = HelpBubble(status_help_html(), self)
        self.help_bubble.show_above(self.help_button)

    def make_cover(self):
        """지금 목차로 표지를 그려 미리 보여 주고, [사용]을 누르면 책 표지로 저장한다."""
        data = generate_cover(self.book.meta, book_contents(self.book))
        if self.book.cover_path and self.book.meta.get("cover_source") != "generated":
            note = "올려 둔 표지를 이 그림으로 바꿉니다."
        else:
            note = "EPUB 만들기에 이 표지가 들어갑니다."
        if not CoverPreviewDialog(data, note, self).exec():
            return
        with open(os.path.join(self.book.folder, "cover.jpg"), "wb") as f:
            f.write(data)
        self.book.meta["cover_source"] = "generated"
        self.book.save()
        self.log("표지를 만들었습니다.")
        self.cover_changed.emit(self.book.book_id)

    def latest_epub(self):
        path = (self.book.meta.get("epub") or {}).get("path")
        return path if path and os.path.isfile(path) else None

    def make_epub(self):
        """원고가 있는 절로 EPUB을 만들고(코드로만), 바로 검사한다."""
        # 1. 만든다
        try:
            cover, generated = read_or_generate_cover(self.book)
            result = build_epub(self.book, cover)
        except (BuildError, OSError) as error:
            QMessageBox.warning(self, "EPUB 만들기", str(error))
            return
        self.book.meta["epub"]["path"] = result["path"]
        self.book.save()
        if generated:
            self.cover_changed.emit(self.book.book_id)

        # 2. 검사는 뒤에서 한다(처음 한 번은 표준 검사 도구를 받느라 시간이 걸린다)
        self.log("EPUB을 만들었습니다. 검사하는 중…")
        self.epub_button.setEnabled(False)
        self.check_worker = EpubCheckWorker(result, self)
        self.check_worker.progress.connect(self.log)
        self.check_worker.checked.connect(self.on_epub_checked)
        self.check_worker.start()

    def on_epub_checked(self, result, checks):
        failed = [c for c in checks if not c[1]]
        lines = ["%s %s: %s" % ("✔" if ok else "✘", name, detail.splitlines()[0] if detail else "")
                 for name, ok, detail in checks]
        self.log("EPUB 만들기: 장 %d개, 절 %d편%s → %s" % (
            len(result["chapters"]), len(result["sections"]),
            ", 원고 없어 뺀 영상 %d편" % len(result["skipped"]) if result["skipped"] else "",
            os.path.basename(result["path"])))
        for line in lines:
            self.log("  " + line)

        # 3. 알린다
        summary = ("장 %d개, 절 %d편으로 만들었습니다.%s\n\n%s\n\n%s" % (
            len(result["chapters"]), len(result["sections"]),
            "\n원고가 없어 뺀 영상: %s" % ", ".join(result["skipped"][:5]) if result["skipped"] else "",
            "\n".join(lines), result["path"]))
        box = QMessageBox(QMessageBox.Warning if failed else QMessageBox.Information, "EPUB 만들기", summary,
                          QMessageBox.Ok, self)
        view = box.addButton("EPUB 보기", QMessageBox.ActionRole)
        box.exec()
        self.check_worker = None
        self.update_buttons()
        if box.clickedButton() is view:
            self.view_epub()

    def view_epub(self):
        path = self.latest_epub()
        if not path:
            QMessageBox.information(self, "EPUB 보기", "아직 만든 EPUB이 없습니다. 먼저 [EPUB 만들기]를 누르세요.")
            return
        from app.viewer import EpubViewer
        self.viewer = EpubViewer(path)
        self.viewer.show()

    def log(self, text):
        self.log_view.appendPlainText("%s  %s" % (now_text()[11:19], text))

    def closeEvent(self, event):
        if self.runner is not None and self.runner.is_running():
            answer = QMessageBox.question(self, "닫기", "원고를 만드는 중입니다. 중지하고 닫을까요?\n"
                                          "(다음에 원고 만들기를 누르면 멈춘 단계부터 이어서 합니다)",
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.runner.stop()
            self.runner.thread.join(10)
        for fetcher in list(self.fetchers):
            fetcher.requestInterruption()
            fetcher.wait(3000)
        self.closed.emit(self.book.book_id)
        super().closeEvent(event)


class CoverPreviewDialog(QDialog):
    """만든 표지 미리보기. [사용]을 누르면 저장한다."""

    def __init__(self, data, note, parent=None):
        super().__init__(parent)
        self.setWindowTitle("표지 생성")
        picture = QLabel()
        pixmap = QPixmap()
        pixmap.loadFromData(data)
        picture.setPixmap(pixmap.scaledToHeight(540, Qt.SmoothTransformation))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("사용")
        buttons.button(QDialogButtonBox.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(picture, alignment=Qt.AlignCenter)
        layout.addWidget(QLabel(note))
        layout.addWidget(buttons)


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

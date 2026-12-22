"""메인 창: 작업 중인 책을 표지 격자로 보여 주고, 위쪽 버튼으로 관리한다.

버튼: 새로 만들기 / 편집 / 삭제 / 메타데이터 수정 / 표지 생성 / EPUB 만들기 / EPUB 보기
[표지 생성]은 Claude가 인터넷에서 책에 어울리는 그림을 찾고, 프로그램이 그 그림에 제목·저자를 얹어 표지로 만든다.
표지를 더블 클릭하면 편집과 같이 책 작업 창을 연다.
"""
import os

from PySide6.QtCore import QItemSelectionModel, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QAction, QColor, QKeySequence, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap,
                           QTextLayout)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QProgressDialog, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSizePolicy, QStyle,
                               QStyledItemDelegate, QToolBar, QVBoxLayout, QWidget)

from app.book_window import BookWindow
from app.cover_tasks import CoverHistoryDialog, CoverWorker
from app.dialogs import KEEP_COVER, MetadataDialog, NewBookDialog, SettingsDialog
from app.epub_tasks import EpubCheckWorker, latest_epub, unfinished_videos
from core.book import Book
from core.cover_history import add_to_history, load_history, use_history_cover
from core.cover import book_contents, make_no_cover_image, read_or_generate_cover, remove_cover, set_cover
from core.epub_builder import BuildError, build_epub

COVER_ICON = QSize(150, 225)        # 격자에 보이는 표지 크기(2:3)
GRID_CELL = QSize(178, 316)         # 표지 + 제목 두 줄 + 저자 한 줄이 들어가는 칸
BOOK_ID_ROLE = Qt.UserRole
COVER_ROLE = Qt.UserRole + 1        # 칸에 그릴 표지 그림(QPixmap)
AUTHOR_ROLE = Qt.UserRole + 2

STYLE = """
QMainWindow { background: #ffffff; }
QToolBar { background: #ffffff; border: none; border-bottom: 1px solid #e6e8eb; padding: 6px 10px; spacing: 6px; }
QToolBar QToolButton { padding: 6px 14px; border: 1px solid #d5d9de; border-radius: 6px; background: #fafbfc;
                       font-size: 13px; }
QToolBar QToolButton:hover { background: #f0f3f6; }
QToolBar QToolButton:disabled { color: #b5bac1; border-color: #eceef1; }
QListWidget { background: #ffffff; border: none; padding: 16px; font-size: 13px; color: #222; }
"""


def resized_font(font, step):
    """글꼴을 한 단계(step: +1 크게, -1 작게) 바꾼 새 글꼴.
    화면 스타일에서 글자 크기를 픽셀로 정하면 포인트 크기를 -1(모름)로 주므로, 그때는 픽셀로 바꾼다."""
    resized = QFont(font)
    if font.pointSizeF() > 0:
        resized.setPointSizeF(font.pointSizeF() + 0.5 * step)
    elif font.pixelSize() > 0:
        resized.setPixelSize(max(1, font.pixelSize() + step))
    return resized


def elided_lines(text, font, width, max_lines):
    """글자를 칸 폭에 맞춰 줄을 바꾸고, max_lines를 넘으면 마지막 줄 끝을 '…'로 줄인다."""
    # 1. 글자 단위로 줄을 나눈다(한글은 띄어쓰기가 없어도 줄이 바뀌어야 하므로 QTextLayout 사용)
    layout = QTextLayout(text, font)
    layout.beginLayout()
    lines = []
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        lines.append(text[line.textStart(): line.textStart() + line.textLength()])
    layout.endLayout()

    # 2. 넘치면 마지막 줄에 남은 글자를 모두 붙여 '…'로 줄인다
    if len(lines) > max_lines:
        rest = "".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [QFontMetrics(font).elidedText(rest, Qt.ElideRight, width)]
    return [line.rstrip() for line in lines]


def draw_spinner(painter, rect, angle):
    """표지(rect) 위를 어둡게 덮고, 가운데에 도는 동그란 로딩 표시를 그린다."""
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(0, 0, 0, 110))
    painter.drawRoundedRect(rect, 3, 3)
    size = 46
    circle = QRectF(rect.center().x() - size / 2, rect.center().y() - size / 2, size, size)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(255, 255, 255, 70), 5))
    painter.drawEllipse(circle)                                  # 옅은 바퀴
    pen = QPen(QColor(255, 255, 255), 5)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.drawArc(circle, int(-angle * 16), 100 * 16)          # 그 위를 도는 짧은 호


class BookCardDelegate(QStyledItemDelegate):
    """격자 한 칸을 직접 그린다: 위에 표지(그림자, 둥근 모서리), 아래에 제목 두 줄과 저자 한 줄.
    loading에 든 책(표지를 만드는 중)은 표지 위를 어둡게 덮고 도는 로딩 표시를 그린다(angle은 메인 창이 돌린다)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.loading = set()
        self.angle = 0

    def sizeHint(self, option, index):
        return GRID_CELL

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        cell = option.rect.adjusted(4, 4, -4, -4)

        # 1. 선택·마우스 올림 배경
        if option.state & QStyle.State_Selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#e8f1fe"))
            painter.drawRoundedRect(cell, 8, 8)
        elif option.state & QStyle.State_MouseOver:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#f4f6f8"))
            painter.drawRoundedRect(cell, 8, 8)

        # 2. 표지: 칸 가운데 위쪽, 비율을 지켜 줄이고 옅은 그림자와 테두리
        pixmap = index.data(COVER_ROLE)
        scaled = pixmap.scaled(COVER_ICON, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = cell.x() + (cell.width() - scaled.width()) // 2
        y = cell.y() + 8 + (COVER_ICON.height() - scaled.height())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 28))
        painter.drawRoundedRect(QRectF(x + 2, y + 3, scaled.width(), scaled.height()), 3, 3)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(x, y, scaled.width(), scaled.height()), 3, 3)
        painter.setClipPath(clip)
        painter.drawPixmap(x, y, scaled)
        painter.setClipping(False)
        painter.setPen(QColor(0, 0, 0, 30))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(x, y, scaled.width(), scaled.height()), 3, 3)
        if index.data(BOOK_ID_ROLE) in self.loading:
            draw_spinner(painter, QRectF(x, y, scaled.width(), scaled.height()), self.angle)

        # 3. 제목(최대 두 줄)과 저자(한 줄, 회색)
        text_x, text_w = cell.x() + 10, cell.width() - 20
        text_y = cell.y() + 8 + COVER_ICON.height() + 10
        title_font = resized_font(option.font, 1)
        title_font.setBold(True)
        line_h = QFontMetrics(title_font).height()
        painter.setFont(title_font)
        painter.setPen(QColor("#1f2329"))
        title_lines = elided_lines(index.data(Qt.DisplayRole), title_font, text_w, 2)
        for i, line in enumerate(title_lines):
            painter.drawText(QRect(text_x, text_y + i * line_h, text_w, line_h), Qt.AlignLeft | Qt.AlignVCenter, line)
        author_font = resized_font(option.font, -1)
        painter.setFont(author_font)
        painter.setPen(QColor("#8a9099"))
        author = QFontMetrics(author_font).elidedText(index.data(AUTHOR_ROLE), Qt.ElideRight, text_w)
        author_y = text_y + len(title_lines) * line_h + 4      # 저자는 제목 바로 밑(제목이 한 줄이면 위로 붙는다)
        painter.drawText(QRect(text_x, author_y, text_w, line_h), Qt.AlignLeft | Qt.AlignVCenter, author)
        painter.restore()


def make_book_grid():
    """표지를 왼쪽에서 오른쪽으로, 창 폭에 맞춰 줄을 바꿔 가며 늘어놓는 격자(메인과 휴지통에서 같이 쓴다).
    파일 탐색기처럼: 빈 곳에서 끌면 사각형 영역 선택, Ctrl+클릭은 하나씩 더하기, Shift+클릭은 범위."""
    grid = QListWidget()
    grid.setViewMode(QListView.IconMode)
    grid.setGridSize(GRID_CELL)
    grid.setResizeMode(QListView.Adjust)
    grid.setMovement(QListView.Static)
    grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
    grid.setSelectionRectVisible(True)
    grid.setMouseTracking(True)
    grid.setItemDelegate(BookCardDelegate(grid))
    return grid


def fill_book_grid(grid, books, no_cover_path, keep=()):
    """격자를 books로 다시 채운다. keep에 든 책 ID는 선택해 둔다."""
    grid.clear()
    for book in books:
        item = QListWidgetItem(book.title)
        item.setData(BOOK_ID_ROLE, book.book_id)
        item.setData(COVER_ROLE, QPixmap(book.cover_path or no_cover_path))
        item.setData(AUTHOR_ROLE, book.meta.get("author") or "저자 미상")
        item.setToolTip("%s\n영상 %d편 · 완료 %d편" % (book.title, book.video_count(), book.done_count()))
        grid.addItem(item)
        if book.book_id in keep:
            item.setSelected(True)


def selected_ids(grid):
    """격자에서 고른 책 ID들(보이는 순서대로)."""
    return [grid.item(i).data(BOOK_ID_ROLE) for i in range(grid.count()) if grid.item(i).isSelected()]


class TrashDialog(QDialog):
    """휴지통: 삭제한 책을 보여 주고 복원하거나 영구 삭제한다. 무엇이든 바뀌면 changed를 True로 둔다."""

    def __init__(self, library, no_cover_path, parent=None):
        super().__init__(parent)
        self.library = library
        self.no_cover_path = no_cover_path
        self.changed = False
        self.setWindowTitle("휴지통")
        self.setStyleSheet(STYLE)

        # 1. 격자와 버튼
        self.grid = make_book_grid()
        self.grid.itemSelectionChanged.connect(self.update_buttons)
        self.info = QLabel()
        self.restore_button = QPushButton("복원", clicked=self.restore_selected)
        self.purge_button = QPushButton("영구 삭제", clicked=self.purge_selected)
        close_button = QPushButton("닫기", clicked=self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.info)
        buttons.addStretch()
        for button in (self.restore_button, self.purge_button, close_button):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.grid)
        layout.addLayout(buttons)

        self.reload()
        self.resize(980, 640)

    def reload(self):
        self.books = {b.book_id: b for b in self.library.trashed_books()}
        fill_book_grid(self.grid, self.books.values(), self.no_cover_path)
        self.update_buttons()

    def selected_books(self):
        return [self.books[i] for i in selected_ids(self.grid) if i in self.books]

    def update_buttons(self):
        count = len(self.selected_books())
        self.restore_button.setEnabled(count > 0)
        self.purge_button.setEnabled(count > 0)
        if not self.books:
            self.info.setText("휴지통이 비어 있습니다.")
        else:
            self.info.setText("%d권 선택" % count if count else "책 %d권" % len(self.books))

    def restore_selected(self):
        """고른 책을 메인 화면으로 되돌린다."""
        for book in self.selected_books():
            self.library.restore(book)
        self.changed = True
        self.reload()

    def purge_selected(self):
        """고른 책을 파일째 완전히 지운다(확인을 받는다)."""
        books = self.selected_books()
        if not books:
            return
        what = "「%s」을(를)" % books[0].title if len(books) == 1 else "책 %d권을" % len(books)
        answer = QMessageBox.warning(
            self, "영구 삭제", "%s 영구 삭제할까요?\n\n원고와 표지 등 모든 파일이 지워지며 되돌릴 수 없습니다." % what,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        for book in books:
            self.library.purge(book)
        self.changed = True
        self.reload()


class MainWindow(QMainWindow):
    def __init__(self, library, assets_dir):
        super().__init__()
        self.library = library
        self.no_cover_path = os.path.join(assets_dir, "no_cover.png")
        if not os.path.exists(self.no_cover_path):
            make_no_cover_image(self.no_cover_path)
        self.open_windows = {}      # 책 ID → 열려 있는 작업 창
        self.check_worker = None    # EPUB을 검사하는 중이면 그 일꾼
        self.epub_progress = None   # EPUB을 만드는 동안 띄우는 로딩 창
        self.cover_workers = {}     # 책 ID → 표지를 만드는 중인 일꾼
        self.spinner_timer = QTimer(self, interval=60)      # 표지를 만드는 책 위의 로딩 표시를 돌린다
        self.spinner_timer.timeout.connect(self.turn_spinner)

        self.setWindowTitle("yt2bk")
        self.setStyleSheet(STYLE)
        self.build_toolbar()
        self.build_grid()
        self.reload_books()
        self.resize(1180, 760)

    # ---------------------------------------------------------------- 화면 만들기
    def build_toolbar(self):
        bar = QToolBar("작업")
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(Qt.TopToolBarArea, bar)
        self.new_action = QAction("새로 만들기", self, triggered=self.create_book)
        self.edit_action = QAction("편집", self, triggered=self.edit_selected_book)
        self.delete_action = QAction("삭제", self, triggered=self.delete_selected_book)
        self.meta_action = QAction("메타데이터 수정", self, triggered=self.edit_selected_metadata)
        for action in (self.new_action, self.edit_action, self.delete_action, self.meta_action):
            bar.addAction(action)
        bar.addSeparator()
        self.cover_action = QAction("표지 생성", self, triggered=self.make_cover)
        self.cover_action.setToolTip("인터넷에서 책에 어울리는 그림을 찾아 표지로 만듭니다(Claude 사용)")
        self.epub_action = QAction("EPUB 만들기", self, triggered=self.make_epub)
        self.view_action = QAction("EPUB 보기", self, triggered=self.view_epub)
        bar.addAction(self.cover_action)
        bar.addAction(self.epub_action)
        bar.addAction(self.view_action)

        # 키보드: Enter 편집, Ctrl+Enter 메타데이터 수정, Del 삭제 (Enter는 큰 엔터와 숫자판 엔터 둘 다)
        self.edit_action.setShortcuts([QKeySequence(Qt.Key_Return), QKeySequence(Qt.Key_Enter)])
        self.meta_action.setShortcuts([QKeySequence(Qt.CTRL | Qt.Key_Return), QKeySequence(Qt.CTRL | Qt.Key_Enter)])
        self.delete_action.setShortcut(QKeySequence(Qt.Key_Delete))
        for action in (self.edit_action, self.meta_action, self.delete_action):
            action.setToolTip("%s (%s)" % (action.text(), action.shortcut().toString(QKeySequence.NativeText)))

        # 휴지통은 오른쪽 끝에 따로 둔다
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(spacer)
        self.settings_action = QAction("설정", self, triggered=self.open_settings)
        self.trash_action = QAction("휴지통", self, triggered=self.open_trash)
        bar.addAction(self.settings_action)
        bar.addAction(self.trash_action)

    def open_settings(self):
        SettingsDialog(self).exec()

    def build_grid(self):
        """표지를 왼쪽에서 오른쪽으로, 창 폭에 맞춰 줄을 바꿔 가며 늘어놓는 격자."""
        grid = make_book_grid()        # 화살표로 책 사이를 옮겨 다니는 것은 격자가 스스로 한다
        grid.itemDoubleClicked.connect(lambda item: self.open_book_window(item.data(BOOK_ID_ROLE)))
        grid.itemSelectionChanged.connect(self.update_buttons)
        self.grid = grid
        self.setCentralWidget(grid)

    def reload_books(self, select_id=None, select_ids=None):
        """library 폴더를 다시 읽어 격자를 새로 그린다. 선택해 둘 책 ID를 하나(select_id) 또는 여럿 받는다."""
        keep = set(select_ids or ()) | ({select_id} if select_id else set())
        # 1. 책 목록을 읽어 칸을 만든다
        self.books = {b.book_id: b for b in self.library.books()}
        fill_book_grid(self.grid, self.books.values(), self.no_cover_path, keep)

        # 화살표를 누르면 선택한 책(없으면 첫 책)부터 움직이도록 현재 위치를 맞추고 격자에 초점을 둔다
        chosen = self.grid.selectedItems()
        if chosen:
            self.grid.setCurrentItem(chosen[0], QItemSelectionModel.NoUpdate)
        elif self.grid.count():
            self.grid.setCurrentRow(0, QItemSelectionModel.NoUpdate)
        self.grid.setFocus()

        # 2. 빈 서재 안내와 버튼 상태
        self.statusBar().showMessage("책 %d권" % len(self.books) if self.books else
                                     "아직 책이 없습니다. 위의 '새로 만들기'로 시작하세요.")
        self.update_buttons()

    # ---------------------------------------------------------------- 선택한 책
    def selected_books(self):
        """선택한 책들(격자에 보이는 순서대로)."""
        return [self.books[i] for i in selected_ids(self.grid) if i in self.books]

    def selected_book(self):
        """한 권만 골랐을 때 그 책. 여러 권이거나 없으면 None."""
        books = self.selected_books()
        return books[0] if len(books) == 1 else None

    def update_buttons(self):
        """편집·삭제는 여러 권도 되고, 메타데이터 수정은 한 권일 때만 된다."""
        count = len(self.selected_books())
        self.edit_action.setEnabled(count > 0)
        self.delete_action.setEnabled(count > 0)
        self.meta_action.setEnabled(count == 1)
        book = self.selected_book()
        self.epub_action.setEnabled(book is not None and self.check_worker is None)
        self.cover_action.setEnabled(book is not None)
        self.view_action.setEnabled(book is not None and latest_epub(self.working_book(book)) is not None)
        if count > 1:
            self.statusBar().showMessage("%d권 선택" % count)
        elif self.books:
            self.statusBar().showMessage("책 %d권" % len(self.books))

    # ---------------------------------------------------------------- 버튼 동작
    def create_book(self):
        dialog = NewBookDialog(self)
        if dialog.exec() != NewBookDialog.Accepted:
            return
        book = self.library.create(dialog.title(), dialog.values())
        self.apply_cover_choice(book, dialog.cover_choice)
        self.reload_books(select_id=book.book_id)

    def apply_cover_choice(self, book, choice):
        """메타데이터 창에서 고른 표지를 책에 반영한다(그대로 / 새 그림 / 빼기)."""
        if choice is KEEP_COVER:
            return
        try:
            set_cover(book.folder, choice) if choice else remove_cover(book.folder)
            book.meta["cover_source"] = "uploaded" if choice else ""
            book.meta.pop("cover_credit", None)     # 인터넷 그림 표지의 출처는 더 이상 맞지 않는다
            book.meta.pop("cover_history_file", None)
            book.save()
        except OSError as error:
            QMessageBox.warning(self, "표지", "표지를 저장하지 못했습니다.\n\n%s" % error)

    def edit_selected_book(self):
        """선택한 책마다 작업 창을 연다."""
        for book in self.selected_books():
            self.open_book_window(book.book_id)

    def open_book_window(self, book_id):
        """책 작업 창을 연다. 이미 열려 있으면 그 창을 앞으로 가져온다."""
        window = self.open_windows.get(book_id)
        if window is None:
            window = BookWindow(self.books[book_id])
            window.closed.connect(self.on_book_window_closed)
            self.open_windows[book_id] = window
        # 최소화돼 있으면 원래 크기(최대화였으면 최대화)로 되돌려야 앞으로 나온다
        if window.isMinimized():
            window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()

    def on_book_window_closed(self, book_id):
        self.open_windows.pop(book_id, None)
        self.reload_books(select_id=book_id)       # 작업 창에서 바뀐 표지·편수를 반영

    def delete_selected_book(self):
        """선택한 책들을 한 번에 확인받고 휴지통 폴더로 옮긴다."""
        # 1. 확인 창(여러 권이면 앞의 다섯 권 제목과 전체 권수)
        books = self.selected_books()
        if not books:
            return
        if len(books) == 1:
            what = "「%s」을(를)" % books[0].title
        else:
            names = "\n".join("· " + b.title for b in books[:5]) + ("\n· …" if len(books) > 5 else "")
            what = "책 %d권을\n\n%s\n\n" % (len(books), names)
        answer = QMessageBox.question(
            self, "삭제", "%s 삭제할까요?\n\n책은 휴지통으로 이동하며, 필요하면 다시 꺼낼 수 있습니다." % what,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

        # 2. 열린 작업 창을 닫고(닫힐 때 격자를 다시 그리지 않게 연결을 끊고) 옮긴다
        for book in books:
            window = self.open_windows.pop(book.book_id, None)
            if window:
                window.closed.disconnect(self.on_book_window_closed)
                window.close()
            self.library.delete(book)
        self.reload_books()

    def edit_selected_metadata(self):
        book = self.selected_book()
        if not book:
            return
        dialog = MetadataDialog(book.meta, self, cover_path=book.cover_path)
        if dialog.exec() != MetadataDialog.Accepted:
            return
        book.meta.update(dialog.values())
        book.save()
        self.apply_cover_choice(book, dialog.cover_choice)
        self.reload_books(select_id=book.book_id)

    # ---------------------------------------------------------------- 표지 생성
    def make_cover(self):
        """표지 기록 창을 띄운다. 거기서 예전 표지를 고르거나, 새로 만들기·멈추기를 한다."""
        selected = self.selected_book()
        if selected is None:
            return
        book = self.working_book(selected)
        dialog = CoverHistoryDialog(book.title, load_history(book.folder), book.meta.get("cover_history_file"),
                                    book.book_id in self.cover_workers, self)
        dialog.exec()
        if dialog.choice == "use":
            try:
                use_history_cover(book, dialog.chosen)
            except OSError as error:
                QMessageBox.warning(self, "표지 생성", "표지를 바꾸지 못했습니다.\n\n%s" % error)
            self.reload_books(select_id=book.book_id)
        elif dialog.choice == "generate":
            self.start_cover_worker(book)
        elif dialog.choice == "stop" and book.book_id in self.cover_workers:
            self.cover_workers[book.book_id].stop()

    def start_cover_worker(self, book):
        """뒤에서 표지를 만든다. 그동안 격자의 그 책 표지 위에 도는 로딩 표시를 얹는다."""
        if book.book_id in self.cover_workers:
            return
        worker = CoverWorker(book.folder, dict(book.meta), book_contents(book), self)
        book_id, title = book.book_id, book.title
        worker.progress.connect(lambda text: self.statusBar().showMessage("표지 생성 「%s」: %s" % (title, text)))
        worker.done.connect(lambda data, credit: self.on_cover_made(book_id, data, credit))
        worker.failed.connect(lambda message: self.on_cover_failed(title, message))
        worker.finished.connect(lambda: self.on_cover_worker_finished(book_id))
        self.cover_workers[book_id] = worker
        self.grid.itemDelegate().loading.add(book_id)
        self.spinner_timer.start()
        worker.start()

    def turn_spinner(self):
        """로딩 표시를 조금씩 돌린다."""
        delegate = self.grid.itemDelegate()
        delegate.angle = (delegate.angle + 30) % 360
        self.grid.viewport().update()

    def on_cover_made(self, book_id, data, credit):
        """만든 표지를 기록에 남기고 바로 그 책의 표지로 쓴다(예전 것은 [표지 생성] 창에서 다시 고를 수 있다)."""
        if book_id not in self.books:           # 만드는 동안 책이 지워졌다
            return
        book = self.working_book(self.books[book_id])
        try:
            use_history_cover(book, add_to_history(book.folder, data, credit))
        except OSError as error:
            QMessageBox.warning(self, "표지 생성", "표지를 저장하지 못했습니다.\n\n%s" % error)
            return
        self.reload_books(select_ids=selected_ids(self.grid))
        self.statusBar().showMessage("「%s」 표지를 만들었습니다. [표지 생성]에서 예전 표지로 바꿀 수 있습니다." % book.title)

    def on_cover_failed(self, title, message):
        if message == "중지됨":
            self.statusBar().showMessage("「%s」 표지 생성을 멈췄습니다." % title)
        else:
            QMessageBox.warning(self, "표지 생성", "「%s」 표지를 만들지 못했습니다.\n\n%s" % (title, message))

    def on_cover_worker_finished(self, book_id):
        self.cover_workers.pop(book_id, None)
        self.grid.itemDelegate().loading.discard(book_id)
        if not self.cover_workers:
            self.spinner_timer.stop()
        self.grid.viewport().update()

    def closeEvent(self, event):
        """표지를 만드는 중에 닫으면 멈추고 끝나기를 잠깐 기다린다(돌던 일꾼이 남아 프로그램이 죽지 않게)."""
        for worker in list(self.cover_workers.values()):
            worker.stop()
        for worker in list(self.cover_workers.values()):
            worker.wait(10000)
        super().closeEvent(event)

    # ---------------------------------------------------------------- EPUB
    def working_book(self, book):
        """작업 창이 열려 있으면 그 창의 책(가장 최근 상태)을, 아니면 파일에서 새로 읽은 책을 쓴다."""
        window = self.open_windows.get(book.book_id)
        return window.book if window is not None else Book.load(book.folder)

    def make_epub(self):
        """선택한 책의 EPUB을 만든다(코드로만). 원고가 다 끝나지 않았으면 먼저 알리고 만든다."""
        # 1. 원고를 만드는 중이면 끝난 뒤에 하게 한다
        selected = self.selected_book()
        if selected is None:
            return
        window = self.open_windows.get(selected.book_id)
        if window is not None and window.is_running():
            QMessageBox.information(self, "EPUB 만들기", "이 책의 원고를 만드는 중입니다. 끝난 뒤에 다시 누르세요.")
            return
        book = self.working_book(selected)

        # 2. 원고가 완료되지 않은 영상이 있으면 경고하고, 확인하면 원고가 있는 절만으로 만든다
        unfinished = unfinished_videos(book)
        if unfinished:
            names = "\n".join("· %s (%s)" % (title[:40], status) for _vid, title, status in unfinished[:8])
            more = "\n· …" if len(unfinished) > 8 else ""
            answer = QMessageBox.warning(
                self, "EPUB 만들기", "원고가 완료되지 않은 영상이 %d편 있습니다.\n\n%s%s\n\n"
                "원고가 없는 영상은 빼고 EPUB을 만듭니다. 계속할까요?" % (len(unfinished), names, more),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer != QMessageBox.Yes:
                return

        # 3. 로딩 창을 띄우고 만든다(검사까지 끝나면 닫는다)
        self.show_epub_progress("EPUB을 만드는 중…")
        try:
            cover, generated = read_or_generate_cover(book)
            result = build_epub(book, cover)
        except (BuildError, OSError) as error:
            self.close_epub_progress()
            QMessageBox.warning(self, "EPUB 만들기", str(error))
            return
        book.meta["epub"]["path"] = result["path"]
        book.save()
        if generated:
            self.reload_books(select_id=book.book_id)

        # 4. 검사는 뒤에서 한다(처음 한 번은 표준 검사 도구를 받느라 시간이 걸린다)
        self.show_epub_progress("EPUB을 만들었습니다. 검사하는 중…")
        self.check_worker = EpubCheckWorker(result, self)
        self.check_worker.progress.connect(self.show_epub_progress)
        self.check_worker.checked.connect(lambda r, c, b=book: self.on_epub_checked(b, r, c))
        self.check_worker.start()
        self.update_buttons()

    def on_epub_checked(self, book, result, checks):
        """검사 결과를 알린다. [EPUB 보기]로 바로 열 수 있다."""
        failed = [c for c in checks if not c[1]]
        lines = ["%s %s: %s" % ("✔" if ok else "✘", name, detail.splitlines()[0] if detail else "")
                 for name, ok, detail in checks]
        summary = ("「%s」\n장 %d개, 절 %d편으로 만들었습니다.%s\n\n%s\n\n%s" % (
            book.title, len(result["chapters"]), len(result["sections"]),
            "\n원고가 없어 뺀 영상: %d편" % len(result["skipped"]) if result["skipped"] else "",
            "\n".join(lines), result["path"]))
        self.close_epub_progress()
        self.check_worker = None
        self.update_buttons()
        self.statusBar().showMessage("EPUB 만들기 끝: %s" % os.path.basename(result["path"]), 8000)
        box = QMessageBox(QMessageBox.Warning if failed else QMessageBox.Information, "EPUB 만들기", summary,
                          QMessageBox.Ok, self)
        view = box.addButton("EPUB 보기", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is view:
            self.open_viewer(result["path"])

    def show_epub_progress(self, text):
        """로딩 창(끝을 모르는 진행 막대)을 띄우거나, 이미 떠 있으면 글만 바꾼다. 다 될 때까지 닫을 수 없다."""
        if self.epub_progress is None:
            dialog = QProgressDialog(text, None, 0, 0, self)
            dialog.setWindowTitle("EPUB 만들기")
            dialog.setWindowModality(Qt.WindowModal)
            dialog.setWindowFlag(Qt.WindowCloseButtonHint, False)
            dialog.setMinimumDuration(0)
            dialog.setMinimumWidth(380)
            dialog.show()
            self.epub_progress = dialog
        self.epub_progress.setLabelText(text)
        QApplication.processEvents()        # 만드는 동안 화면이 멈춰 있어도 창이 먼저 그려지게

    def close_epub_progress(self):
        if self.epub_progress is not None:
            self.epub_progress.close()
            self.epub_progress.deleteLater()
            self.epub_progress = None

    def view_epub(self):
        book = self.selected_book()
        path = latest_epub(book) if book else None
        if not path:
            QMessageBox.information(self, "EPUB 보기", "아직 만든 EPUB이 없습니다. 먼저 [EPUB 만들기]를 누르세요.")
            return
        self.open_viewer(path)

    def open_viewer(self, path):
        from app.viewer import EpubViewer
        self.viewer = EpubViewer(path)
        self.viewer.show()

    def open_trash(self):
        """휴지통 창을 연다. 복원하거나 영구 삭제했으면 메인 격자를 다시 그린다."""
        dialog = TrashDialog(self.library, self.no_cover_path, self)
        dialog.exec()
        if dialog.changed:
            self.reload_books()

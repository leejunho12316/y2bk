"""EPUB 보기 창. 만든 EPUB을 프로그램 안에서 읽어 본다.

화면 구성은 calibre 뷰어를 따랐다: 왼쪽 목차 패널, 가운데 본문, 위 도구줄(이전·다음, 글자 크기).
    - EPUB을 임시 폴더에 풀고 읽는 순서(spine)대로 한 파일씩 내장 웹 화면(QWebEngineView)에 띄운다
    - 목차는 nav.xhtml(없으면 toc.ncx)에서 읽는다. 누르면 그 위치로 간다
    - 전자책처럼 쪽을 넘기며 읽는다: 본문을 창 크기의 쪽으로 나누고(창이 넓으면 두 쪽 펼침) 한 쪽씩 넘긴다
      ←/→, PageUp/PageDown, 스페이스, 마우스 휠: 이전·다음 쪽. 파일 끝에서 넘기면 다음 파일로 이어진다
    - Ctrl+휠·+/−: 글자 크기(쪽을 다시 나눈다)
    - 목차의 '원 영상' 같은 바깥 링크는 기본 브라우저로 연다
    - PC에 calibre가 깔려 있으면 [calibre로 열기]로 calibre 뷰어에서도 열 수 있다
"""
import json
import os
import posixpath
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from PySide6.QtCore import QEvent, QTimer, QUrl, Qt
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QMainWindow, QSplitter, QToolBar, QTreeWidget, QTreeWidgetItem

NS = {"opf": "http://www.idpf.org/2007/opf", "x": "http://www.w3.org/1999/xhtml",
      "ncx": "http://www.daisy.org/z3986/2005/ncx/", "c": "urn:oasis:names:tc:opendocument:xmlns:container",
      "epub": "http://www.idpf.org/2007/ops"}
HREF_ROLE = Qt.UserRole
# 쪽 나누기(보기 화면에서만, EPUB 파일은 건드리지 않는다).
# 본문을 CSS 다단(column)으로 창 높이에 맞춰 옆으로 흘리고, 창 폭만큼씩 옆으로 옮겨 한 쪽씩 보여 준다.
# 창이 넓으면 두 단을 한 화면에 펼친다(두 쪽 보기).
PAGED_JS = r"""
window.yt2bk = window.yt2bk || (function () {
  var page = 0;
  function columns() {
    // 표지·제목·장 제목처럼 한 장짜리 페이지는 펼치지 않고 한 쪽으로 가운데에 보인다
    if (document.querySelector('.cover, .titlepage, .chapter-title')) return 1;
    return window.innerWidth >= 1000 ? 2 : 1;
  }
  function margin() { return Math.round(Math.max(24, Math.min(64, window.innerWidth * 0.05))); }
  function layout() {
    var m = margin(), top = 44, n = columns();
    var w = window.innerWidth, h = window.innerHeight - 2 * top;
    var s = document.getElementById('yt2bk-paged');
    if (!s) { s = document.createElement('style'); s.id = 'yt2bk-paged'; document.head.appendChild(s); }
    s.textContent =
      'html{overflow:hidden !important;height:' + window.innerHeight + 'px !important;margin:0 !important;' +
      'padding:0 0 0 ' + m + 'px !important;}' +
      'body{margin:' + top + 'px 0 0 0 !important;padding:0 !important;width:' + (w - 2 * m) + 'px !important;' +
      'max-width:none !important;height:' + h + 'px !important;column-count:' + n + ';column-gap:' + (2 * m) +
      'px;column-fill:auto;}' +
      'img{max-width:100% !important;max-height:' + h + 'px !important;object-fit:contain;}' +
      'h1,h2,h3{break-after:avoid;} p,li{orphans:2;widows:2;}';
  }
  function count() {
    return Math.max(1, Math.ceil((document.documentElement.scrollWidth - 2) / window.innerWidth));
  }
  function go(p) { page = Math.max(0, Math.min(p, count() - 1)); window.scrollTo(page * window.innerWidth, 0); return page; }
  return {
    setup: function () { layout(); page = 0; window.scrollTo(0, 0); return count(); },
    relayout: function () { layout(); go(page); return count(); },
    go: go,
    pageOf: function (id) {
      var el = document.getElementById(id);
      if (!el) return 0;
      return Math.floor((el.getBoundingClientRect().left + window.scrollX) / window.innerWidth);
    }
  };
})();
"""
CALIBRE_VIEWERS = [r"C:\Program Files\Calibre2\ebook-viewer.exe", r"C:\Program Files (x86)\Calibre2\ebook-viewer.exe",
                   "/Applications/calibre.app/Contents/MacOS/ebook-viewer", "/usr/bin/ebook-viewer"]


class EpubBook:
    """EPUB 하나를 임시 폴더에 풀고 읽는 순서·목차를 읽는다."""

    def __init__(self, path):
        self.path = path
        self.folder = tempfile.mkdtemp(prefix="yt2bk_view_")
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():                       # 폴더 밖으로 나가는 이름은 풀지 않는다
                target = os.path.normpath(os.path.join(self.folder, name))
                if target.startswith(os.path.normpath(self.folder) + os.sep) and not name.endswith("/"):
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, "wb") as f:
                        f.write(z.read(name))
            container = ET.fromstring(z.read("META-INF/container.xml"))
            self.opf_path = container.find(".//c:rootfile", NS).get("full-path")
            opf = ET.fromstring(z.read(self.opf_path))
        base = posixpath.dirname(self.opf_path)
        join = lambda href: posixpath.normpath(posixpath.join(base, href))     # noqa: E731

        # 1. 제목, manifest, 읽는 순서
        title = opf.find(".//{http://purl.org/dc/elements/1.1/}title")
        self.title = title.text if title is not None and title.text else os.path.basename(path)
        manifest = {it.get("id"): it for it in opf.iter("{%s}item" % NS["opf"])}
        self.spine = [join(manifest[r.get("idref")].get("href")) for r in opf.iter("{%s}itemref" % NS["opf"])
                      if r.get("idref") in manifest]

        # 2. 목차: nav(EPUB3) → 없으면 ncx(EPUB2)
        self.toc = []
        nav = next((it for it in manifest.values() if "nav" in (it.get("properties") or "").split()), None)
        ncx = next((it for it in manifest.values() if it.get("media-type") == "application/x-dtbncx+xml"), None)
        if nav is not None:
            nav_path = join(nav.get("href"))
            self.toc = self.read_nav(ET.parse(self.local(nav_path)).getroot(), posixpath.dirname(nav_path))
        if not self.toc and ncx is not None:
            ncx_path = join(ncx.get("href"))
            self.toc = self.read_ncx(ET.parse(self.local(ncx_path)).getroot(), posixpath.dirname(ncx_path))

    def local(self, inner_path):
        return os.path.join(self.folder, *inner_path.split("/"))

    def url(self, inner_href):
        """'OEBPS/sec001.xhtml#sec001' → file:// 주소"""
        file_part, _, frag = inner_href.partition("#")
        url = QUrl.fromLocalFile(self.local(file_part))
        if frag:
            url.setFragment(frag)
        return url

    @staticmethod
    def read_nav(root, base):
        toc_nav = next((n for n in root.iter("{%s}nav" % NS["x"])
                        if n.get("{%s}type" % NS["epub"]) == "toc"), None)
        if toc_nav is None:
            return []

        def walk(ol):
            entries = []
            for li in ol.findall("x:li", NS):
                link = li.find("x:a", NS)
                if link is None:
                    continue
                child = li.find("x:ol", NS)
                entries.append(("".join(link.itertext()).strip(), posixpath.normpath(posixpath.join(base, link.get("href"))),
                                walk(child) if child is not None else []))
            return entries
        ol = toc_nav.find("x:ol", NS)
        return walk(ol) if ol is not None else []

    @staticmethod
    def read_ncx(root, base):
        def walk(parent):
            return [("".join(p.find("ncx:navLabel", NS).itertext()).strip(),
                     posixpath.normpath(posixpath.join(base, p.find("ncx:content", NS).get("src"))),
                     walk(p)) for p in parent.findall("ncx:navPoint", NS)]
        nav_map = root.find("ncx:navMap", NS)
        return walk(nav_map) if nav_map is not None else []

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)


def find_calibre_viewer():
    path = shutil.which("ebook-viewer")
    return path or next((p for p in CALIBRE_VIEWERS if os.path.isfile(p)), None)


class ViewerPage(QWebEnginePage):
    """책 밖 링크(예: 목차의 '원 영상')는 뷰어 안에서 열지 않고 기본 브라우저로 연다."""

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class EpubViewer(QMainWindow):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.book = EpubBook(path)
        self.position = 0           # 읽는 순서(spine)에서 몇 번째 파일인지
        self.page = 0               # 그 파일 안에서 몇 번째 쪽인지
        self.page_count = 1
        self.landing = "first"      # 파일을 열면 갈 곳: "first", "last", 또는 위치 id
        self.zoom = 1.0
        self.setWindowTitle("EPUB 보기 — %s" % self.book.title)

        # 1. 왼쪽 목차, 가운데 본문
        self.toc_tree = QTreeWidget()
        self.toc_tree.setHeaderHidden(True)
        self.toc_tree.itemClicked.connect(lambda item: self.go(item.data(0, HREF_ROLE)))
        self.fill_toc(self.toc_tree.invisibleRootItem(), self.book.toc)
        self.toc_tree.expandAll()
        self.view = QWebEngineView()
        self.view.setPage(ViewerPage(self.view))
        self.view.urlChanged.connect(self.on_url_changed)
        self.view.loadFinished.connect(self.on_load_finished)
        self.view.installEventFilter(self)
        splitter = QSplitter()
        splitter.addWidget(self.toc_tree)
        splitter.addWidget(self.view)
        splitter.setStretchFactor(1, 1)
        self.setCentralWidget(splitter)

        # 2. 도구줄
        bar = QToolBar("보기")
        bar.setMovable(False)
        self.addToolBar(bar)
        self.prev_action = QAction("◀ 이전 쪽", self, triggered=lambda: self.turn(-1))
        self.next_action = QAction("다음 쪽 ▶", self, triggered=lambda: self.turn(1))
        self.prev_action.setShortcuts([QKeySequence(Qt.Key_Left), QKeySequence(Qt.Key_PageUp), QKeySequence(Qt.Key_Up)])
        self.next_action.setShortcuts([QKeySequence(Qt.Key_Right), QKeySequence(Qt.Key_PageDown),
                                       QKeySequence(Qt.Key_Down), QKeySequence(Qt.Key_Space)])
        smaller = QAction("가−", self, triggered=lambda: self.set_zoom(self.zoom - 0.1))
        larger = QAction("가+", self, triggered=lambda: self.set_zoom(self.zoom + 0.1))
        smaller.setShortcut(QKeySequence.ZoomOut)
        larger.setShortcut(QKeySequence.ZoomIn)
        for action in (self.prev_action, self.next_action, smaller, larger):
            action.setShortcutContext(Qt.WindowShortcut)
            bar.addAction(action)
        self.page_label = QLabel()
        bar.addWidget(self.page_label)
        calibre = find_calibre_viewer()
        if calibre:
            bar.addSeparator()
            bar.addAction(QAction("calibre로 열기", self, triggered=lambda: subprocess.Popen([calibre, path])))

        self.fit_to_screen()
        self.show_spine(0)

    def fit_to_screen(self):
        """처음 뜰 때 창 전체(제목 줄 포함)가 화면 안에 들어오게 크기를 정하고 가운데에 둔다."""
        screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        width = min(1200, int(screen.width() * 0.9))
        height = min(860, int(screen.height() * 0.85))      # 제목 줄 높이만큼 여유를 둔다
        self.resize(width, height)
        self.centralWidget().setSizes([min(260, width // 4), width - min(260, width // 4)])
        self.move(screen.x() + (screen.width() - width) // 2, screen.y() + (screen.height() - height) // 2)

    def fill_toc(self, parent, entries):
        for label, href, children in entries:
            item = QTreeWidgetItem([label])
            item.setData(0, HREF_ROLE, href)
            parent.addChild(item)
            self.fill_toc(item, children)

    # ---------------------------------------------------------------- 파일·쪽 이동
    def show_spine(self, index, landing="first"):
        """읽는 순서의 index번째 파일을 연다. 열리면 landing(첫 쪽/끝 쪽/위치)으로 간다."""
        if not self.book.spine:
            return
        self.position = max(0, min(index, len(self.book.spine) - 1))
        self.landing = landing
        self.view.setUrl(self.book.url(self.book.spine[self.position]))
        self.update_page_label()

    def go(self, href):
        """목차에서 고른 곳으로 간다(파일#위치)."""
        if not href:
            return
        file_part, _, fragment = href.partition("#")
        if file_part in self.book.spine:
            self.show_spine(self.book.spine.index(file_part), fragment or "first")

    def turn(self, delta):
        """한 쪽 넘긴다. 파일의 끝이면 다음 파일 첫 쪽으로, 처음이면 앞 파일의 끝 쪽으로 간다."""
        target = self.page + delta
        if 0 <= target < self.page_count:
            self.go_page(target)
        elif delta > 0 and self.position < len(self.book.spine) - 1:
            self.show_spine(self.position + 1, "first")
        elif delta < 0 and self.position > 0:
            self.show_spine(self.position - 1, "last")

    def go_page(self, page):
        self.page = max(0, min(page, self.page_count - 1))
        self.view.page().runJavaScript("yt2bk.go(%d)" % self.page)
        self.update_page_label()

    def on_load_finished(self, ok):
        """파일이 열리면 쪽으로 나누고(js), 쪽 수를 받아 정해 둔 곳으로 간다."""
        if not ok:
            return
        self.view.setZoomFactor(self.zoom)
        self.view.page().runJavaScript(PAGED_JS + "\nyt2bk.setup();", 0, self.on_paged)
        if self.view.focusProxy() is not None:
            self.view.focusProxy().installEventFilter(self)

    def on_paged(self, count):
        self.page_count = int(count or 1)
        if self.landing == "last":
            self.go_page(self.page_count - 1)
        elif self.landing == "first":
            self.go_page(0)
        else:
            self.view.page().runJavaScript("yt2bk.pageOf(%s)" % json.dumps(self.landing), 0,
                                           lambda page: self.go_page(int(page or 0)))

    def on_resized_count(self, count):
        self.page_count = int(count or 1)
        self.page = min(self.page, self.page_count - 1)
        self.update_page_label()

    def set_zoom(self, zoom):
        """글자 크기를 바꾸면 쪽이 다시 나뉜다(js가 창 크기 변화로 알아서 다시 나눈다)."""
        self.zoom = max(0.6, min(2.5, round(zoom, 2)))
        self.view.setZoomFactor(self.zoom)
        QTimer.singleShot(150, lambda: self.view.page().runJavaScript("yt2bk.relayout()", 0, self.on_resized_count))

    def eventFilter(self, watched, event):
        """마우스 휠: 아래로 굴리면 다음 쪽, 위로 굴리면 이전 쪽(Ctrl+휠은 글자 크기)."""
        if event.type() == QEvent.Wheel:
            dy = event.angleDelta().y()
            if event.modifiers() & Qt.ControlModifier:
                self.set_zoom(self.zoom + (0.1 if dy > 0 else -0.1))
            elif dy:
                self.turn(-1 if dy > 0 else 1)
            return True
        if event.type() == QEvent.Resize and watched is self.view:
            QTimer.singleShot(100, lambda: self.view.page().runJavaScript("yt2bk.relayout()", 0,
                                                                          self.on_resized_count))
        return super().eventFilter(watched, event)

    def on_url_changed(self, url):
        """본문 안 링크(목차 페이지 등)로 다른 파일에 가도 위치 표시와 목차 선택을 맞춘다."""
        local = url.toLocalFile().replace("\\", "/")
        root = self.book.folder.replace("\\", "/").rstrip("/") + "/"
        inner = local[len(root):] if local.startswith(root) else ""
        if inner in self.book.spine and self.book.spine.index(inner) != self.position:
            self.position = self.book.spine.index(inner)
            self.landing = url.fragment() or "first"
            self.update_page_label()

    def update_page_label(self):
        self.page_label.setText("  %d / %d 쪽   (파일 %d / %d)" % (self.page + 1, self.page_count, self.position + 1,
                                                               len(self.book.spine)))
        self.select_toc_item(self.book.spine[self.position] if self.book.spine else "")
        self.prev_action.setEnabled(self.position > 0 or self.page > 0)
        self.next_action.setEnabled(self.position < len(self.book.spine) - 1 or self.page < self.page_count - 1)

    def select_toc_item(self, spine_file):
        """지금 보는 파일에 해당하는 목차 줄을 고른다(목차와 본문 위치를 맞춘다)."""
        stack = [self.toc_tree.topLevelItem(i) for i in range(self.toc_tree.topLevelItemCount())]
        while stack:
            item = stack.pop(0)
            if (item.data(0, HREF_ROLE) or "").partition("#")[0] == spine_file:
                self.toc_tree.setCurrentItem(item)
                return
            stack.extend(item.child(j) for j in range(item.childCount()))

    def closeEvent(self, event):
        self.view.setUrl(QUrl("about:blank"))
        self.book.close()
        super().closeEvent(event)

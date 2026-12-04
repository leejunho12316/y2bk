"""EPUB 보기 창. 만든 EPUB을 프로그램 안에서 읽어 본다.

화면 구성은 calibre 뷰어를 따랐다: 왼쪽 목차 패널, 가운데 본문, 위 도구줄(이전·다음, 글자 크기).
    - EPUB을 임시 폴더에 풀고 읽는 순서(spine)대로 한 파일씩 내장 웹 화면(QWebEngineView)에 띄운다
    - 목차는 nav.xhtml(없으면 toc.ncx)에서 읽는다. 누르면 그 위치로 간다
    - ←/→ 또는 PageUp/PageDown: 이전·다음 파일, Ctrl+휠·+/−: 글자 크기
    - PC에 calibre가 깔려 있으면 [calibre로 열기]로 calibre 뷰어에서도 열 수 있다
"""
import os
import posixpath
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QMainWindow, QSplitter, QToolBar, QTreeWidget, QTreeWidgetItem

NS = {"opf": "http://www.idpf.org/2007/opf", "x": "http://www.w3.org/1999/xhtml",
      "ncx": "http://www.daisy.org/z3986/2005/ncx/", "c": "urn:oasis:names:tc:opendocument:xmlns:container",
      "epub": "http://www.idpf.org/2007/ops"}
HREF_ROLE = Qt.UserRole
# 읽기 좋게: 본문 폭을 줄이고 여백을 준다(EPUB 파일은 건드리지 않고 보기 화면에서만)
READING_STYLE_JS = """(function(){var s=document.createElement('style');
s.textContent='body{max-width:44em;margin:0 auto !important;padding:2.2em 2.6em 4em 2.6em !important;}';
document.head.appendChild(s);})();"""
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


class EpubViewer(QMainWindow):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.book = EpubBook(path)
        self.position = 0
        self.zoom = 1.0
        self.setWindowTitle("EPUB 보기 — %s" % self.book.title)

        # 1. 왼쪽 목차, 가운데 본문
        self.toc_tree = QTreeWidget()
        self.toc_tree.setHeaderHidden(True)
        self.toc_tree.itemClicked.connect(lambda item: self.go(item.data(0, HREF_ROLE)))
        self.fill_toc(self.toc_tree.invisibleRootItem(), self.book.toc)
        self.toc_tree.expandAll()
        self.view = QWebEngineView()
        self.view.urlChanged.connect(self.on_url_changed)
        self.view.loadFinished.connect(lambda ok: self.view.page().runJavaScript(READING_STYLE_JS))
        splitter = QSplitter()
        splitter.addWidget(self.toc_tree)
        splitter.addWidget(self.view)
        splitter.setSizes([260, 740])
        self.setCentralWidget(splitter)

        # 2. 도구줄
        bar = QToolBar("보기")
        bar.setMovable(False)
        self.addToolBar(bar)
        self.prev_action = QAction("◀ 이전", self, triggered=lambda: self.step(-1))
        self.next_action = QAction("다음 ▶", self, triggered=lambda: self.step(1))
        self.prev_action.setShortcuts([QKeySequence(Qt.Key_Left), QKeySequence(Qt.Key_PageUp)])
        self.next_action.setShortcuts([QKeySequence(Qt.Key_Right), QKeySequence(Qt.Key_PageDown)])
        smaller = QAction("가−", self, triggered=lambda: self.set_zoom(self.zoom - 0.1))
        larger = QAction("가+", self, triggered=lambda: self.set_zoom(self.zoom + 0.1))
        smaller.setShortcut(QKeySequence.ZoomOut)
        larger.setShortcut(QKeySequence.ZoomIn)
        for action in (self.prev_action, self.next_action, smaller, larger):
            bar.addAction(action)
        self.page_label = QLabel()
        bar.addWidget(self.page_label)
        calibre = find_calibre_viewer()
        if calibre:
            bar.addSeparator()
            bar.addAction(QAction("calibre로 열기", self, triggered=lambda: subprocess.Popen([calibre, path])))

        self.show_spine(0)
        self.resize(1100, 820)

    def fill_toc(self, parent, entries):
        for label, href, children in entries:
            item = QTreeWidgetItem([label])
            item.setData(0, HREF_ROLE, href)
            parent.addChild(item)
            self.fill_toc(item, children)

    def show_spine(self, index):
        if not self.book.spine:
            return
        self.position = max(0, min(index, len(self.book.spine) - 1))
        self.view.setUrl(self.book.url(self.book.spine[self.position]))
        self.update_page_label()

    def step(self, delta):
        self.show_spine(self.position + delta)

    def go(self, href):
        if not href:
            return
        file_part = href.partition("#")[0]
        if file_part in self.book.spine:
            self.position = self.book.spine.index(file_part)
        self.view.setUrl(self.book.url(href))
        self.update_page_label()

    def set_zoom(self, zoom):
        self.zoom = max(0.6, min(2.5, round(zoom, 2)))
        self.view.setZoomFactor(self.zoom)

    def on_url_changed(self, url):
        """본문 안 링크로 다른 파일에 가도 쪽 번호와 목차 선택을 맞춘다."""
        local = url.toLocalFile().replace("\\", "/")
        root = self.book.folder.replace("\\", "/").rstrip("/") + "/"
        inner = local[len(root):] if local.startswith(root) else ""
        if inner in self.book.spine:
            self.position = self.book.spine.index(inner)
            self.update_page_label()
        self.view.setZoomFactor(self.zoom)

    def update_page_label(self):
        self.page_label.setText("  %d / %d" % (self.position + 1, len(self.book.spine)))
        self.select_toc_item(self.book.spine[self.position] if self.book.spine else "")
        self.prev_action.setEnabled(self.position > 0)
        self.next_action.setEnabled(self.position < len(self.book.spine) - 1)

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

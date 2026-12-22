"""EPUB 만들기. AI를 쓰지 않고 코드로만 만든다.

같은 원고·목차·메타데이터·표지라면 몇 번을 만들어도 바이트까지 같은 파일이 나온다.
    - 책 식별자는 책 ID로 정한다(uuid5).
    - 만든 날(dcterms:modified, 출처 페이지의 날짜)은 내용이 바뀐 날로 고정한다.
      내용 지문(hash)을 book.json의 "epub"에 남겨 두고, 지문이 같으면 예전 날짜를 그대로 쓴다.
    - zip 안 파일 순서와 시각을 고정한다.

책 구조 (yt2bk 목차 → 책)
    장(chapter) → 책의 장. 장 제목 페이지가 하나 생긴다.
    영상 한 편   → 그 장 안의 절. 원고(drafts/영상ID.md) 하나가 XHTML 하나가 된다.
    장에 넣지 않은 영상은 장 없이 절만 그 자리에 둔다.
앞부분: 표지 → 출처와 알림 → 제목 → 목차. 목차 페이지에는 절마다 원 영상 링크('원 영상')를 단다.
(뷰어용 목차 nav.xhtml은 읽는 순서(spine)에 넣지 않는다.)
원고 끝의 '작성 메모'는 빼고 넣는다. 원고가 아직 없는 영상은 건너뛴다.

bin/Thursday/epub/build_epub_ordered.py의 원고 해석·XHTML·검사 코드를 옮겨 와 일반화했다.
"""
import datetime
import hashlib
import html
import io
import os
import re
import subprocess
import uuid
import xml.etree.ElementTree as ET
import zipfile

ID_NAMESPACE = uuid.UUID("3b9f0c4e-2d7a-4f61-8e52-9a0c7d1e5b24")
ZIP_TIME = (2026, 1, 1, 0, 0, 0)
MEMO_RE = re.compile(r"\n[ \t]*---[ \t]*\n(?:[ \t]*\n)*##[ \t]+작성 메모[^\n]*(?:\n|$)")

NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "x": "http://www.w3.org/1999/xhtml",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
}

CSS = """@charset "UTF-8";
html, body { margin: 0; padding: 0; }
body { word-break: keep-all; line-height: 1.75; }
p { margin: 0 0 0.9em 0; text-indent: 1em; text-align: justify; word-break: keep-all; }
h1, h2, h3 { word-break: keep-all; line-height: 1.4; font-weight: bold; }
h1 { font-size: 1.6em; text-align: center; margin: 2em 0 1.5em 0; }
h2 { font-size: 1.2em; margin: 1.8em 0 0.8em 0; }
h3 { font-size: 1.05em; margin: 1.4em 0 0.6em 0; }
ul, ol { margin: 0 0 0.9em 1.2em; padding: 0; }
li { margin: 0 0 0.3em 0; word-break: keep-all; }
blockquote { margin: 0 0 0.9em 1em; padding-left: 0.8em; border-left: 2px solid #999; }
hr { border: 0; border-top: 1px solid #999; margin: 1.5em 20%; }
table { border-collapse: collapse; margin: 0 0 0.9em 0; }
td, th { border: 1px solid #999; padding: 0.2em 0.5em; }
.titlepage { text-align: center; }
.titlepage .book-title { font-size: 1.8em; margin: 30% 0 1em 0; text-indent: 0; text-align: center; }
.titlepage .book-creator { font-size: 1.1em; text-indent: 0; text-align: center; }
.chapter-title { font-size: 1.5em; text-align: center; margin: 35% 0 0 0; }
.cover { margin: 0; padding: 0; text-align: center; }
.cover img { max-width: 100%; max-height: 100%; height: auto; }
.credits h1 { font-size: 1.3em; margin: 1em 0 1em 0; }
.credits h2 { font-size: 1em; margin: 1.4em 0 0.5em 0; }
.credits p { text-indent: 0; text-align: left; font-size: 0.9em; }
.contents h1 { font-size: 1.3em; margin: 1em 0 1em 0; }
.contents ol { list-style: none; margin: 0 0 0.6em 0; padding: 0; }
.contents ol ol { margin: 0.3em 0 0.8em 1.2em; }
.contents li { margin: 0 0 0.4em 0; }
.contents li.chapter > a { font-weight: bold; }
.contents a { color: inherit; text-decoration: none; }
.contents a.source { font-size: 0.8em; color: #777; margin-left: 0.5em; text-decoration: underline; }
nav ol { list-style: none; margin-left: 0; }
nav ol ol { margin-left: 1.2em; }
"""

CONTAINER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
    "  <rootfiles>\n"
    '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
    "  </rootfiles>\n"
    "</container>\n"
)


class BuildError(Exception):
    """EPUB을 만들 수 없는 경우(원고가 하나도 없음 등). 메시지는 사용자에게 그대로 보여 준다."""


# ---------------------------------------------------------------- 원고 읽기
def split_body(md_text):
    """원고에서 '작성 메모' 절을 잘라 낸다. (본문, 잘라 냈는지)"""
    text = md_text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    match = MEMO_RE.search(text)
    if match:
        return text[:match.start()].rstrip("\n") + "\n", True
    return text, False


def inline(s):
    """인라인 마크다운(**굵게**, *기울임*)만 처리한다. 나머지 글자는 이스케이프한다."""
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?![\*\w])", r"<em>\1</em>", s)
    return s


def strip_inline(s):
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    return re.sub(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?![\*\w])", r"\1", s)


TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def table_cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_blocks(body):
    """본문을 블록 목록으로 나눈다. 각 블록은 (종류, 값)."""
    blocks, para = [], []

    def flush():
        if para:
            blocks.append(("p", " ".join(x.strip() for x in para)))
            para.clear()

    lines = body.split("\n")
    i = 0
    while i < len(lines):
        st = lines[i].strip()
        if not st:
            flush()
        elif re.match(r"^#{1,6}\s", st):
            flush()
            level = len(st) - len(st.lstrip("#"))
            blocks.append(("h%d" % level, st[level:].strip()))
        elif re.match(r"^(-{3,}|\*{3,}|_{3,})$", st):
            flush()
            blocks.append(("hr", ""))
        elif TABLE_ROW_RE.match(st) and i + 1 < len(lines) and TABLE_RULE_RE.match(lines[i + 1]):
            flush()
            rows = [table_cells(st)]
            i += 2
            while i < len(lines) and TABLE_ROW_RE.match(lines[i]):
                rows.append(table_cells(lines[i]))
                i += 1
            blocks.append(("table", rows))
            continue
        elif re.match(r"^[-*+]\s+", st) or re.match(r"^\d+[.)]\s+", st):
            flush()
            ordered = bool(re.match(r"^\d+[.)]\s+", st))
            items = []
            while i < len(lines) and re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", lines[i]):
                items.append(re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", lines[i]).strip())
                i += 1
            blocks.append(("ol" if ordered else "ul", items))
            continue
        elif st.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            blocks.append(("quote", " ".join(quote)))
            continue
        else:
            para.append(lines[i])
        i += 1
    flush()
    return blocks


def plain_text(blocks):
    """검사용: 블록에서 글자만 뽑는다(EPUB 본문 글자와 비교한다)."""
    out = []
    for kind, value in blocks:
        if kind in ("ul", "ol"):
            out.extend(strip_inline(v) for v in value)
        elif kind == "table":
            out.extend(strip_inline(cell) for row in value for cell in row)
        elif kind != "hr":
            out.append(strip_inline(value))
    return normalize(" ".join(out))


def normalize(s):
    return re.sub(r"\s+", "", s)


# ---------------------------------------------------------------- XHTML
def esc(s):
    return html.escape(s or "", quote=True)


def xhtml_doc(title, body_inner, lang="ko"):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        'xml:lang="%s" lang="%s">\n'
        "<head>\n"
        '<meta charset="UTF-8"/>\n'
        "<title>%s</title>\n"
        '<link rel="stylesheet" type="text/css" href="style.css"/>\n'
        "</head>\n"
        "%s\n"
        "</html>\n"
    ) % (esc(lang), esc(lang), esc(title), body_inner)


def section_xhtml(section, lang):
    out = ['<body epub:type="bodymatter">', '<section epub:type="chapter">']
    for kind, value, anchor in section["rendered"]:
        idattr = ' id="%s"' % anchor if anchor else ""
        if kind.startswith("h"):
            out.append("<%s%s>%s</%s>" % (kind, idattr, inline(value), kind))
        elif kind == "p":
            out.append("<p>%s</p>" % inline(value))
        elif kind == "hr":
            out.append("<hr/>")
        elif kind in ("ul", "ol"):
            out.append("<%s>" % kind)
            out.extend("<li>%s</li>" % inline(v) for v in value)
            out.append("</%s>" % kind)
        elif kind == "quote":
            out.append("<blockquote><p>%s</p></blockquote>" % inline(value))
        elif kind == "table":
            out.append("<table>")
            for row_no, row in enumerate(value):
                cell = "th" if row_no == 0 else "td"
                out.append("<tr>%s</tr>" % "".join("<%s>%s</%s>" % (cell, inline(c), cell) for c in row))
            out.append("</table>")
    out += ["</section>", "</body>"]
    return xhtml_doc(section["title"], "\n".join(out), lang)


def chapter_xhtml(chapter, lang):
    body = ('<body epub:type="bodymatter">\n<section epub:type="part" id="%s">\n'
            '<h1 class="chapter-title">%s</h1>\n</section>\n</body>') % (chapter["anchor"], esc(chapter["title"]))
    return xhtml_doc(chapter["title"], body, lang)


def cover_xhtml(title, lang):
    body = ('<body epub:type="cover">\n<section epub:type="cover" class="cover" id="cover">\n'
            '<img src="cover.jpg" alt="%s 표지"/>\n</section>\n</body>') % esc(title)
    return xhtml_doc("표지", body, lang)


def titlepage_xhtml(meta, lang):
    creator = '<p class="book-creator">%s</p>\n' % esc(meta.get("author")) if meta.get("author") else ""
    body = ('<body epub:type="frontmatter">\n<section epub:type="titlepage" class="titlepage" id="titlepage">\n'
            '<h1 class="book-title">%s</h1>\n%s</section>\n</body>') % (esc(meta["title"]), creator)
    return xhtml_doc(meta["title"], body, lang)


def credits_xhtml(meta, sections, made_date, lang):
    """표지 다음 페이지: 책 정보, 원 영상 출처, 만든 방식."""
    lines = ['<body epub:type="frontmatter">', '<section epub:type="copyright-page" class="credits" id="credits">',
             "<h1>출처와 알림</h1>", "<h2>책 정보</h2>", "<p>제목: %s</p>" % esc(meta["title"])]
    for key, label in (("author", "저자"), ("publisher", "출판사")):
        if meta.get(key):
            lines.append("<p>%s: %s</p>" % (label, esc(meta[key])))
    lines.append("<p>만든 날: %s</p>" % esc(made_date))
    channels = sorted({s["channel"] for s in sections if s["channel"]})
    if channels:
        lines.append("<p>원작: 유튜브 채널 %s의 영상</p>" % ", ".join("「%s」" % esc(c) for c in channels))
    lines += ["<h2>저작권</h2>",
              "<p>각 절의 원래 내용과 저작권은 해당 영상을 만든 사람에게 있습니다. "
              "이 책은 개인 소장과 학습을 위해 만든 것입니다.</p>",
              "<h2>만든 방식</h2>",
              "<p>각 절은 해당 영상의 자막을 바탕으로 영상 내용을 책 문장으로 옮겨 쓴 것입니다. "
              "자동 생성 자막의 음성 인식 오류 때문에 일부 낱말이나 문장은 원래 영상과 다를 수 있습니다. "
              "정확한 내용은 원 영상에서 확인하시기 바랍니다.</p>",
              "<h2>원 영상</h2>",
              "<p>각 절의 원 영상은 목차에 '원 영상' 링크로 넣어 두었습니다.</p>"]
    credit = meta.get("cover_credit") or {}
    if credit.get("page_url"):                      # 인터넷 그림으로 만든 표지면 그림 출처를 밝힌다
        lines += ["<h2>표지 그림</h2>",
                  "<p>%s</p>" % esc(", ".join(x for x in (credit.get("author"), credit.get("license")) if x) or "작자 미상"),
                  '<p><a href="%s">%s</a></p>' % (esc(credit["page_url"]), esc(credit["page_url"]))]
    lines += ["</section>", "</body>"]
    return xhtml_doc("출처와 알림", "\n".join(lines), lang)


def contents_xhtml(order, lang):
    """본문 앞의 목차 페이지. 장 아래에 절을 두고, 절마다 원 영상 링크를 단다(주소는 글자로 드러내지 않는다)."""
    def section_line(s):
        return ('<li><a href="%s#%s">%s</a><a class="source" href="%s">원 영상</a></li>'
                % (s["file"], s["anchor"], esc(s["title"]), esc(s["url"])))
    lines = ['<body epub:type="frontmatter">', '<section class="contents" id="contents">', "<h1>목차</h1>", "<ol>"]
    for part in order:
        if part["kind"] == "chapter":
            lines.append('<li class="chapter"><a href="%s#%s">%s</a>' % (part["file"], part["anchor"], esc(part["title"])))
            lines.append("<ol>")
            lines.extend(section_line(s) for s in part["sections"])
            lines.append("</ol></li>")
        else:
            lines.append(section_line(part["section"]))
    lines += ["</ol>", "</section>", "</body>"]
    return xhtml_doc("목차", "\n".join(lines), lang)


FRONT_ENTRIES = (("표지", "cover.xhtml#cover"), ("출처와 알림", "credits.xhtml#credits"),
                 ("제목", "titlepage.xhtml#titlepage"), ("목차", "contents.xhtml#contents"))


def nav_xhtml(entries, lang):
    """목차(EPUB3). entries: [(이름, 링크, [하위 (이름, 링크)])]"""
    lines = ['<body epub:type="frontmatter">', '<nav epub:type="toc" id="toc">', "<h1>목차</h1>", "<ol>"]
    for label, href, children in entries:
        if children:
            lines.append('<li><a href="%s">%s</a>' % (esc(href), esc(label)))
            lines.append("<ol>")
            lines.extend('<li><a href="%s">%s</a></li>' % (esc(h), esc(l)) for l, h in children)
            lines.append("</ol></li>")
        else:
            lines.append('<li><a href="%s">%s</a></li>' % (esc(href), esc(label)))
    lines += ["</ol>", "</nav>", '<nav epub:type="landmarks" id="landmarks" hidden="hidden">', "<h2>길잡이</h2>", "<ol>",
              '<li><a epub:type="cover" href="cover.xhtml#cover">표지</a></li>',
              '<li><a epub:type="titlepage" href="titlepage.xhtml#titlepage">표제지</a></li>',
              '<li><a epub:type="toc" href="contents.xhtml#contents">목차</a></li>',
              "</ol>", "</nav>", "</body>"]
    return xhtml_doc("목차", "\n".join(lines), lang)


def toc_ncx(title, book_id, entries):
    """목차(EPUB2, 구형 뷰어용)."""
    out, order = [], [0]

    def point(label, href, children, depth):
        order[0] += 1
        pad = "  " * depth
        out.append('%s<navPoint id="np%d" playOrder="%d">' % (pad, order[0], order[0]))
        out.append("%s  <navLabel><text>%s</text></navLabel>" % (pad, esc(label)))
        out.append('%s  <content src="%s"/>' % (pad, esc(href)))
        for child_label, child_href in children:
            point(child_label, child_href, [], depth + 1)
        out.append("%s</navPoint>" % pad)

    for label, href, children in entries:
        point(label, href, children, 2)
    depth = 2 if any(children for _, _, children in entries) else 1
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
            "  <head>\n"
            '    <meta name="dtb:uid" content="%s"/>\n'
            '    <meta name="dtb:depth" content="%d"/>\n'
            '    <meta name="dtb:totalPageCount" content="0"/>\n'
            '    <meta name="dtb:maxPageNumber" content="0"/>\n'
            "  </head>\n"
            "  <docTitle><text>%s</text></docTitle>\n"
            "  <navMap>\n%s\n  </navMap>\n"
            "</ncx>\n") % (esc(book_id), depth, esc(title), "\n".join(out))


def content_opf(meta, book_id, modified, sources, items, spine_ids):
    lang = meta.get("language") or "ko"
    lines = ['    <dc:identifier id="bookid">%s</dc:identifier>' % esc(book_id),
             "    <dc:title>%s</dc:title>" % esc(meta["title"]),
             "    <dc:language>%s</dc:language>" % esc(lang)]
    for key in ("author", "publisher", "description"):
        if meta.get(key):
            tag = {"author": "creator", "publisher": "publisher", "description": "description"}[key]
            lines.append("    <dc:%s>%s</dc:%s>" % (tag, esc(meta[key]), tag))
    lines += ["    <dc:source>%s</dc:source>" % esc(s) for s in sources]
    lines.append('    <meta property="dcterms:modified">%s</meta>' % modified)
    lines.append('    <meta name="cover" content="cover-image"/>')        # 구형 뷰어용 표지 지정
    manifest = []
    for item_id, href, media_type, props in items:
        extra = ' properties="%s"' % props if props else ""
        manifest.append('    <item id="%s" href="%s" media-type="%s"%s/>' % (item_id, esc(href), media_type, extra))
    spine = ['    <itemref idref="%s"/>' % i for i in spine_ids]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="%s">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n%s\n  </metadata>\n'
            "  <manifest>\n%s\n  </manifest>\n"
            '  <spine toc="ncx">\n%s\n  </spine>\n'
            "</package>\n") % (esc(lang), "\n".join(lines), "\n".join(manifest), "\n".join(spine))


# ---------------------------------------------------------------- 책 구성
def draft_path(book_folder, video_id):
    return os.path.join(book_folder, "drafts", video_id + ".md")


def read_section(book_folder, video_id, info, number):
    """원고 하나를 읽어 절로 만든다. 원고가 없으면 None."""
    path = draft_path(book_folder, video_id)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        body, memo_cut = split_body(f.read())
    blocks = parse_blocks(body)
    anchor = "sec%03d" % number
    title, rendered, sub_no = None, [], 0
    for kind, value in blocks:
        mark = None
        if kind == "h1" and title is None:
            title, mark = strip_inline(value), anchor
        elif kind == "h2":
            sub_no += 1
            mark = "%s-%02d" % (anchor, sub_no)
        rendered.append((kind, value, mark))
    custom = (info.get("section_title") or "").strip()     # 목차 편집에서 고친 절 이름
    if title is None:                               # 제목 줄이 없으면 (고친 이름 또는) 영상 제목을 맨 위에 붙인다
        title = custom or info.get("title") or video_id
        rendered.insert(0, ("h1", title, anchor))
        blocks.insert(0, ("h1", title))
    elif custom:                                    # 원고의 제목 줄을 고친 이름으로 바꾼다
        title = custom
        first = next(i for i, (kind, _value, _mark) in enumerate(rendered) if kind == "h1")
        rendered[first] = ("h1", custom, anchor)
        first = next(i for i, (kind, _value) in enumerate(blocks) if kind == "h1")
        blocks[first] = ("h1", custom)
    return {"video_id": video_id, "title": title, "channel": info.get("channel", ""),
            "url": info.get("url") or "https://www.youtube.com/watch?v=%s" % video_id,
            "file": anchor + ".xhtml", "anchor": anchor, "rendered": rendered,
            "plain": plain_text(blocks), "memo_cut": memo_cut, "source": path}


def plan_book(book):
    """목차를 따라 장과 절을 늘어놓는다. 원고가 없는 영상은 skipped에 모은다.
    돌려주는 것: (차례 [{"kind": "chapter"|"section", ...}], 절 목록, 건너뛴 영상 제목 목록)"""
    order, sections, skipped = [], [], []
    chapter_no = 0

    def add_section(video_id):
        info = book.videos.get(video_id, {})
        section = read_section(book.folder, video_id, info, len(sections) + 1)
        if section is None:
            skipped.append(info.get("title") or video_id)
            return None
        sections.append(section)
        return section

    for entry in book.toc:
        if entry.get("type") == "video":
            section = add_section(entry["id"])
            if section:
                order.append({"kind": "section", "section": section})
            continue
        children = [s for s in (add_section(v) for v in entry.get("videos", [])) if s]
        if not children:
            continue                                   # 원고가 하나도 없는 장은 책에 넣지 않는다
        chapter_no += 1
        anchor = "chap%02d" % chapter_no
        order.append({"kind": "chapter", "title": entry.get("title") or "장 %d" % chapter_no,
                      "file": anchor + ".xhtml", "anchor": anchor, "sections": children})
    return order, sections, skipped


def content_fingerprint(book, sections, cover_bytes):
    """책 내용 지문. 원고·목차 구성·메타데이터·표지가 같으면 같은 값이 나온다."""
    digest = hashlib.sha256()
    for key in ("title", "author", "publisher", "language", "description"):
        digest.update(("%s=%s\n" % (key, book.meta.get(key, ""))).encode("utf-8"))
    digest.update(repr([(e.get("type"), e.get("title"), e.get("videos"), e.get("id")) for e in book.toc]).encode("utf-8"))
    for section in sections:
        with open(section["source"], "rb") as f:
            digest.update(section["video_id"].encode() + b"\0" + f.read() + b"\0")
        digest.update((section["channel"] + "\0" + section["url"] + "\0" + section["title"]).encode("utf-8"))
    digest.update(cover_bytes)
    return digest.hexdigest()


def build_date(book, fingerprint, today=None):
    """내용이 지난번과 같으면 지난번 날짜를, 바뀌었으면 오늘 날짜를 쓴다. book.json에 남긴다."""
    previous = book.meta.get("epub") or {}
    if previous.get("fingerprint") == fingerprint and previous.get("date"):
        return previous["date"]
    date = (today or datetime.date.today()).isoformat()
    book.meta["epub"] = {"fingerprint": fingerprint, "date": date}
    return date


def build_epub(book, cover_bytes, out_path=None, today=None):
    """book을 EPUB으로 만든다. cover_bytes는 JPEG 바이트(표지). 돌려주는 것: 결과 dict.
    book.meta["epub"]이 바뀔 수 있으니 부른 쪽에서 book.save()를 한다."""
    # 1. 목차대로 장·절을 모은다
    order, sections, skipped = plan_book(book)
    if not sections:
        raise BuildError("원고가 있는 영상이 없습니다. 먼저 [원고 만들기]로 원고를 만드세요.")
    meta = dict(book.meta)
    meta["title"] = meta.get("title") or "제목 없음"
    lang = meta.get("language") or "ko"

    # 2. 내용이 같으면 같은 날짜·식별자를 쓴다
    fingerprint = content_fingerprint(book, sections, cover_bytes)
    date = build_date(book, fingerprint, today)
    modified = date + "T00:00:00Z"
    made_date = "%s년 %s월 %s일" % tuple(int(x) for x in date.split("-"))
    book_id = "urn:uuid:%s" % uuid.uuid5(ID_NAMESPACE, book.book_id)

    # 3. 목차 항목: 앞부분 + (장 → 절) 또는 장 밖 절
    toc_entries = [(label, href, []) for label, href in FRONT_ENTRIES]
    for part in order:
        if part["kind"] == "chapter":
            toc_entries.append((part["title"], part["file"] + "#" + part["anchor"],
                                [(s["title"], s["file"] + "#" + s["anchor"]) for s in part["sections"]]))
        else:
            s = part["section"]
            toc_entries.append((s["title"], s["file"] + "#" + s["anchor"], []))

    # 4. 파일과 manifest·spine
    files = [("OEBPS/style.css", CSS), ("OEBPS/cover.jpg", cover_bytes),
             ("OEBPS/cover.xhtml", cover_xhtml(meta["title"], lang)),
             ("OEBPS/credits.xhtml", credits_xhtml(meta, sections, made_date, lang)),
             ("OEBPS/titlepage.xhtml", titlepage_xhtml(meta, lang)),
             ("OEBPS/contents.xhtml", contents_xhtml(order, lang)),
             ("OEBPS/nav.xhtml", nav_xhtml(toc_entries, lang))]
    items = [("css", "style.css", "text/css", None), ("cover-image", "cover.jpg", "image/jpeg", "cover-image"),
             ("cover", "cover.xhtml", "application/xhtml+xml", None),
             ("credits", "credits.xhtml", "application/xhtml+xml", None),
             ("titlepage", "titlepage.xhtml", "application/xhtml+xml", None),
             ("contents", "contents.xhtml", "application/xhtml+xml", None),
             ("nav", "nav.xhtml", "application/xhtml+xml", "nav")]
    spine = ["cover", "credits", "titlepage", "contents"]
    for part in order:
        if part["kind"] == "chapter":
            files.append(("OEBPS/" + part["file"], chapter_xhtml(part, lang)))
            items.append((part["anchor"], part["file"], "application/xhtml+xml", None))
            spine.append(part["anchor"])
            members = part["sections"]
        else:
            members = [part["section"]]
        for s in members:
            files.append(("OEBPS/" + s["file"], section_xhtml(s, lang)))
            items.append((s["anchor"], s["file"], "application/xhtml+xml", None))
            spine.append(s["anchor"])
    files.append(("OEBPS/toc.ncx", toc_ncx(meta["title"], book_id, toc_entries)))
    items.append(("ncx", "toc.ncx", "application/x-dtbncx+xml", None))
    opf = content_opf(meta, book_id, modified, [s["url"] for s in sections], items, spine)

    # 5. zip으로 묶는다(순서·시각 고정, mimetype은 맨 앞에 무압축)
    out_path = out_path or os.path.join(book.folder, "epub", safe_file_name(meta["title"]) + ".epub")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(zip_info("mimetype", zipfile.ZIP_STORED), b"application/epub+zip")
        everything = [("META-INF/container.xml", CONTAINER), ("OEBPS/content.opf", opf)] + files
        for name, data in everything:
            z.writestr(zip_info(name, zipfile.ZIP_DEFLATED), data.encode("utf-8") if isinstance(data, str) else data)
    data = buffer.getvalue()
    temp = out_path + ".tmp"
    with open(temp, "wb") as f:
        f.write(data)
    os.replace(temp, out_path)
    return {"path": out_path, "sections": sections, "chapters": [p for p in order if p["kind"] == "chapter"],
            "skipped": skipped, "date": date, "sha256": hashlib.sha256(data).hexdigest()}


def zip_info(name, compress):
    info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
    info.compress_type = compress
    info.external_attr = 0o644 << 16
    info.create_system = 0
    return info


def safe_file_name(title):
    name = re.sub(r'[\\/:*?"<>|\s]+', "_", title).strip("._") or "book"
    return name[:80]


# ---------------------------------------------------------------- 검사
def check_epub(path, sections, java=None, epubcheck_jar=None):
    """만든 EPUB을 검사한다. 돌려주는 것: [(항목, 통과 여부, 설명)].
    epubcheck(표준 검사)는 java와 jar를 받았을 때 돌린다. 못 받았으면 '건너뜀'으로 적는다."""
    results = []
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        names = [i.filename for i in infos]

        # 1. mimetype이 맨 앞에 무압축으로
        first = infos[0]
        results.append(("mimetype", first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
                        and z.read("mimetype") == b"application/epub+zip", first.filename))

        # 2. XML이 모두 읽히는지
        parsed, bad = {}, []
        for name in names:
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                try:
                    parsed[name] = ET.fromstring(z.read(name))
                except ET.ParseError as error:
                    bad.append("%s: %s" % (name, error))
        results.append(("XML 형식", not bad, "; ".join(bad) or "%d개 정상" % len(parsed)))
        if bad:
            return results

        # 3. 목차 링크가 모두 실제 파일·위치를 가리키는지
        ids = {n: {el.get("id") for el in root.iter() if el.get("id")} for n, root in parsed.items()}

        def broken(href):
            file_part, _, frag = href.partition("#")
            target = "OEBPS/" + file_part
            return target not in names or (frag and frag not in ids.get(target, set()))
        nav_links = [a.get("href") for a in parsed["OEBPS/nav.xhtml"].iter("{%s}a" % NS["x"])]
        ncx_links = [c.get("src") for c in parsed["OEBPS/toc.ncx"].iter("{%s}content" % NS["ncx"])]
        dead = [h for h in nav_links + ncx_links if broken(h)]
        results.append(("목차 링크", not dead, ", ".join(dead) or "%d개 정상" % (len(nav_links) + len(ncx_links))))

        # 4. manifest와 실제 파일이 맞는지, spine이 manifest를 가리키는지
        opf = parsed["OEBPS/content.opf"]
        manifest = {it.get("id"): "OEBPS/" + it.get("href") for it in opf.iter("{%s}item" % NS["opf"])}
        content = [n for n in names if n not in ("mimetype", "META-INF/container.xml", "OEBPS/content.opf")]
        missing = sorted(set(manifest.values()) - set(names))
        extra = sorted(set(content) - set(manifest.values()))
        spine = [r.get("idref") for r in opf.iter("{%s}itemref" % NS["opf"])]
        bad_spine = [i for i in spine if i not in manifest]
        results.append(("manifest·spine", not (missing or extra or bad_spine),
                        "없는 파일 %s, 빠진 항목 %s, 잘못된 spine %s" % (missing or "없음", extra or "없음", bad_spine or "없음")))

        # 5. 원고 본문과 EPUB 본문 글자가 같은지(공백 무시), 작성 메모가 빠졌는지
        diffs = []
        for s in sections:
            body = parsed["OEBPS/" + s["file"]].find("x:body", NS)
            got = normalize("".join(body.itertext()))
            if got != s["plain"]:
                at = next((k for k in range(min(len(got), len(s["plain"]))) if got[k] != s["plain"][k]),
                          min(len(got), len(s["plain"])))
                diffs.append("%s(%d번째 글자부터 다름)" % (s["title"], at))
        results.append(("원고 ↔ EPUB 본문", not diffs, ", ".join(diffs) or "%d절 모두 같음" % len(sections)))
        memo_hits = [n for n in names if "작성 메모".encode("utf-8") in z.read(n)]
        results.append(("작성 메모 제외", not memo_hits, ", ".join(memo_hits) or "포함 안 됨"))

    # 6. epubcheck(있을 때만)
    results.append(run_epubcheck(path, java, epubcheck_jar))
    return results


def run_epubcheck(path, java=None, jar=None):
    """W3C epubcheck로 EPUB 표준 검사. java·jar는 core.epubcheck_tool.prepare_epubcheck()가 구해 준다."""
    if not (java and os.path.isfile(java) and jar and os.path.isfile(jar)):
        return ("epubcheck", True, "건너뜀(검사 도구를 준비하지 못함)")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        done = subprocess.run([java, "-Duser.language=en", "-jar", jar, "--locale", "en", path], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=300, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as error:
        return ("epubcheck", False, "실행 실패: %s" % error)
    output = (done.stdout + done.stderr).strip()
    ok = done.returncode == 0 and "No errors or warnings detected" in output
    return ("epubcheck", ok, "오류·경고 없음" if ok else output[-1500:])

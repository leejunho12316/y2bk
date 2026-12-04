"""5단계 확인: EPUB은 코드로만 만들고, 같은 입력이면 바이트까지 같은 파일이 나온다."""
import datetime
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.book import Book  # noqa: E402
from core.cover import generate_cover, read_or_generate_cover  # noqa: E402
from core.epub_builder import BuildError, build_epub, check_epub  # noqa: E402

DRAFT = """# {title}

## 첫 소제목

첫 문단이다. **굵게**도 있다.

- 항목 하나
- 항목 둘

## 둘째 소제목

| 천간 | 장생 |
|---|---|
| 갑 | 해 |

---

## 작성 메모

- [00:10] 확인 필요
"""


def make_book(tmp_path):
    """장 하나(영상 2편) + 장 밖 영상 1편 + 원고 없는 영상 1편."""
    book = Book.create(str(tmp_path / "book"), "시험 책")
    book.meta.update(author="저자", publisher="출판사", description="설명")
    for vid in ("AAAAAAAAAAA", "BBBBBBBBBBB", "CCCCCCCCCCC", "DDDDDDDDDDD"):
        book.videos[vid] = {"title": "영상 " + vid[0], "channel": "채널", "url": "https://youtu.be/" + vid}
    book.toc = [{"type": "chapter", "title": "제1장 : 시작", "videos": ["AAAAAAAAAAA", "BBBBBBBBBBB", "DDDDDDDDDDD"]},
                {"type": "video", "id": "CCCCCCCCCCC"}]
    for vid in ("AAAAAAAAAAA", "BBBBBBBBBBB", "CCCCCCCCCCC"):           # D는 원고가 없다
        with open(os.path.join(book.folder, "drafts", vid + ".md"), "w", encoding="utf-8") as f:
            f.write(DRAFT.format(title="절 " + vid[0]))
    book.save()
    return book


def build(book, out, today=datetime.date(2026, 12, 4)):
    cover, _ = read_or_generate_cover(book)
    result = build_epub(book, cover, str(out), today=today)
    book.save()
    return result


def test_structure_and_checks(tmp_path):
    result = build(make_book(tmp_path), tmp_path / "a.epub")
    assert [s["title"] for s in result["sections"]] == ["절 A", "절 B", "절 C"] and result["skipped"] == ["영상 D"]
    with zipfile.ZipFile(result["path"]) as z:
        opf = z.read("OEBPS/content.opf").decode()
        nav = z.read("OEBPS/nav.xhtml").decode()
        assert z.namelist()[0] == "mimetype"
        assert "<dc:creator>저자</dc:creator>" in opf and "<dc:publisher>출판사</dc:publisher>" in opf
        # 읽는 순서: 표지 → 출처와 알림 → 제목 → 목차 → 장 → 그 장의 절 → 장 밖 절
        spine = [line.split('"')[1] for line in opf.splitlines() if "<itemref" in line]
        assert spine == ["cover", "credits", "titlepage", "contents", "chap01", "sec001", "sec002", "sec003"]
        # 원 영상 주소는 출처 페이지에 늘어놓지 않고, 목차 페이지에 '원 영상' 링크로만 단다
        credits = z.read("OEBPS/credits.xhtml").decode()
        contents = z.read("OEBPS/contents.xhtml").decode()
        assert "youtu.be" not in credits and "목차에 '원 영상' 링크" in credits
        assert '<a class="source" href="https://youtu.be/AAAAAAAAAAA">원 영상</a>' in contents
        assert ">https://" not in contents                    # 주소가 글자로 드러나지 않는다
        assert contents.index("제1장 : 시작") < contents.index("절 A") < contents.index("절 C")
        assert nav.index("제1장 : 시작") < nav.index("절 A") < nav.index("절 B") < nav.index("절 C")
        assert "<table>" in z.read("OEBPS/sec001.xhtml").decode()
    assert all(ok for _name, ok, _detail in check_epub(result["path"], result["sections"]))   # 작성 메모 제외 포함


def test_same_input_same_bytes_and_date_kept(tmp_path):
    book = make_book(tmp_path)
    first = build(book, tmp_path / "a.epub")
    again = build(Book.load(book.folder), tmp_path / "b.epub", today=datetime.date(2027, 1, 1))   # 다음 날 다시 만들어도
    assert first["sha256"] == again["sha256"] and again["date"] == "2026-12-04"

    with open(os.path.join(book.folder, "drafts", "AAAAAAAAAAA.md"), "a", encoding="utf-8") as f:
        f.write("\n덧붙인 문단.\n")                                   # 원고가 바뀌면 날짜도 바뀐다
    changed = build(Book.load(book.folder), tmp_path / "c.epub", today=datetime.date(2027, 1, 1))
    assert changed["sha256"] != first["sha256"] and changed["date"] == "2027-01-01"


def test_generated_cover_is_stable():
    meta = {"title": "같은 제목", "author": "저자"}
    assert generate_cover(meta, ["1장", "2장"]) == generate_cover(meta, ["1장", "2장"])
    assert generate_cover(meta, ["1장"]) != generate_cover(meta, ["1장", "2장"])


def test_no_drafts_is_clear_error(tmp_path):
    book = Book.create(str(tmp_path / "empty"), "빈 책")
    try:
        build_epub(book, generate_cover(book.meta, []))
        assert False, "원고가 없으면 BuildError"
    except BuildError as error:
        assert "원고" in str(error)

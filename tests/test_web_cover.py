"""표지 생성(인터넷 그림) 시험.

이 시험은 실제 Claude를 부르지 않고 인터넷에도 나가지 않는다(사용량을 쓰지 않고, 몇 초 안에 끝나게).
Claude가 하는 일(그림 후보 목록 파일 쓰기)은 fake_claude가 대신하고, 그림은 시험 중에 만든 파일을 받는다.
그래서 여기서 확인하는 것은 프로그램 쪽 처리(후보 고르기·받기·표지 편집·기록)뿐이다.
Claude가 실제로 인터넷에서 그림을 잘 찾는지는 프로그램에서 [표지 생성]을 직접 눌러 봐야 안다.
"""
import io
import json
import os
import pathlib
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.web_cover as web_cover  # noqa: E402
from core.cover import GENERATED_SIZE  # noqa: E402
from core.cover_history import add_to_history, load_history, use_history_cover  # noqa: E402
from core.book import Book  # noqa: E402
from core.epub_builder import credits_xhtml  # noqa: E402
import datetime  # noqa: E402

META = {"title": "시험 책", "author": "글쓴이", "description": ""}


def picture(path, size):
    Image.new("RGB", size, (40, 120, 200)).save(path)
    return pathlib.Path(path).as_uri()


def fake_claude(candidates):
    """claude 대신 후보 목록을 결과 파일에 써 주고, 받은 프롬프트와 도구를 기억한다."""
    calls = []

    def run(prompt, work_dir, log_path, stop_event=None, model=None, allowed_tools=None):
        calls.append((prompt, allowed_tools))
        out = prompt.split("결과 파일: ")[1].split(" (새로 만든다)")[0]
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"topic": "주제", "candidates": candidates}, f)
        return "후보 %d개" % len(candidates)
    return run, calls


def test_prompt_has_book_info(tmp_path):
    text = web_cover.cover_prompt(META, ["1장", "2장"], str(tmp_path / "c.json"))
    assert "시험 책" in text and "- 1장\n- 2장" in text and str(tmp_path / "c.json") in text
    assert "@TITLE@" not in text and "@CONTENTS@" not in text and "@OUT@" not in text


def test_skips_bad_candidates_and_makes_cover(tmp_path, monkeypatch):
    small = picture(str(tmp_path / "small.png"), (300, 300))
    good = picture(str(tmp_path / "good.png"), (1600, 1200))
    candidates = [{"image_url": (tmp_path / "없음.png").as_uri()},
                  {"image_url": small},
                  {"image_url": good, "page_url": "https://example.org/p", "author": "작가", "license": "CC0"}]
    run, calls = fake_claude(candidates)
    monkeypatch.setattr(web_cover, "run_claude", run)

    data, credit = web_cover.make_web_cover(str(tmp_path), META, ["1장"])
    assert Image.open(io.BytesIO(data)).size == GENERATED_SIZE
    assert credit == {"image_url": good, "page_url": "https://example.org/p", "author": "작가", "license": "CC0"}
    assert "WebSearch" in calls[0][1] and "WebFetch" in calls[0][1]


def test_no_usable_picture_is_an_error(tmp_path, monkeypatch):
    run, _ = fake_claude([{"image_url": (tmp_path / "없음.png").as_uri()}])
    monkeypatch.setattr(web_cover, "run_claude", run)
    with pytest.raises(web_cover.CoverError):
        web_cover.make_web_cover(str(tmp_path), META, [])


def test_credits_page_names_cover_picture():
    meta = dict(META, cover_credit={"page_url": "https://example.org/p", "author": "작가", "license": "CC BY 4.0"})
    page = credits_xhtml(meta, [], "2026-12-22", "ko")
    assert "표지 그림" in page and "작가, CC BY 4.0" in page and "https://example.org/p" in page
    assert "표지 그림" not in credits_xhtml(META, [], "2026-12-22", "ko")


def test_history_keeps_every_cover_and_any_can_be_used(tmp_path):
    book = Book.create(str(tmp_path / "책"), "시험 책")
    when = datetime.datetime(2026, 12, 22, 15, 30, 0)
    first = add_to_history(book.folder, b"first", {"page_url": "https://a"}, now=when)
    second = add_to_history(book.folder, b"second", {"page_url": "https://b"}, now=when)     # 같은 초라도 따로
    assert [e["file"] for e in load_history(book.folder)] == [first["file"], second["file"]]
    assert first["file"] != second["file"]

    use_history_cover(book, second)
    use_history_cover(book, load_history(book.folder)[0])                                # 예전 것으로 되돌리기
    with open(book.cover_path, "rb") as f:
        assert f.read() == b"first"
    again = Book.load(book.folder)
    assert again.meta["cover_history_file"] == first["file"] and again.meta["cover_credit"]["page_url"] == "https://a"
    assert again.meta["cover_source"] == "web"


def test_design_keeps_valid_values_and_fills_the_rest():
    design = web_cover.clean_design({"font": "brush", "title_position": "bottom", "title_align": "옆",
                                     "title_color": "#102030", "author_color": "빨강"})
    assert design["font"] == "brush" and design["title_position"] == "bottom"
    assert design["title_align"] == "center"                       # 모르는 값은 기본값
    assert design["title_color"] == (16, 32, 48) and design["author_color"] == (255, 255, 255)
    assert web_cover.clean_design(None)["font"] == "gothic"


@pytest.mark.parametrize("design", [
    {"font": "myeongjo", "title_position": "middle", "title_color": "#ffffff"},
    {"font": "gothic_light", "title_position": "bottom", "title_align": "left", "title_color": "#111111"},
    {"font": "없는글꼴", "title_position": "top", "title_color": "#ffe066"},
])
def test_cover_follows_design(design):
    image = Image.new("RGB", (1500, 1000), (90, 140, 200))
    data = web_cover.compose_cover(image, {"title": "시험 책", "author": "글쓴이"}, design)
    cover = Image.open(io.BytesIO(data))
    assert cover.size == GENERATED_SIZE
    # 어두운 글자면 글자 뒤(제목 자리)를 밝게, 밝은 글자면 어둡게 덮는다
    spot = {"top": 120, "middle": GENERATED_SIZE[1] // 2, "bottom": GENERATED_SIZE[1] - 60}[design["title_position"]]
    brightness = sum(cover.getpixel((40, spot))) / 3
    assert brightness > 160 if design["title_color"] == "#111111" else brightness < 120


def test_prompt_lists_fonts(tmp_path):
    text = web_cover.cover_prompt(META, [], str(tmp_path / "c.json"))
    assert "@FONTS@" not in text and all(key in text for key in web_cover.FONT_STYLES)

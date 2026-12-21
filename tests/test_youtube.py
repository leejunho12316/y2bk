"""2단계 확인: 유튜브 주소 해석, 글자 속 주소 찾기, 책에 영상 넣기·빼기."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.book import Book  # noqa: E402
from core.youtube import find_youtube_urls, format_duration, parse_youtube_url  # noqa: E402

VID = "zvYS5XtKD_c"
LIST = "PLQHZl1lKSrD07JP2QkmErGVJ3fNKBPP33"


def test_parse_video_urls():
    for url in ("https://www.youtube.com/watch?v=%s" % VID, "youtube.com/watch?v=%s&t=30s" % VID,
                "https://m.youtube.com/watch?v=%s" % VID, "https://youtu.be/%s?si=abc" % VID,
                "https://www.youtube.com/shorts/%s" % VID, "https://www.youtube.com/live/%s" % VID,
                "https://www.youtube.com/embed/%s" % VID,
                "https://www.youtube.com/watch?v=%s&list=%s&index=3" % (VID, LIST)):   # 재생목록 안의 영상 → 영상 하나
        assert parse_youtube_url(url) == ("video", VID), url


def test_parse_playlist_and_non_youtube():
    assert parse_youtube_url("https://www.youtube.com/playlist?list=%s" % LIST) == ("playlist", LIST)
    for url in ("https://example.com/watch?v=%s" % VID, "https://www.youtube.com/@목요일사주",
                "https://youtu.be/short", ""):
        assert parse_youtube_url(url) is None, url


def test_find_urls_in_dropped_text():
    # 브라우저에서 끌어다 놓으면 링크·글자·HTML이 섞여 같은 주소가 여러 번 들어온다
    text = ('https://www.youtube.com/watch?v=%s\n<a href="https://youtu.be/%s">장생</a>\n'
            "재생목록 https://www.youtube.com/playlist?list=%s 끝" % (VID, VID, LIST))
    assert find_youtube_urls(text) == [("video", VID), ("playlist", LIST)]


def test_format_duration():
    assert (format_duration(849), format_duration(3723), format_duration(0)) == ("14:09", "1:02:03", "")


def test_add_and_remove_videos(tmp_path):
    book = Book.create(str(tmp_path / "b"), "책")
    entries = [{"id": "a" * 11, "title": "가"}, {"id": "b" * 11, "title": "나"}]
    assert book.add_videos(entries) == (2, 0)
    assert book.add_videos(entries + [{"id": "c" * 11, "title": "다"}]) == (1, 2)    # 중복은 건너뜀
    assert book.all_video_ids() == ["a" * 11, "b" * 11, "c" * 11] and book.videos["c" * 11]["status"] == "대기"

    # 장 안에 든 영상과 장 밖 영상을 함께 빼도 장은 남는다
    book.toc = [{"type": "video", "id": "a" * 11}, {"type": "chapter", "title": "1장", "videos": ["b" * 11]},
                {"type": "video", "id": "c" * 11}]
    book.remove_videos(["b" * 11, "c" * 11])
    assert book.toc == [{"type": "video", "id": "a" * 11}, {"type": "chapter", "title": "1장", "videos": []}]
    assert set(book.videos) == {"a" * 11}


# ---------------------------------------------------------------- 영상 페이지에서 정보 꺼내기(인터넷 없이)
def test_page_info_is_read_from_player_response():
    import json
    from core.youtube import entry_from_player_response, player_response_from_page
    data = {"playabilityStatus": {"status": "OK"},
            "videoDetails": {"videoId": "zvYS5XtKD_c", "title": "장생! {괄호} \"따옴표\"", "author": "목요일사주",
                             "lengthSeconds": "853"}}
    html = "<script>var ytInitialPlayerResponse = %s;var meta = {};</script>" % json.dumps(data, ensure_ascii=False)
    entry = entry_from_player_response(player_response_from_page(html), "zvYS5XtKD_c")
    assert entry == {"id": "zvYS5XtKD_c", "title": "장생! {괄호} \"따옴표\"", "channel": "목요일사주",
                     "duration": 853, "url": "https://www.youtube.com/watch?v=zvYS5XtKD_c"}


def test_page_without_info_falls_back_and_unavailable_is_reported():
    from core.youtube import VideoUnavailable, entry_from_player_response, player_response_from_page
    assert player_response_from_page("<html>모양이 바뀐 페이지</html>") is None          # → yt-dlp로 다시
    try:
        entry_from_player_response({"playabilityStatus": {"status": "ERROR", "reason": "삭제된 영상"}}, "AAAAAAAAAAA")
        assert False
    except VideoUnavailable as error:
        assert "삭제" in str(error)

"""유튜브 주소를 읽어 영상 정보(제목·채널·길이)를 가져온다.

받는 주소
    영상     : youtube.com/watch?v=ID, youtu.be/ID, youtube.com/shorts/ID, /live/ID, /embed/ID (m.·music. 포함)
    재생목록 : youtube.com/playlist?list=ID
    watch?v=ID&list=... 처럼 영상과 재생목록이 같이 있는 주소는 '그 영상 하나'로 본다
    (재생목록 안에서 영상을 눌렀을 때 생기는 주소라서. 재생목록 전체는 playlist 주소로 넣는다).

영상 한 편은 영상 페이지 하나만 받아 그 안의 영상 정보에서 제목·채널·길이를 꺼낸다(빠름).
yt-dlp는 다운로드 준비(재생기 코드 풀기, 화질 목록 정리)까지 해서 느리므로,
재생목록을 읽을 때와 페이지 모양이 바뀌어 정보를 못 꺼낼 때만 쓴다.
"""
import json
import re
import urllib.request
from urllib.parse import parse_qs, urlparse

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
URL_IN_TEXT_RE = re.compile(r"(?:https?://)?(?:[\w-]+\.)*(?:youtube\.com|youtu\.be)/[^\s<>\"']+", re.IGNORECASE)
YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com",
                 "www.youtube-nocookie.com")
PATH_VIDEO_PREFIXES = ("shorts", "live", "embed", "v")


def parse_youtube_url(text):
    """주소 하나를 ("video", 영상ID) 또는 ("playlist", 재생목록ID)로 바꾼다. 유튜브 주소가 아니면 None."""
    # 1. 앞뒤 공백을 지우고, https://가 없으면 붙여서 해석한다
    text = text.strip()
    if not text:
        return None
    if not re.match(r"^https?://", text, re.IGNORECASE):
        text = "https://" + text
    url = urlparse(text)
    host = url.netloc.lower().split(":")[0]
    query = parse_qs(url.query)
    parts = [p for p in url.path.split("/") if p]

    # 2. youtu.be/ID
    if host in ("youtu.be", "www.youtu.be"):
        return ("video", parts[0]) if parts and VIDEO_ID_RE.match(parts[0]) else None
    if host not in YOUTUBE_HOSTS:
        return None

    # 3. watch?v=ID (list=가 같이 있어도 영상 하나)
    if parts[:1] == ["watch"] and VIDEO_ID_RE.match(query.get("v", [""])[0]):
        return ("video", query["v"][0])

    # 4. /shorts/ID, /live/ID, /embed/ID
    if len(parts) >= 2 and parts[0] in PATH_VIDEO_PREFIXES and VIDEO_ID_RE.match(parts[1]):
        return ("video", parts[1])

    # 5. 재생목록
    if query.get("list", [""])[0]:
        return ("playlist", query["list"][0])
    return None


def find_youtube_urls(text):
    """붙여 넣거나 끌어다 놓은 글자에서 유튜브 주소를 모두 찾아 (종류, ID) 목록으로. 같은 것은 한 번만."""
    found = []
    for match in URL_IN_TEXT_RE.findall(text or ""):
        parsed = parse_youtube_url(match)
        if parsed and parsed not in found:
            found.append(parsed)
    return found


def canonical_url(kind, item_id):
    if kind == "video":
        return "https://www.youtube.com/watch?v=%s" % item_id
    return "https://www.youtube.com/playlist?list=%s" % item_id


def video_entry(info):
    """yt-dlp가 준 영상 정보에서 book.json에 넣을 칸만 고른다."""
    video_id = info.get("id")
    return {"id": video_id, "title": info.get("title") or video_id,
            "channel": info.get("channel") or info.get("uploader") or "",
            "duration": int(info.get("duration") or 0), "url": canonical_url("video", video_id)}


class SilentLogger:
    """yt-dlp가 콘솔에 ERROR를 찍지 않게 한다(오류는 예외로 받아 화면에서 알린다)."""
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


PLAYER_RESPONSE_MARK = "ytInitialPlayerResponse = "
PAGE_TIMEOUT = 15
# 제목을 원래 언어로 받으려고 한국어로 요청하고, 유럽 등에서 뜨는 쿠키 동의 페이지를 건너뛴다
PAGE_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/131.0 Safari/537.36",
                "Accept-Language": "ko-KR,ko;q=0.9", "Cookie": "CONSENT=YES+; SOCS=CAI"}


class VideoUnavailable(Exception):
    """비공개·삭제 등으로 볼 수 없는 영상."""


def player_response_from_page(html):
    """영상 페이지 HTML 안의 영상 정보(JSON)를 꺼낸다. 못 찾으면 None."""
    start = html.find(PLAYER_RESPONSE_MARK)
    if start < 0:
        return None
    try:
        data, _end = json.JSONDecoder().raw_decode(html, start + len(PLAYER_RESPONSE_MARK))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def entry_from_player_response(data, video_id):
    """영상 정보에서 book.json에 넣을 칸을 고른다. 볼 수 없는 영상이면 VideoUnavailable, 모양이 다르면 None."""
    details = data.get("videoDetails") or {}
    if details.get("videoId") != video_id:
        status = data.get("playabilityStatus") or {}
        if status.get("status") in ("ERROR", "UNPLAYABLE", "LOGIN_REQUIRED"):
            raise VideoUnavailable(status.get("reason") or "볼 수 없는 영상입니다")
        return None
    return {"id": video_id, "title": details.get("title") or video_id, "channel": details.get("author") or "",
            "duration": int(details.get("lengthSeconds") or 0), "url": canonical_url("video", video_id)}


def fetch_video_from_page(video_id):
    """영상 페이지 하나만 받아 정보를 꺼낸다. 못 꺼내면 None(부르는 쪽이 yt-dlp로 다시 한다)."""
    url = canonical_url("video", video_id) + "&hl=ko"
    request = urllib.request.Request(url, headers=PAGE_HEADERS)
    with urllib.request.urlopen(request, timeout=PAGE_TIMEOUT) as response:
        html = response.read().decode("utf-8", "replace")
    data = player_response_from_page(html)
    return entry_from_player_response(data, video_id) if data else None


def fetch_videos(kind, item_id):
    """영상 하나 또는 재생목록의 영상들 정보를 가져온다. [{id, title, channel, duration, url}, ...]

    재생목록은 목록만 빠르게 읽는다(extract_flat). 비공개·삭제된 영상은 건너뛴다.
    네트워크 오류 등은 그대로 예외로 올린다(부르는 쪽에서 사용자에게 알린다).
    """
    # 0. 영상 한 편은 페이지만 받아 빠르게 꺼낸다(못 꺼내면 아래 yt-dlp로)
    if kind == "video":
        try:
            entry = fetch_video_from_page(item_id)
        except VideoUnavailable:
            raise
        except OSError:
            entry = None        # 네트워크 문제면 yt-dlp로 한 번 더 해 본다(거기서도 실패하면 그 오류를 알린다)
        if entry:
            return [entry]

    import yt_dlp   # 무거운 모듈이라 실제로 가져올 때만 읽는다

    # 1. yt-dlp로 정보를 읽는다
    # 제목을 원래 언어로 받으려고 한국어로 요청한다(안 하면 YouTube가 영어로 자동 번역한 제목을 줄 때가 있다)
    options = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
               "logger": SilentLogger(), "http_headers": {"Accept-Language": "ko-KR,ko;q=0.9"},
               "extractor_args": {"youtube": {"lang": ["ko"]}}}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(canonical_url(kind, item_id), download=False)

    # 2. 영상 하나면 그대로, 재생목록이면 쓸 수 있는 영상만 골라 순서대로
    if kind == "video":
        return [video_entry(info)]
    entries = []
    for entry in info.get("entries") or []:
        title = (entry or {}).get("title") or ""
        if not entry or not VIDEO_ID_RE.match(entry.get("id") or "") or title in ("[Private video]", "[Deleted video]"):
            continue
        entries.append(video_entry(entry))
    return entries


def format_duration(seconds):
    """초 → '14:09' 또는 '1:02:03'."""
    seconds = int(seconds or 0)
    if not seconds:
        return ""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return "%d:%02d:%02d" % (hours, minutes, secs) if hours else "%d:%02d" % (minutes, secs)

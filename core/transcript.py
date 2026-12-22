"""유튜브 자막을 받아 대본 파일(scripts_raw/영상ID.md)로 저장한다. (bin/Thursday/tools/get_tr2.py를 옮긴 것)

대본 파일 머리말
    # 대본: 제목
    - 영상: 주소
    - 출처: 수동 자막 또는 자동 생성 자막 / - 상태: 자막 없음 …(받지 못했을 때)
    - 자막 범위: 00:00 ~ mm:ss / 세그먼트 N개
그 아래 한 줄에 하나씩 "[mm:ss] 자막".
"""
import threading
import time

REQUEST_GAP_SECONDS = 15        # 대본 요청 사이 최소 간격(짧은 시간에 몰아 받으면 YouTube가 막는다)
_request_lock = threading.Lock()
_last_request = [0.0]


def wait_request_turn():
    """여러 영상을 동시에 처리해도 대본 요청은 REQUEST_GAP_SECONDS 간격을 두고 하나씩 나가게 한다."""
    with _request_lock:
        wait = _last_request[0] + REQUEST_GAP_SECONDS - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request[0] = time.monotonic()


def mmss(seconds):
    seconds = int(seconds)
    return "%02d:%02d" % (seconds // 60, seconds % 60)


def fetch_transcript(video_id, title, out_path):
    """자막을 받아 out_path에 쓴다. ("ok"|"none", 설명)을 돌려준다.

    한국어 수동 자막을 먼저, 없으면 한국어 자동 자막을 쓴다. 둘 다 없거나 받을 수 없으면
    상태만 적은 파일을 남기고 "none"을 돌려준다(Writer는 이 상태를 보고 원고를 쓰지 않는다).
    """
    from youtube_transcript_api import YouTubeTranscriptApi

    url = "https://www.youtube.com/watch?v=%s" % video_id
    head = "# 대본: %s\n- 영상: %s\n" % (title, url)

    # 1. 이 영상에 어떤 자막이 있는지 본다
    wait_request_turn()
    try:
        available = YouTubeTranscriptApi().list(video_id)
    except Exception as error:      # 자막 꺼짐·비공개·요청 차단 등
        reason = "자막 없음/접근 불가 (%s)" % type(error).__name__
        write_text(out_path, head + "- 상태: %s\n" % reason)
        return "none", reason

    # 2. 한국어 수동 자막 → 자동 자막 순서로 고른다
    kinds = [(t.language_code, "auto" if t.is_generated else "manual") for t in available]
    transcript, kind = None, ""
    try:
        transcript, kind = available.find_manually_created_transcript(["ko"]), "수동 자막(업로더 제공)"
    except Exception:
        try:
            transcript = available.find_generated_transcript(["ko"])
            kind = "자동 생성 자막(YouTube ASR) - 음성 인식 오류 있을 수 있음"
        except Exception:
            pass
    if transcript is None:
        reason = "한국어 자막 없음. 전체 자막 목록 %s" % kinds
        write_text(out_path, head + "- 상태: %s\n" % reason)
        return "none", reason

    # 3. 받아서 [mm:ss] 줄로 저장한다
    snippets = transcript.fetch().snippets
    lines = ["[%s] %s" % (mmss(s.start), s.text) for s in snippets]
    end = snippets[-1].start + snippets[-1].duration if snippets else 0
    write_text(out_path, head + "- 출처: %s, 언어 ko, youtube-transcript-api로 수집\n- 전체 자막 목록: %s\n"
               "- 자막 범위: 00:00 ~ %s / 세그먼트 %d개\n\n%s\n" % (kind, kinds, mmss(end), len(lines), "\n".join(lines)))
    return "ok", "%s, %s, %d줄" % (kind.split("(")[0], mmss(end), len(lines))


def transcript_ready(path):
    """이미 받아 둔 대본이 쓸 수 있는 상태인지(자막 없음으로 끝난 파일은 다시 받아 본다)."""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(2000)
    except OSError:
        return False
    return "- 출처:" in head and "- 상태:" not in head


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

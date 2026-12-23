"""원고 만들기(Coordinator): 영상 한 편을 대본 → Writer → Checker → 자동 확인 순서로 처리한다.

파일(책 폴더 안, 영상ID로 이름을 붙여 목차 순서가 바뀌어도 파일 이름은 그대로다)
    scripts_raw/ID.md          대본
    drafts/ID.md               원고(Writer가 쓰고 Checker가 고친다)
    reviews/ID_before.md       검수 전 백업
    reviews/ID_review1.md      검수 결과
    reviews/ID_verify.txt      자동 확인 결과
    logs/ID_writer.json, ID_checker.json   claude 실행 기록

이미 끝난 단계는 건너뛴다. 그래서 실패나 중지 뒤에 다시 실행하면 멈춘 단계부터 이어서 한다.
"""
import os
import re
import shutil
import threading

from core.claude_runner import ClaudeError, run_claude
from core.transcript import fetch_transcript, transcript_ready
from core.verify import report_text, verdict_of, verify

PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts")
DEFAULT_CONCURRENCY = 2         # 동시에 처리하는 영상 수
MAX_CONCURRENCY = 4
SECTION_MINUTES = 5             # Writer가 한 번에 이어 쓰는 대본 구간 길이(분)
CONTINUE_MARK = "<!-- 이어 쓰기"     # Writer가 이어 쓰는 자리 표시 `<!-- 이어 쓰기 N -->`(N=다음 구간). 다 쓰면 지운다
CONTINUE_RE = re.compile(r"<!-- 이어 쓰기 (\d+) -->")
PROGRESS_SECONDS = 3            # 원고 파일을 이만큼마다 보고 몇 번째 구간을 쓰는지 알린다
HEADING_RE = re.compile(r"^(#{1,6}\s|-{3,}\s*$|\*{3,}\s*$|_{3,}\s*$)")
TIMESTAMP_RE = re.compile(r"^\[(\d+):(\d\d)\]", re.MULTILINE)


def stamp(seconds):
    return "[%02d:%02d]" % (seconds // 60, seconds % 60)


def script_sections(script_path, minutes=SECTION_MINUTES):
    """대본을 minutes분씩 나눈 구간 목록 글. 예: "1. [00:00] ~ [05:00]". 마지막 구간이 2분보다 짧으면 앞 구간에 붙인다.
    Writer가 한 세션 안에서 이 구간을 하나씩 차례로 원고에 이어 쓴다(한 번에 다 쓰다 줄이거나 빠뜨리지 않게)."""
    ranges = section_ranges(script_path, minutes)
    return "\n".join("%d. %s ~ %s" % (i + 1, stamp(a), stamp(b) if i + 1 < len(ranges) else "끝")
                     for i, (a, b) in enumerate(ranges))


def section_ranges(script_path, minutes=SECTION_MINUTES):
    """대본 구간들 [(시작 초, 끝 초), ...]."""
    with open(script_path, encoding="utf-8") as f:
        times = [int(m) * 60 + int(s) for m, s in TIMESTAMP_RE.findall(f.read())]
    end = max(times) if times else 0
    step = minutes * 60
    starts = list(range(0, end + 1, step)) or [0]
    if len(starts) > 1 and end - starts[-1] < 120:
        starts.pop()
    return [(start, starts[i + 1] if i + 1 < len(starts) else end) for i, start in enumerate(starts)]


def tidy_markdown(path):
    """소제목(#)과 구분선(---) 앞뒤에 빈 줄이 없으면 넣는다. 이어 쓰다 보면 문장 바로 다음 줄에 소제목이 붙곤 한다.
    줄 내용은 바꾸지 않고 빈 줄만 더한다(검수의 '수정 후 문장' 확인에 영향 없음)."""
    if not os.path.exists(path):
        return
    lines = read(path).split("\n")
    out = []
    for i, line in enumerate(lines):
        mark = bool(HEADING_RE.match(line.strip()))
        if mark and out and out[-1].strip():
            out.append("")
        out.append(line)
        if mark and i + 1 < len(lines) and lines[i + 1].strip():
            out.append("")
    text = "\n".join(out)
    if text != "\n".join(lines):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


def watch_sections(draft_path, total, report, done):
    """Writer가 쓰는 동안 원고 파일의 이어 쓰기 표시를 보고 '원고를 구간별로 이어 쓰는 중 (2/3)'처럼 알린다."""
    shown = None
    while True:
        current = 1
        if os.path.exists(draft_path):
            try:
                match = CONTINUE_RE.search(read(draft_path))
            except OSError:
                match = None
            current = min(int(match.group(1)), total) if match else total
        if current != shown:
            report("원고", "원고를 구간별로 이어 쓰는 중 (%d/%d)" % (current, total))
            shown = current
        if done.wait(PROGRESS_SECONDS):
            return


class VideoPaths:
    """영상 한 편의 파일 경로들."""

    def __init__(self, book_folder, video_id):
        join = os.path.join
        self.script = join(book_folder, "scripts_raw", video_id + ".md")
        self.draft = join(book_folder, "drafts", video_id + ".md")
        self.before = join(book_folder, "reviews", video_id + "_before.md")
        self.review = join(book_folder, "reviews", video_id + "_review1.md")
        self.verify = join(book_folder, "reviews", video_id + "_verify.txt")
        self.writer_log = join(book_folder, "logs", video_id + "_writer.json")
        self.checker_log = join(book_folder, "logs", video_id + "_checker.json")
        for path in (self.script, self.draft, self.review, self.writer_log):
            os.makedirs(os.path.dirname(path), exist_ok=True)


def fill_prompt(name, values):
    """prompts/name.md의 @KEY@ 자리에 값을 넣는다. @BOOK_STYLE@에는 prompts/book_style.md(책처럼 쓰는 법)를 넣는다.
    글쓰기 지침을 프로그램 안에 두어, 어느 계정·컴퓨터에서 실행해도 같은 지시로 쓰게 한다."""
    with open(os.path.join(PROMPTS_DIR, name + ".md"), encoding="utf-8") as f:
        text = f.read()
    with open(os.path.join(PROMPTS_DIR, "book_style.md"), encoding="utf-8") as f:
        text = text.replace("@BOOK_STYLE@", f.read().strip())
    for key, value in values.items():
        text = text.replace("@%s@" % key, str(value))
    return text


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class StepFailed(Exception):
    """이 영상을 '보류'로 두어야 하는 실패. 메시지가 보류 사유가 된다."""


def section_rules(script_path, minutes):
    """Writer 지시문의 @SECTION_RULES@ 자리에 넣을 글. minutes가 0이면(설정 '없음') 빈 글이라 한 번에 쓴다."""
    if not minutes:
        return ""
    with open(os.path.join(PROMPTS_DIR, "writer_sections.md"), encoding="utf-8") as f:
        text = f.read().strip()
    return text.replace("@SECTIONS@", script_sections(script_path, minutes))


def process_video(book_folder, video_id, info, book_title, chapter_title, report, stop_event=None, model=None,
                  section_minutes=SECTION_MINUTES):
    """영상 한 편을 끝까지 처리한다. 끝나면 ("완료"|"보류", 사유)를 돌려준다.

    report(상태, 설명)는 단계가 바뀔 때마다 불린다(화면 표시용).
    """
    paths = VideoPaths(book_folder, video_id)
    title = info.get("title", video_id)
    values = {"BOOK": book_title, "CHAPTER": chapter_title or "(장 없음)", "TITLE": title,
              "CHANNEL": info.get("channel", ""), "URL": info.get("url", ""), "SCRIPT": paths.script,
              "DRAFT": paths.draft, "BEFORE": paths.before, "REVIEW": paths.review}
    try:
        # 0. 지난번 검수가 'Writer 반환'이었으면 원고·백업·검수 결과를 _returned로 치워 두고 처음부터 다시 쓴다
        if os.path.exists(paths.review) and "Writer 반환" in verdict_of(read(paths.review)):
            for path in (paths.draft, paths.before, paths.review):
                if os.path.exists(path):
                    os.replace(path, path.replace(".md", "_returned.md"))

        # 1. 대본
        if not transcript_ready(paths.script):
            report("대본", "자막을 받는 중")
            state, detail = fetch_transcript(video_id, title, paths.script)
            if state != "ok":
                raise StepFailed("대본 없음: " + detail)
        stop_check(stop_event)

        # 2. Writer: 대본을 구간별로 나눠 한 세션 안에서 차례로 이어 쓴다(설정 '이어 쓰기 구간'이 없음이면 한 번에)
        #    이어 쓰기 자리가 남은 원고는 끝까지 못 쓴 것이라 치워 두고 처음부터 다시 쓴다
        if os.path.exists(paths.draft) and CONTINUE_MARK in read(paths.draft):
            os.replace(paths.draft, paths.draft.replace(".md", "_unfinished.md"))
        if not os.path.exists(paths.draft):
            values["SECTION_RULES"] = section_rules(paths.script, section_minutes)
            done = threading.Event()
            if section_minutes:                     # 몇 번째 구간을 쓰는지 로그에 (1/3)처럼 보인다
                total = len(section_ranges(paths.script, section_minutes))
                threading.Thread(target=watch_sections, args=(paths.draft, total, report, done), daemon=True).start()
            else:
                report("원고", "원고를 쓰는 중")
            try:
                run_claude(fill_prompt("writer", values), book_folder, paths.writer_log, stop_event, model)
            finally:
                done.set()
            if not os.path.exists(paths.draft):
                raise StepFailed("원고 파일이 만들어지지 않음(로그: logs/%s_writer.json)" % video_id)
            if CONTINUE_MARK in read(paths.draft):
                os.replace(paths.draft, paths.draft.replace(".md", "_unfinished.md"))
                raise StepFailed("원고를 끝까지 쓰지 못함(이어 쓰기 자리가 남음). 다시 실행하면 처음부터 씁니다")
            tidy_markdown(paths.draft)
        stop_check(stop_event)

        # 3. 검수 전 백업 → Checker (검수가 중간에 끊겼으면 백업에서 원고를 되돌린 뒤 다시 검수)
        if not os.path.exists(paths.review):
            if os.path.exists(paths.before):
                shutil.copyfile(paths.before, paths.draft)
            else:
                shutil.copyfile(paths.draft, paths.before)
            report("검수", "대본과 대조해 검수하는 중")
            run_claude(fill_prompt("checker", values), book_folder, paths.checker_log, stop_event, model)
            tidy_markdown(paths.draft)
            if not os.path.exists(paths.review):
                raise StepFailed("검수 결과가 만들어지지 않음(로그: logs/%s_checker.json)" % video_id)

        # 4. 자동 확인
        report("확인", "고친 내용을 확인하는 중")
        review = read(paths.review)
        result = verify(read(paths.before), read(paths.draft), review)
        with open(paths.verify, "w", encoding="utf-8") as f:
            f.write(report_text(result))
        if "Writer 반환" in result["verdict"]:
            raise StepFailed("검수에서 다시 쓰기 판정(Writer 반환). 다시 실행하면 원고를 새로 씁니다")
        if result["passed"]:
            return "완료", "%s → 확인 통과" % (result["verdict"] or "검수 완료")
        return "완료", "%s → 확인 주의(누락 %d, 한자 %d, 전달형 %d)" % (
            result["verdict"] or "검수 완료", len(result["missing"]), result["hanja"], result["relayed"])

    except StepFailed as error:
        return "보류", str(error)
    except ClaudeError as error:
        prefix = "사용량 한도: " if error.limit else ""
        return "보류", prefix + str(error)
    except Exception as error:     # 네트워크·파일 오류 등: 이 영상만 보류하고 다른 영상은 계속한다
        return "보류", "오류: %s" % (str(error)[:200] or type(error).__name__)


def stop_check(stop_event):
    if stop_event is not None and stop_event.is_set():
        raise StepFailed("중지됨")

"""Coordinator 자동 확인: Checker가 고친 뒤 원고를 검사한다. (bin/Thursday/tools/verify2.sh를 옮긴 것)

검사 항목
    - 검수 전 백업과 비교해 바뀐 줄
    - 검수 결과의 '수정 후 문장'이 원고에 실제로 들어갔는지(빠지면 MISS)
    - 한자 0자, 전달형 표현 0개
"""
import difflib
import re

HANJA_RE = re.compile("[⺀-⿟㐀-䶿一-鿿豈-﫿\U00020000-\U0002FA1F]")
RELAYED_SPEECH_RE = re.compile("강의자|에 따르면|라고 한다|영상에서는|강의에서는|저자는")
AFTER_HEADING_RE = re.compile(r"^[-*# ]*수정 후( 문장)?( *\([^)]*\))?[: ]*$")


def after_sentences(review_text):
    """검수 결과에서 '수정 후 문장' 아래의 `> ` 인용 줄들을 꺼낸다."""
    found, inside = [], False
    for line in review_text.splitlines():
        if AFTER_HEADING_RE.match(line):
            inside = True
            continue
        if inside and re.match(r"^ *> ", line):
            found.append(re.sub(r"^ *> ", "", line))
            continue
        if inside and line.strip():
            inside = False
    return found


def verdict_of(review_text):
    """검수 결과 맨 위의 '판정: …' 값. 없으면 빈 글자."""
    for line in review_text.splitlines():
        match = re.match(r"^[#* ]*판정: *(.+?)[* ]*$", line)
        if match:
            return match.group(1).strip()
    return ""


def verify(before_text, draft_text, review_text):
    """검사 결과를 dict로 돌려준다. passed가 True면 '확인 통과'."""
    # 1. 바뀐 줄
    changed = [line for line in difflib.unified_diff(before_text.splitlines(), draft_text.splitlines(), lineterm="", n=0)
               if line[:1] in "+-" and not line.startswith(("+++", "---"))]

    # 2. 수정 후 문장이 원고에 있는지
    missing = [s for s in after_sentences(review_text) if s not in draft_text]

    # 3. 한자·전달형
    hanja = HANJA_RE.findall(draft_text)
    relayed = RELAYED_SPEECH_RE.findall(draft_text)
    return {"verdict": verdict_of(review_text), "changed": changed, "missing": missing,
            "hanja": len(hanja), "relayed": len(relayed),
            "passed": not missing and not hanja and not relayed}


def report_text(result):
    """_verify.txt에 남길 사람이 읽는 형식."""
    lines = ["판정: %s" % (result["verdict"] or "(없음)"), "-- 바뀐 줄 %d" % len(result["changed"])]
    lines += result["changed"]
    lines.append("-- 수정 후 문장 누락 %d" % len(result["missing"]))
    lines += ["MISS " + s[:80] for s in result["missing"]]
    lines.append("-- 한자: %d" % result["hanja"])
    lines.append("-- 전달형: %d" % result["relayed"])
    lines.append("-- 결과: %s" % ("확인 통과" if result["passed"] else "확인 주의"))
    return "\n".join(lines) + "\n"

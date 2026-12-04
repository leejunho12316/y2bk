"""4단계 확인: 자동 확인(verify) 판정과 원고 만들기 순서(대본 → Writer → 백업 → Checker → 확인), 이어서 하기.

claude와 자막 받기는 가짜로 바꿔, 실제로 파일을 쓰는 흉내만 낸다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.pipeline as pipeline  # noqa: E402
from core.claude_runner import ClaudeError  # noqa: E402
from core.verify import after_sentences, verify  # noqa: E402

REVIEW = """판정: 수정 후 통과

1. 영상 / 위치 / 근거 / 전달형
- 수정 전 문장
> 강의자는 갑목이 크다고 한다.
- 수정 후 문장
> 갑목은 크다.

미해결(영상 확인 필요)
- 없음
"""


def test_after_sentences_and_verify():
    assert after_sentences(REVIEW) == ["갑목은 크다."]
    before = "# 갑목\n강의자는 갑목이 크다고 한다.\n"
    good = verify(before, "# 갑목\n갑목은 크다.\n", REVIEW)
    assert good["passed"] and good["verdict"] == "수정 후 통과" and len(good["changed"]) == 2

    bad = verify(before, "# 갑목 甲\n강의자는 크다.\n", REVIEW)        # 수정 후 문장 없음, 한자, 전달형
    assert not bad["passed"] and bad["missing"] == ["갑목은 크다."] and bad["hanja"] == 1 and bad["relayed"] == 1


class FakeWorld:
    """가짜 자막 받기와 가짜 claude. 불린 순서를 calls에 남긴다."""

    def __init__(self, monkeypatch, review=REVIEW, fail_checker_once=False):
        self.calls, self.review, self.fail_checker_once = [], review, fail_checker_once
        monkeypatch.setattr(pipeline, "fetch_transcript", self.fetch)
        monkeypatch.setattr(pipeline, "run_claude", self.claude)

    def fetch(self, video_id, title, out_path):
        self.calls.append("대본")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("# 대본: %s\n- 출처: 자동 생성 자막\n\n[00:00] 강의자는 갑목이 크다고 한다.\n" % title)
        return "ok", "자동"

    def claude(self, prompt, work_dir, log_path, stop_event=None, model=None):
        draft = prompt.split("작성본(수정 대상): ")[1].split("\n")[0] if "Checker" in prompt else \
            prompt.split("출력(이 파일만 만든다): ")[1].split("\n")[0]
        if "역할: Writer" in prompt:
            self.calls.append("Writer")
            with open(draft, "w", encoding="utf-8") as f:
                f.write("# 갑목\n강의자는 갑목이 크다고 한다.\n")
        else:
            self.calls.append("Checker")
            if self.fail_checker_once:
                self.fail_checker_once = False
                with open(draft, "w", encoding="utf-8") as f:     # 고치다가 끊긴 상태
                    f.write("# 반쯤 고친 원고\n")
                raise ClaudeError("사용량 한도", limit=True)
            review = prompt.split("검수 결과(새로 만든다): ")[1].split("\n")[0]
            with open(draft, "w", encoding="utf-8") as f:
                f.write("# 갑목\n갑목은 크다.\n")
            with open(review, "w", encoding="utf-8") as f:
                f.write(self.review)
        return "ok"


def run(tmp_path, steps=None):
    for name in ("scripts_raw", "drafts", "reviews"):
        os.makedirs(tmp_path / name, exist_ok=True)
    info = {"title": "갑목", "channel": "채널", "url": "https://youtu.be/x"}
    return pipeline.process_video(str(tmp_path), "vid00000001", info, "책", "1장",
                                  lambda s, n: steps.append(s) if steps is not None else None)


def test_full_run_then_skip_done_steps(tmp_path, monkeypatch):
    world = FakeWorld(monkeypatch)
    steps = []
    assert run(tmp_path, steps) == ("완료", "수정 후 통과 → 확인 통과")
    assert world.calls == ["대본", "Writer", "Checker"] and steps == ["대본", "원고", "검수", "확인"]
    assert (tmp_path / "reviews" / "vid00000001_before.md").read_text(encoding="utf-8").startswith("# 갑목\n강의자는")
    assert "확인 통과" in (tmp_path / "reviews" / "vid00000001_verify.txt").read_text(encoding="utf-8")

    world.calls.clear()                      # 다시 실행하면 끝난 단계는 건너뛰고 확인만 다시 한다
    assert run(tmp_path)[0] == "완료" and world.calls == []


def test_checker_interrupted_resumes_from_backup(tmp_path, monkeypatch):
    world = FakeWorld(monkeypatch, fail_checker_once=True)
    status, note = run(tmp_path)
    assert status == "보류" and note.startswith("사용량 한도")

    world.calls.clear()                      # 이어서 하면 원고를 백업에서 되돌린 뒤 검수만 다시 한다
    assert run(tmp_path) == ("완료", "수정 후 통과 → 확인 통과") and world.calls == ["Checker"]


def test_writer_returned_rewrites_from_scratch(tmp_path, monkeypatch):
    world = FakeWorld(monkeypatch, review="판정: Writer 반환\n\n- 2절이 통째로 빠짐\n")
    status, note = run(tmp_path)
    assert status == "보류" and "Writer 반환" in note

    world.review = REVIEW                    # 다시 실행하면 예전 원고·검수를 _returned로 치우고 처음부터
    world.calls.clear()
    assert run(tmp_path)[0] == "완료" and world.calls == ["Writer", "Checker"]
    assert (tmp_path / "drafts" / "vid00000001_returned.md").exists()


def test_no_transcript_is_held(tmp_path, monkeypatch):
    FakeWorld(monkeypatch)
    monkeypatch.setattr(pipeline, "fetch_transcript", lambda *a: ("none", "한국어 자막 없음"))
    assert run(tmp_path) == ("보류", "대본 없음: 한국어 자막 없음")


def test_find_claude_falls_back_to_install_folder(tmp_path, monkeypatch):
    # PATH에 없어도(탐색기에서 run.bat을 실행할 때) 공식 설치 위치에서 찾는다
    import core.claude_runner as runner
    exe = tmp_path / ".local" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    monkeypatch.setattr(runner.os.path, "expanduser", lambda path: str(tmp_path))
    assert runner.find_claude() == str(exe)

"""다른 사람의 계정·컴퓨터에서도 똑같이 돌아가는지 확인한다.

    - claude는 개인 설정을 읽지 않는 --safe-mode와, 설정에서 고른 --model로 실행한다
    - 지시문(원고 작성·검수)은 프로그램 안 파일로만 만든다: 홈 폴더·스킬·개인 경로에 기대지 않는다
    - 설정 파일이 없거나 망가져도 기본값으로 돌아간다
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.claude_runner as runner  # noqa: E402
from core.pipeline import fill_prompt  # noqa: E402
from core.settings import DEFAULTS, MODELS, load_settings, save_settings  # noqa: E402

VALUES = {k: "<%s>" % k for k in ("BOOK", "CHAPTER", "TITLE", "CHANNEL", "URL", "SCRIPT", "DRAFT", "BEFORE", "REVIEW")}


def test_command_ignores_personal_setup_and_uses_chosen_model(monkeypatch):
    monkeypatch.setattr(runner, "find_claude", lambda: "claude")
    command = runner.build_command("claude-sonnet-5-5")
    assert "--safe-mode" in command and command[command.index("--model") + 1] == "claude-sonnet-5-5"
    assert "Skill" not in command[command.index("--allowedTools") + 1]


def test_prompts_do_not_depend_on_home_or_skills(monkeypatch, tmp_path):
    first = {name: fill_prompt(name, VALUES) for name in ("writer", "checker")}
    monkeypatch.setenv("HOME", str(tmp_path))            # 다른 사람 컴퓨터처럼 홈 폴더를 바꿔도
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name, text in first.items():
        assert fill_prompt(name, VALUES) == text          # 같은 지시문이 나온다
        assert not re.findall(r"@[A-Z_]+@", text)          # 빈 자리표시자 없음
        assert "스킬" not in text and "book-style-writing" not in text and ".claude" not in text
        assert "책처럼 쓰는 법" in text                      # 글쓰기 지침이 지시문 안에 들어 있다
        assert os.path.expanduser("~") not in text and "leeju" not in text


def test_settings_fall_back_to_defaults(tmp_path):
    path = str(tmp_path / "settings.json")
    assert load_settings(path) == DEFAULTS                 # 파일 없음
    with open(path, "w", encoding="utf-8") as f:
        f.write("{망가진 파일")
    assert load_settings(path) == DEFAULTS                 # 읽을 수 없음
    save_settings({"model": "없는-모델", "concurrency": 99}, path)
    values = load_settings(path)
    assert values["model"] == DEFAULTS["model"] and values["concurrency"] == 4
    save_settings({"model": MODELS[2][0], "concurrency": 3}, path)
    assert load_settings(path)["model"] == MODELS[2][0]


def test_java_found_from_java_home(monkeypatch, tmp_path):
    # PATH에 java가 없어도 JAVA_HOME이나 흔한 설치 위치에서 찾는다(못 찾으면 처음 한 번 받는다)
    import core.epubcheck_tool as tool
    java = tmp_path / "jdk" / "bin" / tool.JAVA_EXE
    java.parent.mkdir(parents=True)
    java.write_text("")
    monkeypatch.setattr(tool.shutil, "which", lambda name: None)
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk"))
    assert tool.find_java(str(tmp_path / "tools")) == str(java)

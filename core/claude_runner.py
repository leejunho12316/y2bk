"""Claude Code CLI(`claude -p`)로 Writer·Checker 한 번을 실행한다.

작업 폴더는 책 폴더. 파일 읽기·쓰기·고치기만 허락한다.
--safe-mode로 실행해 그 컴퓨터의 CLAUDE.md, 스킬, 플러그인, 훅, MCP 같은 개인 설정을 읽지 않는다
(어느 계정에서 실행해도 프로그램이 넘기는 지시문만으로 똑같이 작동하게). 로그인과 사용량은 그 사람의 계정을 쓴다.
실행 기록(JSON 결과)은 책 폴더의 logs/에 남긴다.
"""
import json
import os
import shutil
import subprocess
import threading

TIMEOUT_SECONDS = 40 * 60       # 한 번 실행이 이보다 오래 걸리면 멈추고 실패로 본다
ALLOWED_TOOLS = "Read,Write,Edit,Glob,Grep"
LIMIT_WORDS = ("usage limit", "rate limit", "limit reached", "사용량 한도", "overloaded")


class ClaudeError(Exception):
    """실행 실패. limit=True면 사용량 한도라서 나중에 다시 하면 되는 경우."""

    def __init__(self, message, limit=False):
        super().__init__(message)
        self.limit = limit


def claude_candidates():
    """claude가 흔히 설치되는 자리들. 설치 프로그램이 PATH에 등록하지 않는 경우가 있어서 직접 찾아본다."""
    home = os.path.expanduser("~")
    appdata = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
    local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    return [os.path.join(home, ".local", "bin", "claude.exe"),           # 공식 설치 프로그램(Windows)
            os.path.join(home, ".local", "bin", "claude"),               # 공식 설치 프로그램(macOS·Linux)
            os.path.join(appdata, "npm", "claude.cmd"),                  # npm으로 설치
            os.path.join(local, "Programs", "claude", "claude.exe"),
            os.path.join(home, ".claude", "local", "claude")]


def find_claude():
    """PATH에서 먼저 찾고, 없으면 흔한 설치 위치를 차례로 본다."""
    path = shutil.which("claude")
    if path:
        return path
    for candidate in claude_candidates():
        if os.path.isfile(candidate):
            return candidate
    raise ClaudeError("claude 명령을 찾지 못했습니다. Claude Code가 설치돼 있는지 확인하세요.\n"
                      "찾아본 곳: PATH, " + ", ".join(claude_candidates()))


def build_command(model=None, allowed_tools=ALLOWED_TOOLS):
    """claude 실행 명령. 개인 설정을 읽지 않고(--safe-mode), 고른 모델(--model)로 실행한다.
    allowed_tools: 허락할 도구(기본은 파일 읽기·쓰기·고치기. 표지 찾기는 인터넷 검색도 허락한다)."""
    command = [find_claude(), "-p", "--output-format", "json", "--permission-mode", "acceptEdits",
               "--allowedTools", allowed_tools, "--no-session-persistence", "--safe-mode"]
    if model:
        command += ["--model", model]
    return command


def run_claude(prompt, work_dir, log_path, stop_event=None, model=None, allowed_tools=ALLOWED_TOOLS):
    """prompt를 실행하고 Claude의 마지막 답(글자)을 돌려준다. 실패하면 ClaudeError.

    stop_event가 켜지면 실행 중인 claude를 끝내고 ClaudeError("중지됨")를 낸다.
    """
    # 1. 실행한다(지시문은 표준 입력으로 넘긴다: 명령줄 길이 제한을 피하려고)
    command = build_command(model, allowed_tools)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(command, cwd=work_dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, encoding="utf-8", errors="replace", creationflags=flags)

    # 2. 끝나기를 기다린다. 중지 버튼이나 시간 초과면 끝낸다
    watcher = threading.Thread(target=_kill_when_stopped, args=(process, stop_event), daemon=True)
    watcher.start()
    try:
        out, err = process.communicate(prompt, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        out, err = process.communicate()
        raise ClaudeError("시간 초과(%d분)" % (TIMEOUT_SECONDS // 60))

    # 3. 기록을 남기고 결과를 판정한다
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(out or "")
        if err:
            f.write("\n\n--- stderr ---\n" + err)
    if stop_event is not None and stop_event.is_set():
        raise ClaudeError("중지됨")
    try:
        data = json.loads(out)
    except (ValueError, TypeError):
        text = (err or out or "").strip()
        raise ClaudeError("claude 실행 실패: %s" % text[:200], limit=_is_limit(text))
    result = str(data.get("result") or "")
    if data.get("is_error") or process.returncode != 0:
        raise ClaudeError("claude 실행 실패: %s" % result[:200], limit=_is_limit(result))
    return result


def _is_limit(text):
    lowered = (text or "").lower()
    return any(word in lowered for word in LIMIT_WORDS)


def _kill_when_stopped(process, stop_event):
    """중지 버튼을 누르면 실행 중인 claude를 끝낸다."""
    if stop_event is None:
        return
    while process.poll() is None:
        if stop_event.wait(0.5):
            process.kill()
            return

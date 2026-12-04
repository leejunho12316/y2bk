"""프로그램 설정(settings.json, yt2bk 폴더 안). 원고 생성 모델, 동시에 처리할 편수, epubcheck 위치.

모델 목록은 Claude가 지금 제공하는 모델이다. claude -p를 실행할 때 --model로 넘기므로,
계정의 기본 모델 설정과 상관없이 여기서 고른 모델로 원고를 쓴다.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_FILE = os.path.join(ROOT, "settings.json")

# (모델 ID, 화면에 보일 이름)
MODELS = [
    ("claude-opus-5-5", "Claude Opus 5.5 — 가장 정확함(권장)"),
    ("claude-fable-5-2", "Claude Fable 5.2"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5 — 빠르고 사용량이 적음"),
    ("claude-haiku-5-5", "Claude Haiku 5.5 — 가장 빠르고 가벼움"),
]
DEFAULTS = {"model": "claude-opus-5-5", "concurrency": 2, "java_path": "", "epubcheck_jar": ""}
MIN_CONCURRENCY, MAX_CONCURRENCY = 1, 4


def load_settings(path=SETTINGS_FILE):
    """설정을 읽는다. 파일이 없거나 값이 이상하면 기본값을 쓴다."""
    values = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            values.update({k: v for k, v in saved.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if values["model"] not in {m for m, _ in MODELS}:
        values["model"] = DEFAULTS["model"]
    try:
        values["concurrency"] = min(MAX_CONCURRENCY, max(MIN_CONCURRENCY, int(values["concurrency"])))
    except (TypeError, ValueError):
        values["concurrency"] = DEFAULTS["concurrency"]
    return values


def save_settings(values, path=SETTINGS_FILE):
    clean = {k: values.get(k, DEFAULTS[k]) for k in DEFAULTS}
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    os.replace(temp, path)

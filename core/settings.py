"""원고 생성 설정: 모델, 동시에 처리할 편수, 이어 쓰기 구간. 책마다 book.json에 따로 두고(book_settings),
정하지 않은 칸은 DEFAULTS를 쓴다. (settings.json을 읽는 load_settings는 예전 방식이 남은 것)

모델 목록은 Claude가 지금 제공하는 모델이다. claude -p를 실행할 때 --model로 넘기므로,
계정의 기본 모델 설정과 상관없이 여기서 고른 모델로 원고를 쓴다.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_FILE = os.path.join(ROOT, "settings.json")

# (모델 ID, 화면에 보일 이름)
MODELS = [
    ("claude-fable-5-2", "Claude Fable 5.2"),
    ("claude-opus-5-5", "Claude Opus 5.5 - 가장 정확함(권장)"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5 - 빠르고 사용량이 적음"),
    ("claude-haiku-5-5", "Claude Haiku 5.5 - 가장 빠르고 가벼움"),
]
DEFAULTS = {"model": "claude-sonnet-5-5", "concurrency": 3, "section_minutes": 5}     # 책에서 따로 정하지 않았을 때
MIN_CONCURRENCY, MAX_CONCURRENCY = 1, 4
SECTION_CHOICES = (0, 3, 5, 7, 10, 15, 20, 30)    # 이어 쓰기 구간(분)으로 고를 수 있는 값. 0 = 없음(한 번에 쓴다)


def load_settings(path=SETTINGS_FILE):
    """프로그램 기본 설정(settings.json)을 읽는다. 파일이 없거나 값이 이상하면 기본값을 쓴다.
    책마다 따로 정한 설정이 있으면 그쪽이 우선한다(book_settings)."""
    saved = {}
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        pass
    return clean_settings(saved if isinstance(saved, dict) else {})


def book_settings(book):
    """이 책에 쓸 설정: 기본값(DEFAULTS) 위에 책에서 정한 값(book.settings)을 덮는다.
    (설정은 책마다 목차 편집 창에서 정한다. 예전 settings.json은 더 이상 읽지 않는다)"""
    return clean_settings(dict(book.settings or {}))


def clean_settings(saved):
    """설정 값을 검사해 쓸 수 있는 값만 남긴다(빠지거나 이상한 칸은 기본값)."""
    values = dict(DEFAULTS)
    values.update({k: v for k, v in saved.items() if k in DEFAULTS})
    if values["model"] not in {m for m, _ in MODELS}:
        values["model"] = DEFAULTS["model"]
    try:
        values["concurrency"] = min(MAX_CONCURRENCY, max(MIN_CONCURRENCY, int(values["concurrency"])))
    except (TypeError, ValueError):
        values["concurrency"] = DEFAULTS["concurrency"]
    if values["section_minutes"] not in SECTION_CHOICES:
        values["section_minutes"] = DEFAULTS["section_minutes"]
    return values


def save_settings(values, path=SETTINGS_FILE):
    clean = {k: values.get(k, DEFAULTS[k]) for k in DEFAULTS}
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    os.replace(temp, path)

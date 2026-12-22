"""표지 생성 기록. [표지 생성]으로 만든 표지를 모두 남겨 두고, 그중 아무거나 골라 책 표지로 쓸 수 있게 한다.

책 폴더 안
    covers/20261222_153012.jpg   만든 표지(만든 시각이 이름)
    covers/history.json          [{"file": "20261222_153012.jpg", "made": "...", "credit": {...}}, ...]  만든 순서
지금 쓰는 표지는 cover.jpg에 복사해 두고, book.json의 meta.cover_history_file에 어느 것인지 적는다.
"""
import datetime
import json
import os
import shutil

HISTORY_FOLDER = "covers"
HISTORY_FILE = "history.json"


def history_folder(book_folder):
    return os.path.join(book_folder, HISTORY_FOLDER)


def load_history(book_folder):
    """만든 표지 목록(만든 순서). 파일이 지워진 항목은 뺀다. 항목마다 'path'(그림 파일 전체 경로)를 붙인다."""
    folder = history_folder(book_folder)
    try:
        with open(os.path.join(folder, HISTORY_FILE), encoding="utf-8") as f:
            entries = json.load(f)
    except (OSError, ValueError):
        return []
    result = []
    for entry in entries if isinstance(entries, list) else []:
        path = os.path.join(folder, str(entry.get("file", "")))
        if entry.get("file") and os.path.isfile(path):
            result.append(dict(entry, path=path))
    return result


def add_to_history(book_folder, data, credit, now=None):
    """새로 만든 표지(JPEG 바이트)를 기록에 더하고 그 항목을 돌려준다."""
    # 1. 만든 시각으로 이름을 정한다(같은 초에 또 만들면 뒤에 번호를 붙인다)
    folder = history_folder(book_folder)
    os.makedirs(folder, exist_ok=True)
    now = now or datetime.datetime.now().astimezone()
    stem = now.strftime("%Y%m%d_%H%M%S")
    name, number = stem + ".jpg", 2
    while os.path.exists(os.path.join(folder, name)):
        name, number = "%s_%d.jpg" % (stem, number), number + 1

    # 2. 그림과 목록을 저장한다
    with open(os.path.join(folder, name), "wb") as f:
        f.write(data)
    entries = [{k: v for k, v in e.items() if k != "path"} for e in load_history(book_folder)]
    entry = {"file": name, "made": now.isoformat(timespec="seconds"), "credit": dict(credit or {})}
    entries.append(entry)
    temp = os.path.join(folder, HISTORY_FILE + ".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    os.replace(temp, os.path.join(folder, HISTORY_FILE))
    return dict(entry, path=os.path.join(folder, name))


def use_history_cover(book, entry):
    """기록의 표지 하나를 책 표지(cover.jpg)로 쓴다. book.save()까지 한다."""
    shutil.copyfile(entry["path"], os.path.join(book.folder, "cover.jpg"))
    book.meta["cover_source"] = "web"           # "generated"가 아니라서 EPUB 만들 때 다시 그리지 않는다
    book.meta["cover_credit"] = dict(entry.get("credit") or {})
    book.meta["cover_history_file"] = entry["file"]
    book.save()

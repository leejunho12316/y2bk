"""책 한 권의 데이터(book.json)를 읽고 쓴다.

book.json 모양
    meta   : 제목·저자 등 EPUB 메타데이터
    toc    : 목차이자 영상 목록. 위에서부터 책에 실리는 순서대로, 두 종류가 섞여 있다.
               {"type": "chapter", "title": "1장 제목", "videos": ["영상ID", ...]}   장 하나와 그 안의 영상들
               {"type": "video", "id": "영상ID"}                                    장에 넣지 않은 영상
             책으로 만들면 장은 책의 장, 영상 한 편(원고 한 편)은 그 장 안의 절이 된다.
    videos : 영상ID → {title, channel, url, duration, status, note}
    settings : 이 책의 원고 생성 설정 {model, concurrency, section_minutes}. 빠진 칸은 프로그램 기본값(core.settings)

책 폴더 안에는 지금 작업 방식과 같은 중간 산출물 폴더를 둔다.
    scripts_raw/  drafts/  reviews/  epub/  cover.jpg
"""
import datetime
import json
import os

BOOK_FILE = "book.json"
COVER_FILE = "cover.jpg"
WORK_FOLDERS = ("scripts_raw", "drafts", "reviews", "epub")

# 영상 하나가 거치는 단계. 실패하면 '보류'로 두고 사유를 note에 적는다
VIDEO_STATUSES = ("대기", "대본", "원고", "검수", "확인", "완료", "보류")


def now_text():
    """book.json에 적는 시각 (초 단위, 한국 시간)."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def empty_meta(title):
    return {"title": title, "author": "", "language": "ko", "publisher": "", "description": "",
            "created": now_text(), "modified": now_text()}


def upgrade_toc(toc, pool=None):
    """예전 모양으로 저장된 파일을 지금 모양으로 바꾼다.
    (toc는 장 목록이고 장 밖 영상은 pool에 두던 모양, 장을 type "part"로 적던 모양)"""
    result = []
    for entry in toc or []:
        if entry.get("type") == "video":
            result.append(entry)
        else:
            result.append({"type": "chapter", "title": entry.get("title", ""), "videos": list(entry.get("videos", []))})
    result.extend({"type": "video", "id": vid} for vid in pool or [])
    return result


class Book:
    """책 폴더 하나. 값은 속성으로 고치고 save()로 저장한다."""

    def __init__(self, folder, meta, toc=None, videos=None, settings=None):
        self.folder = folder
        self.meta = meta
        self.toc = toc or []
        self.videos = videos or {}
        self.settings = settings or {}

    # ---------------------------------------------------------------- 만들기·읽기·저장
    @classmethod
    def create(cls, folder, title):
        """새 책 폴더를 만들고 빈 book.json을 저장한다."""
        # 1. 폴더와 중간 산출물 폴더를 만든다
        os.makedirs(folder, exist_ok=False)
        for name in WORK_FOLDERS:
            os.makedirs(os.path.join(folder, name))

        # 2. 빈 책을 저장한다
        book = cls(folder, empty_meta(title))
        book.save()
        return book

    @classmethod
    def load(cls, folder):
        with open(os.path.join(folder, BOOK_FILE), encoding="utf-8") as f:
            data = json.load(f)
        meta = empty_meta(data.get("meta", {}).get("title", ""))
        meta.update(data.get("meta", {}))      # 나중에 메타데이터 칸이 늘어도 옛 파일을 읽을 수 있게
        return cls(folder, meta, upgrade_toc(data.get("toc"), data.get("pool")), data.get("videos"),
                   data.get("settings") if isinstance(data.get("settings"), dict) else {})

    def save(self):
        """임시 파일에 쓴 뒤 바꿔 넣어, 저장 중에 프로그램이 꺼져도 파일이 깨지지 않게 한다."""
        # 1. 고친 시각을 갱신한다
        self.meta["modified"] = now_text()

        # 2. 임시 파일에 쓰고 원래 파일과 바꾼다
        path = os.path.join(self.folder, BOOK_FILE)
        temp_path = path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump({"meta": self.meta, "toc": self.toc, "videos": self.videos, "settings": self.settings},
                      f, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)

    # ---------------------------------------------------------------- 자주 쓰는 값
    @property
    def book_id(self):
        return os.path.basename(self.folder)

    @property
    def title(self):
        return self.meta.get("title", "")

    @property
    def cover_path(self):
        """표지 파일 경로. 아직 표지를 만들지 않았으면 None."""
        path = os.path.join(self.folder, COVER_FILE)
        return path if os.path.exists(path) else None

    # ---------------------------------------------------------------- 영상 목록
    def all_video_ids(self):
        """책에 든 영상 전부, 책에 실리는 순서대로."""
        ids = []
        for entry in self.toc:
            ids.extend(entry["videos"] if entry["type"] == "chapter" else [entry["id"]])
        return ids

    def chapters(self):
        return [entry for entry in self.toc if entry["type"] == "chapter"]

    def add_videos(self, entries):
        """가져온 영상들을 목록 맨 끝에(장 밖에) 넣는다. 이미 책에 있는 영상은 건너뛴다.
        (넣은 개수, 건너뛴 개수)를 돌려준다. 저장은 부르는 쪽에서 한다."""
        existing = set(self.all_video_ids())
        added = skipped = 0
        for entry in entries:
            video_id = entry["id"]
            if video_id in existing:
                skipped += 1
                continue
            existing.add(video_id)
            self.videos[video_id] = {"title": entry.get("title", video_id), "channel": entry.get("channel", ""),
                                     "duration": entry.get("duration", 0), "url": entry.get("url", ""),
                                     "status": "대기", "note": ""}
            self.toc.append({"type": "video", "id": video_id})
            added += 1
        return added, skipped

    def remove_videos(self, video_ids):
        """영상을 책에서 뺀다(장 안이든 밖이든). 이미 만든 원고 파일은 지우지 않는다."""
        targets = set(video_ids)
        self.toc = [entry for entry in self.toc if not (entry["type"] == "video" and entry["id"] in targets)]
        for entry in self.chapters():
            entry["videos"] = [vid for vid in entry["videos"] if vid not in targets]
        for vid in targets:
            self.videos.pop(vid, None)

    def video_count(self):
        """책에 든 영상 수."""
        return len(self.all_video_ids())

    def done_count(self):
        return sum(1 for v in self.videos.values() if v.get("status") == "완료")

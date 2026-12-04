"""1단계 확인: book.json 저장·읽기, 서재 목록·새로 만들기·삭제, '표지 없음' 그림."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.book import BOOK_FILE, WORK_FOLDERS, Book  # noqa: E402
from core.cover import COVER_SIZE, make_no_cover_image  # noqa: E402
from core.library import TRASH_FOLDER, Library  # noqa: E402


def test_book_round_trip(tmp_path):
    # 1. 새 책을 만들면 book.json과 중간 산출물 폴더가 생긴다
    book = Book.create(str(tmp_path / "b1"), "천간모음")
    assert os.path.isfile(tmp_path / "b1" / BOOK_FILE)
    assert all(os.path.isdir(tmp_path / "b1" / name) for name in WORK_FOLDERS)

    # 2. 값을 바꿔 저장하고 다시 읽으면 그대로다
    book.meta["author"] = "목요일 사주"
    book.toc = [{"type": "chapter", "title": "1장", "videos": ["abc"]}, {"type": "video", "id": "def"}]
    book.videos = {"abc": {"title": "갑목", "status": "대기"}}
    book.save()
    again = Book.load(book.folder)
    assert (again.title, again.meta["author"], again.toc, again.videos) == ("천간모음", "목요일 사주", book.toc, book.videos)
    assert again.all_video_ids() == ["abc", "def"]
    assert again.video_count() == 2 and again.cover_path is None


def test_old_book_json_gets_new_meta_fields(tmp_path):
    folder = tmp_path / "old"
    folder.mkdir()
    (folder / BOOK_FILE).write_text(json.dumps({"meta": {"title": "옛 책"}}), encoding="utf-8")
    book = Book.load(str(folder))
    assert book.title == "옛 책" and book.meta["language"] == "ko" and book.toc == []


def test_old_toc_and_pool_are_upgraded(tmp_path):
    folder = tmp_path / "old2"
    folder.mkdir()
    (folder / BOOK_FILE).write_text(json.dumps({"meta": {"title": "옛 책"},
                                                "toc": [{"title": "1장", "videos": ["a"]},
                                                        {"type": "part", "title": "2장", "videos": []}],
                                                "pool": ["b"]}), encoding="utf-8")
    book = Book.load(str(folder))
    assert book.toc == [{"type": "chapter", "title": "1장", "videos": ["a"]}, {"type": "chapter", "title": "2장", "videos": []},
                        {"type": "video", "id": "b"}]


def test_library_create_list_delete(tmp_path):
    library = Library(str(tmp_path / "library"))

    # 1. 같은 제목을 두 번 만들어도 폴더가 겹치지 않고, 파일 이름에 못 쓰는 글자는 바뀐다
    first = library.create("목요일: 사주/강의")
    second = library.create("목요일: 사주/강의")
    assert first.folder != second.folder
    assert ":" not in first.book_id and "/" not in first.book_id

    # 2. 깨진 폴더는 목록에서 빠진다
    os.makedirs(tmp_path / "library" / "broken")
    (tmp_path / "library" / "broken" / BOOK_FILE).write_text("{", encoding="utf-8")
    assert {b.book_id for b in library.books()} == {first.book_id, second.book_id}

    # 3. 삭제하면 휴지통으로 옮겨지고 목록에서 빠진다
    moved = library.delete(first)
    assert os.path.isfile(os.path.join(moved, BOOK_FILE))
    assert os.path.dirname(moved).endswith(TRASH_FOLDER)
    assert [b.book_id for b in library.books()] == [second.book_id]


def test_create_with_full_metadata(tmp_path):
    library = Library(str(tmp_path / "library"))
    book = library.create("천간모음", {"title": "무시됨", "author": "목요일 사주", "publisher": "출판사",
                                     "language": "ko", "description": "열 천간"})
    again = Book.load(book.folder)
    assert (again.title, again.meta["author"], again.meta["publisher"], again.meta["description"]) ==            ("천간모음", "목요일 사주", "출판사", "열 천간")


def test_trash_restore_and_purge(tmp_path):
    library = Library(str(tmp_path / "library"))
    keep, gone = library.create("남길 책"), library.create("지울 책")

    # 1. 둘 다 휴지통으로 → 메인 목록은 비고 휴지통에 두 권
    library.delete(keep)
    library.delete(gone)
    assert library.books() == []
    trashed = {b.title: b for b in library.trashed_books()}
    assert set(trashed) == {"남길 책", "지울 책"} and all("deleted" in b.meta for b in trashed.values())

    # 2. 복원하면 메인 목록으로 돌아오고 지운 시각 표시가 사라진다
    library.restore(trashed["남길 책"])
    assert [(b.title, "deleted" in b.meta) for b in library.books()] == [("남길 책", False)]

    # 3. 영구 삭제하면 폴더째 없어진다(읽기 전용 파일이 있어도)
    target = trashed["지울 책"]
    readonly = os.path.join(target.folder, "drafts", "x.md")
    open(readonly, "w").close()
    os.chmod(readonly, 0o444)
    library.purge(target)
    assert not os.path.exists(target.folder) and library.trashed_books() == []

    # 4. 휴지통 밖의 책은 영구 삭제할 수 없다
    import pytest
    with pytest.raises(ValueError):
        library.purge(library.books()[0])


def test_no_cover_image(tmp_path):
    from PIL import Image
    path = make_no_cover_image(str(tmp_path / "no_cover.png"))
    assert Image.open(path).size == COVER_SIZE


def test_set_and_remove_cover(tmp_path):
    from PIL import Image
    from core.cover import remove_cover, set_cover

    # 투명한 PNG를 올리면 흰 바탕 JPEG cover.jpg로 저장되고, 너무 크면 줄인다
    book = Book.create(str(tmp_path / "b"), "책")
    source = tmp_path / "big.png"
    Image.new("RGBA", (2000, 3000), (255, 0, 0, 0)).save(source)
    set_cover(book.folder, str(source))
    saved = Image.open(book.cover_path)
    assert saved.format == "JPEG" and saved.size == (1707, 2560) and saved.getpixel((5, 5)) == (255, 255, 255)

    remove_cover(book.folder)
    assert book.cover_path is None

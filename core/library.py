"""작업 중인 책들(library/ 폴더)을 관리한다: 목록, 새로 만들기, 삭제, 휴지통(복원·영구 삭제)."""
import datetime
import os
import re
import shutil
import stat

from core.book import BOOK_FILE, Book, now_text

TRASH_FOLDER = ".trash"     # 삭제한 책은 바로 지우지 않고 여기로 옮긴다(휴지통에서 복원할 수 있게)


def free_path(path):
    """path가 이미 있으면 뒤에 _2, _3 …을 붙여 비어 있는 경로를 돌려준다."""
    candidate, number = path, 2
    while os.path.exists(candidate):
        candidate, number = "%s_%d" % (path, number), number + 1
    return candidate


def remove_readonly(func, path, _error):
    """읽기 전용 파일도 지울 수 있게 속성을 풀고 다시 지운다(윈도우에서 rmtree가 실패하지 않게)."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


class Library:
    def __init__(self, root):
        self.root = root
        self.trash = os.path.join(root, TRASH_FOLDER)
        os.makedirs(root, exist_ok=True)

    @staticmethod
    def read_books(folder):
        """folder 안의 책들을 읽는다. 숨김 폴더와 book.json이 깨진 폴더는 건너뛴다."""
        found = []
        if not os.path.isdir(folder):
            return found
        for name in os.listdir(folder):
            book_folder = os.path.join(folder, name)
            if name.startswith(".") or not os.path.isfile(os.path.join(book_folder, BOOK_FILE)):
                continue
            try:
                found.append(Book.load(book_folder))
            except (ValueError, OSError):
                continue
        return found

    def books(self):
        """책 목록. 최근에 고친 책이 앞에 온다."""
        return sorted(self.read_books(self.root), key=lambda b: b.meta.get("modified", ""), reverse=True)

    def create(self, title, meta=None):
        """새 책을 만든다. 폴더 이름은 '만든시각_제목' (파일 이름에 못 쓰는 글자는 뺀다).
        meta를 주면 제목 외의 메타데이터(저자·출판사·언어·설명)도 함께 저장한다."""
        # 1. 폴더 이름을 정한다(같은 초에 두 번 만들면 뒤에 번호)
        safe_title = re.sub(r'[\\/:*?"<>|\s]+', "_", title.strip())[:40].strip("_") or "책"
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = free_path(os.path.join(self.root, "%s_%s" % (stamp, safe_title)))

        # 2. 만들고, 나머지 메타데이터를 넣는다
        book = Book.create(folder, title.strip())
        if meta:
            book.meta.update({key: value for key, value in meta.items() if key != "title"})
            book.save()
        return book

    # ---------------------------------------------------------------- 휴지통
    def delete(self, book):
        """책을 휴지통으로 옮긴다. 지운 시각을 남겨 휴지통에서 최근 것부터 보여 준다."""
        os.makedirs(self.trash, exist_ok=True)
        book.meta["deleted"] = now_text()
        book.save()
        target = free_path(os.path.join(self.trash, book.book_id))
        shutil.move(book.folder, target)
        return target

    def trashed_books(self):
        """휴지통의 책 목록. 최근에 지운 책이 앞에 온다."""
        return sorted(self.read_books(self.trash), key=lambda b: b.meta.get("deleted", ""), reverse=True)

    def restore(self, book):
        """휴지통의 책을 서재로 되돌린다. 같은 이름의 폴더가 있으면 뒤에 번호를 붙인다."""
        book.meta.pop("deleted", None)
        book.save()
        target = free_path(os.path.join(self.root, book.book_id))
        shutil.move(book.folder, target)
        return target

    def purge(self, book):
        """휴지통의 책을 폴더째 완전히 지운다. 되돌릴 수 없다."""
        if os.path.dirname(os.path.abspath(book.folder)) != os.path.abspath(self.trash):
            raise ValueError("휴지통에 있는 책만 영구 삭제할 수 있습니다: %s" % book.folder)
        shutil.rmtree(book.folder, onexc=remove_readonly)

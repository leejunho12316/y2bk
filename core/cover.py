"""표지 그림: '표지 없음' 기본 그림, 사용자가 올린 표지 저장, 표지 생성(코드로 그림, AI 안 씀)."""
import hashlib
import io
import os

from PIL import Image, ImageDraw, ImageFont

COVER_SIZE = (600, 900)     # 책 비율 2:3
FONT_BOLD = "C:/Windows/Fonts/malgunbd.ttf"
FONT_REGULAR = "C:/Windows/Fonts/malgun.ttf"


def make_no_cover_image(path):
    """표지를 아직 만들지 않은 책에 보여 줄 그림: 옅은 회색 바탕, 가운데 책 모양 선, '표지 없음'."""
    # 1. 바탕과 테두리
    width, height = COVER_SIZE
    img = Image.new("RGB", COVER_SIZE, (241, 242, 244))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, width - 1, height - 1), outline=(214, 217, 222), width=3)

    # 2. 가운데 책 아이콘(펼친 책 모양 선)
    cx, cy = width / 2, height / 2 - 70
    line = (176, 181, 189)
    d.rounded_rectangle((cx - 110, cy - 80, cx - 4, cy + 80), radius=10, outline=line, width=8)
    d.rounded_rectangle((cx + 4, cy - 80, cx + 110, cy + 80), radius=10, outline=line, width=8)
    for dy in (-35, 0, 35):
        d.line((cx - 85, cy + dy, cx - 30, cy + dy), fill=line, width=6)
        d.line((cx + 30, cy + dy, cx + 85, cy + dy), fill=line, width=6)

    # 3. 글자
    d.text((cx, cy + 160), "표지 없음", font=ImageFont.truetype(FONT_BOLD, 54), fill=(120, 126, 136), anchor="mm")
    d.text((cx, cy + 230), "위의 [표지 생성]으로 만들 수 있어요", font=ImageFont.truetype(FONT_REGULAR, 26),
           fill=(150, 156, 166), anchor="mm")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    img.save(path)
    return path


IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
MAX_COVER_HEIGHT = 2560     # 이보다 큰 그림은 줄여서 저장한다(EPUB 용량을 줄이려고)


def set_cover(book_folder, image_path):
    """올린 그림을 책 폴더의 cover.jpg로 저장한다. 투명한 부분은 흰 바탕으로 채운다."""
    # 1. 그림을 읽고 RGB로 바꾼다(PNG의 투명 부분은 흰색으로)
    with Image.open(image_path) as source:
        source.load()
        if source.mode in ("RGBA", "LA", "P"):
            rgba = source.convert("RGBA")
            image = Image.new("RGB", rgba.size, (255, 255, 255))
            image.paste(rgba, mask=rgba.split()[3])
        else:
            image = source.convert("RGB")

    # 2. 너무 크면 줄이고 JPEG로 저장한다
    if image.height > MAX_COVER_HEIGHT:
        width = round(image.width * MAX_COVER_HEIGHT / image.height)
        image = image.resize((width, MAX_COVER_HEIGHT), Image.LANCZOS)
    path = os.path.join(book_folder, "cover.jpg")
    image.save(path, "JPEG", quality=92)
    return path


def remove_cover(book_folder):
    path = os.path.join(book_folder, "cover.jpg")
    if os.path.exists(path):
        os.remove(path)


# ---------------------------------------------------------------- 표지 생성
GENERATED_SIZE = (1600, 2400)
# 제목에 따라 정해지는 바탕색(같은 제목이면 항상 같은 색): (바탕, 장식선, 강조)
PALETTES = [((22, 63, 52), (198, 170, 102), (236, 226, 200)),
            ((30, 42, 72), (190, 160, 110), (232, 224, 205)),
            ((84, 30, 36), (214, 176, 120), (240, 228, 210)),
            ((40, 40, 44), (196, 160, 98), (236, 232, 222)),
            ((52, 38, 74), (200, 172, 120), (236, 228, 214)),
            ((26, 70, 88), (210, 184, 126), (232, 230, 220))]


def load_font(bold, size):
    for path in ((FONT_BOLD if bold else FONT_REGULAR), "C:/Windows/Fonts/malgun.ttf",
                 "/System/Library/Fonts/AppleSDGothicNeo.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def wrap_text(draw, text, font, max_width):
    """글자 단위로 줄을 나눈다(한국어는 띄어쓰기가 있으면 거기서 먼저 나눈다)."""
    lines, current = [], ""
    for word in text.split(" "):
        trial = (current + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = ""
        for ch in word:                                     # 한 낱말이 너무 길면 글자 단위로 자른다
            if draw.textlength(current + ch, font=font) > max_width and current:
                lines.append(current)
                current = ""
            current += ch
    if current:
        lines.append(current)
    return lines


def fit_title(draw, title, max_width, max_lines=3):
    """제목이 max_lines 줄 안에 들어가는 가장 큰 글자 크기를 찾는다."""
    for size in range(150, 59, -6):
        font = load_font(True, size)
        lines = wrap_text(draw, title, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
    font = load_font(True, 60)
    return font, wrap_text(draw, title, font, max_width)[:max_lines]


def generate_cover(meta, contents):
    """책 표지를 코드로 그려 JPEG 바이트로 돌려준다. 같은 입력이면 같은 그림이 나온다.

    meta: 제목·저자. contents: 책에 담긴 장(없으면 절) 제목 목록. 표지 가운데에 '이 책에 담긴 것'으로 적는다.
    """
    # 1. 바탕: 제목으로 정한 색, 안쪽 테두리 두 줄
    width, height = GENERATED_SIZE
    title = meta.get("title") or "제목 없음"
    background, line, accent = PALETTES[int(hashlib.sha256(title.encode("utf-8")).hexdigest(), 16) % len(PALETTES)]
    img = Image.new("RGB", GENERATED_SIZE, background)
    d = ImageDraw.Draw(img)
    d.rectangle((70, 70, width - 71, height - 71), outline=line, width=4)
    d.rectangle((92, 92, width - 93, height - 93), outline=line, width=1)

    # 2. 제목(위쪽, 가운데 정렬)
    font, lines = fit_title(d, title, width - 340)
    y = 360
    for text in lines:
        d.text((width / 2, y), text, font=font, fill=accent, anchor="mm")
        y += int(font.size * 1.3)
    d.line((width / 2 - 160, y + 20, width / 2 + 160, y + 20), fill=line, width=3)

    # 3. 가운데: 이 책에 담긴 장(최대 8개, 넘으면 '외 N개')
    shown = [c for c in contents if c][:8]
    if shown:
        small = load_font(False, 44)
        label = load_font(True, 40)
        top = max(y + 140, 1000 - len(shown) * 40)
        d.text((width / 2, top), "이 책에 담긴 것", font=label, fill=line, anchor="mm")
        top += 100
        for item in shown:
            text = item if d.textlength(item, font=small) <= width - 420 else wrap_text(d, item, small, width - 460)[0] + "…"
            d.text((width / 2, top), text, font=small, fill=accent, anchor="mm")
            top += 78
        if len(contents) > len(shown):
            d.text((width / 2, top), "외 %d개" % (len(contents) - len(shown)), font=small, fill=line, anchor="mm")

    # 4. 아래: 저자·출판사
    author = meta.get("author") or ""
    if author:
        d.text((width / 2, height - 330), author, font=load_font(True, 64), fill=accent, anchor="mm")
    if meta.get("publisher"):
        d.text((width / 2, height - 220), meta["publisher"], font=load_font(False, 44), fill=line, anchor="mm")

    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=90, optimize=False)
    return buffer.getvalue()


def book_contents(book):
    """표지에 적을 내용: 장이 있으면 장 제목, 없으면 영상(절) 제목."""
    chapters = [e.get("title", "") for e in book.toc if e.get("type") == "chapter" and e.get("videos")]
    if chapters:
        return chapters
    videos = [book.videos.get(vid, {}) for vid in book.all_video_ids()]
    return [info.get("section_title") or info.get("title", "") for info in videos]


def read_or_generate_cover(book):
    """EPUB에 넣을 표지 바이트와 '새로 그렸는지'.
    사용자가 올린 표지가 있으면 그대로 쓴다. 없거나 예전에 프로그램이 그린 표지면 지금 목차로 다시 그려
    cover.jpg에 저장한다(같은 목차면 같은 그림이라 결과가 바뀌지 않는다). book.save()는 부른 쪽에서 한다."""
    if book.cover_path and book.meta.get("cover_source") != "generated":
        with open(book.cover_path, "rb") as f:
            return f.read(), False
    data = generate_cover(book.meta, book_contents(book))
    with open(os.path.join(book.folder, "cover.jpg"), "wb") as f:
        f.write(data)
    book.meta["cover_source"] = "generated"
    return data, True

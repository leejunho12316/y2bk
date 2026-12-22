"""인터넷 그림으로 표지 만들기.

    1. Claude(prompts/cover.md)가 책 제목·목차를 보고 인터넷에서 어울리는 그림을 찾아
       후보 목록(그림 주소, 출처, 라이선스)을 책 폴더의 cover_work/candidates.json에 적는다
    2. 프로그램이 후보를 차례로 받아 본다(받지 못하거나 너무 작으면 다음 후보)
    3. 받은 그림을 세로 2:3으로 자르고 제목·저자를 얹어 표지로 만든다.
       글꼴·제목 위치·정렬·글자색은 Claude가 책 주제와 분위기, 그림에 맞춰 후보마다 정해 둔 것(design)을 따른다
실행 기록은 cover_work/cover_log.json에 남는다.
"""
import io
import json
import os
import urllib.request

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from core.claude_runner import ClaudeError, run_claude
from core.cover import GENERATED_SIZE, load_font, wrap_text

PROMPT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts", "cover.md")
WORK_FOLDER = "cover_work"
CLAUDE_TOOLS = "WebSearch,WebFetch,Read,Write"     # 인터넷 검색·페이지 읽기, 결과 파일 쓰기
MAX_CONTENTS = 30            # 프롬프트에 넣을 장·절 제목 수
MAX_DOWNLOAD = 30 * 1024 * 1024
MIN_SIDE = 800               # 이보다 작은 그림은 표지로 쓰기에 흐려서 건너뛴다
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) yt2bk/1.0"     # 브라우저가 아니면 막는 사이트가 있다


class CoverError(Exception):
    """표지를 만들지 못함. 메시지는 사용자에게 그대로 보여 준다. limit=True면 사용량 한도."""

    def __init__(self, message, limit=False):
        super().__init__(message)
        self.limit = limit


# ---------------------------------------------------------------- 1. 그림 찾기(Claude)
def cover_prompt(meta, contents, out_path):
    """prompts/cover.md의 @칸@에 책 정보를 넣는다."""
    with open(PROMPT_FILE, encoding="utf-8") as f:
        text = f.read()
    shown = [c for c in contents if c][:MAX_CONTENTS]
    listed = "\n".join("- " + c for c in shown) or "- (아직 없음)"
    if len(contents) > len(shown):
        listed += "\n- 외 %d개" % (len(contents) - len(shown))
    values = {"TITLE": meta.get("title") or "제목 없음", "AUTHOR": meta.get("author") or "(없음)",
              "DESCRIPTION": meta.get("description") or "(없음)", "CONTENTS": listed, "OUT": out_path,
              "FONTS": font_menu()}
    for key, value in values.items():
        text = text.replace("@%s@" % key, value)
    return text


def find_candidates(book_folder, meta, contents, stop_event=None, model=None):
    """Claude에게 그림 후보를 찾게 하고, 적어 둔 후보 목록을 읽어 돌려준다."""
    # 1. 지난번 결과를 지우고 실행한다
    work = os.path.join(book_folder, WORK_FOLDER)
    os.makedirs(work, exist_ok=True)
    out_path = os.path.join(work, "candidates.json")
    if os.path.exists(out_path):
        os.remove(out_path)
    try:
        run_claude(cover_prompt(meta, contents, out_path), work, os.path.join(work, "cover_log.json"),
                   stop_event, model, allowed_tools=CLAUDE_TOOLS)
    except ClaudeError as error:
        raise CoverError(str(error), limit=error.limit)

    # 2. 후보 목록을 읽는다(그림 주소가 없는 후보는 뺀다)
    try:
        with open(out_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        raise CoverError("그림 후보 목록을 받지 못했습니다. 실행 기록: %s" % os.path.join(work, "cover_log.json"))
    candidates = [c for c in data.get("candidates", []) if isinstance(c, dict) and c.get("image_url")]
    if not candidates:
        raise CoverError("어울리는 그림을 찾지 못했습니다. 다시 시도해 보세요.")
    return candidates


# ---------------------------------------------------------------- 2. 그림 받기
def download_image(url):
    """그림을 받아 PIL 그림으로 돌려준다. 그림이 아니거나 너무 크거나 작으면 CoverError."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except (OSError, ValueError) as error:
        raise CoverError("받지 못함: %s" % error)
    if len(data) > MAX_DOWNLOAD:
        raise CoverError("파일이 너무 큼")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (OSError, Image.DecompressionBombError):
        raise CoverError("그림 파일이 아님")
    image = ImageOps.exif_transpose(image).convert("RGB")
    if min(image.size) < MIN_SIDE:
        raise CoverError("그림이 너무 작음(%dx%d)" % image.size)
    return image


# ---------------------------------------------------------------- 3. 표지로 편집
# 글꼴 종류(Claude가 책 분위기에 맞춰 고른다): 이름 → (설명, [(파일, ttc 안 번호), ...] 앞에서부터 있는 것)
FONT_DIR = "C:/Windows/Fonts"
FONT_STYLES = {
    "gothic": ("굵은 고딕. 현대적이고 깔끔함(실용서, 기술, 경제)",
               [("malgunbd.ttf", 0), ("Hancom Gothic Bold.ttf", 0)]),
    "gothic_light": ("가는 고딕. 차분하고 세련됨(에세이, 심리, 디자인)",
                     [("malgunsl.ttf", 0), ("malgun.ttf", 0)]),
    "myeongjo": ("굵은 명조. 문학적이고 진지함(인문, 역사, 철학, 소설)",
                 [("HANBatangB.ttf", 0), ("batang.ttc", 0)]),
    "brush": ("궁서. 전통적이고 동양 고전 느낌(사주, 한문 고전, 전통문화)",
              [("batang.ttc", 2)]),
    "dotum": ("둥근 돋움. 친근하고 부드러움(생활, 육아, 취미, 입문서)",
              [("HanSantteutDotum-Bold.ttf", 0), ("HANDotumB.ttf", 0), ("gulim.ttc", 0)]),
}
POSITIONS = ("top", "middle", "bottom")
ALIGNS = ("center", "left")
DEFAULT_DESIGN = {"font": "gothic", "title_position": "top", "title_align": "center",
                  "title_color": "#ffffff", "author_color": "#ffffff", "accent_color": "#ebe1c8"}


def font_menu():
    """프롬프트에 넣을 글꼴 목록 글."""
    return "\n".join("   - %s: %s" % (key, text) for key, (text, _files) in FONT_STYLES.items())


def style_font(style, size):
    """글꼴 종류 이름으로 글꼴을 연다. 이 PC에 없으면 굵은 고딕(맑은 고딕)으로."""
    for name, index in FONT_STYLES.get(style, FONT_STYLES["gothic"])[1]:
        path = os.path.join(FONT_DIR, name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size, index=index)
    return load_font(True, size)


def parse_color(text, default):
    """'#RRGGBB' → (r, g, b). 이상하면 default."""
    for candidate in (text, default):
        value = str(candidate or "").strip().lstrip("#")
        if len(value) == 6:
            try:
                return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                pass
    return (255, 255, 255)


def clean_design(design):
    """Claude가 적은 디자인을 검사해 쓸 수 있는 값만 남긴다(빠지거나 이상한 칸은 기본값)."""
    design = design if isinstance(design, dict) else {}
    result = dict(DEFAULT_DESIGN)
    if design.get("font") in FONT_STYLES:
        result["font"] = design["font"]
    if design.get("title_position") in POSITIONS:
        result["title_position"] = design["title_position"]
    if design.get("title_align") in ALIGNS:
        result["title_align"] = design["title_align"]
    for key in ("title_color", "author_color", "accent_color"):
        result[key] = parse_color(design.get(key), DEFAULT_DESIGN[key])
    return result


def is_light(color):
    return 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2] > 140


def shade(size, regions, title_light):
    """글자가 놓이는 곳(regions: top/middle/bottom)만 부드럽게 덮는 투명도 마스크.
    밝은 글자면 그 자리를 어둡게, 어두운 글자면 밝게 덮는다(덮는 색은 부르는 쪽이 정한다)."""
    width, height = size
    strength = 200 if title_light else 170
    mask = Image.new("L", size, 0)
    ramp = Image.linear_gradient("L")                        # 위 0(투명) → 아래 255(짙음)
    if "top" in regions:
        mask.paste(ramp.rotate(180).resize((width, 1000)).point(lambda v: v * strength // 255), (0, 0))
    if "bottom" in regions:
        mask.paste(ramp.resize((width, 800)).point(lambda v: v * strength // 255), (0, height - 800))
    if "middle" in regions:                                  # 가운데 띠: 위아래로 흐려지게
        half = ramp.resize((width, 450)).point(lambda v: v * strength // 255)
        band = Image.new("L", size, 0)
        band.paste(half, (0, height // 2 - 450))
        band.paste(half.rotate(180), (0, height // 2))
        mask = ImageChops.lighter(mask, band)               # 위·아래 덮개와 겹치면 짙은 쪽을 쓴다
    return mask


def draw_with_shadow(img, position, text, font, fill, anchor="mm"):
    """글자색과 반대 밝기의 흐린 그림자를 깔고 글자를 쓴다."""
    shadow_color = (0, 0, 0) if is_light(fill) else (255, 255, 255)
    layer = Image.new("L", img.size, 0)
    ImageDraw.Draw(layer).text((position[0] + 4, position[1] + 6), text, font=font, fill=170, anchor=anchor)
    img.paste(shadow_color, mask=layer.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(img).text(position, text, font=font, fill=fill, anchor=anchor)


def fit_title_font(draw, title, style, max_width, max_lines=3):
    """제목이 max_lines 줄 안에 들어가는 가장 큰 글자 크기를 찾는다."""
    for size in range(150, 59, -6):
        font = style_font(style, size)
        lines = wrap_text(draw, title, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
    font = style_font(style, 60)
    return font, wrap_text(draw, title, font, max_width)[:max_lines]


def compose_cover(image, meta, design=None):
    """그림을 표지 크기(2:3)로 자르고 제목·저자를 얹어 JPEG 바이트로 돌려준다.
    design(Claude가 책 분위기에 맞춰 고른 것): 글꼴, 제목 위치(위/가운데/아래), 정렬, 글자색."""
    # 1. 2:3으로 가운데를 잘라 표지 크기로 맞춘다
    width, height = GENERATED_SIZE
    design = clean_design(design)
    img = ImageOps.fit(image, GENERATED_SIZE, Image.LANCZOS, centering=(0.5, 0.5))

    # 2. 제목 자리와 저자 자리를 정한다(제목이 아래면 저자는 위로)
    title_at = design["title_position"]
    author_at = "top" if title_at == "bottom" else "bottom"
    draw = ImageDraw.Draw(img)
    margin = 130
    font, lines = fit_title_font(draw, meta.get("title") or "제목 없음", design["font"], width - 2 * margin)
    line_h = int(font.size * 1.3)
    block_h = line_h * len(lines)
    first_y = {"top": 300, "middle": (height - block_h) // 2 + line_h // 2,
               "bottom": height - 330 - block_h + line_h // 2}[title_at]

    # 3. 글자가 놓이는 곳을 덮는다(밝은 글자면 어둡게, 어두운 글자면 밝게)
    light = is_light(design["title_color"])
    regions = {title_at} | ({author_at} if meta.get("author") or meta.get("publisher") else set())
    img.paste((0, 0, 0) if light else (255, 255, 255), mask=shade(GENERATED_SIZE, regions, light))

    # 4. 제목과 그 아래 가는 선
    left = design["title_align"] == "left"
    x, anchor = (margin, "lm") if left else (width / 2, "mm")
    y = first_y
    for text in lines:
        draw_with_shadow(img, (x, y), text, font, design["title_color"], anchor)
        y += line_h
    line_x = (margin, margin + 280) if left else (width / 2 - 140, width / 2 + 140)
    ImageDraw.Draw(img).line((line_x[0], y - line_h // 2 + 40, line_x[1], y - line_h // 2 + 40),
                             fill=design["accent_color"], width=4)

    # 5. 저자·출판사
    base = 230 if author_at == "top" else height - 260
    if meta.get("author"):
        draw_with_shadow(img, (x, base), meta["author"], style_font(design["font"], 68), design["author_color"], anchor)
    if meta.get("publisher"):
        draw_with_shadow(img, (x, base + 100), meta["publisher"], style_font(design["font"], 44),
                         design["author_color"], anchor)

    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


# ---------------------------------------------------------------- 전체
def make_web_cover(book_folder, meta, contents, progress=None, stop_event=None, model=None):
    """그림을 찾아 받고 표지로 만든다. (JPEG 바이트, 출처 정보) - 출처는 book.json의 cover_credit에 넣는다."""
    report = progress or (lambda text: None)

    # 1. 그림 후보 찾기
    report("어울리는 그림을 인터넷에서 찾는 중… (몇 분 걸릴 수 있습니다)")
    candidates = find_candidates(book_folder, meta, contents, stop_event, model)

    # 2. 받아지는 첫 후보로 표지를 만든다
    problems = []
    for number, candidate in enumerate(candidates, 1):
        if stop_event is not None and stop_event.is_set():
            raise CoverError("중지됨")
        report("그림을 받는 중… (후보 %d / %d)" % (number, len(candidates)))
        try:
            image = download_image(candidate["image_url"])
        except CoverError as error:
            problems.append("%d번: %s" % (number, error))
            continue
        report("표지를 만드는 중…")
        credit = {key: str(candidate.get(key) or "") for key in ("image_url", "page_url", "author", "license")}
        return compose_cover(image, meta, candidate.get("design")), credit
    raise CoverError("찾은 그림을 하나도 받지 못했습니다.\n\n" + "\n".join(problems))

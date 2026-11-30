"""썸네일 만들기: 영상의 한 장면을 9:16으로 맞추고 큰 글자를 얹은 PNG."""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = ["/System/Library/Fonts/AppleSDGothicNeo.ttc", "/Library/Fonts/AppleGothic.ttf", "C:/Windows/Fonts/malgunbd.ttf",
         "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
         "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
W, H = 1080, 1920


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for f in FONTS:
        if Path(f).exists():
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    return ImageFont.load_default()


def grab_frame(src: Path, t: float, out: Path) -> None:
    r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(src), "-frames:v", "1", str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"장면을 뽑지 못했어요: {r.stderr[-300:]}")


def wrap(draw: ImageDraw.ImageDraw, text: str, f, max_w: int) -> list[str]:
    lines, cur = [], ""
    for ch in text.replace("\n", " "):
        if draw.textlength(cur + ch, font=f) > max_w and cur:
            lines.append(cur.strip()); cur = ch
        else:
            cur += ch
    return lines + ([cur.strip()] if cur.strip() else [])


def render(frame: Path, text: str, out: Path, color: str = "#ffe135", position: float = 0.2) -> Path:
    """frame 이미지를 1080x1920에 꽉 채우고(가운데 자르기) text를 position(위에서 비율)에 크게 넣습니다."""
    im = Image.open(frame).convert("RGB")
    k = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * k) + 1, int(im.height * k) + 1))
    im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H))
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for y in range(int(H * 0.45)):   # 위쪽을 살짝 어둡게 해서 글자가 잘 보이게
        sd.line([(0, y), (W, y)], fill=(0, 0, 0, int(150 * (1 - y / (H * 0.45)))))
    im = Image.alpha_composite(im.convert("RGBA"), shade)
    d = ImageDraw.Draw(im)
    size = 150
    f = font(size)
    lines = wrap(d, text, f, int(W * 0.88))
    while len(lines) > 3 and size > 70:
        size -= 10; f = font(size); lines = wrap(d, text, f, int(W * 0.88))
    y = int(H * position)
    for ln in lines:
        w = d.textlength(ln, font=f)
        d.text(((W - w) / 2, y), ln, font=f, fill=color, stroke_width=max(6, size // 12), stroke_fill="#000000")
        y += int(size * 1.2)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.convert("RGB").save(out, "PNG")
    return out


# ---------------------------------------------------------------- 썸네일 후보 자동 추천
def frame_stats(path: Path):
    """프레임 한 장을 (점수, 비교용 작은 그림)으로. 점수 = 선명도 + 밝기 적당함 + 대비 + 색감. 거의 단색(암전·페이드)이면 None."""
    import numpy as np

    im = Image.open(path).convert("RGB")
    im.thumbnail((320, 320))
    a = np.asarray(im, dtype=np.float32) / 255.0
    g = a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    if g.std() < 0.03:
        return None
    lap = g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    sharp = min(1.0, float(np.log1p(lap.var() * 1000)) / 6.0)        # 흐릿하면 낮고, 또렷하면 1에 가까움
    mean = float(g.mean())
    bright = max(0.0, 1 - abs(mean - 0.5) * 2.2)                     # 너무 어둡거나 너무 밝으면 감점
    contrast = min(1.0, float(g.std()) / 0.25)
    sat = float((a.max(2) - a.min(2)).mean())
    color = min(1.0, sat / 0.35)
    score = 0.45 * sharp + 0.25 * bright + 0.15 * contrast + 0.15 * color
    small = np.asarray(Image.fromarray((g * 255).astype("uint8")).resize((16, 16)), dtype=np.float32) / 255.0
    return score, small


def pick_diverse(items: list[dict], count: int, min_gap: float, min_diff: float = 0.06) -> list[dict]:
    """점수 높은 순으로 고르되, 이미 고른 장면과 시각이 너무 가깝거나 그림이 비슷하면 건너뛰어 다양하게 뽑아요."""
    import numpy as np

    chosen: list[dict] = []
    for it in sorted(items, key=lambda x: -x["score"]):
        if all(abs(it["t"] - c["t"]) >= min_gap and float(np.abs(it["_sig"] - c["_sig"]).mean()) >= min_diff for c in chosen):
            chosen.append(it)
        if len(chosen) >= count:
            break
    if len(chosen) < count:        # 비슷한 장면뿐인 영상이면 시각만 떨어뜨려 채워요
        for it in sorted(items, key=lambda x: -x["score"]):
            if it not in chosen and all(abs(it["t"] - c["t"]) >= min_gap / 2 for c in chosen):
                chosen.append(it)
            if len(chosen) >= count:
                break
    return sorted(chosen, key=lambda x: x["t"])


def preview_data_uri(frame: Path) -> str:
    """후보 미리보기: 9:16 가운데 자르기 작은 JPG를 data URI로 (파일을 따로 남기지 않아요)."""
    import base64
    import io

    im = Image.open(frame).convert("RGB")
    k = max(270 / im.width, 480 / im.height)
    im = im.resize((int(im.width * k) + 1, int(im.height * k) + 1))
    im = im.crop(((im.width - 270) // 2, (im.height - 480) // 2, (im.width - 270) // 2 + 270, (im.height - 480) // 2 + 480))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def save_jpeg_preview(frame: Path, out: Path, width: int = 640) -> None:
    """Claude에게 보여 줄 작은 JPG (원래 비율 그대로)."""
    im = Image.open(frame).convert("RGB")
    im.thumbnail((width, width))
    im.save(out, "JPEG", quality=82)

"""Elnazariy ikonkasini chizadi: elnazariy/assets/elnazariy.ico (+ png). Qayta chizish: python scripts/make_icon.py"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "elnazariy" / "assets"
S = 512


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # dumaloq burchakli fon: binafsha gradient
    top, bottom = (139, 124, 246), (91, 70, 214)
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([16, 16, S - 16, S - 16], radius=112, fill=255)
    img.paste(grad, (0, 0), mask)
    # oq romb (◆) va "E" harfi
    c = S // 2
    d.polygon([(c, 92), (S - 92, c), (c, S - 92), (92, c)], fill=(255, 255, 255, 235))
    try:
        font = ImageFont.truetype("seguisb.ttf", 230)
    except OSError:
        font = ImageFont.truetype("arialbd.ttf", 230)
    box = d.textbbox((0, 0), "E", font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text((c - w / 2 - box[0], c - h / 2 - box[1]), "E", font=font, fill=(91, 70, 214, 255))
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    img = draw()
    img.save(OUT / "elnazariy.png")
    img.save(OUT / "elnazariy.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("saqlandi:", OUT)

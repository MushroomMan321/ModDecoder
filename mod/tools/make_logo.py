"""Draws the mod's logo (src/main/resources/logo.png): a speech bubble with a sound wave over a dark,
grass-topped block. Everything is drawn here; nothing comes from Minecraft's textures.

    python mod/tools/make_logo.py
"""
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 256
SS = 4  # supersampling for the smooth shapes
OUT = Path(__file__).resolve().parent.parent / "src" / "main" / "resources" / "logo.png"


def block_layer():
    """The block: a 16x16 pixel grid, green on top, dark soil below, scaled up without smoothing."""
    rnd = random.Random(321)
    px = Image.new("RGBA", (16, 16))
    grass = [(76, 140, 62), (66, 125, 54), (88, 156, 70), (58, 112, 48)]
    soil = [(58, 44, 36), (50, 38, 31), (66, 50, 40), (44, 33, 27)]
    for y in range(16):
        for x in range(16):
            edge = 4 + (1 if (x * 7 + 3) % 5 == 0 else 0) + (1 if (x * 3) % 7 == 0 else 0)
            pal = grass if y < edge else soil
            r, g, b = rnd.choice(pal)
            shade = 1.0 - 0.18 * (y / 15)  # darker towards the bottom
            px.putpixel((x, y), (int(r * shade), int(g * shade), int(b * shade), 255))
    return px.resize((SIZE, SIZE), Image.NEAREST)


def rounded_mask(size, radius):
    m = Image.new("L", (size * SS, size * SS), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size * SS - 1, size * SS - 1), radius * SS, fill=255)
    return m.resize((size, size), Image.LANCZOS)


def bubble_layer():
    big = SIZE * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = lambda v: int(v * SS)  # noqa: E731
    # shadow
    shadow = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((s(42), s(58), s(222), s(178)), s(34), fill=(0, 0, 0, 120))
    sd.polygon([(s(78), s(170)), (s(70), s(222)), (s(122), s(172))], fill=(0, 0, 0, 120))
    shadow = shadow.filter(ImageFilter.GaussianBlur(s(6)))
    img.alpha_composite(shadow)
    # bubble
    cream = (246, 244, 236, 255)
    d.rounded_rectangle((s(34), s(48), s(214), s(168)), s(34), fill=cream)
    d.polygon([(s(70), s(160)), (s(60), s(214)), (s(114), s(162))], fill=cream)
    # sound wave bars, centred in the bubble
    heights = [22, 44, 70, 52, 30, 60, 38, 18]
    bar_w, gap = 12, 8
    total = len(heights) * bar_w + (len(heights) - 1) * gap
    x = (34 + 214) / 2 - total / 2
    cy = (48 + 168) / 2
    for i, h in enumerate(heights):
        col = (52, 120, 46, 255) if i % 2 == 0 else (34, 92, 34, 255)
        d.rounded_rectangle((s(x), s(cy - h / 2), s(x + bar_w), s(cy + h / 2)), s(bar_w / 2), fill=col)
        x += bar_w + gap
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    base = block_layer()
    # darken the block so the bubble stands out
    dark = Image.new("RGBA", (SIZE, SIZE), (10, 12, 16, 110))
    base.alpha_composite(dark)
    base.alpha_composite(bubble_layer())
    out = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    out.paste(base, (0, 0), rounded_mask(SIZE, 36))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.save(OUT, optimize=True)
    print(OUT, out.size)


if __name__ == "__main__":
    main()

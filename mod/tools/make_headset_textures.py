"""Draws the Decoder Headset textures, pixel by pixel. Nothing comes from Minecraft's textures.

    python mod/tools/make_headset_textures.py

- textures/item/decoder_headset.png: the 16x16 inventory icon.
- textures/entity/equipment/humanoid/decoder_headset.png: the 64x32 worn layer (the helmet part of the humanoid
  armor layout: an 8x8x8 head box whose faces sit at top (8,0), right (0,8), front (8,8), left (16,8), back (24,8)).
"""
from pathlib import Path

from PIL import Image

RES = Path(__file__).resolve().parent.parent / "src" / "main" / "resources" / "assets" / "moddecoder" / "textures"

_ = None
O = (22, 24, 28, 255)     # outline
B = (58, 62, 70, 255)     # band
L = (92, 98, 108, 255)    # band highlight
C = (40, 44, 50, 255)     # ear cup
P = (120, 126, 136, 255)  # cup rim highlight
G = (86, 200, 92, 255)    # green light
D = (46, 128, 52, 255)    # dark green
M = (150, 156, 166, 255)  # mic boom

ICON = [
    "................",
    ".....OOOOOO.....",
    "...OOLLLLLLOO...",
    "..OLBBBBBBBBLO..",
    ".OLBOOOOOOOOBLO.",
    ".OBO........OBO.",
    "OOBO........OBOO",
    "OPCO........OCPO",
    "OPCCO......OCCPO",
    "OPGCO......OCGPO",
    "OPDCO......OCDPO",
    "OPCCO......OCCPO",
    ".OCO.MM....OCO..",
    "..OOOOMM...OO...",
    "......OGG.......",
    ".......OO.......",
]
KEY = {".": _, "O": O, "B": B, "L": L, "C": C, "P": P, "G": G, "D": D, "M": M}


def icon():
    im = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    for y, row in enumerate(ICON):
        for x, ch in enumerate(row):
            if KEY[ch]:
                im.putpixel((x, y), KEY[ch])
    return im


def worn():
    im = Image.new("RGBA", (64, 32), (0, 0, 0, 0))

    def px(x, y, c):
        im.putpixel((x, y), c)

    # top face (8..15, 0..7): the band runs ear to ear (x), across the middle (rows 3-4)
    for x in range(8, 16):
        px(x, 3, L)
        px(x, 4, B)
    # side faces (right at x 0..7, left at x 16..23; rows 8..15): the band comes down the middle, then the cup
    for ox in (0, 16):
        for y in range(8, 11):
            px(ox + 3, y, L)
            px(ox + 4, y, B)
        for y in range(11, 16):
            for x in range(1, 7):
                px(ox + x, y, C)
        for x in range(1, 7):
            px(ox + x, 11, P)
        px(ox + 3, 13, G)
        px(ox + 4, 13, G)
        px(ox + 3, 14, D)
        px(ox + 4, 14, D)
    # front face (8..15, 8..15): the mic boom, from the right cup towards the mouth
    for x, y in ((8, 14), (9, 14), (10, 15), (11, 15)):
        px(x, y, M)
    px(12, 15, G)
    return im


def main():
    (RES / "item").mkdir(parents=True, exist_ok=True)
    (RES / "entity" / "equipment" / "humanoid").mkdir(parents=True, exist_ok=True)
    icon().save(RES / "item" / "decoder_headset.png")
    worn().save(RES / "entity" / "equipment" / "humanoid" / "decoder_headset.png")
    print("wrote", RES / "item" / "decoder_headset.png", "and the worn layer")


if __name__ == "__main__":
    main()

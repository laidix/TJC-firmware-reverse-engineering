#!/usr/bin/env python3
"""
List, extract and replace the fonts of a TJC display firmware (.tft).

    tjc_fonts.py list    FW.tft
    tjc_fonts.py extract FW.tft DIR            one PNG sheet per font
    tjc_fonts.py replace FW.tft OUT.tft INDEX --ttf Font.otf --size 12.8
    tjc_fonts.py replace FW.tft OUT.tft INDEX --png sheet.png

Format
------
The font section follows the pictures. It starts with one 44-byte .zi header per
font (magic 04 FF 00 0A), then the data of all fonts. Header fields used here:

    7       u8   height in pixels
    10, 11  u8   first and last character code
    12      u32  number of characters
    16      u8   format version (6)
    17      u8   length of the font name
    20      u32  size of the font data
    24      u32  offset of the font data from the start of the section

The font data is the name, a table of 10-byte entries, two zero bytes and the
packed glyphs. A table entry:

    0 u16 character code    2 u8 width    3, 4 u8 kerning (0 here)
    5 u24 offset of the glyph from the start of the table    8 u16 size

A glyph is a mode byte and a run-length code of its pixels, row by row. `w` are
background and `b` foreground pixels:

    00 0 nnnnn   n w                       both modes
    00 1 nnnnn   n b
    01 0 nnnnn   n w, 1 b
    01 1 nnnnn   n w, 2 b
    10 0 nnnnn   n w, 3 b                  mode 1: black and white
    10 1 nnnnn   n w, 4 b
    11 www bbb   w w, b b
    10 www aaa   w w, one pixel of level a mode 3: smooth edges
    11 aaa bbb   two pixels of level a and b

Levels go from 0 (background) to 7; a run of `b` is fully opaque.
"""

import argparse
import os
import struct
import sys

import tjc_checksums
from build_firmware import resource_index

MAGIC = b"\x04\xff\x00\x0a"
HEADER, ENTRY = 44, 10
FULL = 8
COLUMNS = 16
GAP = b"\0\0"


class Font:
    def __init__(self, header, data):
        self.header = bytearray(header)
        self.height = header[7]
        self.count = struct.unpack_from("<I", header, 12)[0]
        name = header[17]
        self.name = data[:name]
        self.glyphs = []
        for n in range(self.count):
            entry = data[name + ENTRY * n:name + ENTRY * (n + 1)]
            code, width = struct.unpack_from("<HB", entry)
            offset = name + int.from_bytes(entry[5:8], "little")
            size = struct.unpack_from("<H", entry, 8)[0]
            self.glyphs.append([code, width, entry[3:5], data[offset:offset + size]])

    def data(self):
        table, body = bytearray(), bytearray()
        start = ENTRY * len(self.glyphs) + len(GAP)
        for code, width, kerning, packed in self.glyphs:
            table += struct.pack("<HB", code, width) + kerning
            table += (start + len(body)).to_bytes(3, "little")
            table += struct.pack("<H", len(packed))
            body += packed
        return bytes(self.name) + bytes(table) + GAP + bytes(body)


def unpack(packed):
    """Packed glyph -> list of levels, 0 to 8."""
    smooth, pixels = packed[0] == 3, []
    if packed[0] not in (1, 3):
        raise ValueError("unknown glyph mode %d" % packed[0])
    for byte in packed[1:]:
        kind, long, count = byte >> 6, byte & 32, byte & 31
        high, low = byte >> 3 & 7, byte & 7
        if kind == 0:
            pixels += [FULL if long else 0] * count
        elif kind == 1:
            pixels += [0] * count + [FULL] * (2 if long else 1)
        elif smooth:
            pixels += [0] * high + [low] if kind == 2 else [high, low]
        elif kind == 2:
            pixels += [0] * count + [FULL] * (4 if long else 3)
        else:
            pixels += [0] * high + [FULL] * low
    return pixels


def pack(pixels):
    """Shortest code for a list of levels. Smooth mode only when needed."""
    smooth = any(0 < p < FULL for p in pixels)
    size = len(pixels)
    white, black = [0] * (size + 1), [0] * (size + 1)
    for n in range(size - 1, -1, -1):
        white[n] = white[n + 1] + 1 if pixels[n] == 0 else 0
        black[n] = black[n + 1] + 1 if pixels[n] == FULL else 0
    cost, step = [0] * (size + 1), [None] * (size + 1)
    for n in range(size - 1, -1, -1):
        options = []
        w, b = white[n], black[n]
        for count in {min(w, 31), min(w, 24), min(w, 16), min(w, 8), 1 if w else 0}:
            if count:
                options.append((count, count))
        if b:
            options.append((min(b, 31), 32 | min(b, 31)))
        if w <= 31:
            after = black[n + w]
            for count, code in ((1, 64), (2, 96), (3, 128), (4, 160)):
                if after >= count and (count < 3 or not smooth):
                    options.append((w + count, code | w))
            if smooth and w <= 7 and n + w < size and 0 < pixels[n + w] < FULL:
                options.append((w + 1, 128 | w << 3 | pixels[n + w]))
            if not smooth and w <= 7 and after:
                options.append((w + min(after, 7), 192 | w << 3 | min(after, 7)))
        if smooth and n + 1 < size and pixels[n] < FULL and pixels[n + 1] < FULL:
            options.append((2, 192 | pixels[n] << 3 | pixels[n + 1]))
        if smooth and n + 1 == size and 0 < pixels[n] < FULL:
            options.append((1, 128 | pixels[n]))
        cost[n], step[n] = min((1 + cost[n + used], (used, code))
                               for used, code in options)
    result, n = bytearray([3 if smooth else 1]), 0
    while n < size:
        used, code = step[n]
        result.append(code)
        n += used
    if unpack(result) != list(pixels):
        raise AssertionError("glyph does not survive packing")
    return bytes(result)


def section(fw):
    """Start of the font section and its size."""
    start = max(o + size for o, _, _, size in resource_index(fw).values())
    if fw[start:start + 4] != MAGIC:
        raise ValueError("no font section found")
    end = start
    n = 0
    while fw[start + HEADER * n:start + HEADER * n + 4] == MAGIC:
        size, offset = struct.unpack_from("<II", fw, start + HEADER * n + 20)
        end = max(end, start + offset + size)
        n += 1
    return start, end - start, n


def read(fw):
    start, _, count = section(fw)
    fonts = []
    for n in range(count):
        header = fw[start + HEADER * n:start + HEADER * (n + 1)]
        size, offset = struct.unpack_from("<II", header, 20)
        fonts.append(Font(header, fw[start + offset:start + offset + size]))
    return fonts


def write(fw, fonts):
    """Put the fonts back. The section keeps its size, so nothing else moves."""
    start, room, count = section(fw)
    if len(fonts) != count:
        raise ValueError("the number of fonts cannot change")
    headers, body = bytearray(), bytearray()
    for font in fonts:
        data = font.data()
        font.header[17] = len(font.name)
        struct.pack_into("<II", font.header, 20, len(data),
                         HEADER * count + len(body))
        headers += font.header
        body += data
    used = len(headers) + len(body)
    if used > room:
        raise ValueError("fonts need %d bytes, only %d available" % (used, room))
    result = bytearray(fw)
    result[start:start + room] = bytes(headers + body).ljust(room, b"\0")
    result = tjc_checksums.reseal(bytes(result))
    if len(result) != len(fw):
        raise AssertionError("file size changed")
    return result, room - used


def flatten(font):
    """Drop the smooth edges to save space."""
    for glyph in font.glyphs:
        glyph[3] = pack([FULL if p >= 4 else 0 for p in unpack(glyph[3])])


def sheet(font):
    from PIL import Image
    width = max(g[1] for g in font.glyphs)
    rows = -(-font.count // COLUMNS)
    image = Image.new("L", (COLUMNS * width, rows * font.height))
    for n, (_, w, _, packed) in enumerate(font.glyphs):
        for k, level in enumerate(unpack(packed)[:w * font.height]):
            image.putpixel((n % COLUMNS * width + k % w,
                            n // COLUMNS * font.height + k // w), level * 255 // FULL)
    return image


def from_sheet(font, image):
    image = image.convert("L")
    width = image.width // COLUMNS
    for n, glyph in enumerate(font.glyphs):
        x, y = n % COLUMNS * width, n // COLUMNS * font.height
        glyph[3] = pack([(image.getpixel((x + c, y + r)) * FULL + 127) // 255
                         for r in range(font.height) for c in range(glyph[1])])


def from_ttf(font, path, size, baseline=None, gamma=1.0):
    """Render a TrueType font into the fixed cells of the display font.

    Heights are rounded to whole pixels, wide letters are narrowed, and each
    letter is shifted by a part of a pixel to where its stems are sharpest.
    """
    from PIL import Image, ImageDraw, ImageFont
    zoom = 16
    face = ImageFont.truetype(path, size * zoom)

    def draw(char):
        canvas = Image.new("L", (int(size * zoom * 3), int(size * zoom * 3)))
        try:
            ImageDraw.Draw(canvas).text((size * zoom, size * zoom * 1.5), char, 255,
                                        face, anchor="ls", features=["tnum"])
        except (KeyError, ImportError):
            ImageDraw.Draw(canvas).text((size * zoom, size * zoom * 1.5), char, 255,
                                        face, anchor="ls")
        return canvas, canvas.getbbox()

    base = int(size * zoom * 1.5)

    def rise(char):
        return (base - draw(char)[1][1]) / zoom
    tall, small = rise("H"), rise("x")
    if baseline is None:
        baseline = min(font.height - 3, round((font.height + round(tall)) / 2))
    for glyph in font.glyphs:
        char, width = chr(glyph[0]), glyph[1]
        canvas, box = draw(char)
        if box is None:
            glyph[3] = pack([0] * (width * font.height))
            continue
        if char in "acegmnopqrsuvwxyz":
            stretch = round(small) / small
        elif char.isalnum():
            stretch = round(tall) / tall
        else:
            stretch = 1.
        ink = (box[2] - box[0]) / zoom
        room = width - .4
        narrow = min(1., room / ink)
        best = None
        for step in range(-8, 9):
            shift = step / 16.
            left = (width - ink * narrow) / 2 + shift
            if left < 0 or left + ink * narrow > width:
                continue
            cell = canvas.transform(
                (width * zoom, font.height * zoom), Image.AFFINE,
                (1 / narrow, 0, box[0] - left * zoom / narrow,
                 0, 1 / stretch, base - baseline * zoom / stretch),
                Image.BILINEAR).resize((width, font.height), Image.BOX)
            values = [v / 255. for v in cell.tobytes()]
            score = sum(v * v for v in values) - abs(shift) * .4
            if best is None or score > best[0]:
                best = (score, values)
        glyph[3] = pack([min(FULL, int(v ** gamma * FULL + .5)) for v in best[1]])


def main():
    parser = argparse.ArgumentParser(description="Fonts of a TJC .tft file")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("list", help="show all fonts")
    p.add_argument("firmware")
    p = commands.add_parser("extract", help="save every font as a PNG sheet")
    p.add_argument("firmware")
    p.add_argument("directory")
    p = commands.add_parser("replace", help="put a new font in")
    p.add_argument("firmware")
    p.add_argument("output")
    p.add_argument("index", type=int)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--ttf", help="TrueType or OpenType font")
    source.add_argument("--png", help="edited sheet from 'extract'")
    p.add_argument("--size", type=float, default=12.8, help="size for --ttf")
    p.add_argument("--baseline", type=int, help="row of the baseline for --ttf")
    p.add_argument("--gamma", type=float, default=1.0,
                   help="below 1 makes thin strokes bolder")
    p.add_argument("--flatten", type=int, action="append", default=[],
                   metavar="INDEX", help="make another font black and white, "
                   "which frees space")
    args = parser.parse_args()
    with open(args.firmware, "rb") as f:
        fw = f.read()
    fonts = read(fw)
    if args.command == "list":
        for n, font in enumerate(fonts):
            widths = sorted({g[1] for g in font.glyphs})
            print("%d  %2dx%-2d  %d characters  %s  %5d bytes  %s" % (
                n, widths[-1], font.height, font.count,
                "smooth" if any(g[3][0] == 3 for g in font.glyphs) else "plain ",
                len(font.data()), font.name.decode("ascii", "replace").strip()))
    elif args.command == "extract":
        os.makedirs(args.directory, exist_ok=True)
        for n, font in enumerate(fonts):
            path = os.path.join(args.directory, "font%d.png" % n)
            sheet(font).save(path)
            print(path)
    else:
        if args.ttf:
            from_ttf(fonts[args.index], args.ttf, args.size, args.baseline,
                     args.gamma)
        else:
            from PIL import Image
            from_sheet(fonts[args.index], Image.open(args.png))
        for index in args.flatten:
            flatten(fonts[index])
        result, spare = write(fw, fonts)
        with open(args.output, "wb") as f:
            f.write(result)
        print("wrote %s, %d bytes left for fonts" % (args.output, spare))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        sys.exit("error: %s" % error)

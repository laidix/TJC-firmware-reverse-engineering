# The menu program

The panel understands DWIN style commands because of a script in the `.tft`. It is
stored after the fonts (from `0x710296` in the stock file), written in
TJC's script language, not encrypted and not compiled to machine code. The
resident kernel only runs it.

```
python3 tjc_program.py tjc.tft
```

lists it. The encoding is described in the docstring of `tjc_program.py` and in
the "User Code" chapter of `TFT.md`. All 101 jumps of the stock program lead to
the start of a line, so the decoding is consistent. Names marked with `?` are
guesses from the operands.

This page describes what the program does. **Tested** means seen on a real
TJC3224T132_011N. The others are only read from the program so far.

## How it was found

1. **Look for parts that are not compressed.** The entropy of the file is close to
   8 bits per byte in the pictures and far lower in the last 90 KB, after the fonts.
2. **Search there for text.** Pieces such as `=u[2]<<8+u[3]` show up, an expression
   that joins two received bytes.
3. **Apply the known encoding.** `TFT.md` describes the user code of Nextion files.
   The same length and token format fits here.
4. **Name the instructions.** Some are in `TFT.md`. The others follow from their
   operands: x, y, width, height and a color can only be a fill.
5. **Check the jumps.** With one wrong length, some of them would lead into the
   middle of a line. All 101 lead to the start of one.
6. **Change something visible** and flash it. Turning the title bar rule off changed
   the color of a bar at the top from teal to orange.

One line as an example, at `0x4921`:

```
0b 00 00 00   length: 11 bytes
05 34 00 00 00   global variable 34
3d   the character "="
03 45 11 00 00   number 0x1145
```

which reads `var_34=4421`, the color of the title bar.

## Frame

`AA`, command, data, `CC 33 C3 3C`. Numbers are 16 bit, high byte first.
Coordinates are inclusive. There is no checksum: a damaged frame is drawn as it
arrives. The program works through all waiting frames, then waits for the timer.

## Commands

| Code | Data | Effect | |
|---|---|---|---|
| `00` | - | Answers `AA 00 "OK_V1.5" 00 00 50 00 01 CC 33 C3 3C` | tested |
| `5F` | level (1 byte) | Backlight: level x 100 / 64, `0` is off, otherwise at least 30 | tested |
| `40` | fg, bg | Colors for the following commands | tested |
| `52` | - | Clear the screen with bg | tested |
| `51` / `50` | x, y [, x, y ...] | One pixel, or connected lines, in fg / bg | |
| `56` / `5D` | the same | The same in fg / bg | `56` tested with 10 points |
| `59` / `69` | x0, y0, x1, y1 | Frame in fg / bg | `59` tested |
| `5B` / `5A` | x0, y0, x1, y1 | Filled rectangle in fg / bg | `5B` tested |
| `09` | mode, distance, color, x0, y0, x1, y1 | Meant to move an area, by the operands. **No effect** in a test with modes 0 and 1 | tested |
| `71` | picture (1 or 2 bytes), x0, y0, x1, y1, x, y | Draw a part of a picture at x, y. **Shows noise for compressed pictures**, it seems to read raw pixels | tested |
| `97` | x, y, library (1), flag (1), number | Draw a picture from a library | tested |
| `98` | x, y, mode (1), font (1), fg, bg, text | Text. Bit 6 of mode: with background | tested |
| `14` / `15` | mode, fg, bg, digits, decimals, x, y, value | Number of 1, 2, 4 or 8 bytes | |
| `70` | number (1 or 2 bytes) | Opens a page or draws a full picture, by the current page | |
| `84` | - | Sets an unknown option (`qqset`) to 2 | |

Every other code is ignored.

## Details worth knowing

**The title bar.** A filled rectangle with `x0 <= 1`, `y0 <= 1`, `y1 < 40` and
`x1 > 230` is always painted in `0x1145`, the color of the stock title bar. The
color that was asked for is ignored. Tested. Send it in two halves to avoid this.

**Picture libraries.** `97` adds the number to the start of the library. A number
beyond the length is ignored.

| Library | 0 | 2 | 4 | 6 | 9 | 12 | 15 | 17 | 19 | 21 | 23 | 25 | 27 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| First resource | 1 | 182 | 382 | 582 | 782 | 982 | 1182 | 1382 | 1582 | 1782 | 1982 | 2182 | 2382 |
| Length | 181 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 246 |

`71` and `70` do not use libraries, they take the resource number itself.

**Fonts.** With 0 or 5 in the low 4 bits of mode, 2 is subtracted from the font
number. The result is limited to 0 to 6, so font 7 is never used.

**Start.** The page begins with a full-screen picture at 0, 0.

## Instructions the stock program does not use

The language has more instructions than Creality uses, see the
[list of UNUF](https://github.com/UNUF/nxt-doc/blob/main/Protocols/Full%20Instruction%20Set.md).
It has the names, but not the numbers. A changed program tried the unused numbers
of the short names (`09 nn 04`) one after another, each with the operands of a circle:
`160,140,50,63488`. **Tested** on a TJC3224T132_011N:

| Number | Instruction | Operands | Effect |
|---|---|---|---|
| `18` | `cirs` | x, y, radius, color | Filled circle |
| `04` | `cir` | x, y, radius, color | Outline of a circle |

No circle came from `02 03 05 07 08 09 0F 10 11 12 13 14 15 17`. They may need other
operands.

Measured with a command of our own that draws several circles, compared with filled
rectangles, up to 11 in one command:

| Shape | `cirs` or `cir` | Rectangles |
|---|---|---|
| Filled, 12 wide | 5.7 ms | 4.3 ms |
| Filled, 44 wide | 5.8 ms | 14.2 ms |
| Filled, 80 wide | 7.3 ms | 33.6 ms |
| 4 filled, 12 wide each | 7.2 ms | 12.9 ms |
| Outline, 80 wide | 7.7 ms | |

The edges are not smoothed. Outlines inside each other leave gaps, so a thick ring is
better drawn as a filled circle with a smaller one on top.

The list also explains why command `09` of the stock program does nothing: it uses
`move`, and that instruction does not exist for this series.

## Changing it

A changed program runs. Replacing one line by another of the same length and
sealing the file with `tjc_checksums.reseal` is enough, there is no further
check. Tested by turning the title bar rule off (`var_34=4421` at `0x4921`).

## Turning the screen

A TJC3224T132_011N shows 320 x 240 after these changes, tested with direction 1:

| Where | Upright | Turned |
|---|---|---|
| `0x10` in header 1, 2 x 16 bit | 240, 320 | 320, 240 |
| `0x14` in header 1 | 0 | 1 (90 degrees) or 3 (270 degrees) |
| Page records, three times `0, 0, 240, 320, 239, 319` (16 bit) | | `0, 0, 320, 240, 319, 239` |
| Panel setup in the program, `0036 0001 0000` | `0000` | `0060` for 1, `00A0` for 3 |
| Resource 0, the start picture | 240 x 320 | 320 x 240, in the same slot |

The values for the panel come from the ST7789 table in the file, which lists `00`,
`60`, `C0` and `A0` for the four directions. Header 2 did not have to change. The
other pictures and fonts work as they are. With direction 1 the knob is on the
right.

## Consequences

- New commands can take the place of ones that are not needed, such as `09`.
- A graph needs one `56` frame with many points instead of one per segment. The
  size of the receive buffer limits its length and is not known.

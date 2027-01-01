"""List the menu program stored in a TJC display file.

The screen understands DWIN style commands because of a small program written
in TJC's own script language. It is stored after the fonts, not encrypted and
not compiled to machine code. Every line is a 32 bit length and its tokens:

    09 nn 04, 09 nn 08   instruction nn (names of up to 4 or 8 characters)
    01 / 04 / 05 + u32   local / system / global variable
    03 + u32             number
    "T" + number         jump, relative to the next line
    anything else        text, as typed by the author

The first instruction (09 00 04) is "jump unless a <op> b". Its last operand is
the distance to jump, also relative to the next line.

Names marked with ? are guesses from how the instruction is used.

    python3 tjc_program.py tjc.tft            list the program
    python3 tjc_program.py tjc.tft --raw      without names and jump targets
"""
import argparse
import struct
import sys

PARTITIONS = 0x10000
FONTS = 8
NAMES = {(0x00, 4): "unless", (0x01, 4): "pic", (0x04, 4): "cir",
         (0x06, 4): "cls", (0x18, 4): "cirs",
         (0x0A, 4): "xpic", (0x0B, 4): "page", (0x0C, 4): "line",
         (0x0D, 4): "fill", (0x0E, 4): "number?", (0x16, 4): "xstr",
         (0x19, 4): "receive?", (0x1A, 4): "set?", (0x1B, 4): "move",
         (0x05, 8): "copytext?", (0x0B, 8): "printh", (0x11, 8): "remove?",
         (0x19, 8): "lcdinit?"}
OPS = {"1": "==", "2": "<", "3": ">", "4": "<=", "5": ">=", "6": "!="}


def tokens(line, raw=False):
    text, i = "", 0
    while i < len(line):
        c = line[i]
        if c == 9 and i + 2 < len(line):
            key = (line[i + 1], line[i + 2])
            name = None if raw else NAMES.get(key)
            text += (name or "op%02x.%d" % key) + " "
            i += 3
        elif c in (1, 3, 4, 5) and i + 5 <= len(line):
            value = struct.unpack_from("<I", line, i + 1)[0]
            text += {1: "local_%x", 3: "%d", 4: "sys_%x", 5: "var_%x"}[c] % value
            i += 5
        else:
            text += chr(c) if 32 <= c < 127 else "<%02x>" % c
            i += 1
    return text


def signed(text):
    value = int(text)
    return value - (1 << 32) if value >= 1 << 31 else value


def readable(address, line):
    """One line with named operators and absolute jump targets."""
    text, after = tokens(line), address + 4 + len(line)
    if line[:3] == b"\x09\x00\x04":
        a, b, op, jump = text[7:].rsplit(",", 3)
        return "unless %s %s %s goto %x" % (a, OPS.get(op, "op" + op), b,
                                            after + signed(jump))
    if line[:1] == b"T" and text[1:].strip().isdigit():
        return "goto %x" % (after + signed(text[1:]))
    return text


def plausible(line):
    if line[0] == 9:
        return len(line) >= 3 and line[2] in (4, 8)
    return line[0] == 5 or 32 <= line[0] < 127


def chain(data, start):
    """Lines from an address on, up to the first thing that is not a line."""
    result, at, gaps = [], start, 0
    while at + 4 <= len(data):
        size = struct.unpack_from("<I", data, at)[0]
        if size == 0:
            gaps += 1
            if gaps > 4:
                break
            result.append((at, b""))
            at += 4
            continue
        line = data[at + 4:at + 4 + size]
        if size > 512 or len(line) < size or line[0] not in (1, 4) and (
                not plausible(line)):
            break
        gaps = 0
        result.append((at, line))
        at += 4 + size
    while result and not result[-1][1]:
        result.pop()
    return result


def program(fw):
    """(address, line) for the longest chain of lines behind the fonts."""
    offset, size = struct.unpack_from("<II", fw, PARTITIONS + FONTS * 12)
    data, best = fw[PARTITIONS + offset + size:], []
    at = 0
    while at < len(data) - 4:
        if data[at:at + 4] != bytes(4):
            found = chain(data, at)
            if len(found) > len(best):
                best = found
            if len(found) > 20:
                at = found[-1][0] + 4 + len(found[-1][1])
                continue
        at += 1
    return best


def main():
    parser = argparse.ArgumentParser(description="List the menu program")
    parser.add_argument("firmware")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    with open(args.firmware, "rb") as f:
        lines = program(f.read())
    if not lines:
        sys.exit("No program found")
    for address, line in lines:
        text = tokens(line, True) if args.raw else readable(address, line)
        print("%5x  %s" % (address, text if line else ""))


if __name__ == "__main__":
    main()

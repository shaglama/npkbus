"""WP-BUS-11: roles, states and interfaces as at-spi2-core has them, doubles without floating point, and the parts of texts."""

import json
import math
import random
import struct

import suite

program = suite.Program(suite.ROOT / "tests/wp11_parts.npk")
rng = random.Random(11)

# --- Doubles: what Python makes of the same decimal number, and the way back
numbers = [0, 1, -1, 10**6, -10**6, 100000, 10**5 * 3, 1 << 62, -(1 << 62), (1 << 63) - 1, -(1 << 63) + 1, 2**53 * 10**3 + 1, 999999, 1000001, *(rng.randint(-(1 << rng.randint(1, 63)) + 1, (1 << rng.randint(1, 63)) - 1) for _ in range(100000))]
exact = [int(v / 10**6 * 0) or v for v in numbers]
bits = lambda f: struct.unpack("<q", struct.pack("<d", f))[0]
values = [0.0, -0.0, 0.1, 1e-7, 4.9e-7, 5e-7, 5.1e-7, 1e12, -1e12, 9.3e12, 1e300, -1e300, 5e-324, math.inf, -math.inf, *(rng.choice([-1, 1]) * rng.random() * 10**rng.randint(-8, 13) for _ in range(len(numbers) - 16)), math.nan]
MOST = (1 << 63) - 2


def millionths(f: float) -> int:
    if math.isnan(f):
        return -(1 << 63) + 1
    if math.isinf(f):
        return MOST if f > 0 else -MOST
    n, d = abs(f).as_integer_ratio()
    v = min((2 * n * 10**6 + d) // (2 * d), MOST)
    return v if f > 0 else -v


for v, f, (got, back, *_) in zip(exact, values, program.batch("1", [(v, bits(f), b"") for v, f in zip(exact, values)], both=True), strict=True):
    assert got == (bits(v / 10**6) if v else 0) and back == millionths(f), (v, f, struct.unpack("<d", struct.pack("<q", got)), back, millionths(f))

# --- Names, as they were read from libatspi and from GTK's bridge
seen = json.loads((suite.ROOT / "tests/vectors/atspi.json").read_text())
text = lambda case, *n: program.batch(case, [(*n, b"")], both=True)[0][-1].decode()
assert suite.enum("AtspiRole", "desktop/atspi2_types_cache.npk") == ["".join(w.capitalize() for w in r.split()) for r in seen["roles"]]
assert suite.enum("AtspiState", "desktop/atspi2_types_cache.npk") == ["".join(w.capitalize() for w in r.split("-")) for r in seen["states"]]
assert suite.enum("AtspiRelationType", "desktop/atspi2_types_cache.npk") == ["".join(w.capitalize() for w in r.split("_")) for r in seen["relations"]]
for k, number in enumerate((0, seen["roles"].index("button"), seen["roles"].index("application"), seen["roles"].index("entry"), seen["roles"].index("table cell"), len(seen["roles"]) - 1)):
    (got, _, _, _, name), = program.batch("6", [(k, b"")])
    assert (got, name.decode()) == (number, seen["roles"][number])
assert [text("4", 0, k) for k in range(len(seen["states"]) + 1)] == [*seen["states"], ""]
for k in range(11):
    name = text("4", 1, k)
    lines = [l.split("|") for l in text("5", k).split("\n")]
    args = lambda t: [a.split(":")[1] for a in t.split(",") if a]
    mine = sorted((l[0][0], l[0][2:], *map(args, l[1:])) if l[0][0] == "m" else (l[0][0], l[0][2:], args(l[1])) if l[0][0] == "s" else (l[0][0], l[0][2:], l[1], l[2]) for l in lines)
    theirs = sorted((m[0], m[1], [t for _, t in m[2]], [t for _, t in m[3]]) if m[0] == "m" else (m[0], m[1], [t for _, t in m[3]]) if m[0] == "s" else tuple(m) for m in seen["interfaces"][name])
    assert mine == theirs, (name, mine, theirs)

# --- Texts. First what GTK's text view answers, where it says what everybody would
SAMPLE = "line one\nline two is long\n\nlast"
LINES = [0, 9, 26, 27]


def parts(kind: int, places: list[int], which: int = 0, t: str = SAMPLE, lines: list[int] = LINES) -> list[tuple[str, int, int]]:
    got = program.batch("2", [(len(lines), kind, o, which, struct.pack(f"<{len(lines)}q", *(len(t[:l].encode()) for l in lines)) + t.encode()) for o in places], both=True)
    return [(t[a:b], a, b) for a, b, *_ in got]


at = [0, 3, 4, 5, 8, 9, 13, 20, 25, 26, 27, 30, 31, 99]
assert parts(0, at) == [("l", 0, 1), ("e", 3, 4), (" ", 4, 5), ("o", 5, 6), ("\n", 8, 9), ("l", 9, 10), (" ", 13, 14), (" ", 20, 21), ("\n", 25, 26), ("\n", 26, 27), ("l", 27, 28), ("t", 30, 31), ("", 31, 31), ("", 31, 31)]
words = [("line ", 0, 5)] * 3 + [("one\n", 5, 9)] * 2 + [("line ", 9, 14)] * 2 + [("is ", 18, 21)] + [("long\n\n", 21, 27)] * 2 + [("last", 27, 31)] * 4
assert parts(1, at) == words
assert parts(3, at) == [("line one\n", 0, 9)] * 5 + [("line two is long\n\n", 9, 27)] * 5 + [("last", 27, 31)] * 4
for lines in LINES, []:
    assert parts(5, at, lines=lines) == [("line one\n", 0, 9)] * 5 + [("line two is long\n", 9, 26)] * 4 + [("\n", 26, 27)] + [("last", 27, 31)] * 4
assert parts(7, at, lines=[]) == parts(5, at, lines=[])
few = [0, 3, 4, 5, 8, 9, 13, 26, 27]
assert parts(2, few) == [("line", 0, 4)] * 2 + [(" one", 4, 8)] * 2 + [("\nline", 8, 13)] * 2 + [(" two", 13, 17)] + [("\n\nlast", 25, 31)] * 2
assert parts(1, few, -1) == [("", 0, 0)] * 3 + [("line ", 0, 5)] * 2 + [("one\n", 5, 9)] * 2 + [("is ", 18, 21), ("long\n\n", 21, 27)]
assert parts(1, few, 1) == [("one\n", 5, 9)] * 3 + [("line ", 9, 14)] * 2 + [("two ", 14, 18)] * 2 + [("last", 27, 31), ("", 31, 31)]
assert parts(5, few, -1) == [("", 0, 0)] * 5 + [("line one\n", 0, 9)] * 2 + [("line two is long\n", 9, 26), ("\n", 26, 27)]
assert parts(5, few, 1) == [("line two is long\n", 9, 26)] * 5 + [("\n", 26, 27)] * 2 + [("last", 27, 31), ("", 31, 31)]
# And what isn't in that
T = "Don’t go. “Why?” he asked… Dr. No, 3.5 — naïve_x. それは。はい"
assert [w for w, *_ in dict.fromkeys(parts(1, list(range(len(T))), t=T, lines=[]))] == ["Don’t ", "go. “", "Why?” ", "he ", "asked… ", "Dr. ", "No, ", "3.", "5 — ", "naïve_x. ", "それは。", "はい"]
assert [w for w, *_ in dict.fromkeys(parts(3, list(range(len(T))), t=T, lines=[]))] == ["Don’t go. ", "“Why?” ", "he asked… ", "Dr. ", "No, 3.5 — naïve_x. ", "それは。はい"]
assert parts(5, [3, 4, 5, 6, 7], t="abcd\nx", lines=[0, 2, 5]) == [("cd\n", 2, 5)] * 2 + [("x", 5, 6)] * 3 and parts(5, [3], t="ab\n", lines=[]) == [("", 3, 3)] and parts(6, [0, 1, 2, 4, 5], t="abcd\nx", lines=[0, 2, 5]) == [("ab", 0, 2)] * 2 + [("cd", 2, 4), ("\nx", 4, 6), ("\nx", 4, 6)]
assert parts(5, [0, 5], t="", lines=[]) == [("", 0, 0)] * 2


# A second opinion, on random texts
def edges(t: str, lines: list[int], kind: int) -> list[int]:
    wordy = lambda c: c.isascii() and (c.isalnum() or c == "_") or not c.isascii() and c not in "\u00a0\u3000。、“”’…— «»" and not 0x2000 <= ord(c) <= 0x200A
    word = lambda i: 0 <= i < len(t) and (wordy(t[i]) or t[i] in "'’" and 0 < i < len(t) - 1 and wordy(t[i - 1]) and wordy(t[i + 1]))
    space = lambda i: t[i] in " \t\n\r\v\f\u00a0\u3000\u2009"
    out = [0]
    for i in range(1, len(t)):
        head = t[:i].rstrip("\"')]’”»")
        ends = head != "" and head[-1] in ".!?…。"
        match kind:
            case 0: yes = True
            case 1: yes = word(i) and not word(i - 1)
            case 2: yes = word(i - 1) and not word(i)
            case 3:
                k = i
                while k and space(k - 1):
                    k -= 1
                before = t[:k].rstrip("\"')]’”»")
                yes = not space(i) and k < i and ("\n" in t[k:i] or before != "" and before[-1] in ".!?…。")
            case 4: yes = not space(i - 1) if t[i] == "\n" else space(i) and ends
            case 5: yes = i in lines if lines else t[i - 1] == "\n"
            case 6: yes = t[i] == "\n" and (i + 1 in lines or not lines) or bool(lines) and t[i] != "\n" and i in lines and t[i - 1] != "\n"
            case 7: yes = t[i - 1] == "\n"
        if yes:
            out.append(i)
    return out + [len(t)] if t else [0]


cases, want = [], []
letters = "ab c.d!e? \n\n'’\"”)_7é—… 。日\u3000\u2009"
for _ in range(60000):
    t = "".join(rng.choices(letters, k=rng.choice([0, 1, 5, 20, 90, 150])))
    lines = sorted({0, *(i + 1 for i, c in enumerate(t) if c == "\n"), *(rng.randrange(len(t)) for _ in range(3) if t)}) if rng.random() < 0.6 else []
    kind, which, o = rng.randrange(8), rng.choice([0, 0, -1, 1]), rng.randint(-1, len(t) + 1)
    cases.append((len(lines), kind, o, which, struct.pack(f"<{len(lines)}q", *(len(t[:l].encode()) for l in lines)) + t.encode()))
    e, p = edges(t, lines, kind), max(0, min(o, len(t)))
    if p == len(t):
        blank = kind in (5, 6, 7) and t.endswith("\n") or kind == 0
        a, b = (p if blank or not t else max(x for x in e if x < p)), p
    else:
        a, b = max(x for x in e if x <= p), min(x for x in e if x > p)
    if which < 0:
        a, b = (0, 0) if a == 0 else (max(x for x in e if x < a), a)
    elif which > 0:
        a, b = (len(t), len(t)) if b >= len(t) else (b, min(x for x in e if x > b))
    want.append((a, b, len(t), ord(t[p]) if p < len(t) else 0))
for case, w, (a, b, n, c, _) in zip(cases, want, program.batch("2", cases, both=True)):
    assert (a, b, n, c) == w, (case, case[-1][8 * case[0]:].decode(), (a, b, n, c), w)
cases, want = [], []
for _ in range(20000):
    t = "".join(rng.choices(letters, k=rng.choice([0, 1, 63, 64, 65, 200, 700])))
    b = t.encode()
    k, at = rng.randint(-2, len(t) + 2), rng.randint(-2, len(b) + 2)
    cases.append((k, at, b))
    cut = max(0, min(at, len(b)))
    want.append((len(t[:max(0, k)].encode()), len(b[:max(at, 0)].decode(errors="ignore")) if at < len(b) else len(t), len(b[:cut].decode(errors="ignore").encode()), len(t)))
for case, w, got in zip(cases, want, program.batch("3", cases, both=True)):
    assert got[:4] == w, (case, got, w)
program.no_floats()
program.prove("prove_numbers", "prove_text", domains="interval")
print(f"WP-11 PASS: {len(numbers)} numbers to doubles and back, {len(seen['roles'])} roles and {len(seen['states'])} states, the members of 11 interfaces, 60000 parts of texts and 20000 places in them")

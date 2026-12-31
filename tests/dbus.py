"""D-Bus in Python, written from the specification and not from src/wire: a second opinion on every byte. Values are Python's own; which type they have is in the signature."""

import re
import struct

CALL, RETURN, ERROR, SIGNAL = 1, 2, 3, 4
SIZES = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d", "h": "I"}
ALIGN = {"y": 1, "g": 1, "v": 1, "n": 2, "q": 2, "b": 4, "i": 4, "u": 4, "h": 4, "s": 4, "o": 4, "a": 4, "x": 8, "t": 8, "d": 8, "(": 8, "{": 8}
FIELDS = {1: ("path", "o"), 2: ("interface", "s"), 3: ("member", "s"), 4: ("error_name", "s"), 5: ("reply_serial", "u"), 6: ("destination", "s"), 7: ("sender", "s"), 8: ("signature", "g"), 9: ("fds", "u")}
NUMBERS = {name: (code, of) for code, (name, of) in FIELDS.items()}


class Wrong(Exception):
    pass


class Variant:
    def __init__(self, type: str, value):
        self.type, self.value = type, value

    def __eq__(self, other):
        return isinstance(other, Variant) and (self.type, self.value) == (other.type, other.value)

    def __repr__(self):
        return f"<{self.type} {self.value!r}>"

    def __hash__(self):
        return hash(self.type)


def split(signature: str, arrays: int = 0, structs: int = 0) -> list[str]:
    """The complete types of a signature"""
    out, at = [], 0
    while at < len(signature):
        end = one(signature, at, arrays, structs, False)
        out.append(signature[at:end])
        at = end
    return out


def one(s: str, at: int, arrays: int, structs: int, element: bool) -> int:
    if at >= len(s):
        raise Wrong("it ends")
    c = s[at]
    if c in SIZES or c in "sogv":
        return at + 1
    if c == "a":
        if arrays >= 32:
            raise Wrong("too many arrays")
        return one(s, at + 1, arrays + 1, structs, True)
    if c not in "({" or structs >= 32 or c == "{" and not element:
        raise Wrong(c)
    at, inside = at + 1, []
    while at < len(s) and s[at] not in ")}":
        inside.append(s[at])
        at = one(s, at, arrays, structs + 1, False)
    if at >= len(s) or s[at] != {"(": ")", "{": "}"}[c] or not inside or c == "{" and (len(inside) != 2 or inside[0] in "a({v"):
        raise Wrong("brackets")
    return at + 1


class Writer:
    def __init__(self, big: bool = False, at: int = 0):
        self.out, self.order, self.at = bytearray(), ">" if big else "<", at

    def pad(self, n: int) -> None:
        self.out += bytes(-(len(self.out) + self.at) % n)

    def put(self, type: str, v) -> None:
        self.pad(ALIGN[type[0]])
        c = type[0]
        if c in SIZES:
            self.out += struct.pack(self.order + SIZES[c], v)
        elif c in "so":
            t = v if isinstance(v, bytes) else v.encode()
            self.out += struct.pack(self.order + "I", len(t)) + t + b"\0"
        elif c == "g":
            self.out += bytes([len(v)]) + v.encode() + b"\0"
        elif c == "v":
            self.put("g", v.type)
            self.put(v.type, v.value)
        elif c == "a":
            place = len(self.out)
            self.out += bytes(4)
            self.pad(ALIGN[type[1]])
            first = len(self.out)
            for x in v.items() if isinstance(v, dict) else v:
                self.put(type[1:], x)
            self.out[place:place + 4] = struct.pack(self.order + "I", len(self.out) - first)
        else:
            for t, x in zip(split(type[1:-1]), v, strict=True):
                self.put(t, x)


def body(signature: str, values: list, big: bool = False) -> bytes:
    w = Writer(big)
    for t, v in zip(split(signature), values, strict=True):
        w.put(t, v)
    return bytes(w.out)


def message(type: int, serial: int, signature: str = "", values: list = [], flags: int = 0, big: bool = False, order: list | None = None, raw_body: bytes | None = None, **fields) -> bytes:
    """`fields`: path, interface, member and so on. `order` of their numbers, when it isn't the usual one"""
    data = body(signature, values, big) if raw_body is None else raw_body
    if signature:
        fields["signature"] = signature
    w = Writer(big)
    w.out += struct.pack(w.order + "cBBBII", b"B" if big else b"l", type, flags, 1, len(data), serial)
    all = sorted(((NUMBERS[k][0], v) for k, v in fields.items() if v), key=lambda kv: (order or list(FIELDS)).index(kv[0]))
    w.put("a(yv)", [(k, Variant(FIELDS[k][1], v)) for k, v in all])
    w.pad(8)
    return bytes(w.out) + data


class Reader:
    def __init__(self, data: bytes, big: bool, at: int, end: int, files: int = 1 << 32):
        self.data, self.order, self.at, self.end, self.files = data, ">" if big else "<", at, end, files

    def pad(self, n: int) -> None:
        to = self.at + -self.at % n
        if to > self.end or any(self.data[self.at:to]):
            raise Wrong("padding")
        self.at = to

    def take(self, n: int) -> bytes:
        if self.at + n > self.end:
            raise Wrong("short")
        self.at += n
        return self.data[self.at - n:self.at]

    def get(self, type: str, deep: int = 0):
        if deep > 64:
            raise Wrong("too deep")
        c = type[0]
        self.pad(ALIGN[c])
        if c in SIZES:
            [v] = struct.unpack(self.order + SIZES[c], self.take(ALIGN[c]))
            if c == "b" and v > 1:
                raise Wrong("bool")
            if c == "h" and v >= self.files:
                raise Wrong("a descriptor that didn't come")
            return bool(v) if c == "b" else v
        if c in "sog":
            n = self.take(1)[0] if c == "g" else struct.unpack(self.order + "I", self.take(4))[0]
            t = self.take(n + 1)
            if t[-1] or 0 in t[:-1]:
                raise Wrong("no end of a text")
            t = t[:-1].decode()
            if c == "g":
                split(t)
            if c == "o" and not PATH.fullmatch(t):
                raise Wrong("path")
            return t
        if c == "v":
            t = self.get("g")
            if len(split(t)) != 1:
                raise Wrong("variant")
            return Variant(t, self.get(t, deep + 1))
        if c == "a":
            [n] = struct.unpack(self.order + "I", self.take(4))
            self.pad(ALIGN[type[1]])
            if n > 1 << 26 or self.at + n > self.end:
                raise Wrong("array")
            inner = Reader(self.data, self.order == ">", self.at, self.at + n, self.files)
            out = []
            while inner.at < inner.end:
                out.append(inner.get(type[1:], deep + 1))
            self.at += n
            return dict(out) if type[1] == "{" and len(dict((k, 0) for k, _ in out)) == len(out) else out
        return tuple(self.get(t, deep + 1) for t in split(type[1:-1]))


class Message:
    def __init__(self, data: bytes):
        self.big = data[:1] == b"B"
        order = ">" if self.big else "<"
        self.type, self.flags, version, size, self.serial, fields = struct.unpack(order + "BBBIII", data[1:16])
        self.path = self.interface = self.member = self.error_name = self.destination = self.sender = self.signature = ""
        self.reply_serial = self.fds = 0
        r = Reader(data, self.big, 12, 16 + fields)
        for code, v in r.get("a(yv)"):
            if code in FIELDS:
                setattr(self, FIELDS[code][0], v.value)
        self.body_at = 16 + fields + -fields % 8
        r = Reader(data, self.big, self.body_at, self.body_at + size)
        self.body = [r.get(t) for t in split(self.signature)]
        if r.at != r.end or len(data) != r.end:
            raise Wrong("more bytes than the signature says")

    def __repr__(self):
        return f"{['', 'call', 'return', 'error', 'signal'][self.type]} {self.serial} {self.path} {self.interface}.{self.member or self.error_name} {self.signature} {self.body} for {self.destination or 'all'} from {self.sender}"


def size_of(data: bytes) -> int:
    """How long the message is that begins here, or 0 when that can't be told yet"""
    if len(data) < 16:
        return 0
    size, _, fields = struct.unpack(("<" if data[0] == 0x6C else ">") + "III", data[4:16])
    return 16 + fields + -fields % 8 + size


# --- Whether bytes are a message, by every rule that there is
PART = r"[A-Za-z_][A-Za-z0-9_]*"
INTERFACE = re.compile(rf"{PART}(\.{PART})+")
MEMBER = re.compile(PART)
BUS = re.compile(r":[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)+|[A-Za-z_-][A-Za-z0-9_-]*(\.[A-Za-z_-][A-Za-z0-9_-]*)+")
PATH = re.compile(r"/|(/[A-Za-z0-9_]+)+")
is_interface = lambda t: len(t) <= 255 and bool(INTERFACE.fullmatch(t))
is_member = lambda t: len(t) <= 255 and bool(MEMBER.fullmatch(t))
is_bus_name = lambda t: len(t) <= 255 and bool(BUS.fullmatch(t))
NEEDS = {CALL: {1, 3}, RETURN: {5}, ERROR: {4, 5}, SIGNAL: {1, 2, 3}}


def is_message(data: bytes, files: int = 0) -> bool:
    try:
        if data[0] not in b"lB" or data[1] == 0 or data[3] != 1 or size_of(data) != len(data):
            return False
        big = data[:1] == b"B"
        order = ">" if big else "<"
        size, serial, fields = struct.unpack(order + "III", data[4:16])
        if not serial or fields > 1 << 26 or len(data) > 1 << 27 or any(data[16 + fields:16 + fields + -fields % 8]):
            return False
        r = Reader(data, big, 12, 16 + fields)
        seen = {}
        r.at = 16
        while r.at < r.end:             # one by one, because what comes behind a mistake doesn't matter
            code, v = Reader.get(r, "(yv)")
            if code == 0 or code in seen and code in FIELDS or code in FIELDS and v.type != FIELDS[code][1]:
                return False
            seen[code] = v.value
        if not NEEDS.get(data[1], set()) <= set(seen) or seen.get(5, 1) == 0 or seen.get(9, 0) > files:
            return False
        if any(c in seen and not check(seen[c]) for c, check in ((2, is_interface), (3, is_member), (4, is_interface), (6, is_bus_name), (7, is_bus_name))):
            return False
        if seen.get(1) == "/org/freedesktop/DBus/Local" or seen.get(2) == "org.freedesktop.DBus.Local":
            return False
        r = Reader(data, big, 16 + fields + -fields % 8, len(data))
        r.files = seen.get(9, 0)
        for t in split(seen.get(8, "")):
            r.get(t)
        return r.at == r.end
    except (Wrong, UnicodeDecodeError, IndexError, struct.error):
        return False


def steps(type: str, v) -> bytes:
    """A body as tests/body.npk wants to be told of it: for each value and each bracket a letter, a number and some bytes. A descriptor is the number that it has in the program"""
    c = type[0]
    step = lambda letter, n=0, t=b"": letter.encode() + struct.pack("<q", n) + t
    text = lambda letter, t: step(letter, len(t), t)
    if c == "d":
        return step(c, struct.unpack("<q", struct.pack("<d", v))[0])
    if c in SIZES:
        return step(c, v - (1 << 64) if v >= 1 << 63 else v)
    if c in "sog":
        return text(c, v.encode())
    if c == "v":
        return text("v", v.type.encode()) + steps(v.type, v.value) + step("V")
    if c == "a":
        return text("a", type[1:].encode()) + b"".join(steps(type[1:], x) for x in (v.items() if isinstance(v, dict) else v)) + step("]")
    return step(c) + b"".join(steps(t, x) for t, x in zip(split(type[1:-1]), v)) + step({"(": ")", "{": "}"}[c])

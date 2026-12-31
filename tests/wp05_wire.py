#!/usr/bin/env python3
"""WP-BUS-01, 03 to 06, 23, 24 (AT-BUS-03 to 06, 12): messages as bytes.

- 60,000 random names, paths, signatures and texts are judged as tests/dbus.py judges them, which is written from the specification and agrees with GLib, libdbus, sd-bus and GDBus on 42 messages.
- 3,000 random bodies are byte for byte what Python writes, with every gap blank; 25 bodies with one mistake are not written at all.
- Messages of others, and random ones in both byte orders and with their fields in any order, are read as they are meant. 200,000 that are damaged are taken or not taken as Python does it, at -O0 and -O2.
- Introspection gives XML that says what the texts say.
"""

import json
import random
import re
import struct
import xml.etree.ElementTree

import dbus
from dbus import Variant
import suite

program = suite.Program(suite.ROOT / "tests/wp05_wire.npk")
FAULTS = suite.enum("WireFault", "wire/demarshaler.npk")
MISTAKES = suite.enum("EncodeFault", "wire/marshaler.npk")
rng = random.Random(5)


# --- Names
def judged(t: bytes) -> int:
    def good(check) -> bool:
        try:
            return bool(check(t.decode("ascii")))
        except (dbus.Wrong, UnicodeDecodeError):
            return False
    signature = good(lambda s: len(s) <= 255 and dbus.split(s) is not None)
    try:
        utf8 = 0 not in t and t.decode() is not None
    except UnicodeDecodeError:
        utf8 = False
    checks = [signature, signature and len(dbus.split(t.decode())) == 1, good(dbus.PATH.fullmatch), good(dbus.is_interface), good(dbus.is_member), good(lambda s: s[:1] == ":" and dbus.is_bus_name(s)),
              good(dbus.is_bus_name), utf8]
    return sum(bool(c) << i for i, c in enumerate(checks))


def some_type(deep: int = 0) -> str:
    c = rng.choice("ybnqiuxtdsogvvaaa((" if deep < 5 else "ybnqiuxtdsog")
    if c == "a":
        return "a{" + rng.choice("ybnqiuxtdsog") + some_type(deep + 1) + "}" if rng.random() < 0.4 else "a" + some_type(deep + 1)
    return "(" + "".join(some_type(deep + 1) for _ in range(rng.randint(1, 4))) + ")" if c == "(" else c


texts = [b"", b"/", b"//", b"/a/", b"a" * 255, b"a" * 256, b"a." * 127 + b"b", b"a." * 128 + b"b", b":1.42", b":", b".a", b"a..b", b"a" * 33 + b"y", b"a" * 32 + b"y", b"(" * 32 + b"y" + b")" * 32, b"(" * 33 + b"y" + b")" * 33,
         b"a(" * 32 + b"y" + b")" * 32, b"a{sv", b"{sv}", b"a{vs}", b"a{s}", b"a{sss}", b"()", b"a", b"a()", b"((y)", b"y)", b"(a)", b"a{s(a)}", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xc0\x80", b"\xe0\x9f\xbf", b"\xf0\x8f\xbf\xbf",
         b"\xc3", b"\xe2\x82", "ab€𝄞".encode(), b"\xff", b"\x80"]
letters = {"names": b"abZ_09.:-/", "types": b"yasv(){}bug", "text": bytes(range(1, 256))}
for _ in range(20000):
    texts.append(bytes(rng.choice(letters["names"]) for _ in range(rng.randint(0, 12))))
    texts.append(bytes(rng.choice(letters["types"]) for _ in range(rng.randint(0, 9))) if rng.random() < 0.5 else some_type().encode())
    t = bytearray(rng.choice(["ab€𝄞", "ñ", "x\u07ff\u0800\uffff", "\U0010ffff"]).encode() * rng.randint(1, 3))
    if rng.random() < 0.7:
        t[rng.randrange(len(t))] = rng.choice(letters["text"])
    texts.append(bytes(t))
answers = program.batch("1", [(t,) for t in texts], both=True)
for t, (got, *_) in zip(texts, answers):
    assert got == judged(t), (t, bin(got), bin(judged(t)))


# --- Writing
def some_value(type: str, deep: int = 0):
    c = type[0]
    if c in "bh":
        return rng.random() < 0.5 if c == "b" else rng.randrange(3)
    if c == "d":
        return rng.choice([0.0, -1.5, 1e300, rng.random()])
    if c in dbus.SIZES:
        bits = 8 * struct.calcsize("<" + dbus.SIZES[c])
        v = rng.getrandbits(bits) >> rng.randrange(bits)
        return v - (1 << bits) if c in "nix" and v >> bits - 1 else v
    if c == "s":
        return rng.choice(["", "a", "abc", "wörld", "€" * rng.randint(0, 9)])
    if c == "o":
        return rng.choice(["/", "/a", "/org/x_1/y"])
    if c == "g":
        return rng.choice(["", "s", "a{sv}(ii)"])
    if c == "v":
        t = some_type(3 + deep)
        return Variant(t, some_value(t, deep + 1))
    if c == "a":
        values = [some_value(type[1:], deep + 1) for _ in range(rng.choice([0, 0, 1, 2, 3]))]
        return {k: v for k, v in values} if type[1] == "{" else values
    return tuple(some_value(t, deep + 1) for t in dbus.split(type[1:-1]))


def numbered(type: str, v, files: list):
    """Descriptors as the message has them: the place of each among those that go along"""
    if type == "h":
        if v not in files:
            files.append(v)
        return files.index(v)
    if type[0] == "v":
        return Variant(v.type, numbered(v.type, v.value, files))
    if type[0] == "a":
        return {k: x for k, x in (numbered(type[1:], kv, files) for kv in v.items())} if isinstance(v, dict) else [numbered(type[1:], x, files) for x in v]
    if type[0] in "({":
        return tuple(numbered(t, x, files) for t, x in zip(dbus.split(type[1:-1]), v))
    return v


bodies = []
while len(bodies) < 3000:
    types = [some_type() for _ in range(rng.choice([0, 1, 1, 2, 3]))]
    if sum(map(len, types)) <= 255 and not any(re.search(r"\{h", t) for t in types):
        bodies.append((types, [some_value(t) for t in types]))
heads = {1: 7, 2: 0, 3: 8, 4: 7}
cases, want = [], []
for i, (types, values) in enumerate(bodies):
    type, files = 1 + i % 4, []
    which = heads[type] | rng.choice([0, 16])
    reply = rng.getrandbits(31) | 1 if type in (2, 3) else 0
    cases.append((type, i % 8, i + 1, reply, which, b"".join(map(dbus.steps, types, values))))
    values = [numbered(t, v, files) for t, v in zip(types, values)]
    parts = {"path": "/a/b_1", "interface": "org.x.Y", "member": "Do", "error_name": "org.x.No", "destination": ":1.7"}
    want.append((dbus.message(type, i + 1, "".join(types), values, i % 8, reply_serial=reply, fds=len(files), **{k: v for j, (k, v) in enumerate(parts.items()) if which >> j & 1}), len(files)))
for (types, values), (good, fault, files, _, got), (data, n) in zip(bodies, program.batch("2", cases, both=True), want):
    assert good and got == data and files == n, (types, values, MISTAKES[fault], got.hex(), data.hex())
mistakes = {"WrongType": [("a", "s", [("i", 5)]), ("v", "s", [("i", 5)]), ("a", "(si)", [("(", ""), ("s", "x"), ("s", "y")]), ("a", "(si)", [("(", ""), ("s", "x"), (")", "")]), ("a", "s", [("(", "")]), ("a", "as", [("a", "i")]),
                          ("v", "i", [("V", "")]), ("v", "i", [("i", 1), ("i", 2)]), ("a", "(ii)", [("{", "")]), ("{", "", [])],
            "BadSignature": [("a", "", []), ("a", "ss", []), ("a", "{vs}", []), ("v", "", []), ("v", "ss", []), ("v", "{ss}", []), ("(", "", [(")", "")]), ("g", "a", []), ("a", "a" * 32 + "y", [])],
            "BadText": [("s", b"\xff", []), ("s", b"a\0b", [])], "BadPath": [("o", "", []), ("o", "a/b", [])], "Open": [("(", "", [("i", 1)]), ("a", "i", []), ("]", "", []), ("a", "i", [(")", "")])]}
cases, names = [], []
for fault, all in mistakes.items():
    for letter, text, rest in all:
        data = b""
        for c, x in [(letter, text), *rest]:
            t = x if isinstance(x, bytes) else b"" if isinstance(x, int) else x.encode()
            data += c.encode() + struct.pack("<q", x if isinstance(x, int) else len(t)) + t
        cases.append((1, 0, 1, 0, 7, data))
        names.append(fault)
for name, case, (good, fault, _, _, got) in zip(names, cases, program.batch("2", cases, both=True)):
    assert not good and MISTAKES[fault] == name and not got, (name, case, MISTAKES[fault], good)
for type, which, reply, serial in ((1, 1, 0, 1), (1, 4, 0, 1), (2, 0, 0, 1), (3, 8, 0, 1), (3, 0, 5, 1), (4, 5, 0, 1), (4, 6, 0, 1), (5, 7, 0, 1), (1, 7, 0, 0)):
    assert not program.batch("2", [(type, 0, serial, reply, which, b"")])[0][0], (type, which)

# --- Reading: what others have written, and what Python writes
vectors = json.loads((suite.ROOT / "tests/vectors/others.json").read_text())
messages = [(bytes.fromhex(v["hex"]), dbus.Message(bytes.fromhex(v["hex"])).fds) for v in vectors]
for i, (types, values) in enumerate(bodies):
    type, order, files = 1 + i % 4, list(dbus.FIELDS), []
    values = [numbered(t, v, files) for t, v in zip(types, values)]
    rng.shuffle(order)
    fields = dict(path="/a/b", interface="org.x.Y", member="Do", sender=":1.5", destination=rng.choice(["", "org.x.Service"]), error_name="org.x.No" if type == 3 else "", reply_serial=9 if type in (2, 3) else 0)
    messages.append((dbus.message(type, i + 1, "".join(types), values, big=i % 3 == 0, order=order, fds=len(files), **fields), len(files)))


def read_back(got: bytes) -> tuple:
    out, at = [], 0
    for _ in range(7):
        [n] = struct.unpack_from("<q", got, at)
        out.append(got[at + 8:at + 8 + n].decode())
        at += 8 + n
    return (*out, *struct.unpack_from("<6q", got, at))


again = []
for (data, files), (fault, size, _, _, got) in zip(messages, program.batch("3", [(n, data) for data, n in messages], both=True)):
    m = dbus.Message(data)
    assert FAULTS[fault] == "None" and size == len(data), (FAULTS[fault], m)
    assert read_back(got) == (m.path, m.interface, m.member, m.error_name, m.destination, m.sender, m.signature, m.type, m.flags, m.serial, m.reply_serial, m.fds, m.body_at), m
for v, (data, _) in zip(vectors, messages):
    m = dbus.Message(data)
    assert repr(m.body) == v["body"] and dbus.body(m.signature, m.body, m.big) == data[m.body_at:], v          # the same bytes again: there is only one way to write a body


# --- Damage
def damaged(seed: int) -> dict:
    r = random.Random(seed)
    cases = []
    for _ in range(10000):
        data, files = r.choice(messages)
        d = bytearray(data)
        for _ in range(r.choice([1, 1, 2, 4])):
            what = r.random()
            at = r.randrange(len(d)) if r.random() < 0.7 else r.randrange(min(len(d), 80))
            if what < 0.5:
                d[at] = r.choice([0, 1, 2, 4, 8, 0x7F, 0x80, 0xFF, r.randrange(256), d[at] ^ 1 << r.randrange(8), *b"asv(){}yoglB"])
            elif what < 0.7:
                del d[at:at + r.choice([1, 4, 8])]
            elif what < 0.9:
                d[at:at] = bytes(r.choice([1, 4, 8]))
            else:
                d[at:at] = d[r.randrange(len(d)):][:r.choice([4, 8, 16])]
            d = d or bytearray(b"l")
        if r.random() < 0.8 and len(d) >= 16:                   # so that its length is right, and what is wrong lies deeper
            order = "<" if d[0] == 0x6C else ">"
            [fields] = struct.unpack(order + "I", d[12:16])
            size = len(d) - (16 + fields + -fields % 8)
            if 0 <= size < 1 << 20:
                d[4:8] = struct.pack(order + "I", size)
        cases.append((r.choice([files, files, 0]), bytes(d)))
    seen = {}
    for (files, data), (fault, *_) in zip(cases, program.batch("3", cases, both=True)):
        name = FAULTS[fault]
        assert (name == "None") == dbus.is_message(data, files), (name, files, data.hex())
        seen[name] = seen.get(name, 0) + 1
    return seen


seen = {}
for one in suite.spread(damaged, list(range(20))):
    for k, n in one.items():
        seen[k] = seen.get(k, 0) + n
assert set(seen) == set(FAULTS) - {"TooDeep"} and seen["None"] > 5000, seen
# Values in each other: 64 are read, and 65 are not. An array beyond 64 MiB is not even looked at
for n in 30, 63, 64, 65, 80:
    v = 1
    for i in range(n):
        v = Variant("y" if i == 0 else "v", v)
    data = dbus.message(1, 1, "v", [v], path="/", member="Do")
    assert (FAULTS[program.batch("3", [(data,)])[0][0]] == "None") == (n <= 64), n
assert FAULTS[program.batch("3", [(dbus.message(1, 1, "ay", raw_body=struct.pack("<I", (1 << 26) + 1), path="/", member="Do"),)])[0][0]] == "TooLong"
whole = messages[5][0]
sizes = program.batch("3", [(whole[:n],) for n in range(len(whole) + 1)])
assert [s[1] for s in sizes] == [0] * 16 + [len(whole)] * (len(whole) - 15)

# --- Dictionaries
for wanted, value in ((Variant("u", 7), 7), (Variant("v", Variant("u", 7)), None), (None, 0)):
    d = {"a": Variant("a{sv}", {"wanted": Variant("u", 1)}), "yes": Variant("b", True), "text": Variant("s", "héllo"), "z": Variant("(ia(yy))", (1, [(2, 3)]))}
    if wanted:
        d["wanted"] = wanted
    [(there, number, yes, missing, got)] = program.batch("4", [(dbus.message(4, 1, "a{sv}", [d], path="/", interface="a.b", member="C"),)], both=True)
    n = struct.unpack_from("<q", got)[0]
    assert (there, yes, missing, got[8:8 + n].decode(), got[16 + n:].decode()) == (bool(wanted), 1, 1, wanted.type if wanted else "", "héllo") and value in (None, number)

# --- Introspection
text = "m First||\nm Second|a:i,b:a{sv}|at:(so)\ns Happened|what:s,where:(ii)\np Version|u|read\np Name|s|readwrite"
[(there, takes, gives, half, got)] = program.batch("5", [(text.encode(),)], both=True)
assert (there, takes, gives, half) == (1, 1, 1, 0)
found = []
tree = xml.etree.ElementTree.fromstring(got)
for member in tree.find("interface[@name='org.x.Y']"):
    kind, a = member.tag[0], member.attrib
    if kind == "p":
        found.append(f"p {a['name']}|{a['type']}|{a['access']}")
    else:
        lists = {d: ",".join(f"{x.get('name')}:{x.get('type')}" for x in member if x.get("direction") in (d, None if d == "in" else d)) for d in ("in", "out")}
        found.append(f"{kind} {a['name']}|{lists['in']}" + (f"|{lists['out']}" if kind == "m" else ""))
assert "\n".join(found) == text and tree.find("node").get("name") == "child", found

program.no_floats()
for level in suite.LEVELS:
    program.run(level=level)
program.prove("prove_names", "prove_values", "prove_message", "prove_lines", "prove_addresses", domains="interval")         # the relational domain takes more than ten minutes
print(f"WP-05 PASS: {len(texts)} names and texts, {len(bodies)} bodies written, {len(messages)} messages read, {len(vectors)} of them by other libraries; of 200000 that are damaged {seen['None']} are still messages, and both sides say so")

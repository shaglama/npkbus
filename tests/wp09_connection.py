"""WP-BUS-07 to WP-BUS-10 and WP-BUS-17: addresses, being let in, sockets, and everything that a connection does, with a bus that Python plays. The same goes for a program built at -O0 and at -O2."""

import itertools
import os
import random
import re
import sys

import suite
import dbus
from dbus import CALL, ERROR, RETURN, SIGNAL, Variant
from player import *

program = suite.Program(suite.ROOT / "tests/wp09_player.npk")
rng = random.Random(9)
bus: Bus
E = "org.freedesktop.DBus.Error."


def refused(name: str, act, *args, **more) -> None:
    try:
        act(*args, **more)
    except Refused as why:
        assert str(why) == name, (name, why)
    else:
        raise AssertionError(f"not refused with {name}")


def kinds(events: list[Event]) -> list[str]:
    return [e.kind for e in events]


def opened(p: Player) -> None:
    p.open(bus.address)
    assert kinds(bus.greet(p)) == ["Connected"]


# --- Addresses, and a second opinion on them
def parsed(text: bytes, runtime: bytes) -> list | str:
    found, long = [], False
    for one in text.split(b";"):
        if not one.startswith(b"unix:"):
            continue
        name, abstract, guid, good = b"", False, b"", True
        parts = one[5:].split(b",")
        for i, kv in enumerate(parts):
            if not kv and i == len(parts) - 1:
                break
            key, equals, value = kv.partition(b"=")
            good = bool(equals)
            if not good:
                break
            broken = re.search(rb"%(?![0-9a-fA-F]{2})|\0|%00", value)
            plain = b"" if broken else re.sub(rb"%(..)", lambda m: bytes([int(m[1], 16)]), value)
            if key in (b"path", b"abstract"):
                long = long or len(re.sub(rb"%[0-9a-fA-F]{2}", b"x", (value[:broken.start()] if broken else value))) > 107
                good = not broken and 0 < len(plain) <= 107 and not name
                name, abstract = plain if good else b"", key == b"abstract"
            elif key == b"runtime":
                good = value == b"yes" and 0 < len(runtime) <= 103 and not name
                name = runtime + b"/bus" if good else b""
            elif key == b"guid":
                good = not broken and len(plain) == 32
                guid = plain
            if not good:
                break
        if good and name:
            found.append((abstract, name, guid))
    return found or ("AddressTooLong" if long else "Address")


def told(p: Player, text: bytes, runtime: bytes) -> list | str:
    try:
        n, data = p.say(27, data=text + b"\0" + runtime + b"\0")
    except Refused as why:
        return str(why)
    out, at = [], 0
    for _ in range(n):
        abstract, size = struct.unpack_from("<2q", data, at)
        name = data[at + 16:at + 16 + size]
        at += 16 + size
        size, = struct.unpack_from("<q", data, at)
        out.append((bool(abstract), name, data[at + 8:at + 8 + size]))
        at += 8 + size
    return out


def addresses(level: str) -> int:
    p = Player(program, level)
    G = b"0123456789abcdef0123456789ABCDEF"
    known = {b"unix:path=/run/user/1000/bus": [(False, b"/run/user/1000/bus", b"")], b"unix:abstract=/tmp/dbus-x%2dy,guid=" + G: [(True, b"/tmp/dbus-x-y", G)],
             b"tcp:host=localhost,port=1;unix:runtime=yes": [(False, b"/run/me/bus", b"")], b"unix:path=/a;unix:tmpdir=/tmp;unix:path=/b,new=1": [(False, b"/a", b""), (False, b"/b", b"")],
             b"unix:path=" + b"a" * 107: [(False, b"a" * 107, b"")], b"unix:path=" + b"a" * 108: "AddressTooLong", b"unix:abstract=" + b"%61" * 108: "AddressTooLong", b"": "Address", b"autolaunch:": "Address",
             b"unix:path=/a%2": "Address", b"unix:path=/a%zz": "Address", b"unix:path=/a%00b": "Address", b"unix:": "Address", b"unix:path=": "Address", b"unix:path=/a,path=/b": "Address", b"unix:path=/a,guid=12": "Address",
             b"unix:path=/a,x": "Address", b"unixexec:path=/bin/sh": "Address", b";;unix:path=/a;;": [(False, b"/a", b"")]}
    for text, want in known.items():
        assert told(p, text, b"/run/me") == want == parsed(text, b"/run/me"), (text, told(p, text, b"/run/me"), parsed(text, b"/run/me"))
    parts = [b"unix:", b"tcp:", b"path=", b"abstract=", b"runtime=", b"yes", b"guid=", G, b"/tmp/x", b"%2f", b"%", b",", b";", b"=", b":", b"a" * 60, b"x=y", b"/", b"\xff", b"%zz"]
    n = 20000 if level == "O2" else 4000
    good = 0
    for _ in range(n):
        text = b"unix:" + b"".join(rng.choices(parts, k=rng.randint(1, 9)))
        runtime = rng.choice([b"/run/me", b"", b"r" * 103, b"r" * 104])
        want = parsed(text, runtime)
        assert told(p, text, runtime) == want, (text, runtime, want, told(p, text, runtime))
        good += isinstance(want, list)
    p.end()
    # Those of this program's environment
    for which, env, want in ((0, {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/x", "XDG_RUNTIME_DIR": "/run/me"}, "unix:path=/x"), (0, {"XDG_RUNTIME_DIR": "/run/me"}, "unix:runtime=yes"), (0, {"XXDG_RUNTIME_DIR": "a"}, ""),
                             (1, {}, "unix:path=/run/dbus/system_bus_socket"), (1, {"DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/y"}, "unix:path=/y"), (2, {}, ""), (2, {"AT_SPI_BUS_ADDRESS": "unix:path=/z"}, "unix:path=/z")):
        kept, wanted = dict(os.environ), {"DBUS_SESSION_BUS_ADDRESS": "", "DBUS_SYSTEM_BUS_ADDRESS": "", "AT_SPI_BUS_ADDRESS": "", "XDG_RUNTIME_DIR": ""} | env
        p = Player(program, level, wanted)
        assert p.say(28, which)[1].decode() == want, (which, env)
        if not want:
            refused("NoBus", p.open, "")
        p.end()
    return good


# --- Being let in
def handshakes(level: str) -> None:
    p = Player(program, level)
    before = p.files()
    refused("NoBus", p.open, "unix:path=/nowhere/at/all")
    refused("AddressTooLong", p.open, "unix:path=" + "a" * 200)
    p.open("unix:path=/nowhere/at/all;" + bus.address)          # the second of a list
    assert kinds(bus.greet(p)) == ["Connected"] and p.name() == ":1.7" and p.state()["takes_files"] == 1
    p.drop()
    uid = str(os.getuid()).encode().hex().encode()
    ok = b"OK " + bus.GUID.encode() + b"\r\n"

    def talk(lines: list[tuple[bytes, bytes]], address: str = bus.address, split=lambda b: [b]) -> list[Event]:
        """What the client has to say first, and what it hears then"""
        p.open(address)
        bus.accept()
        events = p.step()
        first = True
        for want, answer in lines:
            assert bus.line() == (b"\0" if first else b"") + want, (want, answer)
            first = False
            for part in split(answer):
                bus.write(part)
                events += p.step()
        return events

    def ended(events: list[Event], reason: str) -> None:
        assert kinds(events) == ["Disconnected"] and p.state()["reason"] == reason and p.state()["state"] == "Closed" and p.state()["descriptor"] == -1, (events, p.state())
        assert p.state()["deadline"] == NEVER and p.step() == [] and p.counts()["files"] == before
        refused("Disconnected", p.call, BUS, BUS_PATH, BUS, "GetId")
        p.drop()

    usual = [(b"AUTH EXTERNAL " + uid, ok), (b"NEGOTIATE_UNIX_FD", b"AGREE_UNIX_FD\r\n")]
    other_way = [(b"AUTH EXTERNAL " + uid, b"REJECTED EXTERNAL DBUS_COOKIE_SHA1\r\n"), (b"AUTH EXTERNAL", b"DATA\r\n"), (b"DATA", ok), (b"NEGOTIATE_UNIX_FD", b"AGREE_UNIX_FD\r\n")]
    singly = lambda b: [b[i:i + 1] for i in range(len(b))]
    for lines, split in itertools.product((usual, other_way), (lambda b: [b], singly, lambda b: [b[:-1], b[-1:]])):
        assert talk(lines, split=split) == [] and p.state()["state"] == "Greeting"
        assert bus.line() == b"BEGIN"
        assert kinds(bus.settle(p)) == ["Connected"]
        p.drop()
    # Without descriptors: they can't be sent, and everything else can
    talk([usual[0], (b"NEGOTIATE_UNIX_FD", b"ERROR no such thing\r\n")])
    assert bus.line() == b"BEGIN" and kinds(bus.settle(p)) == ["Connected"] and p.state()["takes_files"] == 0
    file = p.file(b"abc")
    p.call(":1.3", "/a", "", "Do", "h", file)
    assert kinds(p.step()) == ["CallLost", "Disconnected"] and p.state()["reason"] == "NoDescriptors"
    p.shut(file)
    p.drop()
    # Which bus it is
    talk(usual, bus.address + ",guid=" + bus.GUID)
    assert p.state()["state"] == "Greeting"
    p.drop()
    ended(talk(usual[:1], bus.address + ",guid=" + "f" * 32), "Rejected")
    ended(talk([other_way[0], (b"AUTH EXTERNAL", b"REJECTED\r\n")]), "Rejected")
    ended(talk([*other_way[:2], (b"DATA", b"REJECTED\r\n")]), "Rejected")
    for wrong in b"HELLO\r\n", b"OK 12\r\n", b"OK " + b"g" * 32 + b"\r\n", b"OK\r\n", b"\r\n", b"DATA\r\n", b"AGREE_UNIX_FD\r\n", b"OK " + bus.GUID.encode() + b"\n", b"\n", b"OK \xff\r\n", b"ERROR\r\n":
        ended(talk([(usual[0][0], wrong)]), "BadHandshake")
    ended(talk([usual[0], (usual[1][0], b"REJECTED\r\n")]), "BadHandshake")
    # A line without an end, a bus that says nothing, and one that goes
    p.open(bus.address)
    bus.accept()
    p.step()
    bus.write(b"OK " + b"x" * 17000)
    ended(p.step(), "BadHandshake")
    p.open(bus.address)
    bus.accept()
    assert p.state()["deadline"] == p.now + 5 * SECOND and p.tick(5 * SECOND - 1) == []
    ended(p.tick(1), "TimedOut")
    p.open(bus.address)                                         # let in, but nobody says who we are
    bus.stops = ["Hello"]
    bus.shake(p)
    assert bus.settle(p) == [] and p.state()["state"] == "Greeting" and [m.member for m in bus.asked] == ["Hello"]
    c = p.call(BUS, BUS_PATH, BUS, "GetId")                      # waits until then
    assert bus.settle(p) == [] and len(bus.asked) == 1
    assert kinds(p.tick(5 * SECOND)) == ["CallLost", "Disconnected"] and p.state()["reason"] == "TimedOut"
    bus.stops = []
    p.drop()
    p.open(bus.address)
    bus.accept()
    bus.socket.close()
    ended(p.step(), "Gone")
    for gives in "x", "org.x.Name", "":                          # no name that a bus gives
        p.open(bus.address)
        bus.stops = ["Hello"]
        bus.shake(p)
        bus.settle(p)
        if gives:
            bus.answer(bus.asked[0], "s", gives)
        else:
            bus.refuse(bus.asked[0], E + "LimitsExceeded")
        ended(p.step(), "BadHandshake" if gives else "Rejected")
        bus.stops = []
    assert p.files() == before
    p.end()


# --- Calls and who may answer them
def answers(level: str) -> None:
    p = Player(program, level)
    before = p.files()
    opened(p)
    # To a unique name: only from there, or an error from the bus
    calls = [p.call(":1.3", "/a", "org.x.Y", "Do", "u", i) for i in range(4)]
    assert bus.settle(p) == [] and [m.body for m in bus.calls] == [[0], [1], [2], [3]] and not bus.rules
    m = bus.calls
    for forged in (lambda: bus.answer(m[0], "u", 9, sender=":1.4"), lambda: bus.answer(m[0], "u", 9, sender=BUS), lambda: bus.answer(m[0], "u", 9, sender=""), lambda: bus.refuse(m[0], "org.x.No", sender=":1.4"),
                   lambda: bus.send(RETURN, sender=":1.3", reply_serial=77777), lambda: bus.send(RETURN, sender=":1.3", reply_serial=m[3].serial + 1)):
        forged()
        assert p.step() == []
    assert p.counts()["refused_replies"] == 6 and p.counts()["pending"] == 4
    # CVE-2026-143951, 143952 and 94422: signals and calls that say they are answers
    bus.send(SIGNAL, "u", [9], sender=":1.3", path="/a", interface="org.x.Y", member="S", reply_serial=m[0].serial)
    bus.send(CALL, "u", [9], sender=":1.3", path="/a", interface="org.x.Y", member="M", reply_serial=m[0].serial)
    bus.send(7, "u", [9], sender=":1.3", reply_serial=m[0].serial)              # and a kind of message that nobody knows
    assert p.step() == [] and p.counts()["pending"] == 4 and p.state()["state"] == "Open"
    bus.answer(m[2], "u", 12, sender=":1.3")
    bus.answer(m[0], "u", 10, sender=":1.3")
    bus.refuse(m[1], E + "NoReply", "gone", sender=BUS)
    bus.refuse(m[3], "org.x.No", "no", sender=":1.3")
    got = p.step()
    assert [(e.kind, e.id, e.good, e.m.body) for e in got] == [("Reply", calls[2], True, [12]), ("Reply", calls[0], True, [10]), ("Reply", calls[1], False, ["gone"]), ("Reply", calls[3], False, ["no"])], got
    assert got[3].m.error_name == "org.x.No" and p.counts()["pending"] == 0
    bus.answer(m[0], "u", 10, sender=":1.3")                                    # twice
    assert p.step() == [] and p.counts()["refused_replies"] == 7
    # To the bus itself
    c = p.call(BUS, BUS_PATH, BUS, "GetNameOwner", "s", "org.nobody")
    assert [(e.id, e.good, e.m.error_name) for e in bus.settle(p)] == [(c, False, E + "NameHasNoOwner")]
    # To a name that somebody has, that nobody has until the call starts it, and that goes from one to the other
    bus.names["org.x.Service"] = ":1.3"
    c = p.call("org.x.Service", "/a", "org.x.Y", "Do")
    assert bus.settle(p) == [] and [m.member for m in bus.asked[-2:]] == ["AddMatch", "GetNameOwner"] and [m.member for m in bus.calls] == ["Do"]
    m = bus.calls[0]
    bus.answer(m, sender=":1.4")
    assert p.step() == []
    bus.answer(m, sender=":1.3")
    assert [(e.kind, e.id) for e in p.step()] == [("Reply", c)]
    c = p.call("org.x.Late", "/a", "org.x.Y", "Do")
    assert bus.settle(p) == []
    m = bus.calls[0]
    bus.answer(m, sender=":1.9")
    assert p.step() == []                                                       # it isn't theirs yet
    bus.give("org.x.Late", ":1.9")
    bus.answer(m, sender=":1.9")
    assert [(e.kind, e.id) for e in p.step()] == [("Reply", c)]
    c = [p.call("org.x.Late", "/a", "org.x.Y", "Do") for _ in range(2)]
    bus.settle(p)
    m = bus.calls
    bus.give("org.x.Late", ":1.10")                                             # who had it when it was called, and who has it now
    bus.answer(m[0], sender=":1.9")
    bus.answer(m[1], sender=":1.10")
    assert [e.id for e in p.step()] == c
    c = p.call("org.x.Late", "/a", "org.x.Y", "Do")
    bus.settle(p)
    bus.answer(bus.calls[0], sender=":1.9")                                     # not any more
    assert p.step() == []
    # Deadlines
    assert p.state()["deadline"] == p.now + 25 * SECOND
    d = p.call(":1.3", "/a", "", "Do", until=p.now + 100)
    e = p.call(":1.3", "/a", "", "Do", until=p.now + 50)
    f = p.call(":1.3", "/a", "", "Do", until=p.now + 60)
    bus.settle(p)
    m = bus.calls
    p.forget(f)
    assert p.state()["deadline"] == p.now + 50 and p.tick(49) == []
    assert [(x.kind, x.id) for x in p.tick(1)] == [("CallTimedOut", e)]
    bus.answer(m[1], sender=":1.3")                                             # too late
    bus.answer(m[2], sender=":1.3")
    assert p.step() == [] and p.state()["deadline"] == p.now + 50
    bus.answer(m[0], sender=":1.3")
    assert [x.id for x in p.step()] == [d]
    assert [(x.kind, x.id) for x in p.tick(25 * SECOND)] == [("CallTimedOut", c)] and p.counts()["pending"] == 0 and p.state()["deadline"] == NEVER
    # That want no answer, and numbers of calls that are long gone
    assert p.call(":1.3", "/a", "", "Do", flags=1) == 0 and bus.settle(p) == [] and bus.calls[0].flags == 1 and p.counts()["pending"] == 0
    p.forget(d), p.forget(0), p.forget(-5), p.forget(1 << 40)
    for wrong in (("", "/a", "", "Do"), (":1.3", "", "", "Do"), (":1.3", "a", "", "Do"), (":1.3", "/a", "x", "Do"), (":1.3", "/a", "", ""), (":1.3", "/a", "", "a.b"), ("nobody", "/a", "", "Do")):
        refused("BadUse", p.call, *wrong)
    assert bus.settle(p) == [] and not bus.calls
    # The bus goes: everything that waits is told, and then nothing is left
    c = [p.call(":1.3", "/a", "", "Do") for _ in range(3)]
    bus.settle(p)
    bus.answer(bus.calls[1], "s", "last", sender=":1.3")
    bus.socket.close()
    got = p.step()
    assert [(e.kind, e.id) for e in got] == [("Reply", c[1]), ("CallLost", c[0]), ("CallLost", c[2]), ("Disconnected", 0)] and p.state()["reason"] == "Gone", got
    assert p.counts()["files"] == before
    p.drop()
    p.end()


# --- Limits
def limits(level: str) -> None:
    p = Player(program, level)
    opened(p)
    calls = [p.call(":1.3", "/a", "", "Do") for _ in range(256)]
    assert len(set(calls)) == 256
    refused("TooManyPending", p.call, ":1.3", "/a", "", "Do")
    assert p.call(":1.3", "/a", "", "Do", flags=1) == 0
    bus.settle(p)
    bus.answer(bus.calls[100], sender=":1.3")
    assert [e.id for e in p.step()] == [calls[100]]
    again = p.call(":1.3", "/a", "", "Do")
    assert again not in calls                                                   # in the same place, with another number
    p.forget(calls[100])
    assert p.counts()["pending"] == 256
    assert [e.kind for e in p.close()] == ["CallLost"] * 256 + ["Disconnected"] and p.state()["reason"] == "ByOwner"
    p.drop()
    # The queue: what doesn't fit isn't sent at all
    p.limit(queue_bytes=20000, queue_msgs=50, rules=5, watches=4, per_ready=10, msg_bytes=100000)
    opened(p)
    n = 0
    try:
        while True:
            p.signal("/a", "org.x.Y", "S", "s", "x" * 1000)
            n += 1
    except Refused as why:
        assert str(why) == "SendQueueFull" and 17 <= n <= 19 and p.state()["queued"] <= 20000
    refused("SendQueueFull", p.call, ":1.3", "/a", "", "Do", "s", "y" * 1000)
    bus.settle(p)
    assert len(bus.calls) == n and p.state()["queued"] == 0 and p.state()["wants"] == 1 and p.counts()["pending"] == 0
    for _ in range(50):
        p.signal("/a", "org.x.Y", "S")
    refused("SendQueueFull", p.signal, "/a", "org.x.Y", "S")
    assert p.state()["wants"] == 5
    bus.settle(p)
    refused("BadUse", p.signal, "/a", "org.x.Y", "S", "ay", [0] * 100000)
    # A slow reader: nothing is lost and nothing waits
    big = [bytes([i]) * 9000 for i in range(20)]
    sent, got = 0, []
    while sent < 200:
        try:
            p.signal("/a", "org.x.Y", "S", "us", sent, chr(65 + sent % 20) * 9000)
            sent += 1
        except Refused:
            p.step()
            if rng.random() < 0.2:
                got += bus.pump()
    while len(got) < 200:
        p.step()
        got += bus.pump()
    assert [m.body for m in got] == [[i, chr(65 + i % 20) * 9000] for i in range(200)]
    # Rules and names
    ids = [p.match(member=f"M{i}") for i in range(5)]
    refused("TooManyRules", p.match, member="M9")
    p.unmatch(ids[2])
    p.unmatch(ids[2])
    ids[2] = p.match(member="M9")
    names = [p.watch(f"org.x.N{i}") for i in range(4)]
    refused("TooManyRules", p.watch, "org.x.N9")
    refused("TooManyRules", p.call, "org.x.N9", "/a", "", "Do")
    assert p.watch("org.x.N0") == names[0]                                      # the same once more
    p.unwatch(names[1])
    p.unwatch(names[0])
    refused("BadUse", p.watch, ":1.3")
    new = p.watch("org.x.N9")
    bus.settle(p)
    assert sum("NameOwnerChanged" in r for r in bus.rules) == 4 and not any("org.x.N1'" in r for r in bus.rules) and p.owner(names[1]) == ""
    # A flood: ten messages in one round, and the rest at once in the next ones
    for i in range(35):
        bus.signal(":1.3", "/a", "org.x.Y", "M0", "u", i)
    rounds = [p.step()]
    while p.state()["deadline"] <= p.now:
        rounds.append(p.tick())
    assert [len(r) for r in rounds] == [10, 10, 10, 5] and [e.m.body[0] for r in rounds for e in r] == list(range(35))
    # A message that is too long, though the protocol allows it
    bus.write(dbus.message(SIGNAL, 9, "ay", [[0] * 100000], path="/a", interface="a.b", member="C", sender=":1.3"))
    assert kinds(p.step())[-1:] == ["Disconnected"] and p.state()["reason"] == "BadMessage"
    p.drop()
    p.end()
    p = Player(program, level)                                                  # and a long one that isn't
    opened(p)
    p.match()
    bus.settle(p)
    text = "".join(rng.choices("abcdefgh", k=10 ** 6)) * 5
    data = dbus.message(SIGNAL, 9, "s", [text], path="/a", interface="a.b", member="C", sender=":1.3")
    at, got = 0, []
    while at < len(data):
        try:
            at += bus.socket.send(data[at:at + 300000])
        except BlockingIOError:
            pass
        got += p.step()
    got += p.step()
    assert len(got) == 1 and got[0].m.body == [text]
    p.end()


# --- Descriptors
def descriptors(level: str) -> None:
    p = Player(program, level)
    opened(p)
    before = p.counts()["files"]
    pipes = []

    def file(data: bytes) -> int:
        f = os.memfd_create("x")
        os.write(f, data)
        pipes.append(f)
        return f

    p.match(member="F")
    bus.settle(p)
    # In: those that come are closed in programs that are started later
    bus.signal(":1.3", "/a", "org.x.Y", "F", "hsh", 0, "between", 1, files=[file(b"first"), file(b"second")])
    bus.signal(":1.3", "/a", "org.x.Y", "F", "s", "none")
    bus.signal(":1.3", "/a", "org.x.Y", "F", "ah", list(range(16)), files=[file(b"%d" % i) for i in range(16)])
    got = p.step()
    assert [e.files for e in got] == [[(True, b"first"), (True, b"second")], [], [(True, b"%d" % i) for i in range(16)]] and p.counts()["files"] == before
    p.say(2, 0)                                                                 # nobody takes them
    for _ in range(100):
        bus.signal(":1.3", "/a", "org.x.Y", "F", "h", 0, files=[file(b"x"), file(b"y")])
        bus.signal(":1.3", "/a", "org.x.Y", "Other", "h", 0, files=[file(b"z")])         # nobody wants the signal
        p.step()
    p.step()
    assert p.counts()["files"] == before and p.counts()["unwanted_signals"] == 100
    p.say(2, 1)
    # Out: the caller's own can be closed at once
    files = [p.file(b"out %d" % i) for i in range(3)]
    p.call(":1.3", "/a", "", "Do", "hshh", files[0], "x" * 5000, files[1], files[0])
    p.signal("/a", "org.x.Y", "S", "s", "between")
    p.call(":1.3", "/a", "", "Do", "ah", [files[2]])
    for f in files:
        p.shut(f)
    bus.settle(p)
    assert [m.body for m in bus.calls] == [[0, "x" * 5000, 1, 0], ["between"], [[0]]] and [[os.pread(f, 99, 0) for f in m.files] for m in bus.calls] == [[b"out 0", b"out 1"], [], [b"out 2"]]
    assert p.counts()["files"] == before
    files = [p.file(b"") for _ in range(17)]
    refused("BadUse", p.call, ":1.3", "/a", "", "Do", "ah", files)
    refused("BadUse", p.call, ":1.3", "/a", "", "Do", "h", 900)                 # it isn't open
    for f in files:
        p.shut(f)
    p.call(":1.3", "/a", "", "Do", "h", file2 := p.file(b"never sent"))
    p.shut(file2)
    p.drop()
    assert p.files() == before - 1
    # CVE-2020-12049: messages with too many, too few, or that are none
    for wrong in range(5):
        opened(p)
        some = [file(b"x") for _ in range(16)]
        match wrong:
            case 0:     # more than one message can have
                bus.socket.setblocking(True)
                socket.send_fds(bus.socket, [b"l"], some + [file(b"y") for _ in range(4)])
            case 1:     # one that isn't there
                bus.write(dbus.message(SIGNAL, 5, "ah", [[0, 1]], path="/a", interface="a.b", member="C", sender=":1.3", fds=2), some[:1])
            case 2:
                bus.write(dbus.message(SIGNAL, 5, "u", [1], path="/a", interface="a.b", member="C", sender=":1.3", fds=16)[:-1] + b"\0", some)
                bus.write(b"xxxxxxxxxxxxxxxxxxxxxxxx", some[:3])
            case 3:     # in the middle of one, again and again
                for f in some:
                    bus.write(b"l" if f == some[0] else b"\1", [f, f, f])
            case 4:     # a value that names another
                bus.write(dbus.message(SIGNAL, 5, "h", [3], path="/a", interface="a.b", member="C", sender=":1.3", fds=3), some[:3])
        events = p.step() + p.step()
        assert kinds(events) == ["Disconnected"] and p.state()["reason"] in ("BadMessage", "LostDescriptors") and p.counts()["files"] == before - 1, (wrong, events, p.state())
        p.drop()
    # Whoever writes to somebody who is gone gets no signal
    opened(p)
    for _ in range(100):
        p.signal("/a", "org.x.Y", "S", "s", "x" * 1000)
    bus.socket.close()
    assert kinds(p.step(read=False)) == ["Disconnected"] and p.state()["reason"] == "Gone"
    p.end()
    for f in pipes:
        os.close(f)


# --- Signals, with a second opinion on who wants them
def quoted(rule: str) -> dict:
    """The keys of a rule, as the bus reads it"""
    out, at = {}, 0
    while at < len(rule):
        key, at = rule[at:rule.index("=", at)], rule.index("=", at) + 1
        value, inside = "", False
        while at < len(rule) and (inside or rule[at] != ","):
            if rule[at] == "'":
                inside = not inside
            elif rule[at] == "\\" and not inside and rule[at + 1:at + 2] == "'":
                value, at = value + "'", at + 1
            else:
                value += rule[at]
            at += 1
        out[key], at = value, at + 1
    return out


def signals(level: str) -> int:
    p = Player(program, level)
    opened(p)
    names = {"org.x.A": ":1.3", "org.x.B": ":1.4", "org.x.C": ""}
    bus.names = {k: v for k, v in names.items() if v}
    senders, paths, members, args = [*names, ":1.3", ":1.4", ":1.5", BUS], ["/", "/a", "/a/b", "/ab", "/a/b/c"], ["One", "Two"], ["x", "it's", "a,b='c'", "wörld", "back\\slash"]
    rules: dict[int, dict] = {}
    pick = lambda of: rng.choice(["", *of])
    delivered = 0
    for round in range(400 if level == "O2" else 60):
        for _ in range(rng.randint(0, 3)):
            if rules and rng.random() < 0.45:
                id = rng.choice(list(rules))
                p.unmatch(id)
                del rules[id]
            elif len(rules) < 60:
                r = dict(sender=pick(senders), path="", space="", interface=pick(["org.x.Y", "org.x.Z"]), member=pick(members), arg0=pick(args) if rng.random() < 0.3 else "")
                r[rng.choice(["path", "space"])] = pick(paths)
                rules[p.match(**r)] = r
        assert bus.settle(p) == []
        want = {tuple(sorted(({"type": "signal"} | {{"space": "path_namespace"}.get(k, k): v for k, v in r.items() if v}).items())) for r in rules.values()}
        have = [tuple(sorted(quoted(r).items())) for r in bus.rules if "NameOwnerChanged" not in r]
        assert len(have) == len(set(have)) and set(have) == want, (have, want)             # each once, and nothing that nobody wants
        if rng.random() < 0.3:
            name = rng.choice(list(names))
            names[name] = rng.choice(["", ":1.3", ":1.4", ":1.5"])
            bus.give(name, names[name])
        expected = []
        for i in range(rng.randint(1, 5)):
            sender, path, interface, member = rng.choice([":1.3", ":1.4", ":1.5", BUS]), rng.choice(paths), rng.choice(["org.x.Y", "org.x.Z"]), rng.choice(members)
            signature, values = rng.choice([("", []), ("s", [rng.choice(args)]), ("su", [rng.choice(args), 5]), ("u", [5]), ("o", ["/x"]), ("as", [["x"]])])
            bus.signal(sender, path, interface, member, signature, *values, to=rng.choice(["", ":1.7"]))
            for id, r in rules.items():
                fits = not r["sender"] or names.get(r["sender"], r["sender"]) == sender
                fits = fits and r["path"] in ("", path) and (not r["space"] or path == r["space"] or path.startswith(r["space"].rstrip("/") + "/"))
                fits = fits and r["interface"] in ("", interface) and r["member"] in ("", member) and (not r["arg0"] or signature[:1] == "s" and values[0] == r["arg0"])
                if fits:
                    expected.append((bus.serial, id))
        got = p.step()
        # Of one signal the order is that of the table
        assert sorted((e.m.serial, e.id) for e in got) == sorted(expected) and [e.m.serial for e in got] == sorted(e.m.serial for e in got) and all(e.kind == "Signal" for e in got), (got, expected, rules)
        delivered += len(got)
    for wrong in dict(sender="x"), dict(path="a"), dict(path="/a", space="/a"), dict(space="/a/"), dict(interface="x"), dict(member="a.b"), dict(arg0="x" * 1010):
        refused("BadUse", p.match, **wrong)
    # The bus has enough
    bus.stops = ["AddMatch"]
    id = p.match(member="Refused")
    bus.settle(p)
    bus.refuse(bus.asked[-1], E + "LimitsExceeded")
    assert [(e.kind, e.id) for e in p.step()] == [("MatchRefused", id)]
    bus.stops = []
    p.end()
    return delivered


def names(level: str) -> None:
    p = Player(program, level)
    opened(p)
    bus.names = {"org.x.A": ":1.3"}
    a, b = p.watch("org.x.A"), p.watch("org.x.B")
    got = bus.settle(p)
    assert [(e.kind, e.id, e.good) for e in got] == [("NameOwner", a, True), ("NameOwner", b, False)] and p.owner(a) == ":1.3" and p.owner(b) == ""
    bus.give("org.x.B", ":1.4")
    bus.give("org.x.A", "")
    assert [(e.kind, e.id, e.good) for e in p.step()] == [("NameOwner", b, True), ("NameOwner", a, False)] and p.owner(a) == "" and p.owner(b) == ":1.4"
    bus.signal(":1.9", BUS_PATH, BUS, "NameOwnerChanged", "sss", "org.x.B", ":1.4", ":1.9", to=":1.7")         # by somebody who isn't the bus
    bus.signal(BUS, BUS_PATH, BUS, "NameOwnerChanged", "ss", "org.x.B", ":1.4")
    assert p.step() == [] and p.owner(b) == ":1.4"
    c = p.request("org.mpris.MediaPlayer2.test", 4)
    got = bus.settle(p)
    assert [(e.kind, e.id, e.part) for e in got] == [("Reply", c, ""), ("NameAcquired", 0, "org.mpris.MediaPlayer2.test")] and got[0].m.body == [1] and bus.asked[-1].body == ["org.mpris.MediaPlayer2.test", 4]
    c = p.give_back("org.mpris.MediaPlayer2.test")
    assert [(e.kind, e.id, e.part) for e in bus.settle(p)] == [("Reply", c, ""), ("NameLost", 0, "org.mpris.MediaPlayer2.test")]
    p.end()


# --- Being called
PLAYER = "m Play||\nm Seek|offset:x|\nm Add|uri:s,after:o|id:u\ns Seeked|position:x\np Volume|d|readwrite\np Status|s|read\np Secret|s|write"
OTHER = "m Play|now:b|\nm Quit||\np Name|s|read"


def objects(level: str) -> None:
    p = Player(program, level)
    opened(p)
    plain, tree, known = p.register("/org/x/Plain"), p.register("/org/a11y/atspi", True), p.register("/org/mpris/MediaPlayer2")
    p.interface(known, "org.mpris.Player", PLAYER)
    p.interface(known, "org.mpris.Root", OTHER)
    refused("BadUse", p.register, "/org/x/Plain")
    refused("BadUse", p.register, "org")
    refused("BadUse", p.interface, known, "nodots", "")

    def ask(path: str, interface: str, member: str, signature: str = "", *values, flags: int = 0) -> tuple:
        """What the program is told, and what the caller hears"""
        serial = bus.send(CALL, signature, list(values), sender=":1.3", path=path, interface=interface, member=member, flags=flags)
        events = bus.settle(p)
        assert all(m.reply_serial == serial and m.destination == ":1.3" and m.flags == 1 for m in bus.calls)
        return events, [m.error_name.removeprefix(E) or m.body for m in bus.calls]

    # Those that answer everything themselves
    for path, id in (("/org/x/Plain", plain), ("/org/a11y/atspi", tree), ("/org/a11y/atspi/accessible/root", tree)):
        (e,), said = ask(path, "org.x.Y", "Do", "su", "x", 5)
        assert (e.kind, e.id, e.place, e.m.body, said) == ("MethodCall", id, -1, ["x", 5], [])
        p.answer(e.call, "s", "done")
        bus.settle(p)
        assert [m.body for m in bus.calls] == [["done"]]
        refused("BadUse", p.answer, e.call)                                     # once is enough
    (e,), _ = ask("/org/x/Plain", "", "Do")
    p.refuse(e.call, "org.x.No", "not today")
    bus.settle(p)
    assert [(m.error_name, m.body) for m in bus.calls] == [("org.x.No", ["not today"])]
    (e,), _ = ask("/org/x/Plain", "org.x.Y", "Do", flags=1)                      # whoever doesn't want to know isn't told
    assert e.call == 0
    p.answer(e.call)
    assert bus.settle(p) == [] and bus.calls == []
    # Those that are nowhere
    for path in "/", "/org/x/Plain/below", "/org/x/Plai", "/org/a11y/atsp", "/org/a11y/atspix", "/org/mpris/MediaPlayer2/x":
        said = ask(path, "org.x.Y", "Do")
        assert said == ([], ["UnknownObject"]), (path, said)
        assert ask(path, "org.x.Y", "Do", flags=1) == ([], [])
    # What everybody has
    machine = next((open(f).read().strip() for f in ("/etc/machine-id", "/var/lib/dbus/machine-id") if os.path.exists(f)), "")
    for path in "/", "/org/x/Plain", "/org/mpris/MediaPlayer2":
        assert ask(path, "org.freedesktop.DBus.Peer", "Ping") == ([], [[]])
        assert ask(path, "org.freedesktop.DBus.Peer", "GetMachineId") == ([], [[machine]] if machine else ["Failed"])
        assert ask(path, "org.freedesktop.DBus.Peer", "Pong") == ([], ["UnknownMethod"]) and ask(path, "org.freedesktop.DBus.Peer", "Ping", "s", "x") == ([], ["InvalidArgs"])
    # One that says what it can do
    MP, I, PROPS = "/org/mpris/MediaPlayer2", "org.mpris.Player", "org.freedesktop.DBus.Properties"
    for interface, member, signature, values, place in ((I, "Play", "", (), 0), ("", "Play", "", (), 0), (I, "Seek", "x", (5,), 0), (I, "Add", "so", ("a", "/b"), 0), ("org.mpris.Root", "Play", "b", (True,), 1), ("", "Quit", "", (), 1)):
        (e,), said = ask(MP, interface, member, signature, *values)
        assert (e.kind, e.id, e.place, said, e.m.body) == ("MethodCall", known, place, [], list(values))
        p.answer(e.call)
        bus.settle(p)
    for interface, member, signature, values, why in (("org.x.Y", "Play", "", (), "UnknownInterface"), (I, "Quit", "", (), "UnknownMethod"), ("", "Nothing", "", (), "UnknownMethod"), (I, "Seek", "", (), "InvalidArgs"),
                                                      (I, "Seek", "t", (5,), "InvalidArgs"), (I, "Play", "x", (5,), "InvalidArgs"), (I, "Add", "s", ("a",), "InvalidArgs"), (I, "Seeked", "", (), "UnknownMethod"),
                                                      (I, "Volume", "", (), "UnknownMethod"), (PROPS, "Get", "s", (I,), "InvalidArgs"), (PROPS, "Take", "", (), "UnknownMethod"), (PROPS, "Get", "ss", (I, "Name"), "UnknownProperty"),
                                                      (PROPS, "Get", "ss", ("org.x.Y", "Volume"), "UnknownInterface"), (PROPS, "Get", "ss", ("", "Nothing"), "UnknownProperty"), (PROPS, "Get", "ss", (I, "Secret"), "AccessDenied"),
                                                      (PROPS, "Set", "ssv", (I, "Status", Variant("s", "x")), "PropertyReadOnly"), (PROPS, "Set", "ssv", (I, "Volume", Variant("s", "x")), "InvalidArgs"),
                                                      (PROPS, "Set", "ssv", (I, "Volume", Variant("(d)", (0.5,))), "InvalidArgs"), (PROPS, "GetAll", "s", ("org.x.Y",), "UnknownInterface")):
        assert ask(MP, interface, member, signature, *values) == ([], [why]), (interface, member, signature, values, ask(MP, interface, member, signature, *values))
    for member, signature, values, kind, part, place in (("Get", "ss", (I, "Volume"), "PropertyGet", "Volume", 0), ("Get", "ss", ("", "Name"), "PropertyGet", "Name", 1), ("Set", "ssv", (I, "Volume", Variant("d", 0.5)), "PropertySet", "Volume", 0),
                                                         ("Set", "ssv", (I, "Secret", Variant("s", "x")), "PropertySet", "Secret", 0), ("GetAll", "s", ("org.mpris.Root",), "PropertyGetAll", "", 1), ("GetAll", "s", ("",), "PropertyGetAll", "", 0)):
        got, said = ask(MP, PROPS, member, signature, *values)
        if values == ("",):
            assert said == ["UnknownInterface"]
            continue
        e, = got
        assert (e.kind, e.id, e.part, e.place, said) == (kind, known, part, place, []), e
        if member == "Set":
            assert dbus.Reader(e.raw, False, e.value_at, len(e.raw)).get("v") == values[2]
        p.answer(e.call)
        bus.settle(p)
    # Looking around
    import xml.etree.ElementTree as xml
    look = lambda path: xml.fromstring(ask(path, "org.freedesktop.DBus.Introspectable", "Introspect")[1][0][0].split("\n", 2)[2])
    children = lambda path: [n.get("name") for n in look(path).findall("node")]
    assert children("/") == ["org"] and sorted(children("/org")) == ["a11y", "mpris", "x"] and children("/org/x") == ["Plain"] and children(MP) == []
    faces = {i.get("name"): i for i in look(MP).findall("interface")}
    assert list(faces) == ["org.freedesktop.DBus.Peer", "org.freedesktop.DBus.Introspectable", PROPS, I, "org.mpris.Root"]
    assert [(m.get("name"), [(a.get("name"), a.get("type"), a.get("direction")) for a in m]) for m in faces[I].findall("method")] == [("Play", []), ("Seek", [("offset", "x", "in")]), ("Add", [("uri", "s", "in"), ("after", "o", "in"), ("id", "u", "out")])]
    assert [(q.get("name"), q.get("type"), q.get("access")) for q in faces[I].findall("property")] == [("Volume", "d", "readwrite"), ("Status", "s", "read"), ("Secret", "s", "write")]
    # Gone
    p.unregister(known)
    p.unregister(known)
    assert ask(MP, I, "Play") == ([], ["UnknownObject"]) and sorted(children("/org")) == ["a11y", "x"]
    again = p.register(MP)
    p.interface(again, "org.x.New", "m Do||")
    assert ask(MP, "", "Do")[0][0].place == 0 and ask(MP, "", "Quit")[1] == ["UnknownMethod"] and p.counts()["refused_calls"] > 20
    # Too many who wait, and somebody who only asks
    got, no = [], 0
    for _ in range(11):
        for _ in range(100):
            bus.send(CALL, sender=":1.3", path="/org/x/Plain", interface="org.x.Y", member="Do")
        got += bus.settle(p)
        no += sum(m.error_name == E + "LimitsExceeded" for m in bus.calls)
    assert len(got) + no == 1100 and 1000 < len(got) < 1100, (len(got), no)
    p.end()


# --- The same bytes in other pieces, and damaged ones
def recorded() -> list[bytes]:
    """What a bus says to somebody who listens, calls and is called"""
    n = itertools.count(3)
    m = lambda type, signature="", values=[], sender=":1.3", **f: dbus.message(type, next(n), signature, values, sender=sender, destination=":1.7", **f)
    return [m(SIGNAL, "sa{sv}", ["x", {"k": Variant("(ii)", (1, 2))}], path="/a", interface="org.x.Y", member="S"), m(RETURN, "as", [["a", "b"]], reply_serial=3), m(CALL, "u", [5], path="/org/x/Plain", interface="org.x.Y", member="Do"),
            m(SIGNAL, "sss", ["org.x.A", "", ":1.3"], sender=BUS, path=BUS_PATH, interface=BUS, member="NameOwnerChanged"), m(ERROR, "s", ["no"], error_name="org.x.No", reply_serial=4), m(CALL, path="/", interface="org.freedesktop.DBus.Peer", member="Ping"),
            m(SIGNAL, "ayv", [[1, 2, 3], Variant("d", 0.5)], path="/a/b", interface="org.x.Z", member="T")]


def listening(p: Player) -> None:
    bus.names = {}
    opened(p)
    p.match()
    p.register("/org/x/Plain")
    bus.settle(p)
    p.call(":1.3", "/a", "", "Do")
    p.call(":1.3", "/a", "", "Do")
    bus.settle(p)
    p.match(sender="org.x.A")
    bus.settle(p)


def pieces(level: str) -> tuple[int, int]:
    p = Player(program, level)
    data = b"".join(recorded())

    def play(parts: list[bytes]) -> list:
        listening(p)
        got = []
        for part in parts:
            if part:
                bus.write(part)
            got += p.step()
        return [(e.kind, e.id, e.good, repr(e.m)) for e in got]

    reference = play([data])
    assert [r[0] for r in reference] == ["Signal", "Reply", "MethodCall", "Signal", "Reply", "Signal", "Signal"], reference
    p.drop()
    cuts = range(1, len(data)) if level == "O2" else range(1, len(data), 17)
    for cut in cuts:
        assert play([data[:cut], data[cut:]]) == reference, cut
        p.drop()
    assert play([data[i:i + 1] for i in range(len(data))]) == reference
    p.drop()
    # Damaged: it ends well, and says why
    files = p.files()
    n = 4000 if level == "O2" else 500
    ended = 0
    for i in range(n):
        d = bytearray(data)
        for _ in range(rng.choice([1, 1, 2, 5])):
            k = rng.randrange(len(d))
            match rng.randrange(4):
                case 0: d[k] = rng.randrange(256)
                case 1: d[k] ^= 1 << rng.randrange(8)
                case 2: del d[k:k + rng.randint(1, 9)]
                case 3: d[k:k] = rng.randbytes(rng.randint(1, 9))
        listening(p)
        try:
            bus.write(bytes(d))
        except (BrokenPipeError, ConnectionResetError):
            pass
        events = p.step() + p.step() + p.tick(30 * SECOND)
        s = p.state()
        ended += s["state"] == "Closed"
        assert s["state"] == "Open" or s["reason"] == "BadMessage" and s["fault"] != "None" and events[-1].kind == "Disconnected", (s, bytes(d).hex())
        p.drop()
        assert p.files() == files, bytes(d).hex()
    p.end()
    return len(cuts), ended


def lines(level: str) -> int:
    """Damaged lines while being let in"""
    p = Player(program, level)
    files = p.files()
    n = 1500 if level == "O2" else 300
    through = 0
    for _ in range(n):
        d = bytearray(b"OK " + bus.GUID.encode() + b"\r\n" + b"AGREE_UNIX_FD\r\n")
        for _ in range(rng.choice([0, 1, 1, 2, 4])):
            k = rng.randrange(len(d))
            match rng.randrange(3):
                case 0: d[k] = rng.choice([13, 10, 0, 32, 255, rng.randrange(256)])
                case 1: del d[k]
                case 2: d[k:k] = rng.choice([b"\r\n", b"REJECTED\r\n", b"DATA\r\n", b"\n", b" ", b"OK "])
        p.open(bus.address)
        bus.accept()
        p.step()
        cut = rng.randrange(len(d) + 1)
        for part in bytes(d[:cut]), bytes(d[cut:]):
            if part:
                try:
                    bus.write(part)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            p.step()
        s = p.state()
        assert s["state"] in ("Handshake", "Greeting") or s["reason"] in ("BadHandshake", "Rejected"), (s, bytes(d))
        through += s["state"] == "Greeting"
        p.drop()
        assert p.files() == files
    p.end()
    return through


PARTS = addresses, handshakes, answers, limits, descriptors, signals, names, objects, pieces, lines


def part(job: tuple[str, str]):
    global bus, rng
    bus, rng = Bus(), random.Random(9)
    try:
        return globals()[job[0]](job[1])
    finally:
        bus.close()


if __name__ == "__main__":
    jobs = [(f.__name__, level) for f in PARTS for level in suite.LEVELS]
    if len(sys.argv) > 1:               # some of them, for whoever looks for a fault
        for job in jobs:
            if job[0] in sys.argv[1:]:
                print(*job, part(job))
        sys.exit()
    done = dict(zip(jobs, suite.spread(part, jobs)))
    good, delivered, (cuts, ended), through = (done[name, "O2"] for name in ("addresses", "signals", "pieces", "lines"))
    # No clock, no waiting, and nothing of C's
    source = "".join(f.read_text() for f in (suite.ROOT / "src").rglob("*.npk"))
    for word in "mono_now", "suspend_until", "suspend_io", "io_watch", "timerfd", "clock_gettime", "epoll_wait", "nanosleep", "extern":
        assert not re.search(rf"\b{word}\b", source), word
    program.no_floats()
    print(f"WP-09 PASS: 20000 lists of addresses, {good} of them with one; {through} of 1500 damaged talks let somebody in; {delivered} signals for whom they are; {cuts} ways to cut a stream in two; {ended} of 4000 damaged streams end the connection and none the program")

"""The connection on a real bus: a dbus-daemon of its own, somebody else in Python, a service that the bus has to start, and the tools gdbus, busctl and dbus-send looking at an object of ours."""

import os
import shutil
import subprocess
import sys
import time

import suite
import dbus
import peer
from dbus import CALL, ERROR, RETURN, Variant
from player import *

SERVICE = """import sys
sys.path.insert(0, {tests!r})
import dbus, peer
p = peer.Peer({address!r})
p.bus("RequestName", "su", "org.npkbus.Started", 4)
m = p.wait(lambda m: m.member == "Do")
p.answer(m, "s", "started for " + m.body[0])
p.wait(lambda m: m.member == "Leave")
"""


def on_a_real_bus(level: str) -> str:
    daemon = peer.Daemon()
    try:
        return talk(level, daemon)
    finally:
        daemon.close()


def talk(level: str, daemon: peer.Daemon) -> str:
    folder = daemon.folder / "services"
    folder.mkdir()
    (daemon.folder / "service.py").write_text(SERVICE.format(tests=str(suite.ROOT / "tests"), address=daemon.address))
    (folder / "org.npkbus.Started.service").write_text(f"[D-BUS Service]\nName=org.npkbus.Started\nExec={sys.executable} -B {daemon.folder / 'service.py'}\n")
    (daemon.folder / "bus.conf").write_text((daemon.folder / "bus.conf").read_text().replace("</busconfig>", f"<servicedir>{folder}</servicedir></busconfig>"))
    other = peer.Peer(daemon.address)
    other.bus("ReloadConfig")
    p = Player(program, level)

    def until(enough, serve=None) -> list[Event]:
        """Events, until there are enough of them"""
        got, end = [], time.monotonic() + 20
        while not enough(got):
            assert time.monotonic() < end, (got, p.state())
            p.now = time.monotonic_ns()
            got += p.step()
            if serve:
                serve()
            time.sleep(0.0005)
        return got

    one = lambda kind: lambda got: any(e.kind == kind for e in got)
    p.now = time.monotonic_ns()
    p.open(daemon.address)
    assert [e.kind for e in until(one("Connected"))] == ["Connected"] and p.name().startswith(":1.") and p.state()["takes_files"] == 1
    c = p.call(BUS, BUS_PATH, BUS, "GetId")
    e, = until(one("Reply"))
    assert e.id == c and e.m.body == other.bus("GetId")
    # Calls both ways, with descriptors
    file = p.file(b"from Nitpick")
    c = p.call(other.name, "/a", "org.x.Y", "Do", "sha{sv}", "hello", file, {"k": Variant("ai", [1, 2, 3])})
    p.shut(file)
    p.step()
    m = other.wait(lambda m: m.member == "Do")
    assert m.sender == p.name() and m.body == ["hello", 0, {"k": Variant("ai", [1, 2, 3])}] and os.pread(m.files[0], 99, 0) == b"from Nitpick"
    os.close(m.files[0])
    f = os.memfd_create("x")
    os.write(f, b"from Python")
    other.answer(m, "h", 0, files=[f])
    os.close(f)
    e, = until(one("Reply"))
    assert e.id == c and e.files == [(True, b"from Python")]
    known = p.register("/org/npkbus/Object")
    p.interface(known, "org.npkbus.Test", "m Double|n:i|twice:i\nm File||f:h\ns Changed|to:i\np Speed|d|readwrite\np Name|s|read")
    p.interface(known, "org.npkbus.Other", "m Nothing||")
    c = p.request("org.npkbus.Test", 4)
    got = until(lambda got: len(got) >= 2)
    assert sorted(e.kind for e in got) == ["NameAcquired", "Reply"] and other.bus("GetNameOwner", "s", "org.npkbus.Test") == [p.name()]

    def serve(command: list[str], act) -> str:
        """What a tool prints that calls us"""
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=os.environ | {"DBUS_SESSION_BUS_ADDRESS": daemon.address, "LC_ALL": "C"})
        end = time.monotonic() + 20
        while process.poll() is None:
            assert time.monotonic() < end, command
            for e in p.step():
                act(e)
            time.sleep(0.0005)
        said = process.stdout.read()
        process.stdout.close()
        assert process.returncode == 0, (command, said)
        return said

    speed = [1.5]

    def act(e: Event) -> None:
        match e.kind, e.m.member if e.m else "", e.part:
            case "MethodCall", "Double", _:
                p.answer(e.call, "i", 2 * e.m.body[0])
            case "PropertyGet", _, "Speed":
                p.answer(e.call, "v", Variant("d", speed[0]))
            case "PropertyGet", _, "Name":
                p.answer(e.call, "v", Variant("s", "me"))
            case "PropertySet", _, "Speed":
                speed[0] = dbus.Reader(e.raw, False, e.value_at, len(e.raw)).get("v").value
                p.answer(e.call)
            case "PropertyGetAll", _, _:
                p.answer(e.call, "a{sv}", {"Speed": Variant("d", speed[0]), "Name": Variant("s", "me")} if e.place == 0 else {})
    tools = []
    at = ["org.npkbus.Test", "/org/npkbus/Object"]
    if shutil.which("gdbus"):
        tools.append("gdbus")
        g = lambda *a: serve(["gdbus", a[0], "--session", "--dest", at[0], "--object-path", at[1], *a[1:]], act)
        assert g("call", "--method", "org.npkbus.Test.Double", "21") == "(42,)\n"
        assert g("call", "--method", "org.freedesktop.DBus.Properties.Get", "org.npkbus.Test", "Speed") == "(<1.5>,)\n"
        g("call", "--method", "org.freedesktop.DBus.Properties.Set", "org.npkbus.Test", "Speed", "<2.5>")
        assert speed == [2.5]
        seen = g("introspect")
        for line in "interface org.npkbus.Test {", "Double(in  i n,", "out i twice);", "File(out h f);", "Changed(i to);", "readwrite d Speed = 2.5;", "readonly s Name = 'me';", "interface org.npkbus.Other {":
            assert line in seen, (line, seen)
    if shutil.which("busctl"):
        tools.append("busctl")
        b = lambda verb, *a: serve(["busctl", f"--address={daemon.address}", verb, *at, *a], act)
        assert b("call", "org.npkbus.Test", "Double", "i", "4") == "i 8\n" and b("get-property", "org.npkbus.Test", "Name") == 's "me"\n'
        b("set-property", "org.npkbus.Test", "Speed", "d", "0.25")
        seen = b("introspect")
        assert speed == [0.25] and "org.npkbus.Test" in seen and ".Double" in seen and ".Speed" in seen and "emits-change writable" in seen, seen
        assert "/org/npkbus/Object" in serve(["busctl", f"--address={daemon.address}", "tree", at[0]], act)
    if shutil.which("dbus-send"):
        tools.append("dbus-send")
        assert "int32 -14" in serve(["dbus-send", "--session", "--print-reply", f"--dest={at[0]}", at[1], "org.npkbus.Test.Double", "int32:-7"], act)
        assert "string" in serve(["dbus-send", "--session", "--print-reply", f"--dest={at[0]}", "/", "org.freedesktop.DBus.Peer.GetMachineId"], act) or not os.path.exists("/etc/machine-id")
    # Signals: ours to others, theirs to us, and only those that we asked for
    other.bus("AddMatch", "s", "type='signal',interface='org.npkbus.Test'")
    p.signal("/org/npkbus/Object", "org.npkbus.Test", "Changed", "i", 5)
    p.step()
    assert other.wait(lambda m: m.member == "Changed").body == [5]
    ids = p.match(sender="org.npkbus.Peer", interface="org.x.Y", arg0="it's, a='test'"), p.match(interface="org.x.Y", space="/b")
    c = p.call(BUS, BUS_PATH, BUS, "GetId")                 # when that is answered, the bus knows the rules
    until(one("Reply"))
    other.bus("RequestName", "su", "org.npkbus.Peer", 4)
    for path, text in ("/a", "it's, a='test'"), ("/a", "x"), ("/b/c", "it's, a='test'"), ("/c", "y"), ("/b", "z"):
        other.signal(path, "org.x.Y", "S", "s", text)
    got = until(lambda got: len(got) >= 4)
    assert sorted((e.m.path, e.m.body[0], ids.index(e.id)) for e in got) == [("/a", "it's, a='test'", 0), ("/b", "z", 1), ("/b/c", "it's, a='test'", 0), ("/b/c", "it's, a='test'", 1)] and p.counts()["unwanted_signals"] == 0, got
    # A service that isn't there until it is called, and that goes
    c = p.call("org.npkbus.Started", "/", "org.x.Y", "Do", "s", "me")
    e, = until(one("Reply"))
    assert e.id == c and e.good and e.m.body == ["started for me"] and p.counts()["refused_replies"] == 0, e
    w = p.watch("org.npkbus.Started")
    c = p.call("org.npkbus.Started", "/", "org.x.Y", "Leave")
    got = until(lambda got: len(got) >= 2)
    assert {e.kind for e in got} == {"NameOwner", "Reply"} and [e.m.error_name for e in got if e.kind == "Reply"] == ["org.freedesktop.DBus.Error.NoReply"] and p.owner(w) == "", got
    c = p.call("org.nobody.Knows", "/", "org.x.Y", "Do")
    e, = until(one("Reply"))
    assert e.m.error_name == "org.freedesktop.DBus.Error.ServiceUnknown"
    # Much at once
    n = 5000
    sent, back = 0, []
    while len(back) < n:
        while sent < n and sent - len(back) < 200:
            p.call(BUS, BUS_PATH, BUS, "NameHasOwner", "s", "org.x.N%d" % sent if sent % 2 else "org.npkbus.Test")
            sent += 1
        back += p.step()
    assert [e.m.body[0] for e in back] == [i % 2 == 0 for i in range(n)]
    other.close()
    daemon.process.kill()
    got = until(one("Disconnected"))
    assert got[-1].kind == "Disconnected" and p.state()["reason"] == "Gone"
    p.drop()
    p.end()
    return ", ".join(tools)


if __name__ == "__main__":
    if not peer.has_daemon():
        sys.exit("WP-10 needs dbus-daemon (package dbus)")
    program = suite.Program(suite.ROOT / "tests/wp09_player.npk")
    tools = on_a_real_bus(sys.argv[1]) if len(sys.argv) > 1 else suite.spread(on_a_real_bus, list(suite.LEVELS), 2)[1]
    print(f"WP-10 PASS: on a dbus-daemon of its own, with calls and descriptors both ways, signals, a service that the bus starts, 5000 calls at once, and an object that {tools} look at")

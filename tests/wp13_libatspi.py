"""WP-BUS-13 with the real ones: a bus of our own with at-spi2-core's launcher and registry on it, and libatspi, through which Orca sees the world, as the one who asks. Without at-spi2-core there is nothing to do."""

from dataclasses import replace
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import time

import suite
import dbus
import peer
from desktop import *
from wp12_atspi import sample

LAUNCHER = next((p for p in ("/usr/libexec/at-spi-bus-launcher", "/usr/lib/at-spi2-core/at-spi-bus-launcher", "/usr/lib/at-spi-bus-launcher") if os.path.exists(p)), None)
PYTHON = "/usr/bin/python3"


def is_there() -> bool:
    return LAUNCHER is not None and peer.has_daemon() and subprocess.run([PYTHON, "-c", "import gi; gi.require_version('Atspi', '2.0')"], stderr=subprocess.DEVNULL).returncode == 0


class Room:
    """A session bus and a folder for sockets of our own, with nothing of the real session in it"""

    def __init__(self, *flags: str):
        self.daemon = peer.Daemon()
        run, home = self.daemon.folder / "run", self.daemon.folder / "home"
        run.mkdir(mode=0o700), home.mkdir()
        self.env = {"PATH": os.environ["PATH"], "DBUS_SESSION_BUS_ADDRESS": self.daemon.address, "XDG_RUNTIME_DIR": str(run), "HOME": str(home), "GSETTINGS_BACKEND": "memory", "XDG_DATA_DIRS": "/usr/share", "LC_ALL": "C.UTF-8"}
        self.launcher = subprocess.Popen([LAUNCHER, "--launch-immediately", *flags], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.other = peer.Peer(self.daemon.address)
        end = time.monotonic() + 20
        while self.other.bus("NameHasOwner", "s", "org.a11y.Bus") != [True]:
            assert time.monotonic() < end
            time.sleep(0.02)

    def close(self) -> None:
        # Whoever has this folder in its environment was started for this room, and nobody else of this user has
        def ours() -> list[int]:
            found = []
            for p in Path("/proc").glob("[0-9]*/environ"):
                try:
                    if f"XDG_RUNTIME_DIR={self.env['XDG_RUNTIME_DIR']}\0".encode() in p.read_bytes() and int(p.parent.name) not in (os.getpid(), self.launcher.pid):
                        found.append(int(p.parent.name))
                except OSError:
                    pass
            return found
        self.launcher.terminate()
        self.launcher.wait()
        end = time.monotonic() + 10
        while (left := ours()) and time.monotonic() < end:
            for pid in left:
                try:
                    os.kill(pid, 15)
                except ProcessLookupError:
                    pass
            time.sleep(0.05)
        self.other.close()
        self.daemon.close()


def with_libatspi(level: str) -> int:
    room = Room("--a11y=0", "--screen-reader=0")
    try:
        return talk(level, room)
    finally:
        room.close()


def talk(level: str, room: Room) -> int:
    desk = Desk(program, level, room.daemon.address, env=room.env)
    client = subprocess.Popen([PYTHON, "-B", "-W", "ignore", suite.ROOT / "tests/atspi_client.py"], env=room.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    news: list[News] = []

    def go(until, seconds: float = 20):
        """Both sides go on until this is something"""
        end = time.monotonic() + seconds
        while True:
            desk.now = time.monotonic_ns()
            some = desk.step()
            if desk.state()["deadline"] <= desk.now:
                some += desk.tick()
            news.extend(n for n in some if n.news.startswith("A11y"))
            if (x := until()):
                return x
            assert time.monotonic() < end, (desk.state(), news)
            time.sleep(0.0005)

    def ask(*what):
        client.stdin.write(json.dumps(what) + "\n")
        client.stdin.flush()
        go(lambda: select.select([client.stdout], [], [], 0)[0])
        return json.loads(client.stdout.readline())

    client.stdout.readline()
    desk.now = time.monotonic_ns()
    desk.start()
    end = time.monotonic() + 0.3
    go(lambda: time.monotonic() > end)
    assert desk.state()["phase"] == "Dormant" and ask("tree") is None
    room.other.call("org.a11y.Bus", "/org/a11y/bus", PROPERTIES, "Set", "ssv", "org.a11y.Status", "IsEnabled", Variant("b", True))
    go(lambda: news)
    assert [n.news for n in news] == ["A11yActivated"]
    t = sample()
    for n in t.values():            # a name for each, to find it by
        n.name = n.name or f"node {n.id}"
    desk.publish(list(t.values()), whole=True, focus=3, windows=[(1, 2)])
    go(lambda: desk.state()["phase"] == "Active")
    t[1].states.add("active"), t[3].states.add("focused")

    def same(seen: dict, id: int, parent: str) -> int:
        n = t[id]
        want = {"name": n.name, "role": n.role, "description": n.description, "states": sorted(n.states), "faces": sorted(f.removeprefix(A) for f in n.faces()), "attributes": dict(n.attributes), "id": n.identifier, "box": list(n.bounds), "parent": parent}
        assert {k: seen[k] for k in want} == want, (id, seen, want)
        if n.can & TEXT:
            assert seen["text"] == [len(n.text), n.text, n.caret, "zweite Zeile äöü\n", 11, 28]
        if n.can & ACTION:
            assert seen["actions"] == [list(a) for a in n.actions]
        if n.can & VALUE:
            assert seen["value"] == [v / 10**6 for v in n.value[:4]]
        if n.can & SELECT:
            assert seen["selected"] == [t[c].name for c in n.children if "selected" in t[c].states]
        if n.can & TABLE:
            assert seen["table"] == [1000, 2, "17 KB", "Size"]
        assert len(seen["children"]) == len(n.children)
        return 1 + sum(same(c, k, n.name) for c, k in zip(seen["children"], n.children))

    seen = ask("tree")
    assert (seen["name"], seen["role"], seen["parent"]) == ("Tested", "application", "main") and [c["name"] for c in seen["children"]] == ["Main", "Question"], seen
    count = same(seen["children"][0], 1, "Tested") + same(seen["children"][1], 30, "Tested")
    about = ask("toolkit")
    assert count == len(t) and about[:3] == ["npkgui", "0.9", "2.1"], (count, about)
    # What is asked for arrives
    news.clear()
    editor = t[3]
    for question, request in ((("do", "Open", 0), ("DoAction", 2, 0, 0, b"")), (("focus", "Open"), ("GrabFocus", 2, 0, 0, b"")), (("caret", "Editor", 24), ("SetCaret", 3, 24, 0, b"")), (("insert", "Editor", 25, "ß!"), ("InsertText", 3, 26, 0, "ß!".encode())),
                              (("value", "Volume", 0.1), ("SetValue", 4, 100000, 0, b"")), (("select", "Files", 2), ("SelectChild", 5, 10, 0, b""))):
        assert ask(*question) is True, question
        n = go(lambda: news)[0]
        assert (n.request, n.id, n.a, n.b, n.text) == request, n
        news.clear()
    # And what changes is heard
    for event in "object:", "window:":
        ask("listen", event)

    def change(*nodes, focus=3, **more) -> list:
        for n in nodes:
            t[n.id] = n
        desk.publish(list(nodes), focus=focus, **more)
        got, end = [], time.monotonic() + 20
        quiet = 0
        while quiet < 3:
            new = ask("heard")
            got += new
            quiet = 0 if new or not got else quiet + 1
            assert time.monotonic() < end
        return got

    ask("heard")
    assert change(replace(t[2], name="Close")) == [["object:property-change:accessible-name", 0, 0, "Close", "Close"]]
    assert change(focus=2) == [["object:state-changed:focused", 0, 0, 0, "Editor"], ["object:state-changed:focused", 1, 0, 0, "Close"]]
    assert change(replace(editor, text=editor.text + "ü!", caret=len(editor.text) + 2, selected=(0, 0)), focus=2) == [["object:text-changed:insert", 37, 2, "ü!", "Editor"], ["object:text-selection-changed", 0, 0, "", "Editor"], ["object:text-caret-moved", 39, 0, 0, "Editor"]]
    got = change(replace(t[5], children=[8, 40, 9, 10]), Node(40, 5, "list item", "between", []), focus=2)
    assert got == [["object:children-changed:add", 1, 0, "between", "Files"]], got
    assert change(focus=31, windows=[(30, 2)])[-3:] == [["window:activate", 0, 0, "Question", "Question"], ["object:state-changed:focused", 0, 0, 0, "Close"], ["object:state-changed:focused", 1, 0, 0, "Yes"]]
    assert change(say=[(2, "Saved", True)], focus=31) == [["object:announcement", 2, 0, "Saved", "Close"]]
    got = change(removed=[40], focus=31)
    # libatspi itself says of whoever is gone that they are
    assert [g[:3] for g in got if g[0] != "object:state-changed:defunct"] == [["object:children-changed:remove", 1, 0]] and len(got) > 1, got
    t[5].children.remove(40)
    t[1].states.discard("active"), t[3].states.discard("focused"), t[30].states.add("active"), t[31].states.add("focused")
    seen = ask("tree")
    assert [c["name"] for c in seen["children"][0]["children"][3]["children"]] == ["file 0", "file 1", "file 2"] and seen["children"][0]["children"][0]["name"] == "Close" and seen["children"][1]["children"][0]["states"] == sorted(t[31].states)
    # Nobody needs it any more
    news.clear()
    room.other.call("org.a11y.Bus", "/org/a11y/bus", PROPERTIES, "Set", "ssv", "org.a11y.Status", "IsEnabled", Variant("b", False))
    go(lambda: news)
    assert [n.news for n in news] == ["A11yDeactivated"] and ask("tree") is None
    client.stdin.close()
    client.wait(20)
    client.stdout.close()
    desk.stop()
    desk.end()
    return count


if __name__ == "__main__":
    if not is_there():
        print("WP-13 SKIPPED: at-spi2-core, or its bindings for Python (at-spi2-core, gir1.2-atspi-2.0, python3-gi)")
        sys.exit()
    program = suite.Program(suite.ROOT / "tests/wp12_desktop.npk")
    count = with_libatspi(sys.argv[1]) if len(sys.argv) > 1 else suite.spread(with_libatspi, list(suite.LEVELS), 2)[1]
    print(f"WP-13 PASS: libatspi sees the same {count} things as the application tells of, with all that they are and can do, asks for 6 things to be done, and hears what changes")

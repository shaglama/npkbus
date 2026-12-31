"""The services with the real ones, where they are installed: xdg-desktop-portal with its GTK dialogs on a virtual screen, and IBus. On a bus and in a folder of their own: nothing of the real session sees any of it."""

import os
import shutil
import subprocess
import sys
import time

import suite
import dbus
import peer
from dbus import RETURN, SIGNAL, Variant
from desktop import *
from wp13_libatspi import Room

find = lambda *paths: next((p for p in paths if os.path.exists(p)), None)
PORTAL = find("/usr/libexec/xdg-desktop-portal", "/usr/lib/xdg-desktop-portal")
GTK = find("/usr/libexec/xdg-desktop-portal-gtk", "/usr/lib/xdg-desktop-portal-gtk")
STORE = find("/usr/libexec/xdg-permission-store", "/usr/lib/xdg-permission-store")
IBUS = find("/usr/libexec/ibus-portal", "/usr/lib/ibus/ibus-portal", "/usr/lib/ibus-portal")


class Screen(Room):
    """A room with a virtual screen, and programs that are started in it"""

    def __init__(self, number: int):
        super().__init__("--a11y=0", "--screen-reader=0")
        self.number = number
        self.env |= {"DISPLAY": f":{number}", "XDG_CURRENT_DESKTOP": "npkbus", "GDK_BACKEND": "x11"}
        config = self.daemon.folder / "home/.config/xdg-desktop-portal"
        config.mkdir(parents=True)
        (config / "portals.conf").write_text("[preferred]\ndefault=gtk\n")
        self.started = [subprocess.Popen(["Xvfb", f":{number}", "-screen", "0", "800x600x24", "-nolisten", "tcp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        end = time.monotonic() + 10
        while not os.path.exists(f"/tmp/.X11-unix/X{number}"):
            assert time.monotonic() < end
            time.sleep(0.02)

    def start(self, *command: str, name: str) -> None:
        self.started.append(subprocess.Popen(command, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        end = time.monotonic() + 20
        while self.other.bus("NameHasOwner", "s", name) != [True]:
            assert time.monotonic() < end, name
            time.sleep(0.02)

    def close(self) -> None:
        for p in reversed(self.started):
            p.terminate()
            p.wait()
        super().close()


class Loop:
    """The hub's own loop, until something has happened"""

    def __init__(self, desk: Desk):
        self.desk, self.news = desk, []

    def until(self, enough, seconds: float = 20) -> list[News]:
        end = time.monotonic() + seconds
        while not (found := enough(self.news)):
            assert time.monotonic() < end, (self.news, self.desk.state())
            self.desk.now = time.monotonic_ns()
            self.news += self.desk.step()
            if self.desk.state()["deadline"] <= self.desk.now:
                self.news += self.desk.tick()
            time.sleep(0.0005)
        out, self.news = self.news, []
        return out

    def first(self, *kinds: str) -> News:
        return next(n for n in self.until(lambda all: any(n.news in kinds for n in all)) if n.news in kinds)


def portal(level: str) -> None:
    room = Screen(91 if level == "O0" else 92)
    try:
        room.start(STORE, name="org.freedesktop.impl.portal.PermissionStore")
        room.start(GTK, name="org.freedesktop.impl.portal.desktop.gtk")
        room.start(PORTAL, name="org.freedesktop.portal.Desktop")
        desk = Desk(program, level, room.daemon.address, env=room.env)
        loop = Loop(desk)
        desk.now = time.monotonic_ns()
        desk.start()
        loop.first("BusReady")
        id = desk.say(31, data=pack("org.freedesktop.appearance", "color-scheme"))[0]
        n = loop.first("SettingRead")
        assert (n.id, n.outcome, n.b, n.a) == (id, "Done", ord("u"), 0), n
        id = desk.say(31, data=pack("org.nobody.has", "this"))[0]
        assert loop.first("SettingRead").outcome == "Refused" and desk.can()["portal"] == "Yes"
        # A dialog opens on the screen, and closes when the application says so
        windows = lambda: subprocess.run(["xwininfo", "-root", "-tree"], env=room.env, stdout=subprocess.PIPE, text=True).stdout.count("Open this")
        id = desk.say(32, data=pack(0, "", "Open this", "", True, "", str(room.daemon.folder), "", 0) + struct.pack("<q", 1) + pack("All") + pack([(False, "*")]))[0]
        if shutil.which("xwininfo"):
            loop.until(lambda _: windows() > 0)
        else:
            end = time.monotonic() + 1
            loop.until(lambda _: time.monotonic() > end)
        assert not any(n.news == "FileDialogCompleted" for n in loop.news)
        # Taking it back: the portal passes that on (xdg-desktop-portal-gtk 1.15.3 then doesn't find its own dialog, and leaves it open), and nothing more is said about it
        spy = peer.Peer(room.daemon.address)
        spy.bus("AddMatch", "s", "eavesdrop=true,type='method_call',interface='org.freedesktop.impl.portal.Request'")
        desk.say(33, id)
        loop.until(lambda _: any(m.member == "Close" for m in iter(lambda: spy.next(0.001), None)))
        spy.close()
        end = time.monotonic() + 0.3
        assert loop.until(lambda _: time.monotonic() > end) == []
        desk.stop()
        desk.end()
    finally:
        room.close()


def ibus(level: str) -> None:
    room = Screen(93 if level == "O0" else 94)
    try:
        room.start("ibus-daemon", "--panel=disable", "--config=disable", "--emoji-extension=disable", name="org.freedesktop.IBus")
        room.start(IBUS, name="org.freedesktop.portal.IBus")
        desk = Desk(program, level, room.daemon.address, env=room.env)
        loop = Loop(desk)
        desk.now = time.monotonic_ns()
        desk.start(ime=True)
        assert loop.first("ImeReady").text == b"ibus"
        desk.say(61, 1), desk.say(63, 10, 10, 1, 15), desk.say(64, 2, 2, data=pack("ab"))
        tickets = [desk.say(60, 0x61, 38, 0, released, 5)[0] for released in (0, 1)]
        loop.until(lambda all: [n.id for n in all if n.news == "ImeKeyVerdict"] == tickets)
        desk.say(62), desk.say(61, 0)
        desk.stop()
        desk.end()
    finally:
        room.close()


if __name__ == "__main__":
    from wp13_libatspi import LAUNCHER
    base = LAUNCHER and peer.has_daemon() and shutil.which("Xvfb")
    jobs = ([(portal, l) for l in suite.LEVELS] if base and PORTAL and GTK and STORE else []) + ([(ibus, l) for l in suite.LEVELS] if base and IBUS and shutil.which("ibus-daemon") else [])
    if not jobs:
        print("WP-16 SKIPPED: xdg-desktop-portal with its GTK dialogs, or IBus, with Xvfb and at-spi2-core")
        sys.exit()
    program = suite.Program(suite.ROOT / "tests/wp12_desktop.npk")
    if len(sys.argv) > 1:
        for f, l in jobs:
            if l == sys.argv[1]:
                f(l)
                print(f.__name__, l)
        sys.exit()
    for job in jobs:
        job[0](job[1])
    print(f"WP-16 PASS: with the real {' and '.join(dict.fromkeys(f.__name__ for f, _ in jobs))}: a setting, a dialog that opens on the screen and is taken back, and the verdicts on two keys")

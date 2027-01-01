"""The desktop services in a program of their own (tests/wp12_desktop.npk), told what to do by Python, and what they talk to: a session bus and a bus of assistive technologies that Python plays."""

from dataclasses import dataclass, field, replace
import json
import re
import struct

import dbus
from dbus import Variant
from player import *

SEEN = json.loads((suite.ROOT / "tests/vectors/atspi.json").read_text())
ROLES, STATES = SEEN["roles"], SEEN["states"]
PHASES = suite.enum("AtspiPhase", "desktop/atspi2_bridge.npk")
NEWS = suite.enum("DesktopNews", "desktop/desktop_events.npk")
OUTCOMES = suite.enum("DesktopOutcome", "desktop/desktop_events.npk")
COMMANDS = re.findall(r"\w+(?=;)", re.sub("//.*", "", (suite.ROOT / "src/desktop/desktop_events.npk").read_text().split("enum:PlayerCommand = {")[1].split("};")[0]))
CHANCES = suite.enum("Chance", "api/graceful_degrade.npk")
CODES[10] = "PortalUnavailable"
REQUESTS = suite.enum("AtspiRequest", "desktop/atspi2_types_cache.npk")
A = "org.a11y.atspi."
FACES = [A + n for n in ("Accessible", "Application", "Component", "Action", "Text", "EditableText", "Value", "Selection", "Table", "TableCell")]
ACTION, TEXT, EDIT, VALUE, SELECT, TABLE, CELL = (1 << k for k in range(3, 10))
ROOT, NULL, CACHE = "/org/a11y/atspi/accessible/root", "/org/a11y/atspi/null", "/org/a11y/atspi/cache"
PROPERTIES = "org.freedesktop.DBus.Properties"
path_of = lambda id: ROOT if id == 0 else f"/org/a11y/atspi/accessible/{id}"


def pack(*all) -> bytes:
    """Numbers, texts, bytes, and lists of them with their length in front, as tests/pieces.npk reads them"""
    out = b""
    for v in all:
        if isinstance(v, str):
            v = v.encode()
        if isinstance(v, bytes):
            out += struct.pack("<q", len(v)) + v
        elif isinstance(v, list):
            out += struct.pack("<q", len(v)) + pack(*(x for one in v for x in (one if isinstance(one, tuple) else (one,))))
        elif isinstance(v, tuple):
            out += pack(*v)
        else:
            out += struct.pack("<q", int(v))
    return out


@dataclass
class Node:
    id: int
    parent: int = 0
    role: str = "panel"
    name: str = ""
    children: list[int] = field(default_factory=list)
    states: set[str] = field(default_factory=lambda: {"showing", "visible", "sensitive", "enabled"})
    description: str = ""
    help: str = ""
    identifier: str = ""
    can: int = 0
    bounds: tuple = (0, 0, 0, 0)
    window: int = 0
    screen: tuple | None = None
    active: int = 0
    actions: list[tuple[str, str, str]] = field(default_factory=list)
    attributes: list[tuple[str, str]] = field(default_factory=list)
    relations: list[tuple[int, int]] = field(default_factory=list)
    value: tuple = (0, 0, 0, 0, "")             # millionths
    text: str = ""
    lines: list[int] = field(default_factory=list)          # characters
    caret: int = 0
    selected: tuple[int, int] = (0, 0)
    caret_box: tuple = (0, 0, 0, 0)
    line_boxes: list[tuple] = field(default_factory=list)
    table: tuple[int, int] = (0, 0)
    cell: tuple[int, int, int, int] = (0, 0, 1, 1)

    def packed(self) -> bytes:
        byte = lambda at: len(self.text[:at].encode())
        bits = sum(1 << STATES.index(s) for s in self.states)
        return pack(self.id, self.parent, ROLES.index(self.role), self.name, self.children, bits, self.description, self.help, self.identifier, self.can, self.bounds, self.window, self.screen is not None, self.screen or (0, 0), self.active,
                    self.actions, self.attributes, self.relations, self.value, self.text, [byte(l) for l in self.lines], byte(self.caret), byte(self.selected[0]), byte(self.selected[1]), self.caret_box, self.line_boxes, self.table, self.cell)

    def faces(self) -> list[str]:
        return [FACES[k] for k in range(10) if (self.can & ~7 | 5) >> k & 1]


@dataclass
class News:
    news: str
    id: int = 0
    outcome: str = "None"
    a: int = 0
    b: int = 0
    c: int = 0
    file: int = -1
    request: str = "None"
    command: str = "None"
    text: bytes = b""
    texts: list[bytes] = field(default_factory=list)
    numbers: list[int] = field(default_factory=list)
    content: bytes = b""            # what the descriptor has in it


class Desk(Player):
    """A hub, and the buses that it finds in its environment. What Player has for one connection isn't here"""

    def __init__(self, program: suite.Program, level: str = "O2", session: str = "", system: str = "", env: dict | None = None):
        super().__init__(program, level, {"DBUS_SESSION_BUS_ADDRESS": session, "DBUS_SYSTEM_BUS_ADDRESS": system or "unix:path=/nowhere/at/all", "AT_SPI_BUS_ADDRESS": "", "XDG_RUNTIME_DIR": "", "XMODIFIERS": ""} | (env or {}))

    def limit(self, **limits: int) -> None:
        for name, value in limits.items():
            self.say(0, {"queue_bytes": 3, "handshake_ns": 9, "text_bytes": 11}[name], value)

    def start(self, name: str = "Tested", entry: str = "org.x.Tested", system: bool = False, ime: bool = False) -> list[News]:
        return self.news(self.say(1, self.now, data=pack(name, entry, "npkgui", "0.9", system, ime))[1])

    def news(self, data: bytes) -> list[News]:
        out, at = [], 0

        def sized() -> bytes:
            nonlocal at
            n, = struct.unpack_from("<q", data, at)
            at += 8 + n
            return data[at - n:at]

        def count() -> int:
            nonlocal at
            at += 8
            return struct.unpack_from("<q", data, at - 8)[0]
        while at < len(data):
            news, id, outcome, a, b, c, file, request, command = struct.unpack_from("<9q", data, at)
            at += 72
            text = sized()
            texts = [sized() for _ in range(count())]
            numbers = [count() for _ in range(count())]
            out.append(News(NEWS[news], id, OUTCOMES[outcome], a, b, c, file, REQUESTS[request], COMMANDS[command], text, texts, numbers, sized()))
        return out

    def step(self, after: int = 0) -> list[News]:
        self.now += after
        return self.news(self.say(3, self.now)[1])

    def tick(self, after: int = 0) -> list[News]:
        self.now += after
        return self.news(self.say(4, self.now)[1])

    def force(self, how: int) -> list[News]:
        return self.news(self.say(5, how)[1])

    def stop(self) -> list[News]:
        return self.news(self.say(25)[1])

    def publish(self, nodes: list[Node] = [], whole: bool = False, removed: list[int] = [], focus: int = 0, windows: list[tuple[int, int]] = [], say: list[tuple[int, str, bool]] = [], moved: list[tuple[int, int, int, int, int]] = []) -> None:
        self.say(6, self.now, data=pack(whole, focus) + struct.pack("<q", len(nodes)) + b"".join(n.packed() for n in nodes) + pack(removed, windows, say, moved))

    def state(self) -> dict:
        s = dict(zip(("phase", "descriptor", "wants", "deadline", "session", "session_wants", "system", "system_wants", "files"), struct.unpack("<9q", self.say(7)[1])))
        return s | {"phase": PHASES[s["phase"]]}

    def can(self) -> dict:
        return {k: CHANCES[self.say(70, i)[0]] for i, k in enumerate(("session", "system", "portal", "ime", "logind"))}


class Stage:
    """A session bus and maybe a system bus, played by Python, with a hub on them. Who else is there has a method for each interface: `serve_...`"""

    def __init__(self, level: str, program: suite.Program, names: dict[str, str] | None = None, system: bool = False, ime: bool = False, env: dict | None = None, limits: dict | None = None):
        self.session = Bus()
        self.session.names = dict(names or {})
        self.system = Bus() if system else None
        self.desk = Desk(program, level, self.session.address, self.system.address if system else "", env)
        self.files = self.desk.files()
        self.desk.limit(**(limits or {}))
        self.buses = [b for b in (self.session, self.system) if b]
        self.all: list[News] = self.desk.start(system=system, ime=ime)
        self.unanswered: list[dbus.Message] = []        # calls that nobody here serves
        self.signals: list[dbus.Message] = []
        self.answers: list[dbus.Message] = []

    def end(self) -> None:
        self.desk.stop()
        assert self.desk.files() == self.files
        self.desk.end()
        for b in self.buses:
            b.close()

    @staticmethod
    def shake(bus: Bus) -> None:
        """Whatever has come of being let in is answered"""
        while b"\r\n" in bus.data:
            line, bus.data = bus.data.split(b"\r\n", 1)
            if line.lstrip(b"\0").startswith(b"AUTH"):
                bus.write(b"OK " + bus.GUID.encode() + b"\r\n")
            elif line == b"NEGOTIATE_UNIX_FD":
                bus.write(b"AGREE_UNIX_FD\r\n")
            else:
                assert line == b"BEGIN", line
                bus.shaken = True
                break

    def pump(self, bus: Bus) -> int:
        """What has come on one of the buses, and how much that was"""
        n = 0
        bus.listener.setblocking(False)
        try:
            bus.accept()
            bus.shaken, bus.there, n = False, True, 1
        except BlockingIOError:
            pass
        if not getattr(bus, "there", False):
            return n
        bus.receive()
        n += len(bus.data)
        if not bus.shaken:
            self.shake(bus)
        if bus.shaken:
            for m in bus.pump():
                if m.type == dbus.SIGNAL:
                    self.signals.append(m)
                elif m.type != dbus.CALL:
                    self.answers.append(m)
                elif m.destination not in (*bus.names, *bus.names.values()):
                    if not m.flags & 1:
                        bus.refuse(m, "org.freedesktop.DBus.Error.ServiceUnknown", f"nobody is {m.destination}")
                elif not self.serve(bus, m):
                    self.unanswered.append(m)
        return n

    def serve(self, bus: Bus, m: dbus.Message) -> bool:
        """A call for somebody on this bus. False when nobody here answers it"""
        return False

    def settle(self, after: int = 0) -> list[News]:
        """Everybody goes on until nothing happens any more"""
        got, quiet = [], 0
        self.desk.now += after
        got += self.desk.tick()
        while quiet < 2:
            some = self.desk.step()
            n = sum(self.pump(b) for b in self.buses)
            got += some
            quiet = 0 if some or n else quiet + 1
        self.all += got
        return got

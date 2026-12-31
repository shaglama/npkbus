"""The desktop services in a program of their own (tests/wp12_desktop.npk), told what to do by Python, and what they talk to: a session bus and a bus of assistive technologies that Python plays."""

from dataclasses import dataclass, field, replace
import json
import struct

import dbus
from dbus import Variant
from player import *

SEEN = json.loads((suite.ROOT / "tests/vectors/atspi.json").read_text())
ROLES, STATES = SEEN["roles"], SEEN["states"]
PHASES = suite.enum("AtspiPhase", "desktop/atspi2_bridge.npk")
NEWS = suite.enum("AtspiNews", "desktop/atspi2_bridge.npk")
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
class Asked:
    news: str
    request: str
    node: int
    a: int
    b: int
    text: bytes


class Desk(Player):
    """Everything from Player that isn't about one connection works here, too"""

    def limit(self, **limits: int) -> None:
        for name, value in limits.items():
            self.say(0, {"queue_bytes": 3, "handshake_ns": 9, "text_bytes": 11}[name], value)

    def news(self, data: bytes) -> list[Asked]:
        out, at = [], 0
        while at < len(data):
            news, request, node, a, b, size = struct.unpack_from("<6q", data, at)
            out.append(Asked(NEWS[news], REQUESTS[request], node, a, b, data[at + 48:at + 48 + size]))
            at += 48 + size
        return out

    def step(self, after: int = 0) -> list[Asked]:
        self.now += after
        return self.news(self.say(3, self.now)[1])

    def tick(self, after: int = 0) -> list[Asked]:
        self.now += after
        return self.news(self.say(4, self.now)[1])

    def force(self, how: int) -> list[Asked]:
        return self.news(self.say(5, how)[1])

    def publish(self, nodes: list[Node] = [], whole: bool = False, removed: list[int] = [], focus: int = 0, windows: list[tuple[int, int]] = [], say: list[tuple[int, str, bool]] = []) -> None:
        self.say(6, self.now, data=pack(whole, focus) + struct.pack("<q", len(nodes)) + b"".join(n.packed() for n in nodes) + pack(removed, windows, say))

    def state(self) -> dict:
        s = dict(zip(("phase", "descriptor", "wants", "deadline", "session_wants", "files"), struct.unpack("<6q", self.say(7)[1])))
        return s | {"phase": PHASES[s["phase"]]}

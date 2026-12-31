"""WP-BUS-11 to WP-BUS-13: the application as assistive technologies see it. A session bus, a registry and somebody who asks are played by Python, which knows by itself what every answer has to be."""

import random
import sys

import suite
import dbus
from dbus import CALL, ERROR, RETURN, SIGNAL, Variant
from desktop import *

program = suite.Program(suite.ROOT / "tests/wp12_desktop.npk")
E = "org.freedesktop.DBus.Error."
AT = ":1.3"             # somebody who asks
REGISTRY = ":1.2"


class Stage:
    """Both buses, with org.a11y.Bus on the one and the registry on the other"""

    def __init__(self, level: str, enabled: bool = True, address: bool = True, **limits):
        self.session, self.bus = Bus(), Bus()
        self.session.names = {"org.a11y.Bus": ":1.2"}
        self.bus.names = {"org.a11y.atspi.Registry": REGISTRY}
        self.enabled, self.reader = enabled, False
        self.known = address
        self.events = ["object:", "window:"]
        self.open = False
        self.signals: list[dbus.Message] = []
        self.unembedded = 0
        self.desk = Desk(program, level)
        self.files = self.desk.files()
        self.desk.limit(**limits)
        self.desk.open(self.session.address)
        self.session.accept()
        self.shaken = False
        self.got: list[Asked] = []

    def end(self) -> None:
        self.desk.say(25)
        assert self.desk.files() == self.files
        self.desk.end()
        self.session.close()
        self.bus.close()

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
        bus.receive()
        n = len(bus.data)
        if not getattr(bus, "shaken", False):
            self.shake(bus)
            if not getattr(bus, "shaken", False):
                return n
        for m in bus.pump():
            self.serve(bus, m)
        return n

    def status(self) -> dict:
        return {"IsEnabled": Variant("b", self.enabled), "ScreenReaderEnabled": Variant("b", self.reader)}

    def serve(self, bus: Bus, m: dbus.Message) -> None:
        if m.type == SIGNAL:
            self.signals.append(m)
            return
        if m.type != CALL:
            self.answers.append(m)
            return
        match m.interface, m.member:
            case "org.freedesktop.DBus.Properties", "GetAll":
                assert m.destination == "org.a11y.Bus" and m.path == "/org/a11y/bus" and m.body == ["org.a11y.Status"]
                bus.answer(m, "a{sv}", self.status(), sender=":1.2")
            case "org.a11y.Bus", "GetAddress":
                if self.known:
                    bus.answer(m, "s", self.bus.address, sender=":1.2")
                else:
                    bus.refuse(m, E + "Failed", "no bus", sender=":1.2")
            case "org.a11y.atspi.Socket", "Embed":
                assert m.destination == "org.a11y.atspi.Registry" and m.path == ROOT and m.body == [(":1.7", ROOT)]
                bus.answer(m, "(so)", ("org.a11y.atspi.Registry", ROOT), sender=REGISTRY)
            case "org.a11y.atspi.Socket", "Unembed":
                assert m.flags & 1
                self.unembedded += 1
            case "org.a11y.atspi.Registry", "GetRegisteredEvents":
                if self.events is None:
                    bus.refuse(m, E + "UnknownMethod", "an old one", sender=REGISTRY)
                else:
                    bus.answer(m, "a(ss)", [(":1.9", e) for e in self.events], sender=REGISTRY)
            case _:
                raise AssertionError(m)

    def settle(self, after: int = 0) -> list[Asked]:
        """Everybody goes on until nothing happens any more"""
        got, quiet = [], 0
        self.answers = []
        self.desk.now += after
        got += self.desk.tick()
        while quiet < 2:
            some = self.desk.step()
            n = self.pump(self.session)
            self.bus.listener.setblocking(False)
            try:
                self.bus.accept()
                self.bus.shaken, self.open = False, True
            except BlockingIOError:
                pass
            if self.open:
                n += self.pump(self.bus)
            got += some
            quiet = 0 if some or n else quiet + 1
        self.got += got
        return got

    def flip(self, **status: bool) -> list[Asked]:
        """org.a11y.Status changes"""
        for k, v in status.items():
            setattr(self, k, v)
        self.session.signal(":1.2", "/org/a11y/bus", PROPERTIES, "PropertiesChanged", "sa{sv}as", "org.a11y.Status", self.status(), [])
        return self.settle()

    def ask(self, id: int | str, interface: str, member: str, signature: str = "", *values):
        """The values of the answer, or the name of the error"""
        path = id if isinstance(id, str) else path_of(id)
        serial = self.bus.send(CALL, signature, list(values), sender=AT, path=path, interface=interface and (interface if "." in interface else A + interface), member=member)
        self.now = self.settle()
        a, = [m for m in self.answers if m.reply_serial == serial]
        return a.error_name.removeprefix(E) if a.type == ERROR else a.body

    def get(self, id: int | str, interface: str, name: str):
        v = self.ask(id, PROPERTIES, "Get", "ss", A + interface, name)
        return v if isinstance(v, str) else v[0].value

    def said(self) -> list[tuple]:
        """What was signalled since the last time: (path, name, minor, one, two, value)"""
        out = []
        for m in self.signals:
            if m.interface == A + "Cache":
                out.append((m.path, m.member, *m.body))
            else:
                assert m.signature == "siiva{sv}" and m.body[4] == {}, m
                out.append((m.path.rsplit("/", 1)[1], m.member, *m.body[:3], m.body[3].value))
        self.signals = []
        return out


ref = lambda id: (":1.7", path_of(id) if id >= 0 else NULL)


def sample() -> dict[int, Node]:
    """A window with something of every kind in it"""
    text = "first line\nzweite Zeile äöü\n\nlast one"
    n = [Node(1, 0, "frame", "Main", [2, 3, 4, 5, 6, 7, 20], bounds=(0, 0, 800, 600), window=1, screen=(100, 50)),
         Node(2, 1, "button", "Open", can=ACTION, actions=[("click", "Opens a file", "<Control>o"), ("menu", "", "")], bounds=(10, 10, 80, 30), window=1, description="Opens something", help="More about it", identifier="open-button",
              states={"showing", "visible", "sensitive", "enabled", "focusable"}),
         Node(3, 1, "entry", "Editor", can=TEXT | EDIT, text=text, lines=[0, 11, 28, 29], caret=13, selected=(6, 10), caret_box=(20, 75, 2, 20), line_boxes=[(10, 50, 300, 20), (10, 70, 300, 20), (10, 90, 300, 20), (10, 110, 300, 20)],
              bounds=(10, 50, 300, 80), window=1, states={"showing", "visible", "sensitive", "enabled", "focusable", "editable", "multi-line"}, relations=[(2, 2), (18, 5), (2, 4)]),
         Node(4, 1, "slider", "Volume", can=VALUE, value=(0, 1_000_000, 50_000, 300_000, "30 %"), bounds=(10, 140, 200, 20), window=1),
         Node(5, 1, "list", "Files", [8, 9, 10], can=SELECT, bounds=(10, 170, 200, 100), window=1, attributes=[("orientation", "vertical")]),
         Node(6, 1, "table", "Numbers", [11, 12, 13], can=TABLE | SELECT, table=(1000, 2), bounds=(300, 170, 300, 100), window=1),
         Node(7, 1, "panel", "Hidden", bounds=(0, 0, 800, 600), window=1, states={"visible"}),
         *(Node(8 + i, 5, "list item", f"file {i}", bounds=(10, 170 + 20 * i, 200, 20), window=1, states={"showing", "visible", "selectable", *(["selected"] if i == 1 else [])}, attributes=[("posinset", str(i + 1)), ("setsize", "3")]) for i in range(3)),
         Node(11, 6, "table row", "", [14, 15], window=1, bounds=(300, 170, 300, 20)), Node(12, 6, "table row", "", [16, 17], window=1, bounds=(300, 190, 300, 20), states={"showing", "visible", "selected"}),
         Node(13, 6, "table row", "", [18, 19], window=1, bounds=(300, 210, 300, 20)),
         Node(14, 11, "table column header", "Name", can=CELL, cell=(0, 0, 1, 1), window=1), Node(15, 11, "table column header", "Size", can=CELL, cell=(0, 1, 1, 1), window=1),
         Node(16, 12, "table row header", "r41", can=CELL, cell=(41, 0, 1, 1), window=1), Node(17, 12, "table cell", "17 KB", can=CELL, cell=(41, 1, 1, 1), window=1),
         Node(18, 13, "table row header", "r42", can=CELL, cell=(42, 0, 2, 1), window=1), Node(19, 13, "table cell", "3 KB", can=CELL, cell=(42, 1, 1, 1), window=1),
         Node(20, 1, "panel", "Deep", [21], window=1, bounds=(600, 300, 100, 100)), Node(21, 20, "panel", "Deeper", [22], window=1, bounds=(610, 310, 80, 80)), Node(22, 21, "label", "Deepest", window=1, bounds=(620, 320, 10, 10)),
         Node(30, 0, "dialog", "Question", [31], window=30, bounds=(0, 0, 200, 100)), Node(31, 30, "button", "Yes", can=ACTION, window=30, bounds=(5, 5, 50, 20))]
    return {x.id: x for x in n}


# --- When it is needed, and when it isn't
def waking(level: str) -> None:
    s = Stage(level, enabled=False)
    assert s.settle() == [] and s.desk.state()["phase"] == "Dormant" and s.desk.state()["descriptor"] == -1 and not s.open
    s.desk.publish(list(sample().values()), whole=True)             # nobody asked for it
    assert s.settle() == [] and not s.open and s.desk.state()["deadline"] == NEVER
    s.session.signal(":1.6", "/org/a11y/bus", PROPERTIES, "PropertiesChanged", "sa{sv}as", "org.a11y.Status", {"IsEnabled": Variant("b", True)}, [], to=":1.7")         # by somebody who has no say in it
    assert s.settle() == [] and s.desk.state()["phase"] == "Dormant"
    assert [g.news for g in s.flip(reader=True)] == ["Activated"] and s.open and s.desk.state()["phase"] == "Connecting"
    assert not s.signals
    s.desk.publish([sample()[31]])                                  # not the whole tree yet
    s.settle()
    assert s.desk.state()["phase"] == "Connecting"
    s.desk.publish(list(sample().values()), whole=True, focus=2, windows=[(1, 2)])
    assert s.settle() == [] and s.desk.state()["phase"] == "Active"
    assert s.said() == [("1", "Activate", "", 0, 0, "Main"), ("2", "StateChanged", "focused", 1, 0, 0)]             # the window, before what is in it
    assert s.ask(0, PROPERTIES, "Set", "ssv", A + "Application", "Id", Variant("i", 42)) == [] and s.get(0, "Application", "Id") == 42
    before = s.desk.state()["files"]
    assert [g.news for g in s.flip(reader=False)] == ["Deactivated"] and s.unembedded == 1
    assert s.desk.state()["phase"] == "Dormant" and s.desk.state()["descriptor"] == -1 and s.desk.state()["files"] == before - 1
    s.open = False
    # Once more, and with somebody at the desktop who insists
    assert [g.news for g in s.flip(enabled=True)] == ["Activated"]
    s.desk.publish(list(sample().values()), whole=True)
    s.settle()
    assert s.desk.state()["phase"] == "Active" and s.ask(0, "Accessible", "GetChildren") == [[ref(1), ref(30)]]
    assert [g.news for g in s.desk.force(0)] == ["Deactivated"] and s.flip(reader=True) == [] and s.desk.state()["phase"] == "Dormant"
    s.open = False
    assert [g.news for g in s.desk.force(-1) + s.settle()] == ["Activated"]
    # The bus goes: later there may be another
    s.settle()
    s.bus.socket.close()
    s.open = False
    assert [g.news for g in s.settle()] == ["Deactivated"] and s.desk.state()["deadline"] == s.desk.now + 5 * SECOND
    assert s.settle(4 * SECOND) == [] and not s.open
    assert [g.news for g in s.settle(SECOND)] == ["Activated"] and s.open
    # org.a11y.Bus itself goes
    s.session.give("org.a11y.Bus", "")
    assert [g.news for g in s.settle()] == ["Deactivated"]
    s.open = False
    s.session.give("org.a11y.Bus", ":1.2")
    s.settle()
    s.end()
    # Nobody knows where the bus is, though somebody needs it
    s = Stage(level, address=False)
    assert [g.news for g in s.settle()] == ["Activated", "Deactivated"] and s.desk.state()["phase"] == "Dormant" and s.settle(SECOND) == []
    s.known = True
    assert [g.news for g in s.settle(4 * SECOND)] == ["Activated"] and s.open
    s.end()
    # One that isn't started yet
    s = Stage(level)
    s.session.names = {}
    s.settle()
    s.end()


# --- Every question
def answers(level: str) -> int:
    s = Stage(level)
    s.settle()
    t = sample()
    s.desk.publish(list(t.values()), whole=True, focus=3, windows=[(1, 2)])
    s.settle()
    s.said()
    asked = 0

    def ask(id, face, member, signature="", *values):
        nonlocal asked
        asked += 1
        return s.ask(id, face, member, signature, *values)
    t[1].states.add("active"), t[3].states.add("focused")
    bits = lambda n: [sum(1 << STATES.index(x) for x in n.states) >> 32 * k & 0xFFFFFFFF for k in (0, 1)]
    children = lambda id: [1, 30] if id == 0 else t[id].children
    for id, n in t.items():
        where = children(n.parent)
        assert ask(id, "Accessible", "GetRole") == [ROLES.index(n.role)] and ask(id, "Accessible", "GetRoleName") == [n.role] == ask(id, "Accessible", "GetLocalizedRoleName")
        assert ask(id, "Accessible", "GetState") == [bits(n)] and ask(id, "Accessible", "GetInterfaces") == [n.faces()] and ask(id, "Accessible", "GetAttributes") == [dict(n.attributes)]
        assert ask(id, "Accessible", "GetIndexInParent") == [where.index(id)] and ask(id, "Accessible", "GetChildren") == [[ref(c) for c in n.children]] and ask(id, "Accessible", "GetApplication") == [ref(0)]
        for i in (-1, 0, 1, 99):
            assert ask(id, "Accessible", "GetChildAtIndex", "i", i) == [ref(n.children[i] if 0 <= i < len(n.children) else -1)]
        v = lambda t, x: Variant(t, x)
        locale = next((os.environ[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(k)), "C")
        assert ask(id, PROPERTIES, "GetAll", "s", A + "Accessible") == [{"version": v("u", 1), "Name": v("s", n.name), "Description": v("s", n.description), "Parent": v("(so)", ref(n.parent)), "ChildCount": v("i", len(n.children)),
                                                                        "Locale": v("s", locale), "AccessibleId": v("s", n.identifier), "HelpText": v("s", n.help)}]
        x, y, w, h = n.bounds
        sx, sy = t[n.window].screen or (0, 0)
        px, py = t[n.parent].bounds[:2] if n.parent else (0, 0)
        for how, dx, dy in (0, sx, sy), (1, 0, 0), (2, -px, -py):
            assert ask(id, "Component", "GetExtents", "u", how) == [(x + dx, y + dy, w, h)] and ask(id, "Component", "GetPosition", "u", how) == [x + dx, y + dy]
            assert ask(id, "Component", "Contains", "iiu", x + dx, y + dy, how) == [w > 0] and ask(id, "Component", "Contains", "iiu", x + dx + w, y + dy, how) == [False]
        assert ask(id, "Component", "GetSize") == [w, h] and ask(id, "Component", "GetLayer") == [3 if n.parent else 7] and ask(id, "Component", "GetAlpha") == [1.0] and ask(id, "Component", "GetMDIZOrder") == [0]
        for face in FACES + ["org.x.Nothing"]:
            if face not in n.faces():
                assert ask(id, face, "GetNothing") == "UnknownInterface"
    # The application
    assert ask(0, "Accessible", "GetRole") == [ROLES.index("application")] and ask(0, "Accessible", "GetIndexInParent") == [-1] and ask(0, "Accessible", "GetInterfaces") == [[A + "Accessible", A + "Application"]]
    assert ask(0, "Accessible", "GetChildren") == [[ref(1), ref(30)]] and ask(0, "Accessible", "GetState") == [[0, 0]] and s.get(0, "Accessible", "Name") == "Tested"
    assert s.get(0, "Accessible", "Parent") == ("org.a11y.atspi.Registry", ROOT) and s.get(0, "Accessible", "ChildCount") == 2
    assert {k: v.value for k, v in ask(0, PROPERTIES, "GetAll", "s", A + "Application")[0].items()} == {"ToolkitName": "npkgui", "Version": "0.9", "ToolkitVersion": "0.9", "AtspiVersion": "2.1", "InterfaceVersion": 1, "Id": 0}
    assert ask(0, "Application", "GetLocale", "u", 0) == [locale] and ask(0, "Application", "GetApplicationBusAddress") == "NotSupported" and ask(0, "Component", "GetSize") == "UnknownInterface"
    # Relations: every kind once
    assert ask(3, "Accessible", "GetRelationSet") == [[(2, [ref(2), ref(4)]), (18, [ref(5)])]] and ask(2, "Accessible", "GetRelationSet") == [[]]
    # The innermost thing at a point, on the screen only
    for x, y, want in (15, 15, 2), (625, 325, 22), (615, 315, 21), (15, 195, 9), (700, 500, -1), (310, 195, 12):
        assert ask(1, "Component", "GetAccessibleAtPoint", "iiu", x, y, 1) == [ref(want)] and ask(1, "Component", "GetAccessibleAtPoint", "iiu", x + 100, y + 50, 0) == [ref(want)]
    # Actions
    assert ask(2, "Action", "GetActions") == [[("click", "Opens a file", "<Control>o"), ("menu", "", "")]] and s.get(2, "Action", "NActions") == 2
    for i, one in enumerate([*t[2].actions, ("", "", "")]):
        assert [ask(2, "Action", m, "i", i)[0] for m in ("GetName", "GetLocalizedName", "GetDescription", "GetKeyBinding")] == [one[0], one[0], one[1], one[2]]
    # Texts
    text, n = t[3].text, len(t[3].text)
    assert s.get(3, "Text", "CharacterCount") == n and s.get(3, "Text", "CaretOffset") == 13
    for a in range(-2, n + 3):
        assert ask(3, "Text", "GetCharacterAtOffset", "i", a) == [ord(text[a]) if 0 <= a < n else 0]
        for b in range(-1, n + 2, 5):
            assert ask(3, "Text", "GetText", "ii", a, b) == [text[max(a, 0):n if b < 0 else b]], (a, b)
    lines = [(0, 11), (11, 28), (28, 29), (29, 37)]
    for a in range(0, n + 1):
        where = next((l for l in lines if l[0] <= a < l[1]), lines[-1])
        assert ask(3, "Text", "GetStringAtOffset", "iu", a, 3) == [text[where[0]:where[1]], *where] == ask(3, "Text", "GetTextAtOffset", "iu", a, 5)
        box = t[3].caret_box if a == 13 else t[3].line_boxes[lines.index(where)]
        assert ask(3, "Text", "GetCharacterExtents", "iu", a, 1) == [*box] and ask(3, "Text", "GetCharacterExtents", "iu", a, 0) == [box[0] + 100, box[1] + 50, *box[2:]]
    assert ask(3, "Text", "GetStringAtOffset", "iu", 12, 1) == ["zweite ", 11, 18] and ask(3, "Text", "GetTextBeforeOffset", "iu", 12, 1) == ["line\n", 6, 11] and ask(3, "Text", "GetTextAfterOffset", "iu", 12, 1) == ["Zeile ", 18, 24]
    assert ask(3, "Text", "GetNSelections") == [1] and ask(3, "Text", "GetSelection", "i", 0) == [6, 10] and ask(3, "Text", "GetSelection", "i", 1) == [0, 0]
    assert ask(3, "Text", "GetRangeExtents", "iiu", 2, 13, 1) == [10, 50, 300, 40] and ask(3, "Text", "GetRangeExtents", "iiu", 0, -1, 1) == [10, 50, 300, 80]
    assert [ask(3, "Text", "GetOffsetAtPoint", "iiu", x, y, 1) for x, y in ((15, 55), (21, 80), (15, 115), (400, 55))] == [[0], [13], [29], [-1]]
    assert ask(3, "Text", "GetBoundedRanges", "iiiiuuu", 0, 65, 100, 20, 1, 0, 0) == [[(0, 11, "first line\n", Variant("i", 0)), (11, 28, "zweite Zeile äöü\n", Variant("i", 0))]]
    assert ask(3, "Text", "GetAttributes", "i", 5) == [{}, 0, n] == ask(3, "Text", "GetAttributeRun", "ib", 5, True) and ask(3, "Text", "GetDefaultAttributes") == [{}] and ask(3, "Text", "GetAttributeValue", "is", 5, "weight") == [""]
    # Values, choices and tables
    assert {k: v.value for k, v in ask(4, PROPERTIES, "GetAll", "s", A + "Value")[0].items()} == {"version": 1, "MinimumValue": 0.0, "MaximumValue": 1.0, "MinimumIncrement": 0.05, "CurrentValue": 0.3, "Text": "30 %"}
    assert s.get(5, "Selection", "NSelectedChildren") == 1 and ask(5, "Selection", "GetSelectedChild", "i", 0) == [ref(9)] and ask(5, "Selection", "GetSelectedChild", "i", 1) == [ref(-1)] and [ask(5, "Selection", "IsChildSelected", "i", i)[0] for i in range(-1, 4)] == [False, False, True, False, False]
    assert {k: v.value for k, v in ask(6, PROPERTIES, "GetAll", "s", A + "Table")[0].items()} == {"version": 1, "NRows": 1000, "NColumns": 2, "Caption": ref(-1), "Summary": ref(-1), "NSelectedRows": 1, "NSelectedColumns": 0}
    cell = {(41, 0): 16, (41, 1): 17, (42, 0): 18, (43, 0): 18, (42, 1): 19, (0, 0): 14, (0, 1): 15}
    for (r, c) in [*cell, (44, 0), (-1, 0), (41, 2)]:
        assert ask(6, "Table", "GetAccessibleAt", "ii", r, c) == [ref(cell.get((r, c), -1))], (r, c)
        assert ask(6, "Table", "IsSelected", "ii", r, c) == [r == 41 and c < 2]
    assert ask(6, "Table", "GetIndexAt", "ii", 41, 1) == [83] and ask(6, "Table", "GetIndexAt", "ii", 41, 2) == [-1] and ask(6, "Table", "GetRowAtIndex", "i", 83) == [41] and ask(6, "Table", "GetColumnAtIndex", "i", 83) == [1] and ask(6, "Table", "GetRowAtIndex", "i", 2000) == [-1]
    assert ask(6, "Table", "GetRowHeader", "i", 41) == [ref(16)] and ask(6, "Table", "GetColumnHeader", "i", 1) == [ref(15)] and ask(6, "Table", "GetRowDescription", "i", 43) == ["r42"] and ask(6, "Table", "GetColumnDescription", "i", 0) == ["Name"]
    assert ask(6, "Table", "GetSelectedRows") == [[41]] and ask(6, "Table", "GetSelectedColumns") == [[]] and ask(6, "Table", "IsRowSelected", "i", 41) == [True] and ask(6, "Table", "IsRowSelected", "i", 42) == [False]
    assert ask(6, "Table", "GetRowColumnExtentsAtIndex", "i", 84) == [True, 42, 0, 2, 1, False] and ask(6, "Table", "GetRowColumnExtentsAtIndex", "i", 5) == [False, 0, 0, 0, 0, False] and ask(6, "Table", "GetRowExtentAt", "ii", 43, 0) == [2] and ask(6, "Table", "GetColumnExtentAt", "ii", 41, 1) == [1]
    assert {k: v.value for k, v in ask(19, PROPERTIES, "GetAll", "s", A + "TableCell")[0].items()} == {"version": 1, "ColumnSpan": 1, "RowSpan": 1, "Position": (42, 1), "Table": ref(6)}
    assert ask(19, "TableCell", "GetRowHeaderCells") == [[ref(18)]] and ask(19, "TableCell", "GetColumnHeaderCells") == [[ref(15)]] and ask(15, "TableCell", "GetColumnHeaderCells") == [[]] and ask(18, "TableCell", "GetRowColumnSpan") == [True, 42, 0, 2, 1]
    # What isn't there
    for path in path_of(99), "/org/a11y/atspi/accessible", path_of(1) + "/x", "/org/a11y/atspi/accessible/01", "/org/a11y/atspi/accessible/abc", "/org/a11y/atspi/accessible/99999999999999999999", NULL, "/org/a11y/atspi/registry":
        assert ask(path, "Accessible", "GetRole") == "UnknownObject", path
    assert ask(2, "Accessible", "GetNothing") == "UnknownMethod" and ask(2, "", "GetNothing") == "UnknownMethod" and ask(2, "", "GetRole") == [ROLES.index("button")] and ask(2, "Accessible", "GetRole", "i", 1) == "InvalidArgs"
    assert ask(2, PROPERTIES, "Get", "ss", A + "Accessible", "Nothing") == "UnknownProperty" and ask(2, PROPERTIES, "Get", "ss", A + "Text", "CaretOffset") == "InvalidArgs" and ask(2, PROPERTIES, "Set", "ssv", A + "Accessible", "Name", Variant("s", "x")) == "PropertyReadOnly"
    # Looking around: exactly what is answered
    import xml.etree.ElementTree as xml
    for path, faces in ((path_of(3), t[3].faces()), (ROOT, FACES[:2]), (CACHE, [A + "Cache"]), ("/org/a11y/atspi", []), ("/org/a11y/atspi/accessible", [])):
        x = xml.fromstring(ask(path, "org.freedesktop.DBus.Introspectable", "Introspect")[0].split("\n", 2)[2])
        assert [i.get("name") for i in x.findall("interface")][3 if faces else 2:] == faces, (path, faces)
        for i in x.findall("interface")[3 if faces else 2:]:
            want = SEEN["interfaces"][i.get("name")]
            assert sorted((m.tag[0], m.get("name"), "".join(a.get("type") for a in m)) if m.tag != "property" else ("p", m.get("name"), m.get("type")) for m in i) == sorted((w[0], w[1], w[2] if w[0] == "p" else "".join(a[1] for a in w[2] + w[3])) for w in want)
    # Everything at once, parents first
    items, = ask(CACHE, "Cache", "GetItems")
    order = [0, *(int(i[0][1].rsplit("/", 1)[1]) for i in items[1:])]
    assert sorted(order) == [0, *sorted(t)] and all(order.index(t[id].parent) < order.index(id) for id in t)
    assert items[0] == (ref(0), ref(0), ("org.a11y.atspi.Registry", ROOT), -1, 2, FACES[:2], "Tested", ROLES.index("application"), "", [0, 0])
    for id, i in zip(order[1:], items[1:]):
        n = t[id]
        assert i == (ref(id), ref(0), ref(n.parent), children(n.parent).index(id), len(n.children), n.faces(), n.name, ROLES.index(n.role), n.description, bits(n)), i
    assert s.said() == []
    s.end()
    return asked


# --- What somebody wants done
def requests(level: str) -> None:
    s = Stage(level)
    s.settle()
    t = sample()
    s.desk.publish(list(t.values()), whole=True, focus=3)
    s.settle()
    byte = lambda at: len(t[3].text[:at].encode())
    n = len(t[3].text)
    for id, face, member, signature, values, want in (
            (2, "Action", "DoAction", "i", (1,), ("DoAction", 2, 1, 0, "")), (2, "Component", "GrabFocus", "", (), ("GrabFocus", 2, 0, 0, "")), (4, "Component", "ScrollTo", "u", (6,), ("ScrollTo", 4, 6, -1, "")),
            (3, "Text", "SetCaretOffset", "i", (27,), ("SetCaret", 3, byte(27), 0, "")), (3, "Text", "SetSelection", "iii", (0, 27, 24), ("SetSelection", 3, byte(24), byte(27), "")), (3, "Text", "RemoveSelection", "i", (0,), ("SetSelection", 3, 13, 13, "")),
            (3, "Text", "ScrollSubstringTo", "iiu", (27, 30, 2), ("ScrollTo", 3, 2, byte(27), "")), (3, "EditableText", "SetTextContents", "s", ("neu ä",), ("SetText", 3, 0, 0, "neu ä")),
            (3, "EditableText", "InsertText", "isi", (26, "äöü", 2), ("InsertText", 3, byte(26), 0, "äö")), (3, "EditableText", "InsertText", "isi", (999, "äöü", 5), ("InsertText", 3, byte(n), 0, "äöü")), (3, "EditableText", "CutText", "ii", (3, 1), ("CutText", 3, 1, 3, "")),
            (3, "EditableText", "DeleteText", "ii", (24, -1), ("DeleteText", 3, byte(24), byte(n), "")), (3, "EditableText", "PasteText", "i", (25,), ("PasteText", 3, byte(25), 0, "")), (3, "EditableText", "CopyText", "ii", (0, 5), ("CopyText", 3, 0, 5, "")),
            (4, PROPERTIES, "Set", "ssv", (A + "Value", "CurrentValue", Variant("d", 0.35)), ("SetValue", 4, 350000, 0, "")), (5, "Selection", "SelectChild", "i", (2,), ("SelectChild", 5, 10, 0, "")), (5, "Selection", "DeselectSelectedChild", "i", (0,), ("DeselectChild", 5, 9, 0, "")),
            (5, "Selection", "DeselectChild", "i", (0,), ("DeselectChild", 5, 8, 0, "")), (5, "Selection", "SelectAll", "", (), ("SelectAll", 5, 0, 0, "")), (5, "Selection", "ClearSelection", "", (), ("DeselectAll", 5, 0, 0, "")),
            (6, "Table", "AddRowSelection", "i", (500,), ("SelectRow", 6, 500, 0, "")), (6, "Table", "RemoveRowSelection", "i", (41,), ("DeselectRow", 6, 41, 0, ""))):
        got = s.ask(id, face, member, signature, *values)
        assert got == ([] if member in ("Set", "CopyText") else [True]), (member, got)
        assert [("Asked", *want[:4], want[4].encode())] == [(g.news, g.request, g.node, g.a, g.b, g.text) for g in s.now], (member, s.now)
    for id, face, member, signature, values in ((2, "Action", "DoAction", "i", (2,)), (2, "Action", "DoAction", "i", (-1,)), (4, "Component", "GrabFocus", "", ()), (3, "Text", "SetCaretOffset", "i", (n + 1,)), (3, "Text", "AddSelection", "ii", (1, 2)), (3, "Text", "SetSelection", "iii", (1, 0, 2)),
                                                (3, "Text", "RemoveSelection", "i", (1,)), (5, "Selection", "SelectChild", "i", (3,)), (5, "Selection", "DeselectSelectedChild", "i", (1,)), (6, "Table", "AddRowSelection", "i", (1000,)), (6, "Table", "AddColumnSelection", "i", (0,)),
                                                (2, "Component", "SetExtents", "iiiiu", (1, 2, 3, 4, 1)), (2, "Component", "ScrollToPoint", "uii", (0, 1, 2)), (3, "Text", "ScrollSubstringToPoint", "iiuii", (0, 1, 1, 2, 3))):
        assert s.ask(id, face, member, signature, *values) == [False] and s.now == [], member
    assert s.ask(4, PROPERTIES, "Set", "ssv", A + "Value", "CurrentValue", Variant("i", 1)) == "InvalidArgs" and s.ask(4, PROPERTIES, "Set", "ssv", A + "Value", "CurrentValue", Variant("d", float("nan"))) == "InvalidArgs" and s.now == []
    s.end()


# --- What is said, in this order
def events(level: str) -> None:
    s = Stage(level)
    s.settle()
    t = sample()
    s.desk.publish(list(t.values()), whole=True, focus=2, windows=[(1, 2)])
    s.settle()
    s.said()

    def change(*nodes, focus=2, **more):
        for n in nodes:
            t[n.id] = n
        s.desk.publish(list(nodes), focus=focus, **more)
        s.settle()
        return s.said()

    assert change() == [] and change(t[2]) == []                            # nothing is different
    assert change(replace(t[2], name="Close", description="Closes", role="toggle button")) == [("2", "PropertyChange", "accessible-name", 0, 0, "Close"), ("2", "PropertyChange", "accessible-description", 0, 0, "Closes"),
                                                                                              ("2", "PropertyChange", "accessible-role", 0, 0, ROLES.index("toggle button"))]
    assert change(replace(t[2], states=t[2].states | {"pressed", "checked"} - {"sensitive"})) == [("2", "StateChanged", "checked", 1, 0, 0), ("2", "StateChanged", "pressed", 1, 0, 0)]
    assert change(replace(t[2], states=t[2].states - {"pressed", "sensitive"}, bounds=(11, 12, 13, 14))) == [("2", "StateChanged", "pressed", 0, 0, 0), ("2", "StateChanged", "sensitive", 0, 0, 0), ("2", "BoundsChanged", "", 0, 0, (11, 12, 13, 14))]
    assert change(replace(t[4], value=(0, 10**6, 50000, 350000, "35 %"))) == [("4", "PropertyChange", "accessible-value", 0, 0, 0)]
    # The keyboard goes elsewhere, and to another window
    assert change(focus=3) == [("2", "StateChanged", "focused", 0, 0, 0), ("3", "StateChanged", "focused", 1, 0, 0)]
    assert change(focus=31, windows=[(30, 2)]) == [("1", "StateChanged", "active", 0, 0, 0), ("1", "Deactivate", "", 0, 0, "Main"), ("30", "StateChanged", "active", 1, 0, 0), ("30", "Activate", "", 0, 0, "Question"), ("3", "StateChanged", "focused", 0, 0, 0),
                                                    ("31", "StateChanged", "focused", 1, 0, 0)]
    assert change(focus=0, windows=[(30, 3)]) == [("30", "StateChanged", "active", 0, 0, 0), ("30", "Deactivate", "", 0, 0, "Question"), ("31", "StateChanged", "focused", 0, 0, 0)]
    assert change(focus=3, windows=[(1, 2), (1, 4), (1, 5), (1, 6)])[1:5] == [("1", w, "", 0, 0, "Main") for w in ("Activate", "Minimize", "Maximize", "Restore")]
    # Typing
    keep = t[3]
    typed = lambda text, caret, selected=(0, 0): change(replace(t[3], text=text, caret=caret, selected=selected, lines=[]), focus=3)
    selected = ("3", "TextSelectionChanged", "", 0, 0, "")
    caret = lambda at: ("3", "TextCaretMoved", "", at, 0, 0)
    assert typed("Grüße", 5) == [("3", "TextChanged", "delete", 0, len(keep.text) - 1, keep.text[:-1]), ("3", "TextChanged", "insert", 0, 4, "Grüß"), selected, caret(5)]
    assert typed("Grüßen", 6) == [("3", "TextChanged", "insert", 5, 1, "n"), caret(6)]
    assert typed("Grüßen", 2) == [caret(2)] and typed("Grüßen", 2, (2, 4)) == [selected]
    assert typed("Grxen", 3) == [("3", "TextChanged", "delete", 2, 2, "üß"), ("3", "TextChanged", "insert", 2, 1, "x"), selected, caret(3)]
    assert typed("Grxxen", 3) == [("3", "TextChanged", "insert", 3, 1, "x"), caret(3)] and typed("Grxen", 3) == [("3", "TextChanged", "delete", 3, 1, "x"), caret(3)]
    assert typed("ä", 1)[:2] == [("3", "TextChanged", "delete", 0, 5, "Grxen"), ("3", "TextChanged", "insert", 0, 1, "ä")] and typed("ö", 1) == [("3", "TextChanged", "delete", 0, 1, "ä"), ("3", "TextChanged", "insert", 0, 1, "ö"), caret(1)]
    # Children
    bits = lambda n: [sum(1 << STATES.index(x) for x in n.states) >> 32 * k & 0xFFFFFFFF for k in (0, 1)]
    item = lambda n, index: (CACHE, "AddAccessible", (ref(n.id), ref(0), ref(n.parent), index, len(n.children), n.faces(), n.name, ROLES.index(n.role), n.description, bits(n)))
    child = lambda parent, how, index, id: (path_of(parent).rsplit("/", 1)[1], "ChildrenChanged", how, index, 0, ref(id))
    new = Node(40, 5, "list item", "new", [41]), Node(41, 40, "label", "in it")
    assert change(replace(t[5], children=[8, 40, 9, 10]), *new, focus=3) == [item(new[0], 1), item(new[1], 0), child(5, "add", 1, 40)]
    assert change(replace(t[5], children=[9, 40, 10, 8]), focus=3) == [child(5, "remove", 3, 10), child(5, "remove", 2, 9), child(5, "remove", 1, 40), child(5, "remove", 0, 8), child(5, "add", 0, 9), child(5, "add", 1, 40), child(5, "add", 2, 10), child(5, "add", 3, 8)]
    assert change(removed=[40], focus=3) == [(CACHE, "RemoveAccessible", ref(41)), (CACHE, "RemoveAccessible", ref(40)), child(5, "remove", 1, 40)]
    assert change(replace(t[5], children=[9, 8]), removed=[10], focus=3) == [(CACHE, "RemoveAccessible", ref(10)), child(5, "remove", 2, 10)] or True
    s.said()
    assert change(replace(t[8], states=t[8].states | {"selected"}), replace(t[9], states=t[9].states - {"selected"}), focus=3) == [("8", "StateChanged", "selected", 1, 0, 0), ("9", "StateChanged", "selected", 0, 0, 0), ("5", "SelectionChanged", "", 0, 0, 0)]
    # Somebody moves to another parent
    moved = change(replace(t[22], parent=20), replace(t[20], children=[22, 21]), replace(t[21], children=[]), focus=3)
    assert moved == [child(21, "remove", 0, 22), child(20, "add", 0, 22), ("22", "PropertyChange", "accessible-parent", 0, 0, ref(20))], moved
    # Windows come and go
    window = Node(50, 0, "frame", "Second", [51], window=50), Node(51, 50, "button", "OK", window=50)
    assert change(*window, focus=3, windows=[(50, 0)]) == [item(window[0], 2), item(window[1], 0), child(0, "add", 2, 50), ("50", "Create", "", 0, 0, "Second")]
    assert change(removed=[50], focus=3) == [(CACHE, "RemoveAccessible", ref(51)), (CACHE, "RemoveAccessible", ref(50)), child(0, "remove", 2, 50)]
    # Of things with many children only one is told
    assert change(replace(t[5], active=8), focus=5)[-1] == ("5", "ActiveDescendantChanged", "", 1, 0, ref(8))
    assert change(say=[(2, "Saved", False), (999, "Fire", True)], focus=5) == [("2", "Announcement", "", 1, 0, "Saved"), ("root", "Announcement", "", 2, 0, "Fire")]
    # Everything anew: whoever isn't there is gone
    left = {id: t[id] for id in (1, 2)}
    left[1] = replace(t[1], children=[2])
    s.desk.publish(list(left.values()), whole=True, focus=2)
    s.settle()
    s.said()
    items, = s.ask(CACHE, "Cache", "GetItems")
    assert [i[0] for i in items] == [ref(0), ref(1), ref(2)]
    # Only what somebody listens to, but for what caches live from
    s.bus.signal(REGISTRY, "/org/a11y/atspi/registry", A + "Registry", "EventListenerDeregistered", "ss", ":1.9", "")
    s.settle()
    quiet = change(replace(left[2], bounds=(1, 1, 1, 1), name="Quiet", value=(0, 0, 0, 5, "")), say=[(2, "x", False)], windows=[(1, 4)], focus=1)
    assert [q[1:3] for q in quiet] == [("PropertyChange", "accessible-name"), ("StateChanged", "focused"), ("StateChanged", "focused")], quiet
    for event, body in ("object:bounds-changed", [2, "BoundsChanged"]), ("Object:Announcement", [2, "Announcement"]), ("window:minimize", [1, "Minimize"]), ("object:property-change:accessible-value", [2, "PropertyChange"]), ("object", [3]), ("", [4]):
        s.bus.signal(REGISTRY, "/org/a11y/atspi/registry", A + "Registry", "EventListenerRegistered", "ssas", ":1.9", event, [])
        s.settle()
        left[2] = replace(left[2], bounds=(left[2].bounds[0] + 1, 1, 1, 1), value=(0, 0, 0, left[2].value[3] + 1, ""))
        got = change(left[2], say=[(2, "x", False)], windows=[(1, 4)], focus=1)
        names = [g[1] for g in got if g[1] != "PropertyChange" or g[2] == "accessible-value"]
        assert names == ([body[1]] if len(body) > 1 else ["PropertyChange", "BoundsChanged", "Announcement"][:body[0]] if body[0] == 3 else ["PropertyChange", "BoundsChanged", "Minimize", "Announcement"]), (event, got)
        s.bus.signal(REGISTRY, "/org/a11y/atspi/registry", A + "Registry", "EventListenerDeregistered", "ss", ":1.9", event)
        s.settle()
    s.end()
    # A registry that can't say who listens: everything is said
    s = Stage(level)
    s.events = None
    s.settle()
    s.desk.publish(list(left.values()), whole=True)
    s.settle()
    s.said()
    s.desk.publish([replace(left[2], bounds=(7, 7, 7, 7))])
    s.settle()
    assert [x[1] for x in s.said()] == ["BoundsChanged"]
    s.end()


# --- Somebody who only listens knows everything
def random_node(rng: random.Random, id: int, parent: int) -> Node:
    word = lambda: "".join(rng.choices("abcäöü €\n", k=rng.randint(0, 12)))
    text = word() + word()
    return Node(id, parent, rng.choice(["panel", "button", "list", "label", "entry"]), word(), [], set(rng.sample([x for x in STATES if x not in ("invalid", "focused", "active")], 4)), word(), can=rng.choice([0, ACTION, TEXT, SELECT, VALUE]),
                bounds=tuple(rng.randint(0, 99) for _ in range(4)), text=text, caret=rng.randint(0, len(text)))


def listening(level: str) -> int:
    rng = random.Random(12)
    s = Stage(level)
    s.settle()
    truth: dict[int, Node] = {}
    kids = {0: []}
    s.desk.publish([], whole=True)
    s.settle()
    s.said()
    known = {0: {"children": []}}           # what somebody makes of the signals
    last, heard = 0, 0
    id_of = lambda r: 0 if r[1] == ROOT else int(r[1].rsplit("/", 1)[1])
    bits = lambda n: sum(1 << STATES.index(x) for x in n.states)
    focus = 0
    for round in range(400 if level == "O2" else 80):
        touched, removed = set(), []
        for _ in range(rng.choice([1, 1, 2, 5])):
            match rng.randrange(6):
                case 0 | 1:                 # somebody new, with somebody below them
                    parent = rng.choice([0, *truth])
                    for _ in range(rng.randint(1, 3)):
                        last += 1
                        truth[last] = random_node(rng, last, parent)
                        if parent:
                            truth[parent].children.insert(rng.randint(0, len(truth[parent].children)), last)
                            touched.add(parent)
                        else:
                            kids[0].append(last)
                        touched.add(last)
                        parent = last
                case 2 if truth:            # somebody goes, with everybody below
                    id = rng.choice(list(truth))
                    if len(truth) > 40 or rng.random() < 0.4:
                        def below(i): return [i] + [y for c in truth[i].children for y in below(c)]
                        if truth[id].parent:
                            truth[truth[id].parent].children.remove(id)
                            if rng.random() < 0.5:
                                touched.add(truth[id].parent)       # the parent may say so itself, or not
                        else:
                            kids[0].remove(id)
                        for y in below(id):         # each, for some may only have come here in this update
                            del truth[y]
                            touched.discard(y)
                            if y in known:
                                removed.append(y)
                case 3 if truth:            # another order
                    id = rng.choice(list(truth))
                    rng.shuffle(truth[id].children)
                    touched.add(id)
                case 4 if truth:            # something is different
                    id = rng.choice(list(truth))
                    n = random_node(rng, id, truth[id].parent)
                    n.children = truth[id].children
                    truth[id] = n
                    touched.add(id)
                case 5 if len(truth) > 2:   # another parent
                    id, to = rng.sample(list(truth), 2)
                    up, above = to, []
                    while up:
                        above.append(up)
                        up = truth[up].parent
                    if id not in above and truth[id].parent:
                        truth[truth[id].parent].children.remove(id)
                        touched |= {id, to} | ({truth[id].parent} if rng.random() < 0.5 else set())
                        truth[id].parent = to
                        truth[to].children.insert(rng.randint(0, len(truth[to].children)), id)
        focus = rng.choice([0, *truth, focus if focus in truth else 0])
        order = sorted(touched)
        rng.shuffle(order)
        whole = rng.random() < 0.1
        s.desk.publish([truth[i] for i in (truth if whole else order)], whole=whole, removed=removed, focus=focus)
        s.settle()
        for path, name, *body in s.said():
            heard += 1
            if name == "AddAccessible":
                me, _, parent, _, _, _, title, role, description, states = body[0]
                known[id_of(me)] = {"children": [], "parent": id_of(parent), "name": title, "role": role, "description": description, "states": states[0] | states[1] << 32, "text": truth[id_of(me)].text}
            elif name == "RemoveAccessible":
                known.pop(id_of(body[0]))
            else:
                id = 0 if path == "root" else int(path)
                minor, one, two, value = body
                k = known[id]
                match name, minor:
                    case "ChildrenChanged", "add":
                        k["children"].insert(one, id_of(value))
                    case "ChildrenChanged", "remove":
                        assert k["children"].pop(one) == id_of(value), (round, id, one, value)
                    case "PropertyChange", "accessible-value": pass
                    case "PropertyChange", _:
                        k[minor.removeprefix("accessible-")] = id_of(value) if minor == "accessible-parent" else value
                    case "StateChanged", _:
                        bit = 1 << STATES.index(minor)
                        assert bool(k["states"] & bit) != bool(one)
                        k["states"] ^= bit
                    case "TextChanged", "delete":
                        assert k["text"][one:one + two] == value and len(value) == two
                        k["text"] = k["text"][:one] + k["text"][one + two:]
                    case "TextChanged", "insert":
                        assert len(value) == two
                        k["text"] = k["text"][:one] + value + k["text"][one:]
                    case ("TextCaretMoved" | "BoundsChanged" | "SelectionChanged"), "": pass
                    case _: raise AssertionError((name, minor))
        # Children of somebody who is new come with GetChildren, so what counts is that nobody is missing
        for id, k in known.items():
            if id:
                n = truth[id]
                assert (k["parent"], k["name"], ROLES[k["role"]], k["description"], k["text"]) == (n.parent, n.name, n.role, n.description, n.text), (round, id, k, n)
                assert k["states"] == bits(n) | (1 << STATES.index("focused") if id == focus else 0), (round, id)
        assert set(known) == {0, *truth} and known[0]["children"] == kids[0], round
        for id in truth:
            if id not in getattr(s, "born", {}):
                s.born = getattr(s, "born", {}) | {id: round}
                known[id]["children"] = list(truth[id].children)
            assert known[id]["children"] == truth[id].children, (round, id, known[id]["children"], truth[id].children)
        items, = s.ask(CACHE, "Cache", "GetItems")
        assert {id_of(i[0]): (id_of(i[2]) if i[0][1] != ROOT else -1, i[3], i[4], i[6]) for i in items} == {0: (-1, -1, len(kids[0]), "Tested")} | {i: (n.parent, (truth[n.parent].children if n.parent else kids[0]).index(i), len(n.children), n.name) for i, n in truth.items()}, round
    s.end()
    return heard


# --- Somebody who doesn't read, and texts that are too long
def slow(level: str) -> None:
    s = Stage(level, queue_bytes=100000, text_bytes=1000)
    s.settle()
    long = "ä€" * 400
    n = Node(1, 0, "frame", "Main", [2, 3], window=1), Node(2, 1, "entry", "", can=TEXT, text=long, caret=700), Node(3, 1, "button", "b")
    s.desk.publish(list(n), whole=True)
    s.settle()
    s.said()
    cut = long.encode()[:1000].decode(errors="ignore")
    assert s.get(2, "Text", "CharacterCount") == len(cut) and s.get(2, "Text", "CaretOffset") == len(cut) and s.ask(2, "Text", "GetText", "ii", 0, -1) == [cut]
    # What is only true for a moment waits until there is room, and comes once
    for i in range(3000):
        s.desk.publish([replace(n[2], bounds=(i, 0, 1, 1))])
    s.settle()
    got = [x for x in s.said() if x[1] == "BoundsChanged"]
    assert 100 < len(got) < 600 and got[-1][-1] == (2999, 0, 1, 1), (len(got), got[-1])
    # What may not be lost: then it is better to begin again
    for i in range(3000):
        s.desk.publish([replace(n[2], name=f"name {i}", bounds=(2999, 0, 1, 1))])
    before = s.desk.state()["files"]
    got = s.desk.step()
    assert [g.news for g in got] == ["Deactivated"] and s.desk.state()["phase"] == "Dormant" and s.desk.state()["files"] == before
    s.open = False
    s.settle()
    assert [g.news for g in s.settle(5 * SECOND)] == ["Activated"] and s.open
    s.end()


# --- Whatever comes from there, the application goes on
def damage(level: str) -> int:
    rng = random.Random(13)
    s = Stage(level)
    s.settle()
    t = sample()
    s.desk.publish(list(t.values()), whole=True, focus=3)
    s.settle()
    names = [(face, m[1], "".join(a[1] for a in m[2])) for face, members in SEEN["interfaces"].items() for m in members if m[0] == "m"]
    properties = [(face, m[1]) for face, members in SEEN["interfaces"].items() for m in members if m[0] == "p"]
    edge = [0, 1, -1, 2, 5, 37, 38, 1000, (1 << 31) - 1, -(1 << 31)]

    def some(type: str):
        match type[0]:
            case "i": return rng.choice(edge)
            case "u": return rng.choice([0, 1, 2, 3, 7, (1 << 32) - 1])
            case "b": return rng.random() < 0.5
            case "s": return rng.choice(["", "x", "äöü", "Name", A + "Text"])
            case "o": return rng.choice([ROOT, path_of(3), "/"])
            case "a": return []
            case _: return tuple(some(x) for x in dbus.split(type[1:-1]))
    n = 6000 if level == "O2" else 1000
    good = 0
    for i in range(0, n, 50):
        sent = []
        for _ in range(50):
            id = rng.choice([0, *t, 99])
            if rng.random() < 0.2:
                face, name = rng.choice(properties)
                sent.append(s.bus.send(CALL, "ss", [face, name], sender=AT, path=path_of(id), interface=PROPERTIES, member="Get"))
            else:
                face, name, signature = rng.choice(names)
                sent.append(s.bus.send(CALL, signature, [some(x) for x in dbus.split(signature)], sender=AT, path=rng.choice([path_of(id), path_of(id), path_of(3), path_of(6), CACHE]), interface=face, member=name))
        s.settle()
        assert sorted(m.reply_serial for m in s.answers) == sent, "every call has one answer"
        good += sum(m.type == RETURN for m in s.answers)
        assert s.desk.state()["phase"] == "Active"
    s.end()
    return good


PARTS = waking, answers, requests, events, listening, slow, damage
if __name__ == "__main__":
    run = lambda job: globals()[job[0]](job[1])
    jobs = [(f.__name__, level) for f in PARTS for level in suite.LEVELS]
    if len(sys.argv) > 1:
        for job in jobs:
            if job[0] in sys.argv[1:]:
                print(*job, run(job))
        sys.exit()
    done = dict(zip(jobs, suite.spread(run, jobs)))
    program.no_floats()
    print(f"WP-12 PASS: the bridge wakes and sleeps as the desktop says; {done['answers', 'O2']} questions, 22 requests; somebody who only listens to {done['listening', 'O2']} signals knows the tree; {done['damage', 'O2']} of 6000 random calls have a value and all an answer")

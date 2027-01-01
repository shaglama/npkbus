"""WP-BUS-14 to WP-BUS-20, WP-BUS-22 and WP-BUS-29: portals, notifications, staying awake, media keys, logind and input methods. The others are played by Python, which holds every call against the types that the real ones
have (tests/vectors/desktop.json: read from xdg-desktop-portal 1.21, systemd's logind, ibus-portal 1.5.34, and the source of fcitx5 5.1.12)."""

import os
import random
import sys
import urllib.parse

import suite
import dbus
from dbus import CALL, ERROR, RETURN, SIGNAL, Variant
from desktop import *

program = suite.Program(suite.ROOT / "tests/wp12_desktop.npk")
E = "org.freedesktop.DBus.Error."
REAL = json.loads((suite.ROOT / "tests/vectors/desktop.json").read_text())
PORTAL, PORTAL_PATH, P = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal."
NOTES, SAVER, LOGIN = "org.freedesktop.Notifications", "org.freedesktop.ScreenSaver", "org.freedesktop.login1"
IBUS, FCITX = "org.freedesktop.portal.IBus", "org.freedesktop.portal.Fcitx"
SESSION = "/org/freedesktop/login1/session/_39"
WHO = {PORTAL: ":1.20", NOTES: ":1.21", SAVER: ":1.22", IBUS: ":1.23", FCITX: ":1.24"}
LOOK = "org.freedesktop.appearance"
CONTEXT = {IBUS: ("/org/freedesktop/IBus/InputContext_1", "org.freedesktop.IBus.InputContext"), FCITX: ("/org/freedesktop/portal/inputcontext/7", "org.fcitx.Fcitx.InputContext1")}


class Desktop(Stage):
    """Everybody whom a desktop has, as far as `names` lets them be there"""

    def __init__(self, level: str, *there: str, **more):
        self.settings = {LOOK: {"color-scheme": Variant("u", 0), "contrast": Variant("u", 0)}}
        self.version = 2
        self.early = False              # whether the answer to a request comes before its handle
        self.result: tuple | None = (0, {"uris": Variant("as", ["file:///a"])})             # None: it is still open
        self.handles: list[tuple[str, dbus.Message]] = []
        self.own_handles = False        # an old portal, which makes up its own
        self.abilities: list[str] = ["body", "actions"]
        self.calls: list[dbus.Message] = []
        self.refused: dict[str, str] = {}                # member -> error
        self.held: list[dbus.Message] = []               # members of `hold` aren't answered yet
        self.hold: set[str] = set()
        self.devices: list[int] = []
        self.number = 100
        super().__init__(level, program, {n: WHO[n] for n in there if n in WHO}, **{"system": LOGIN in there} | more)
        if self.system:
            self.system.names[LOGIN] = ":1.1"

    def end(self) -> None:
        super().end()
        for f in self.devices:
            os.close(f)

    def take(self) -> list[dbus.Message]:
        """The calls that came since the last time, but for those at the start"""
        out, self.calls = self.calls, []
        return out

    def respond(self, handle: str, how: int, results: dict, sender: str = WHO[PORTAL], to: str = ":1.7") -> None:
        self.session.signal(sender, handle, P + "Request", "Response", "ua{sv}", how, results, to=to)

    def serve(self, bus: Bus, m: dbus.Message) -> bool:
        face = REAL.get(m.interface)
        if m.interface not in ("org.freedesktop.DBus.Properties", P + "Request", NOTES, SAVER):
            assert face and face[m.member][0] == "m" and face[m.member][1] == m.signature, m
        me = bus.names.get(m.destination, m.destination)
        if m.interface != "org.freedesktop.DBus.Properties" and m.member != "ReadAll":
            self.calls.append(m)
        if m.member in self.hold:
            self.held.append(m)
            return True
        if m.member in self.refused:
            bus.refuse(m, self.refused[m.member], "no", sender=me)
            return True
        return self.answer(bus, m, me)

    def answer(self, bus: Bus, m: dbus.Message, me: str) -> bool:
        reply = lambda signature="", *values, files=[]: m.flags & 1 or bus.answer(m, signature, *values, sender=me, files=files)
        match m.interface.removeprefix(P), m.member:
            case "org.freedesktop.DBus.Properties", "Get":
                assert m.destination == PORTAL and m.body == [P + "Settings", "version"]
                reply("v", Variant("u", self.version))
            case "Settings", "ReadAll":
                assert m.body == [[LOOK]]
                reply("a{sa{sv}}", self.settings)
            case "Settings", ("ReadOne" | "Read"):
                assert m.member == ("ReadOne" if self.version >= 2 else "Read"), m
                space, key = m.body
                if key not in self.settings.get(space, {}):
                    bus.refuse(m, "org.freedesktop.portal.Error.NotFound", "no such setting", sender=me)
                else:
                    v = self.settings[space][key]
                    reply("v", v if self.version >= 2 else Variant("v", v))
            case ("FileChooser" | "OpenURI" | "Inhibit"), _:
                options = m.body[-1]
                handle = f"{PORTAL_PATH}/request/1_7/{options['handle_token'].value}"
                assert options["handle_token"].type == "s"
                if self.own_handles:
                    handle = f"{PORTAL_PATH}/request/old_{len(self.handles)}"
                self.handles.append((handle, m))
                if m.interface == P + "Inhibit":
                    reply("o", handle)
                elif self.early and self.result:
                    self.respond(handle, *self.result)
                    reply("o", handle)
                else:
                    reply("o", handle)
                    if self.result:
                        self.respond(handle, *self.result)
            case "Request", "Close":
                pass
            case "Notification", _:
                reply()
            case "org.freedesktop.Notifications", "GetCapabilities":
                reply("as", self.abilities)
            case "org.freedesktop.Notifications", "Notify":
                assert m.signature == "susssasa{sv}i"
                self.number += 1
                reply("u", m.body[1] or self.number)
            case "org.freedesktop.Notifications", "CloseNotification":
                assert m.signature == "u"
            case "org.freedesktop.ScreenSaver", "Inhibit":
                assert m.signature == "ss" and m.path == "/org/freedesktop/ScreenSaver"
                reply("u", 4242)
            case "org.freedesktop.ScreenSaver", "UnInhibit":
                assert m.signature == "u"
            case "org.freedesktop.login1.Manager", ("GetSessionByPID" | "GetSession"):
                reply("o", SESSION)
            case "org.freedesktop.login1.Manager", "Inhibit":
                reply("h", 0, files=[self.file(b"lock")])
            case "org.freedesktop.DBus.Properties", "GetAll":
                assert m.path == SESSION and m.body == ["org.freedesktop.login1.Session"]
                reply("a{sv}", {"Id": Variant("s", "39"), "Seat": Variant("(so)", ("seat0", "/org/freedesktop/login1/seat/seat0")), "Active": Variant("b", True), "VTNr": Variant("u", 3)})
            case "org.freedesktop.login1.Session", "TakeDevice":
                reply("hb", 0, False, files=[self.file(b"%d:%d" % tuple(m.body))])
            case "org.freedesktop.login1.Session", _:
                reply()
            case "org.freedesktop.login1.Seat", _:
                assert m.path == "/org/freedesktop/login1/seat/seat0"
                reply()
            case "org.freedesktop.IBus.Portal", _:
                reply("o", CONTEXT[IBUS][0])
            case "org.fcitx.Fcitx.InputMethod1", _:
                reply("oay", CONTEXT[FCITX][0], list(b"0123456789abcdef"))
            case ("org.freedesktop.IBus.InputContext" | "org.fcitx.Fcitx.InputContext1"), "ProcessKeyEvent":
                reply("b", True)
            case ("org.freedesktop.IBus.InputContext" | "org.fcitx.Fcitx.InputContext1"), _:
                reply()
            case _:
                return False
        return True

    def file(self, data: bytes) -> int:
        f = os.memfd_create("device")
        os.write(f, data)
        self.devices.append(f)
        return f

    def look(self) -> dict:
        s, accent, r, g, b, contrast, motion = struct.unpack("<7q", self.desk.say(30)[1])
        return {"scheme": s, "accent": (r, g, b) if accent else None, "contrast": bool(contrast), "motion": bool(motion)}


def refused(name: str, act, *args, **more) -> None:
    try:
        act(*args, **more)
    except Refused as why:
        assert str(why) == name, (name, why)
    else:
        raise AssertionError(f"not refused with {name}")


names = lambda news: [n.news for n in news]


# --- How the desktop looks
def settings(level: str) -> None:
    s = Desktop(level, PORTAL)
    s.settings[LOOK] = {"color-scheme": Variant("u", 1), "accent-color": Variant("(ddd)", (0.2, 0.4, 1.0))}
    assert names(s.settle()) == ["BusReady", "SystemThemeChanged"] and s.look() == {"scheme": 1, "accent": (200000, 400000, 10**6), "contrast": False, "motion": False} and s.desk.can()["portal"] == "Yes"

    def change(key: str, value: Variant, space: str = LOOK, sender: str = WHO[PORTAL]) -> list[str]:
        s.session.signal(sender, PORTAL_PATH, P + "Settings", "SettingChanged", "ssv", space, key, value)
        return names(s.settle())
    for key, value, field_, want in (("color-scheme", Variant("u", 2), "scheme", 2), ("color-scheme", Variant("u", 7), "scheme", 0), ("color-scheme", Variant("v", Variant("u", 1)), "scheme", 1), ("color-scheme", Variant("s", "dark"), "scheme", 0),
                                     ("contrast", Variant("u", 1), "contrast", True), ("contrast", Variant("u", 2), "contrast", False), ("reduced-motion", Variant("u", 1), "motion", True), ("reduced-motion", Variant("b", True), "motion", False),
                                     ("accent-color", Variant("(ddd)", (0.0, 1.0, 0.123456)), "accent", (0, 10**6, 123456)), ("accent-color", Variant("(ddd)", (0.0, 1.0000001, 0.1)), "accent", None), ("accent-color", Variant("(ddd)", (-0.0, 0.5, 0.1)), "accent", (0, 500000, 100000)),
                                     ("accent-color", Variant("(ddd)", (-1e-9, 0.5, 0.1)), "accent", None), ("accent-color", Variant("(ddd)", (0.5, 0.5, 0.5)), "accent", (500000,) * 3), ("accent-color", Variant("(ddd)", (float("nan"), 0.5, 0.1)), "accent", None)):
        assert change(key, value) == ["SystemThemeChanged"] and s.look()[field_] == want, (key, value, s.look())
    assert change("color-scheme", Variant("u", 0)) == [] and change("color-scheme", Variant("u", 1), sender=":1.66") == [] and change("color-scheme", Variant("u", 1), space="org.x") == [] and change("wallpaper", Variant("s", "x")) == []
    # Other settings, of every type; a second version and a first
    s.settings["org.x"] = {"b": Variant("b", True), "i": Variant("i", -5), "u": Variant("u", 7), "x": Variant("x", -(1 << 40)), "t": Variant("t", 9), "d": Variant("d", 1.25), "s": Variant("s", "Größe"), "as": Variant("as", ["a"])}
    read = lambda space, key: s.desk.say(31, data=pack(space, key))[0]
    for s.version in 2, 1:
        if s.version == 1:
            s.end()
            s = Desktop(level, PORTAL)
            s.version = 1
            s.settings["org.x"] = {"b": Variant("b", True), "s": Variant("s", "Größe"), "d": Variant("d", 1.25)}
            s.settle()
        for key, v in s.settings["org.x"].items():
            id = read("org.x", key)
            n, = s.settle()
            want = {"b": (98, 1, b""), "i": (105, -5, b""), "u": (117, 7, b""), "x": (120, -(1 << 40), b""), "t": (116, 9, b""), "d": (100, 1250000, b""), "s": (115, 0, "Größe".encode()), "as": (0, 0, b"")}[key]
            assert (n.news, n.id, n.outcome, n.b, n.a, n.text) == ("SettingRead", id, "Done", *want), n
        id = read("org.x", "nothing")
        n, = s.settle()
        assert (n.id, n.outcome) == (id, "Refused")
    s.end()
    # Nobody is there: said once
    s = Desktop(level)
    assert names(s.settle()) == ["BusReady", "PortalUnavailable"] and s.desk.can()["portal"] == "No" and s.look() == {"scheme": 0, "accent": None, "contrast": False, "motion": False}
    refused("PortalUnavailable", read, "org.x", "b")
    refused("PortalUnavailable", s.desk.say, 34, 0, data=pack("", "https://x.org", ""))
    s.session.give(PORTAL, WHO[PORTAL])                                         # and comes later
    s.settle()
    s.settings[LOOK]["color-scheme"] = Variant("u", 1)
    assert change("color-scheme", Variant("u", 1)) == ["SystemThemeChanged"] and s.desk.can()["portal"] == "Yes"
    s.end()


# --- Files and links
def dialogs(level: str) -> int:
    rng = random.Random(15)
    s = Desktop(level, PORTAL)
    s.settle()
    F = [("Pictures", [(False, "*.png"), (True, "image/jpeg")]), ("Everything", [(False, "*")])]
    dialog = lambda kind=0, parent="x11:3a", title="Öffnen", label="", many=False, name="", folder=b"", file=b"", filter=-1, filters=[]: s.desk.say(32, data=pack(kind, parent, title, label, many, name, folder, file, filter) + struct.pack("<q", len(filters)) +
                                                                                                                                                            b"".join(pack(n) + pack(r) for n, r in filters))[0]
    s.take()
    v = lambda t, x: Variant(t, x)
    asked = lambda: s.take()[0]
    shape = [(n, [(int(t), p) for t, p in r]) for n, r in F]
    # What is asked for
    for more, member, want in ((dict(label="Los", many=True, folder="/home/ä".encode(), filters=F, filter=1), "OpenFile", {"accept_label": v("s", "Los"), "modal": v("b", True), "multiple": v("b", True), "directory": v("b", False), "filters": v("a(sa(us))", shape),
                                                                                                                              "current_filter": v("(sa(us))", shape[1]), "current_folder": v("ay", [*"/home/ä".encode(), 0])}),
                               (dict(kind=2, parent=""), "OpenFile", {"modal": v("b", False), "multiple": v("b", False), "directory": v("b", True)}),
                               (dict(kind=1, name="neu.txt", folder=b"/tmp/\xff", file=b"/tmp/\xff/a"), "SaveFile", {"modal": v("b", True), "current_name": v("s", "neu.txt"), "current_folder": v("ay", [*b"/tmp/\xff", 0]), "current_file": v("ay", [*b"/tmp/\xff/a", 0])})):
        id = dialog(**more)
        n, = s.settle()
        m = asked()
        token = m.body[2].pop("handle_token").value
        assert m.member == member and m.body[:2] == [more.get("parent", "x11:3a"), "Öffnen"] and m.body[2] == want, m
        assert (n.news, n.id, n.outcome, n.texts, n.a) == ("FileDialogCompleted", id, "Done", [b"/a"], -1)
        assert any(f"path='{PORTAL_PATH}/request/1_7/{token}'" in x.body[0] for x in s.session.asked if x.member == "AddMatch")
    refused("BadUse", dialog, folder=b"/a\0b")
    refused("BadUse", dialog, filter=2, filters=F)
    # What comes back
    raw = [b"/tmp/a b", "/tmp/Größe".encode(), b"/tmp/\xff\x01%", b"/", b"/" + bytes(range(1, 256))]
    uri = lambda p: "file://" + urllib.parse.quote(p)
    s.result = (0, {"uris": v("as", [*map(uri, raw), "file://localhost/x", "smb://host/x", "file://elsewhere/x", "file:///a%zz%2", "file:///nul%00", "file://"]), "current_filter": v("(sa(us))", shape[1]), "choices": v("a(ss)", [("a", "b")])})
    dialog(many=True, filters=F)
    n, = s.settle()
    assert n.texts == [*raw, b"/x", b"smb://host/x", b"file://elsewhere/x", b"/a%zz%2", b"/nul%00", b"file://"] and n.a == 1, n.texts
    for how, outcome in (1, "Cancelled"), (2, "Ended"), (99, "Ended"):
        s.result = (how, {})
        id = dialog()
        assert [(n.news, n.id, n.outcome, n.texts) for n in s.settle()] == [("FileDialogCompleted", id, outcome, [])]
    for error, outcome in (E + "UnknownMethod", "Unavailable"), (E + "Failed", "Refused"), ("org.freedesktop.portal.Error.NotAllowed", "Refused"):
        s.refused = {"OpenFile": error}
        id = dialog()
        assert [(n.id, n.outcome) for n in s.settle()] == [(id, outcome)]
    s.refused = {}
    # The answer is faster than the handle: a thousand times, and not one is lost
    s.early, count = True, 1000 if level == "O2" else 200
    got = []
    for _ in range(count // 20):
        ids = []
        for _ in range(20):
            s.result = (0, {"uris": v("as", [f"file:///{len(got) + len(ids)}"])})
            ids.append(dialog())
            if rng.random() < 0.5:
                got += s.settle()
        got += s.settle()
    assert len(got) == count == len({n.id for n in got}) and all(n.outcome == "Done" and len(n.texts) == 1 for n in got)
    s.early = False
    assert s.desk.state()["deadline"] == NEVER and len([r for r in s.session.rules if "Request" in r]) == 0             # nothing is left behind
    # An old portal, that has other handles
    s.own_handles, s.result = True, None
    id = dialog()
    assert s.settle() == [] and sum("Request" in r for r in s.session.rules) == 2
    s.respond(s.handles[-1][0], 0, {"uris": v("as", ["file:///old"])})
    assert [(n.id, n.texts) for n in s.settle()] == [(id, [b"/old"])] and not any("Request" in r for r in s.session.rules)
    s.own_handles = False
    # Somebody else says that they are the portal
    id = dialog()
    s.settle()
    handle = s.handles[-1][0]
    s.respond(handle, 0, {"uris": v("as", ["file:///etc/passwd"])}, sender=":1.66")
    assert s.settle() == []
    s.session.signal(WHO[PORTAL], handle, P + "Request", "Response", "s", "nonsense", to=":1.7")
    assert s.settle() == []
    s.respond(handle, 1, {})
    assert [(n.id, n.outcome) for n in s.settle()] == [(id, "Cancelled")]
    s.respond(handle, 0, {"uris": v("as", ["file:///twice"])})
    assert s.settle() == []
    # The application changes its mind, and the portal goes
    id = dialog()
    s.settle()
    s.take()
    s.desk.say(33, id)
    s.settle()
    m = asked()
    assert (m.interface, m.member, m.path) == (P + "Request", "Close", s.handles[-1][0])
    s.respond(s.handles[-1][0], 0, {"uris": v("as", ["file:///late"])})
    assert s.settle() == []
    ids = [dialog() for _ in range(3)]
    s.settle()
    s.session.give(PORTAL, "")
    assert [(n.news, n.id, n.outcome) for n in s.settle()] == [("FileDialogCompleted", i, "PeerGone") for i in ids]
    s.session.give(PORTAL, WHO[PORTAL])
    s.settle()
    # Links
    s.result = (0, {})
    s.take()
    link = lambda uri, parent="wayland:x", activation="", ask=False: s.desk.say(34, ask, data=pack(parent, uri, activation))[0]
    id = link("https://example.org/ä?b", activation="tok", ask=True)
    assert [(n.news, n.id, n.outcome) for n in s.settle()] == [("UriOpened", id, "Done")]
    m = asked()
    m.body[2].pop("handle_token")
    assert m.member == "OpenURI" and m.body == ["wayland:x", "https://example.org/ä?b", {"activation_token": v("s", "tok"), "ask": v("b", True)}]
    for wrong in "file:///etc/passwd", "FILE:///x", "FiLe:x", "":
        refused("BadUse", link, wrong)
    for folder in 0, 1:
        f = s.desk.file(b"to be opened")
        id = s.desk.say(35, f, folder | 2, data=pack("", "tok"))[0]
        s.desk.shut(f)
        assert [(n.news, n.id, n.outcome) for n in s.settle()] == [("UriOpened", id, "Done")]
        m = asked()
        m.body[2].pop("handle_token")
        assert m.member == ["OpenFile", "OpenDirectory"][folder] and m.body == ["", 0, {"activation_token": v("s", "tok")} | ({} if folder else {"writable": v("b", True)})] and os.pread(m.files[0], 99, 0) == b"to be opened"
        os.close(m.files[0])
    # The whole bus goes
    s.result = None
    id = dialog()
    s.settle()
    waits = dialog()
    s.session.socket.close()
    s.session.there = False
    got = s.settle()
    assert {(n.news, n.id, n.outcome) for n in got} == {("BusDisconnected", 0, "None"), ("FileDialogCompleted", id, "PeerGone"), ("FileDialogCompleted", waits, "PeerGone")}, got
    refused("Disconnected", dialog)
    s.end()
    return count


# --- Notifications
def notifications(level: str) -> None:
    s = Desktop(level, PORTAL, NOTES)
    s.settle()
    s.take()
    v = lambda t, x: Variant(t, x)
    notify = lambda id, title="T", body="a <b> & c", urgency=1, buttons=[]: s.desk.say(36, urgency, data=pack(id, title, body, buttons))
    notify("mail", buttons=[("reply", "Antworten"), ("drop", "Weg")], urgency=2)
    assert s.settle() == []
    m, = s.take()
    assert m.member == "AddNotification" and m.body == ["mail", {"title": v("s", "T"), "body": v("s", "a <b> & c"), "priority": v("s", "urgent"), "default-action": v("s", "default"),
                                                                 "buttons": v("aa{sv}", [{"label": v("s", "Antworten"), "action": v("s", "reply")}, {"label": v("s", "Weg"), "action": v("s", "drop")}])}]
    s.session.signal(WHO[PORTAL], PORTAL_PATH, P + "Notification", "ActionInvoked", "ssav", "mail", "reply", [], to=":1.7")
    assert [(n.news, n.text, n.texts) for n in s.settle()] == [("NotificationActivated", b"mail", [b"reply"])]
    notify("mail")
    s.settle()
    s.desk.say(37, data=pack("mail"))
    s.settle()
    assert [(m.member, m.body[0]) for m in s.take()] == [("AddNotification", "mail"), ("RemoveNotification", "mail")]
    # The portal doesn't know who this is: then the server, that reads markup or doesn't
    s.refused = {"AddNotification": "org.freedesktop.portal.Error.NotAllowed"}
    for abilities, body in (["body", "body-markup", "actions"], "a &lt;b&gt; &amp; c"), (["body"], "a <b> & c"):
        s.abilities = abilities
        notify("one", buttons=[("ok", "Gut")]), notify("two", urgency=0)
        assert s.settle() == []
        calls = [m for m in s.take() if m.interface == NOTES]
        assert [m.member for m in calls] == ["GetCapabilities", "Notify", "Notify"], calls
        assert calls[1].body == ["Tested", 0, "", "T", body, ["default", "", "ok", "Gut"] if "actions" in abilities else [], {"urgency": v("y", 1), "desktop-entry": v("s", "org.x.Tested")}, -1] and calls[2].body[6]["urgency"] == v("y", 0)
        one = s.number - 1
        notify("one", title="Changed")                                          # takes the place of the first
        s.settle()
        assert [m.body[:2] for m in s.take()] == [["Tested", one]]
        for number, action in (one, "ok"), (one, "default"), (9999, "ok"):
            s.session.signal(WHO[NOTES], "/org/freedesktop/Notifications", NOTES, "ActionInvoked", "us", number, action)
        assert [(n.news, n.text, n.texts) for n in s.settle()] == [("NotificationActivated", b"one", [b"ok"]), ("NotificationActivated", b"one", [b"default"])]
        s.session.signal(WHO[NOTES], "/org/freedesktop/Notifications", NOTES, "NotificationClosed", "uu", one, 2)
        s.session.signal(":1.66", "/org/freedesktop/Notifications", NOTES, "NotificationClosed", "uu", one + 1, 2)
        assert [(n.news, n.text) for n in s.settle()] == [("NotificationClosed", b"one")]
        s.desk.say(37, data=pack("two")), s.desk.say(37, data=pack("nothing"))
        s.settle()
        assert [(m.member, m.body) for m in s.take()] == [("CloseNotification", [one + 1])]
        s.end()
        s = Desktop(level, PORTAL, NOTES)
        s.settle()
        s.take()
        s.refused = {"AddNotification": "org.freedesktop.portal.Error.NotAllowed"}
    s.end()
    s = Desktop(level)                                                          # nobody at all
    s.settle()
    notify("x")
    assert [(n.news, n.text) for n in s.settle()] == [("NotificationFailed", b"x")]
    refused("PortalUnavailable", notify, "y")
    s.end()


# --- Staying awake
def awake(level: str) -> None:
    v = lambda t, x: Variant(t, x)
    hold = lambda what=12, parent="x11:1", reason="Film": s.desk.say(38, what, data=pack(parent, reason))[0]
    s = Desktop(level, PORTAL, SAVER, LOGIN)
    s.settle()
    s.take()
    id = hold()
    assert [(n.news, n.id, n.outcome) for n in s.settle()] == [("InhibitReady", id, "Done")]
    m, = s.take()
    assert m.interface == P + "Inhibit" and m.body[:2] == ["x11:1", 12] and m.body[2]["reason"] == v("s", "Film")
    s.desk.say(39, id), s.desk.say(39, id)
    s.settle()
    assert [(m.member, m.path) for m in s.take()] == [("Close", s.handles[-1][0])]
    # Let go before anybody has said yes
    s.hold = {"Inhibit"}
    id = hold()
    s.settle()
    s.desk.say(39, id)
    s.hold = set()
    s.session.answer(s.held[0], "o", "/late/handle", sender=WHO[PORTAL])
    assert s.settle() == [] and [(m.member, m.path) for m in s.take()][1:] == [("Close", "/late/handle")]
    # The portal goes, and what it held with it
    id = hold()
    s.settle()
    s.session.give(PORTAL, "")
    assert [(n.news, n.id, n.outcome) for n in s.settle()] == [("InhibitReady", id, "PeerGone")]
    # Without it the screen saver, and logind for what that can't do
    s.take()
    id = hold()
    assert [(n.id, n.outcome) for n in s.settle()] == [(id, "Done")]
    assert [(m.interface, m.body) for m in s.take()] == [(SAVER, ["Tested", "Film"])]
    s.desk.say(39, id)
    s.settle()
    assert [(m.member, m.body) for m in s.take()] == [("UnInhibit", [4242])]
    files = s.desk.state()["files"]
    id = hold(what=4)
    assert [(n.id, n.outcome) for n in s.settle()] == [(id, "Done")] and s.desk.state()["files"] == files + 1
    assert [(m.interface, m.body) for m in s.take()] == [(LOGIN + ".Manager", ["sleep", "Tested", "Film", "block"])]
    s.desk.say(39, id)
    assert s.desk.state()["files"] == files
    s.session.give(SAVER, "")
    id = hold(what=8)
    s.settle()
    assert s.take()[-1].body == ["idle", "Tested", "Film", "block"]
    s.end()
    s = Desktop(level)
    s.settle()
    id = hold()
    assert [(n.id, n.outcome) for n in s.settle()] == [(id, "Unavailable")]
    s.end()


# --- Media keys
def player(level: str) -> None:
    v = lambda t, x: Variant(t, x)
    MP, ROOT_FACE, PLAYER, PROPS = "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player", "org.freedesktop.DBus.Properties"
    state = dict(playback=0, repeat=0, shuffle=False, fullscreen=False, rate=10**6, least=500000, most=2 * 10**6, volume=10**6, path="/t/1", length=60_000_000, title="Lied", album="Album", url="file:///a.flac", art="", artists=["Ä", "B"], can=0b0111111)
    s = Desktop(level)
    s.session.names["org.mpris.MediaPlayer2.tested"] = ":1.50"                  # somebody has the name
    serve = s.session.serve

    def bus_serve(m: dbus.Message) -> None:
        if m.member == "RequestName" and m.body[0] in s.session.names:
            assert m.body[1] == 4
            s.session.answer(m, "u", 3)
        else:
            serve(m)
    s.session.serve = bus_serve
    s.settle()
    s.desk.say(40, 777, data=pack("tested", "Der Spieler", "org.x.Tested", "file https", "audio/flac video/webm"))
    assert [(n.news, n.text) for n in s.settle() if n.news.startswith("Player")] == [("PlayerNamed", b"org.mpris.MediaPlayer2.tested.instance777")]

    def update(position: int = 0, jumped: bool = False, **changes) -> list[tuple]:
        state.update(changes)
        s.signals = []
        s.desk.say(41, position, jumped, data=pack(*state.values()))
        s.settle()
        return [(m.member, *m.body) for m in s.signals]

    def ask(face: str, member: str, signature: str = "", *values):
        s.answers = []
        s.session.send(CALL, signature, list(values), sender=":1.3", path=MP, interface=face, member=member)
        news = s.settle()
        a, = s.answers
        return (a.error_name.removeprefix(E) if a.type == ERROR else a.body), [(n.command, n.a, n.text.decode()) for n in news]
    meta = {"mpris:trackid": v("o", "/t/1"), "mpris:length": v("x", 60_000_000), "xesam:title": v("s", "Lied"), "xesam:album": v("s", "Album"), "xesam:url": v("s", "file:///a.flac"), "xesam:artist": v("as", ["Ä", "B"])}
    can = {"CanGoNext": v("b", True), "CanGoPrevious": v("b", True), "CanPlay": v("b", True), "CanPause": v("b", True), "CanSeek": v("b", True)}
    first = update()
    assert first == [("PropertiesChanged", PLAYER, {"Metadata": v("a{sv}", meta), "MinimumRate": v("d", 0.5), "MaximumRate": v("d", 2.0)} | can, [])], first
    assert update() == [] and update(playback=1, volume=250000) == [("PropertiesChanged", PLAYER, {"PlaybackStatus": v("s", "Playing"), "Volume": v("d", 0.25)}, [])]
    assert update(can=0b1111111, fullscreen=True) == [("PropertiesChanged", ROOT_FACE, {"Fullscreen": v("b", True), "CanRaise": v("b", True)}, [])] and update(5_000_000, True) == [("Seeked", 5_000_000)]
    get = lambda face, name: ask(PROPS, "Get", "ss", face, name)[0][0].value
    assert get(PLAYER, "Position") == 5_000_000
    s.settle(1_500_000_000)
    assert get(PLAYER, "Position") == 6_500_000                                 # it goes on by itself
    update(10_000_000, rate=2 * 10**6)
    s.settle(1_000_000_123)
    assert get(PLAYER, "Position") == 12_000_000
    update(10_000_000, playback=2, repeat=1, shuffle=True)
    s.settle(SECOND)
    assert get(PLAYER, "Position") == 10_000_000 and get(PLAYER, "PlaybackStatus") == "Paused" and get(PLAYER, "LoopStatus") == "Track" and get(PLAYER, "Metadata") == meta
    all = {k: x.value for k, x in ask(PROPS, "GetAll", "s", PLAYER)[0][0].items()}
    assert all == {"PlaybackStatus": "Paused", "LoopStatus": "Track", "Rate": 2.0, "Shuffle": True, "Metadata": meta, "Volume": 0.25, "Position": 10_000_000, "MinimumRate": 0.5, "MaximumRate": 2.0, "CanGoNext": True, "CanGoPrevious": True, "CanPlay": True,
                   "CanPause": True, "CanSeek": True, "CanControl": True}, all
    all = {k: x.value for k, x in ask(PROPS, "GetAll", "s", ROOT_FACE)[0][0].items()}
    assert all == {"CanQuit": False, "Fullscreen": True, "CanSetFullscreen": False, "CanRaise": True, "HasTrackList": False, "Identity": "Der Spieler", "DesktopEntry": "org.x.Tested", "SupportedUriSchemes": ["file", "https"], "SupportedMimeTypes": ["audio/flac", "video/webm"]}, all
    for member in "Play", "Pause", "PlayPause", "Stop", "Next", "Previous":
        assert ask(PLAYER, member) == ([], [(member, 0, "")])
    assert ask(PLAYER, "Seek", "x", -5) == ([], [("Seek", -5, "")]) and ask(PLAYER, "OpenUri", "s", "https://x/ä") == ([], [("OpenUri", 0, "https://x/ä")]) and ask(ROOT_FACE, "Raise") == ([], [("Raise", 0, "")]) and ask(ROOT_FACE, "Quit") == ([], [])
    assert ask(PLAYER, "SetPosition", "ox", "/t/1", 7) == ([], [("SetPosition", 7, "/t/1")]) and ask(PLAYER, "SetPosition", "ox", "/t/0", 7) == ([], []) and ask(PLAYER, "SetPosition", "ox", "/t/1", 60_000_001) == ([], [])
    set_ = lambda face, name, value: ask(PROPS, "Set", "ssv", face, name, value)
    assert set_(PLAYER, "Volume", v("d", 0.5)) == ([], [("SetVolume", 500000, "")]) and set_(PLAYER, "Volume", v("d", -1.0)) == ([], [("SetVolume", 0, "")]) and set_(PLAYER, "Rate", v("d", 1.5)) == ([], [("SetRate", 1500000, "")]) and set_(PLAYER, "Rate", v("d", 3.0)) == ([], [])
    assert set_(PLAYER, "Rate", v("d", 0.0)) == ([], [("Pause", 0, "")]) and set_(PLAYER, "Shuffle", v("b", True)) == ([], [("SetShuffle", 1, "")]) and set_(PLAYER, "LoopStatus", v("s", "Playlist")) == ([], [("SetLoop", 2, "")]) and set_(ROOT_FACE, "Fullscreen", v("b", True)) == ([], [])
    assert set_(PLAYER, "PlaybackStatus", v("s", "Playing"))[0] == "PropertyReadOnly" and ask(PLAYER, "Eject")[0] == "UnknownMethod"
    update(can=0b0100000)
    assert ask(PLAYER, "Next") == ([], []) and ask(PLAYER, "PlayPause") == ("NotSupported", []) and ask(PLAYER, "Seek", "x", 5) == ([], [])
    s.desk.say(42)
    s.settle()
    assert "org.mpris.MediaPlayer2.tested.instance777" not in s.session.names and ask(PLAYER, "Play")[0] == "UnknownObject"
    s.end()


# --- Screens and keyboards without a desktop
def logind(level: str) -> None:
    v = lambda t, x: Variant(t, x)
    s = Desktop(level, LOGIN)
    s.settle()
    session = lambda member, *body, signature="": s.system.signal(":1.1", SESSION, LOGIN + ".Session", member, signature, *body)
    calls = lambda: [(m.member, *m.body) for m in s.take()]
    d = s.desk
    refused("BadUse", d.say, 52, 226, 0)
    d.say(50)
    n, = s.settle()
    assert (n.news, n.a, n.b, n.text) == ("SessionReady", 3, 1, b"seat0") and calls() == [("GetSessionByPID", 0)] and d.can()["logind"] == "Yes"
    refused("BadUse", d.say, 52, 226, 0)                        # not before it is in control
    d.say(51, 0)
    assert [(n.news, n.outcome) for n in s.settle()] == [("ControlTaken", "Done")] and calls() == [("Activate",), ("TakeControl", False)]
    files = d.state()["files"]
    d.say(2, 1)                                                 # what is taken stays open
    d.say(52, 226, 0), d.say(52, 13, 64)
    refused("BadUse", d.say, 52, 226, 0)
    got = s.settle()
    assert [(n.news, n.outcome, n.a, n.b, n.c, n.content) for n in got] == [("VtDeviceTaken", "Done", 226, 0, 0, b"226:0"), ("VtDeviceTaken", "Done", 13, 64, 0, b"13:64")] and d.state()["files"] == files + 2
    screen, keyboard = got[0].file, got[1].file
    # Another terminal: whoever is asked says when they have stopped
    s.take()
    session("PauseDevice", 226, 0, "pause", signature="uus"), session("PauseDevice", 13, 64, "force", signature="uus"), session("PauseDevice", 13, 99, "pause", signature="uus")
    s.system.signal(":1.1", SESSION, PROPERTIES, "PropertiesChanged", "sa{sv}as", LOGIN + ".Session", {"Active": v("b", False)}, [])
    assert [(n.news, n.a, n.b, n.c) for n in s.settle()] == [("VtDevicePaused", 226, 0, 0), ("VtDevicePaused", 13, 64, 1), ("SessionActive", 0, 0, 0)] and calls() == []
    d.say(53, 226, 0)
    s.settle()
    assert calls() == [("PauseDeviceComplete", 226, 0)]
    # And back: the screen works again, and the keyboard is another file
    d.shut(keyboard)
    resume = lambda major, minor, data: s.system.send(SIGNAL, "uuh", [major, minor, 0], [s.file(data)], ":1.1", path=SESSION, interface=LOGIN + ".Session", member="ResumeDevice")
    resume(226, 0, b"again"), resume(13, 64, b"new"), resume(13, 99, b"nobody's")
    got = s.settle()
    assert [(n.news, n.a, n.b, n.content) for n in got] == [("VtDeviceResumed", 226, 0, b""), ("VtDeviceResumed", 13, 64, b"new")] and got[0].file == -1 and d.state()["files"] == files + 2
    refused("BadUse", d.say, 53, 226, 0)
    session("PauseDevice", 13, 64, "gone", signature="uus")
    assert [(n.news, n.c) for n in s.settle()] == [("VtDevicePaused", 2)] and calls() == [("ReleaseDevice", 13, 64)]
    d.shut(got[1].file)
    # Sleep, another terminal, somebody else's session, and one who isn't logind
    s.system.signal(":1.1", "/org/freedesktop/login1", LOGIN + ".Manager", "PrepareForSleep", "b", True)
    s.system.signal(":1.1", "/org/freedesktop/login1", LOGIN + ".Manager", "SessionRemoved", "so", "7", "/org/freedesktop/login1/session/_37")
    s.system.signal(":1.66", SESSION, LOGIN + ".Session", "PauseDevice", "uus", 226, 0, "gone", to=":1.7")
    d.say(55, 2)
    assert [(n.news, n.b) for n in s.settle()] == [("SleepComing", 1)] and calls() == [("SwitchTo", 2)]
    # Refused, and in the background
    s.refused = {"TakeDevice": E + "AccessDenied"}
    d.say(52, 13, 65)
    n, = s.settle()
    assert (n.news, n.outcome, n.b, n.file, n.text.decode()) == ("VtDeviceTaken", "Refused", 65, -1, E + "AccessDenied")
    s.refused, s.hold = {}, {"TakeDevice"}
    d.say(52, 13, 66)
    s.settle()
    d.say(54, 13, 66)                                           # not wanted any more, before it came
    d.say(52, 13, 67)
    s.settle()
    s.take()
    s.system.answer(s.held[0], "hb", 0, False, sender=":1.1", files=[s.file(b"late")])
    s.system.answer(s.held[1], "hb", 0, True, sender=":1.1", files=[s.file(b"behind")])
    n, = s.settle()
    assert (n.b, n.c, n.content) == (67, 1, b"behind") and calls() == [("ReleaseDevice", 13, 66)] and d.state()["files"] == files + 2
    d.shut(n.file), d.shut(screen)
    d.say(56)
    s.settle()
    assert calls() == [("ReleaseDevice", 226, 0), ("ReleaseDevice", 13, 67), ("ReleaseControl",)] and d.state()["files"] == files
    # The other ways to find a session, and none
    d.say(50)
    s.refused = {"GetSessionByPID": LOGIN + ".NoSessionForPID"}
    assert names(s.settle()) == ["SessionReady"] and calls() == [("GetSessionByPID", 0), ("GetSession", "auto")]
    session_gone = lambda: s.system.signal(":1.1", "/org/freedesktop/login1", LOGIN + ".Manager", "SessionRemoved", "so", "39", SESSION)
    session_gone()
    assert names(s.settle()) == ["SessionGone"] and d.can()["logind"] == "Unknown"
    s.end()
    for env, news in ({"XDG_SESSION_ID": "c1"}, "SessionFailed"), ({"XDG_SESSION_ID": ""}, "SessionFailed"):
        s = Desktop(level, LOGIN, env=env)
        s.settle()
        s.refused = {"GetSessionByPID": LOGIN + ".NoSessionForPID", "GetSession": LOGIN + ".NoSuchSession"}
        s.desk.say(50)
        assert names(s.settle()) == [news] and calls() == [("GetSessionByPID", 0), ("GetSession", "auto")] + ([("GetSession", "c1")] if env["XDG_SESSION_ID"] else [])
        s.end()
    s = Desktop(level, LOGIN)                                   # another program has the control
    s.settle()
    s.refused = {"TakeControl": E + "AccessDenied", "Activate": E + "Failed"}
    s.desk.say(50)
    s.settle()
    s.desk.say(51, 1)
    assert [(n.news, n.outcome) for n in s.settle()] == [("ControlTaken", "Refused")]
    s.system.socket.close()
    s.system.there = False
    assert names(s.settle()) == ["BusDisconnected", "SessionGone"]
    s.end()


# --- Input methods
def typing(level: str) -> None:
    v = lambda t, x: Variant(t, x)
    text = lambda t: v("(sa{sv}sv)", ("IBusText", {}, t, v("(sa{sv}av)", ("IBusAttrList", {}, []))))
    key = lambda sym=0x61, code=38, modifiers=0, released=0, time=5: s.desk.say(60, sym, code, modifiers, released, time)[0]
    for there, env, engine in ((FCITX,), {}, FCITX), ((IBUS,), {}, IBUS), ((FCITX, IBUS), {"XMODIFIERS": "@im=ibus"}, IBUS), ((FCITX, IBUS), {"XMODIFIERS": "@im=fcitx"}, FCITX), ((FCITX, IBUS), {}, FCITX), ((IBUS,), {"XMODIFIERS": "@im=fcitx"}, IBUS):
        s = Desktop(level, *there, ime=True, env=env)
        got = s.settle()
        path, face = CONTEXT[engine]
        assert [(n.news, n.text) for n in got if n.news.startswith("Ime")] == [("ImeReady", b"fcitx" if engine == FCITX else b"ibus")] and s.desk.can()["ime"] == "Yes"
        create, abilities = s.take()
        assert create.member == "CreateInputContext" and create.body == ([[("program", "Tested")]] if engine == FCITX else ["Tested"]) and abilities.body == ([82] if engine == FCITX else [41]) and abilities.path == path
        say = lambda member, signature, *values: s.session.signal(WHO[engine], path, face, member, signature, *values, to=":1.7")
        # What the application tells it
        s.desk.say(61, 1), s.desk.say(63, 10, 20, 1, 15), s.desk.say(64, 3, 1, data=pack("Größe")), s.desk.say(62), s.desk.say(61, 0)
        s.settle()
        assert [(m.member, m.body) for m in s.take()] == [("FocusIn", []), ("SetCursorRect" if engine == FCITX else "SetCursorLocation", [10, 20, 1, 15]), ("SetSurroundingText", ["Größe" if engine == FCITX else text("Größe"), 3, 1]), ("Reset", []), ("FocusOut", [])]
        # Three keys, whose verdicts come the wrong way round, each with what was typed before it
        s.hold = {"ProcessKeyEvent"}
        tickets = [key(0x61 + i, 38 + i, 4, i == 1, 5 + i) for i in range(3)]
        assert tickets == [1, 2, 3] and s.settle() == []
        keys = [m.body for m in s.take()]
        assert keys == ([[0x61, 38, 4, False, 5], [0x62, 39, 4, True, 6], [0x63, 40, 4, False, 7]] if engine == FCITX else [[0x61, 30, 4], [0x62, 31, 4 | 1 << 30], [0x63, 32, 4]])
        commit = lambda t: say("CommitString", "s", t) if engine == FCITX else say("CommitText", "v", text(t))
        for i, used in (2, True), (1, False), (0, True):
            commit(f"nach {i}")
            s.session.answer(s.held[i], "b", used, sender=WHO[engine])
        got = s.settle()
        assert [(n.news, n.id, n.b, n.text.decode()) for n in got] == [("ImeCommit", 0, 0, "nach 2"), ("ImeCommit", 0, 0, "nach 1"), ("ImeCommit", 0, 0, "nach 0"), ("ImeKeyVerdict", 1, 1, ""), ("ImeKeyVerdict", 2, 0, ""), ("ImeKeyVerdict", 3, 1, "")]
        # One that takes too long wasn't used, and holds up nobody for longer
        late, after = key(), key()
        s.settle()
        s.session.answer(s.held[4], "b", True, sender=WHO[engine])
        assert s.settle() == [] and s.desk.state()["deadline"] == s.desk.now + 10**8 and s.settle(10**8 - 1) == []
        assert [(n.id, n.b) for n in s.settle(1)] == [(late, 0), (after, 1)]
        s.session.answer(s.held[3], "b", True, sender=WHO[engine])
        assert s.settle() == []
        # What is being typed
        if engine == FCITX:
            say("UpdateFormattedPreedit", "a(si)i", [("ni", 8), ("hǎo", 24), ("!", 0)], 2)
            n, = s.settle()
            assert (n.news, n.text.decode(), n.a, n.numbers) == ("ImePreedit", "nihǎo!", 2, [0, 2, 1, 2, 6, 3, 6, 7, 0])
            say("UpdateFormattedPreedit", "a(si)i", [], -1), say("UpdateFormattedPreedit", "a(si)i", [], -1)
            assert [(n.news, n.text, n.a) for n in s.settle()] == [("ImePreedit", b"", -1)]
            say("ForwardKey", "uub", 0xFF0D, 1, True)
        else:
            say("UpdatePreeditText", "vub", text("hǎo"), 2, True)
            n, = s.settle()
            assert (n.news, n.text.decode(), n.a) == ("ImePreedit", "hǎo", 3)
            say("UpdatePreeditText", "vub", text(""), 0, False), say("HidePreeditText", "")
            assert [(n.news, n.text, n.a) for n in s.settle()] == [("ImePreedit", b"", -1)]
            say("CommitText", "v", v("s", "no text of IBus"))
            say("ForwardKeyEvent", "uuu", 0xFF0D, 28, 1 | 1 << 30)
        say("DeleteSurroundingText", "iu", -2, 2)
        s.session.signal(":1.66", path, face, "CommitString" if engine == FCITX else "CommitText", "s" if engine == FCITX else "v", "forged" if engine == FCITX else text("forged"), to=":1.7")
        assert [(n.news, n.a, n.b, n.c) for n in s.settle()] == [("ImeForwardKey", 0xFF0D, 1, 1), ("ImeDeleteSurrounding", -2, 2, 0)]
        # It goes: keys that wait weren't used, and later ones aren't either
        s.take()
        waiting = key()
        s.settle()
        s.session.give(engine, "")
        got = s.settle()
        others = [e for e in there if e != engine]
        assert [(n.news, n.id, n.b) for n in got][:2] == [("ImeGone", 0, 0), ("ImeKeyVerdict", waiting, 0)] and names(got)[2:] == ["ImeReady"] * len(others), got
        if not others:
            assert key() == waiting + 1 and [(n.news, n.id, n.b) for n in s.settle()] == [("ImeKeyVerdict", waiting + 1, 0)]
            s.session.give(engine, WHO[engine])
            assert names(s.settle()) == ["ImeReady"]
        s.end()
    s = Desktop(level, ime=True)                                # nobody
    s.settle()
    assert key() == 1 and [(n.news, n.id, n.b) for n in s.settle()] == [("ImeKeyVerdict", 1, 0)] and s.desk.state()["deadline"] == NEVER
    s.end()


# --- Without any of it
def without(level: str) -> None:
    for session in "", "unix:path=/nowhere/at/all", "tcp:host=localhost,port=1", "unix:path=" + "a" * 200, "nonsense":
        d = Desk(program, level, session)
        before = d.files()
        news = d.start(system=True)
        assert [(n.news, n.a) for n in news] == [("NoBusAvailable", 0), ("NoBusAvailable", 1)] and set(d.can().values()) == {"No"} and d.state()["deadline"] == NEVER and d.state()["files"] == before
        for what, *more in ((32, pack(0, "", "", "", 0, "", "", "", -1, [])), (34, pack("", "https://x", "")), (31, pack("a", "b"))):
            refused("PortalUnavailable", d.say, what, data=more[0])
        refused("Disconnected", d.say, 36, 1, data=pack("a", "b", "c", []))
        d.publish([Node(1, 0, "frame")], whole=True)
        assert [(n.news, n.outcome) for n in (d.say(38, 8, data=pack("", "x")), d.step() + d.tick())[1]] == [("InhibitReady", "Unavailable")] and d.say(60, 1, 2, 3, 0, 5)[0] == 1 and names(d.tick()) == ["ImeKeyVerdict"]
        refused("Disconnected", d.say, 50)
        refused("NoBus" if "nowhere" in session or not session else "AddressTooLong" if "aaa" in session else "Address", d.say, 71, 0)
        d.stop()
        d.end()
    # Somebody who lets nobody in: the application doesn't wait for them
    s = Desktop(level)
    s.session.accept()
    assert s.desk.can()["session"] == "Unknown" and s.desk.step() == [] and s.desk.state()["deadline"] == s.desk.now + 5 * SECOND
    assert s.desk.tick(5 * SECOND - 1) == [] and [(n.news, n.a) for n in s.desk.tick(1)] == [("NoBusAvailable", 0)] and s.desk.can()["session"] == "No"
    # And one that comes back
    s.desk.say(71, 0)
    refused("BadUse", s.desk.say, 71, 0)
    s.session.names[PORTAL] = WHO[PORTAL]
    assert names(s.settle()) == ["BusReady"] and s.desk.can()["session"] == "Yes" and s.desk.can()["portal"] == "Yes"
    s.session.socket.close()
    s.session.there = False
    assert names(s.settle()) == ["BusDisconnected"]
    s.desk.say(71, 0)
    assert names(s.settle()) == ["BusReady"]
    s.end()
    # A hub that hasn't opened any bus: it is silent, and then it opens only the one that is asked for
    s = Desktop(level, LOGIN, system=2)
    assert s.all == [] and s.desk.state()["files"] == s.files and set(s.desk.can().values()) == {"No"} and s.desk.state()["deadline"] == NEVER and s.desk.tick(100 * SECOND) == []
    refused("Disconnected", s.desk.say, 50)
    s.desk.say(71, 1)
    s.desk.say(50)
    assert names(s.settle()) == ["BusReady", "SessionReady"] and not getattr(s.session, "there", False) and s.desk.can()["logind"] == "Yes" and s.desk.can()["session"] == "No"
    s.end()


PARTS = settings, dialogs, notifications, awake, player, logind, typing, without
if __name__ == "__main__":
    run = lambda job: globals()[job[0]](job[1])
    jobs = [(f.__name__, level) for f in PARTS for level in suite.LEVELS]
    if len(sys.argv) > 1:
        for job in jobs:
            if job[0] in sys.argv[1:]:
                print(*job, run(job))
        sys.exit()
    done = dict(zip(jobs, suite.spread(run, jobs)))
    print(f"WP-15 PASS: settings, dialogs ({done['dialogs', 'O2']} answers faster than their handle, none lost), links, notifications two ways, staying awake three ways, a player, logind's devices, two input methods, and a program without any of it")

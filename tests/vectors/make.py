#!/usr/bin/env python3
"""Writes others.json: messages that other people's libraries have made, and what is in them. GLib builds some; the rest are calls of dbus-send (libdbus), busctl (sd-bus) and gdbus through a dbus-daemon,
as they came out of it. This library's encoder and its decoder could have the same mistake; these bytes can't. Needs python3-gi, dbus-daemon, dbus-send, busctl and gdbus, and only when the file is
made again."""

import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dbus                                 # noqa: E402
from peer import Daemon, Peer               # noqa: E402

import gi                                   # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib         # noqa: E402

vectors = []


def keep(source: str, data: bytes) -> None:
    m = dbus.Message(data)                  # which has to agree
    vectors.append({"source": source, "hex": data.hex(), "type": m.type, "flags": m.flags, "serial": m.serial, "reply_serial": m.reply_serial, "path": m.path, "interface": m.interface, "member": m.member,
                    "error_name": m.error_name, "destination": m.destination, "sender": m.sender, "signature": m.signature, "body": repr(m.body)})


BODIES = {"y": "(byte 7,)", "b": "(true,)", "nqiuxtd": "(int16 -2, uint16 3, -4, uint32 5, int64 -6, uint64 7, 8.5)", "sog": "('tëxt', objectpath '/a/b', signature 'a{sv}(ii)')", "as": "(['', 'a', 'bcd'],)",
          "ax": "(@ax [],)", "a{sv}": "(@a{sv} {},)", "ya(yv)": "(byte 1, @a(yv) [(1, <'x'>), (2, <uint32 9>)])", "a{sv}(ii)": "({'a': <1>, 'b': <[1, 2]>, 'c': <{'d': <true>}>}, (3, 4))",
          "aaay": "([[b'ab', b''], @aay []],)", "v": "(<<<int64 5>>>,)", "(s(yd)a(so))": "(('a', (byte 1, 2.0), [('x', objectpath '/')]),)", "a((so)(so)(so)iiassusau)": "([((':1.1', '/a'), (':1.1', '/r'), (':1.1', '/p'), 1, 2, ['i'], 'n', 3, 'd', [4, 5])],)"}
for big in False, True:
    for type, text in BODIES.items():
        m = Gio.DBusMessage.new_method_call(None if big else "org.x.Service", "/org/x", "org.x.Y", "Do")
        m.set_byte_order(Gio.DBusMessageByteOrder.BIG_ENDIAN if big else Gio.DBusMessageByteOrder.LITTLE_ENDIAN)
        m.set_serial(77)
        m.set_body(GLib.Variant.parse(None, text if not type.startswith("a((so)") else "@(a((so)(so)(so)iiassusau)) " + text, None, None))
        assert m.get_signature() == type, (m.get_signature(), type)
        keep(f"GLib {GLib.MAJOR_VERSION}.{GLib.MINOR_VERSION}", bytes(m.to_blob(Gio.DBusCapabilityFlags.NONE)))
for m in (Gio.DBusMessage.new_signal("/org/x", "org.x.Y", "Changed"),):
    m.set_serial(1)
    keep("GLib", bytes(m.to_blob(Gio.DBusCapabilityFlags.NONE)))

daemon = Daemon()
service = Peer(daemon.address)
service.bus("RequestName", "su", "org.x.Service", 4)
at = ["org.x.Service", "/org/x", "org.x.Y", "Do"]
CALLS = {"libdbus": [["dbus-send", f"--bus={daemon.address}", "--dest=org.x.Service", "--type=method_call", "/org/x", "org.x.Y.Do", *args] for args in (
             [], ["string:hello", "int32:-5", "double:2.5", "boolean:true", "byte:9", "objpath:/a"], ["array:string:a,b,c", "dict:string:uint32:x,1,y,2"], ["variant:uint64:18446744073709551615"], ["array:byte:"])],
         "sd-bus": [["busctl", f"--address={daemon.address}", "--expect-reply=no", "call", *at, *args] for args in (
             [], ["sias", "text", "7", "2", "a", "b"], ["a{sv}", "2", "one", "u", "5", "two", "(ss)", "a", "b"], ["aaq", "2", "2", "1", "2", "0"], ["vgo", "ai", "3", "1", "2", "3", "a{ss}", "/x/y"])],
         "GDBus": [["gdbus", "call", "--address", daemon.address, "--timeout", "1", "--dest", "org.x.Service", "--object-path", "/org/x", "--method", "org.x.Y.Do", *args] for args in (
             [], ["'text'", "@ay []"], ["{'a': <1>}", "[(1, 'x')]"])]}
for source, commands in CALLS.items():
    for command in commands:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        m = service.wait(lambda m: m.type == dbus.CALL and m.member == "Do")
        keep(f"{source}, through dbus-daemon", m.raw)
        if not m.flags & 1:
            service.answer(m)
        process.wait()
keep("dbus-daemon", service.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionCredentials", "s", service.name).raw)
keep("dbus-daemon", service.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner", "s", "org.nobody.Here").raw)
daemon.close()
(Path(__file__).parent / "others.json").write_text(json.dumps(vectors, indent=0, ensure_ascii=False) + "\n")
print(f"{len(vectors)} messages")

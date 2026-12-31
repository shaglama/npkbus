"""One connection of the library in a program of its own, told what to do by Python, which also says what time it is. And a bus that says exactly what a test wants it to say."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile

import dbus
import suite

EVENTS = suite.enum("BusEventKind", "transport/bus_connection.npk")
STATES = suite.enum("ConnState", "transport/bus_connection.npk")
REASONS = suite.enum("CloseReason", "transport/bus_connection.npk")
FAULTS = suite.enum("WireFault", "wire/demarshaler.npk")
LIMITS = "msg_bytes", "fds", "pending", "queue_bytes", "queue_msgs", "rules", "watches", "objects", "per_ready", "handshake_ns", "call_ns"
CODES = {1: "Wire", 2: "BadUse", 3: "Address", 4: "AddressTooLong", 5: "NoBus", 6: "TooManyPending", 7: "TooManyRules", 8: "SendQueueFull", 9: "Disconnected"}
SECOND = 10**9
NEVER = (1 << 63) - 1
BUS, BUS_PATH = "org.freedesktop.DBus", "/org/freedesktop/DBus"


class Refused(Exception):
    pass


@dataclass
class Event:
    kind: str
    id: int
    call: int
    good: bool
    place: int
    part: str
    m: dbus.Message | None
    value_at: int
    raw: bytes
    files: list = field(default_factory=list)       # (closed on exec, first bytes) of the descriptors


def texts(*all: str) -> bytes:
    return b"".join(t.encode() + b"\0" for t in all)


class Player:
    def __init__(self, program: suite.Program, level: str = "O2", env: dict | None = None):
        self.process = subprocess.Popen([f"{program.prefix}.{level}"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=os.environ | (env or {}))
        self.now = SECOND

    def say(self, what: int, *numbers: int, data: bytes = b"") -> tuple[int, bytes]:
        """The number and the bytes that it answers, or its error"""
        try:
            self.process.stdin.write(struct.pack("<7q", len(data), what, *numbers, *[0] * (5 - len(numbers))) + data)
            self.process.stdin.flush()
            size, code, value, _, _ = struct.unpack("<5q", self.process.stdout.read(40))
        except (struct.error, BrokenPipeError):
            raise AssertionError(f"the program is gone, exit code {self.process.wait()}") from None
        data = self.process.stdout.read(size)
        if code:
            raise Refused(CODES.get(code, code))
        return value, data

    def limit(self, **limits: int) -> None:
        for name, value in limits.items():
            self.say(0, LIMITS.index(name), value)

    def open(self, address: str) -> None:
        self.say(1, self.now, data=address.encode())

    def drop(self) -> None:
        """Closes the connection and forgets it. Then another can be opened"""
        self.say(25)

    def events(self, data: bytes) -> list[Event]:
        out, at = [], 0
        while at < len(data):
            kind, id, call, good, place, value = struct.unpack_from("<6q", data, at)
            at += 48
            parts = []
            for _ in range(2):
                size, = struct.unpack_from("<q", data, at)
                parts.append(data[at + 8:at + 8 + size])
                at += 8 + size
            n, = struct.unpack_from("<q", data, at)
            at += 8
            files = []
            for _ in range(n):
                closed, size = struct.unpack_from("<2q", data, at)
                files.append((bool(closed), data[at + 16:at + 16 + size]))
                at += 16 + size
            out.append(Event(EVENTS[kind], id, call, bool(good), place, parts[0].decode(), dbus.Message(parts[1]) if parts[1] else None, value, parts[1], files))
        return out

    def step(self, read: bool = True, write: bool = True, after: int = 0) -> list[Event]:
        """The socket is ready. `after` so many nanoseconds"""
        self.now += after
        return self.events(self.say(3, self.now, read + 2 * write)[1])

    def tick(self, after: int = 0) -> list[Event]:
        self.now += after
        return self.events(self.say(4, self.now)[1])

    def call(self, to: str, path: str, interface: str, member: str, signature: str = "", *values, flags: int = 0, until: int = 0) -> int:
        return self.say(5, flags, until, data=texts(to, path, interface, member) + b"".join(map(dbus.steps, dbus.split(signature), values)))[0]

    def signal(self, path: str, interface: str, member: str, signature: str = "", *values, to: str = "") -> None:
        self.say(6, data=texts(to, path, interface, member) + b"".join(map(dbus.steps, dbus.split(signature), values)))

    def answer(self, call: int, signature: str = "", *values) -> None:
        self.say(7, call, data=b"".join(map(dbus.steps, dbus.split(signature), values)))

    def refuse(self, call: int, name: str, text: str = "") -> None:
        self.say(8, call, data=texts(name, text))

    def match(self, sender: str = "", path: str = "", space: str = "", interface: str = "", member: str = "", arg0: str = "") -> int:
        return self.say(9, data=texts(sender, path, space, interface, member, arg0))[0]

    def unmatch(self, id: int) -> None:
        self.say(10, id)

    def watch(self, name: str) -> int:
        return self.say(11, data=texts(name))[0]

    def unwatch(self, id: int) -> None:
        self.say(12, id)

    def owner(self, id: int) -> str:
        return self.say(13, id)[1].decode()

    def request(self, name: str, flags: int = 0) -> int:
        return self.say(14, flags, data=texts(name))[0]

    def give_back(self, name: str) -> int:
        return self.say(15, data=texts(name))[0]

    def register(self, path: str, below: bool = False) -> int:
        return self.say(16, 0, below, data=texts(path))[0]

    def interface(self, object: int, name: str, members: str) -> None:
        self.say(17, object, data=texts(name, members))

    def unregister(self, object: int) -> None:
        self.say(18, object)

    def forget(self, call: int) -> None:
        self.say(19, call)

    def file(self, data: bytes) -> int:
        return self.say(20, data=data)[0]

    def shut(self, file: int) -> None:
        self.say(26, file)

    def counts(self) -> dict:
        return dict(zip(("refused_replies", "unwanted_signals", "refused_calls", "files", "pending"), struct.unpack("<5q", self.say(21)[1])))

    def files(self) -> int:
        """Open ones, while there is no connection"""
        return self.say(21)[0]

    def close(self) -> list[Event]:
        return self.events(self.say(22)[1])

    def state(self) -> dict:
        s = dict(zip(("state", "reason", "fault", "wants", "deadline", "queued", "takes_files", "descriptor"), struct.unpack("<8q", self.say(23)[1])))
        return s | {"state": STATES[s["state"]], "reason": REASONS[s["reason"]], "fault": FAULTS[s["fault"]]}

    def name(self) -> str:
        return self.say(24)[1].decode()

    def end(self) -> None:
        """It has to end by itself, and well"""
        self.process.stdin.close()
        assert self.process.wait(20) == 0, self.process.returncode
        self.process.stdout.close()


class Bus:
    """The other end of a Player's connection: a bus of which Python writes every byte. `names`: who has which. What the bus itself is asked is answered as one does, and everything else is kept in `calls`"""
    GUID = "0123456789abcdef0123456789abcdef"

    def __init__(self):
        self.folder = tempfile.TemporaryDirectory(prefix="npkbus-mock-")
        self.path = str(Path(self.folder.name) / "bus")
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(self.path)
        self.listener.listen(8)
        self.address = f"unix:path={self.path}"
        self.names: dict[str, str] = {}
        self.client = ":1.7"
        self.stops: list[str] = []          # members of the bus that aren't answered

    def accept(self) -> None:
        self.socket, _ = self.listener.accept()
        self.socket.setblocking(False)
        self.data, self.files, self.serial, self.rules, self.asked = b"", [], 0, [], []

    def close(self) -> None:
        self.listener.close()
        self.folder.cleanup()

    def receive(self) -> bytes:
        """What has come now"""
        while True:
            try:
                data, files, _, _ = socket.recv_fds(self.socket, 1 << 20, 16)
            except BlockingIOError:
                return self.data
            except ConnectionResetError:
                return self.data
            self.data += data
            self.files += files
            if not data:
                return self.data

    def line(self) -> bytes:
        """The line that has come, without its end"""
        self.receive()
        assert b"\r\n" in self.data, self.data
        one, self.data = self.data.split(b"\r\n", 1)
        return one

    def write(self, data: bytes, files: list[int] = []) -> None:
        self.socket.setblocking(True)
        if files:
            socket.send_fds(self.socket, [data], files)
        else:
            self.socket.sendall(data)
        self.socket.setblocking(False)

    def shake(self, player: Player) -> None:
        """Lets the client in"""
        self.accept()
        player.step()
        assert self.line() == b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode()
        self.write(b"OK " + self.GUID.encode() + b"\r\n")
        player.step()
        assert self.line() == b"NEGOTIATE_UNIX_FD"
        self.write(b"AGREE_UNIX_FD\r\n")
        player.step()
        assert self.line() == b"BEGIN"

    def greet(self, player: Player) -> list[Event]:
        """Lets it in, and gives it a name"""
        self.shake(player)
        return self.settle(player)

    def send(self, type: int, signature: str = "", values: list = [], files: list[int] = [], sender: str = BUS, **fields) -> int:
        self.serial += 1
        self.write(dbus.message(type, self.serial, signature, values, fds=len(files), sender=sender, **{"destination": self.client} | fields), files)
        return self.serial

    def answer(self, m: dbus.Message, signature: str = "", *values, sender: str = BUS, files: list[int] = [], **fields) -> None:
        self.send(dbus.RETURN, signature, list(values), files, sender, reply_serial=m.serial, **fields)

    def refuse(self, m: dbus.Message, name: str, text: str = "", sender: str = BUS) -> None:
        self.send(dbus.ERROR, "s", [text], sender=sender, error_name=name, reply_serial=m.serial)

    def signal(self, sender: str, path: str, interface: str, member: str, signature: str = "", *values, to: str = "", files: list[int] = []) -> None:
        self.send(dbus.SIGNAL, signature, list(values), files, sender, path=path, interface=interface, member=member, destination=to)

    def give(self, name: str, owner: str) -> None:
        """The name goes to somebody else, or to nobody. The client is told if it wants to know"""
        before = self.names.pop(name, "")
        if owner:
            self.names[name] = owner
        if any(f"member='NameOwnerChanged',arg0='{name}'" in r for r in self.rules):
            self.signal(BUS, BUS_PATH, BUS, "NameOwnerChanged", "sss", name, before, owner)

    def pump(self) -> list[dbus.Message]:
        """The messages that have come and aren't for the bus itself"""
        out = []
        self.receive()
        while (size := dbus.size_of(self.data)) and len(self.data) >= size:
            one, self.data = self.data[:size], self.data[size:]
            assert dbus.is_message(one, 16), one.hex()
            m = dbus.Message(one)
            m.files, self.files = self.files[:m.fds], self.files[m.fds:]
            if m.destination != BUS:
                out.append(m)
                continue
            self.asked.append(m)
            if m.member not in self.stops:
                self.serve(m)
        return out

    def serve(self, m: dbus.Message) -> None:
        match m.member:
            case "Hello":
                self.answer(m, "s", self.client)
                self.signal(BUS, BUS_PATH, BUS, "NameAcquired", "s", self.client, to=self.client)
            case "AddMatch":
                self.rules.append(m.body[0])
                self.answer(m)
            case "RemoveMatch":
                self.rules.remove(m.body[0])
                self.answer(m)
            case "GetNameOwner":
                if m.body[0] in self.names:
                    self.answer(m, "s", self.names[m.body[0]])
                else:
                    self.refuse(m, "org.freedesktop.DBus.Error.NameHasNoOwner", "nobody has it")
            case "RequestName":
                self.answer(m, "u", 1)
                self.signal(BUS, BUS_PATH, BUS, "NameAcquired", "s", m.body[0], to=self.client)
                self.give(m.body[0], self.client)
            case "ReleaseName":
                self.answer(m, "u", 1)
                self.signal(BUS, BUS_PATH, BUS, "NameLost", "s", m.body[0], to=self.client)
                self.give(m.body[0], "")
            case _:
                raise AssertionError(m)

    def settle(self, player: Player) -> list[Event]:
        """Both sides go on until nothing happens any more. Messages for others are in `calls`"""
        self.calls, events = [], []
        while True:
            some = player.step()
            asked = len(self.asked)
            more = self.pump()
            events += some
            self.calls += more
            if not some and not more and len(self.asked) == asked and not player.state()["wants"] & 4:
                return events

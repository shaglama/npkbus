"""Somebody on a bus, in Python: connects, says hello, calls, answers and listens. And a real dbus-daemon for the tests alone."""

import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import time

import dbus


class Peer:
    def __init__(self, address: str | None = None, hello: bool = True, connection: socket.socket | None = None):
        self.socket = connection or socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if address:
            path = dict(kv.split("=", 1) for kv in address.split(":", 1)[1].split(","))
            self.socket.connect(path.get("path") or "\0" + path["abstract"])
        self.data, self.files, self.serial, self.held, self.raw = b"", [], 0, [], []
        self.socket.sendall(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\nNEGOTIATE_UNIX_FD\r\nBEGIN\r\n")
        while self.data.count(b"\r\n") < 2:
            self.data += self.socket.recv(4096)
        said, self.data = self.data.split(b"\r\n", 2)[:2], self.data.split(b"\r\n", 2)[2]
        assert said[0].startswith(b"OK ") and said[1] == b"AGREE_UNIX_FD", said
        self.name = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello").body[0] if hello else ""

    def send(self, type: int, signature: str = "", values: list = [], files: list[int] = [], **fields) -> int:
        self.serial += 1
        data = dbus.message(type, self.serial, signature, values, fds=len(files), **fields)
        if files:
            socket.send_fds(self.socket, [data], files)
        else:
            self.socket.sendall(data)
        return self.serial

    def next(self, timeout: float = 10) -> dbus.Message | None:
        """The next message, or None after so many seconds"""
        until = time.monotonic() + timeout
        while not (size := dbus.size_of(self.data)) or len(self.data) < size:
            left = until - time.monotonic()
            if left <= 0:
                return None
            self.socket.settimeout(left)
            try:
                data, files, _, _ = socket.recv_fds(self.socket, 65536, 16)
            except TimeoutError:
                return None
            if not data:
                raise EOFError("the other side has gone")
            self.data += data
            self.files += files
        one, self.data = self.data[:size], self.data[size:]
        m = dbus.Message(one)
        m.raw, m.files = one, self.files[:m.fds]
        self.files = self.files[m.fds:]
        return m

    def wait(self, wanted, timeout: float = 10) -> dbus.Message:
        """The first message for which this is true. The others are kept for later"""
        for m in self.held:
            if wanted(m):
                self.held.remove(m)
                return m
        until = time.monotonic() + timeout
        while (left := until - time.monotonic()) > 0 and (m := self.next(left)):
            if wanted(m):
                return m
            self.held.append(m)
        raise TimeoutError(self.held)

    def call(self, name: str, path: str, interface: str, member: str, signature: str = "", *values, files: list[int] = [], timeout: float = 10) -> dbus.Message:
        serial = self.send(dbus.CALL, signature, list(values), files, destination=name, path=path, interface=interface, member=member)
        return self.wait(lambda m: m.type in (dbus.RETURN, dbus.ERROR) and m.reply_serial == serial, timeout)

    def bus(self, member: str, signature: str = "", *values) -> list:
        m = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", member, signature, *values)
        assert m.type == dbus.RETURN, m
        return m.body

    def answer(self, m: dbus.Message, signature: str = "", *values, files: list[int] = []) -> None:
        self.send(dbus.RETURN, signature, list(values), files, reply_serial=m.serial, destination=m.sender)

    def refuse(self, m: dbus.Message, name: str, text: str = "") -> None:
        self.send(dbus.ERROR, "s", [text], error_name=name, reply_serial=m.serial, destination=m.sender)

    def signal(self, path: str, interface: str, member: str, signature: str = "", *values, to: str = "") -> None:
        self.send(dbus.SIGNAL, signature, list(values), path=path, interface=interface, member=member, destination=to)

    def close(self) -> None:
        self.socket.close()


CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path={folder}/bus</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""


class Daemon:
    """dbus-daemon with a socket and rules of its own: nothing of the real session is touched"""

    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="npkbus-daemon-"))
        (self.folder / "bus.conf").write_text(CONFIG.format(folder=self.folder))
        self.process = subprocess.Popen(["dbus-daemon", f"--config-file={self.folder / 'bus.conf'}", "--nofork", "--print-address"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.address = self.process.stdout.readline().strip()

    def close(self) -> None:
        self.process.terminate()
        self.process.wait()
        self.process.stdout.close()
        shutil.rmtree(self.folder, ignore_errors=True)


def has_daemon() -> bool:
    return shutil.which("dbus-daemon") is not None

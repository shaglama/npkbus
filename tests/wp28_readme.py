"""WP-BUS-28: the program in the README does what it says, and every name in it is there."""

import re
import shutil
import subprocess
import threading

import suite
import dbus
import peer
from dbus import Variant

text = (suite.ROOT / "README.md").read_text()
[source] = re.findall(r"```nitpick\n(.*?)```", text, re.S)
# It is beside this repository, as somebody's own would be
folder = suite.CACHE / "readme"
shutil.rmtree(folder, ignore_errors=True)
(folder / "own/src").mkdir(parents=True)
(folder / "npkbus").symlink_to(suite.ROOT)
(folder / "own/src/look.npk").write_text(source)
done = subprocess.run([suite.SCRIPTS / "build.sh", "-o", folder / "out", folder / "own/src/look.npk"], capture_output=True, text=True)
assert done.returncode == 0, (done.stdout + done.stderr)[-1500:]


def portal(address: str, scheme: int, stop: threading.Event) -> None:
    """One that knows a single thing"""
    p = peer.Peer(address)
    p.bus("RequestName", "su", "org.freedesktop.portal.Desktop", 4)
    ready.set()
    while not stop.is_set():
        m = p.next(0.05)
        if m and m.member == "ReadAll":
            p.answer(m, "a{sa{sv}}", {"org.freedesktop.appearance": {"color-scheme": Variant("u", scheme)}})
        elif m and m.type == dbus.CALL and not m.flags & 1:
            p.refuse(m, "org.freedesktop.DBus.Error.UnknownMethod")
    p.close()


for level in suite.LEVELS:
    run = lambda address: subprocess.run([folder / f"out/look.{level}"], env={"DBUS_SESSION_BUS_ADDRESS": address}, timeout=60).returncode
    assert run("") == 2 and run("unix:path=/nowhere") == 2
    daemon = peer.Daemon()
    try:
        assert run(daemon.address) == 2
        for scheme, answer in (1, 0), (2, 1):
            stop, ready = threading.Event(), threading.Event()
            other = threading.Thread(target=portal, args=(daemon.address, scheme, stop))
            other.start()
            ready.wait(20)
            assert run(daemon.address) == answer, (level, scheme)
            stop.set()
            other.join()
    finally:
        daemon.close()
code = "".join(p.read_text() for p in (suite.ROOT / "src").rglob("*.npk"))
names = {n for n in re.findall(r"`((?:hub_|Hub|Atspi|mpris_|conn_|call_|add_|watch_|request_|register_|emit_|File|Player)\w+)`", text)}
gone = [n for n in names if not re.search(rf"^pub (?:func|struct|enum|fixed \w+):{n}\b", code, re.M)]
news = suite.enum("DesktopNews", "desktop/desktop_events.npk")
said = {n for n in re.findall(r"`((?:A11y|NoBus|Portal|Vt)\w+)`", text)}
assert not gone and len(names) > 45 and said <= set(news), (gone, len(names), said - set(news))
for link in re.findall(r"\]\((?!http)([^)#]+)\)", text):
    assert (suite.ROOT / link).exists(), link
print(f"WP-28 PASS: the README's program says whether the desktop is dark, and the {len(names)} names of its tables are there")

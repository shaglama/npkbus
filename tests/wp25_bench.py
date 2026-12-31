"""WP-BUS-25 (AT-BUS-13): what assistive technologies cost the application's loop: an answer with 5,000 things in it, 1,000 changes in one update, a key that was typed, and a plain question.

With --record the numbers go into roadmap/PERF-BASELINE.md; without it they are held against four times those there, so that a machine with other work to do doesn't fail."""

from dataclasses import replace
import json
import platform
import re
import statistics
import struct
import sys

import suite
import dbus
import wp12_atspi
from desktop import *
from wp12_atspi import AT, Room

program = wp12_atspi.program
s = Room("O2")
s.settle()
# An application: rows of a panel and nine buttons
rows = 500
nodes = [Node(1, 0, "frame", "Main", list(range(2, 2 + rows)), window=1)]
for i in range(rows):
    buttons = list(range(2 + rows + 9 * i, 2 + rows + 9 * i + 9))
    nodes.append(Node(2 + i, 1, "panel", f"row {i}", buttons, window=1))
    nodes += [Node(c, 2 + i, "button", f"button {c}", can=ACTION, actions=[("click", "", "")], window=1, bounds=(c % 50, c % 70, 20, 20)) for c in buttons]
text = "a line of text\n" * 400
nodes[0].children.append(9000)
nodes.append(Node(9000, 1, "entry", "Editor", can=TEXT | EDIT, text=text, caret=3000, window=1))


def publish(some: list[Node], whole: bool = False, focus: int = 0) -> int:
    """How long it took, in nanoseconds"""
    return s.desk.say(6, s.desk.now, data=pack(whole, focus) + struct.pack("<q", len(some)) + b"".join(n.packed() for n in some) + pack([], [], []))[0]


def ask(path: str, interface: str, member: str, signature: str = "", *values) -> int:
    s.bus.send(dbus.CALL, signature, list(values), sender=AT, path=path, interface=interface, member=member)
    took = s.desk.say(3, s.desk.now)[0]
    s.settle()
    assert s.answers[-1].type == dbus.RETURN
    return took


times: dict[str, list[int]] = {k: [] for k in ("all 5,002 things", "1,000 changes", "a key typed into 6,000 letters", "one question")}
publish(nodes, True)
s.settle()
for i in range(12):
    times["all 5,002 things"].append(ask(CACHE, A + "Cache", "GetItems"))
    times["one question"] += [ask(path_of(9000), A + "Text", "GetStringAtOffset", "iu", 100 * k, 1) for k in range(10)]
    s.said()
    times["1,000 changes"].append(publish([replace(n, bounds=(i, *n.bounds[1:])) for n in nodes[1000:2000]]))
    s.settle()
    assert len(s.said()) > 850
    for k in range(5):
        at = 3000 + 7 * i + k
        text = text[:at] + "x" + text[at:]
        times["a key typed into 6,000 letters"].append(publish([replace(nodes[-1], text=text, caret=at + 1)]))
        s.settle()
        assert [x[1] for x in s.said()] == ["TextChanged", "TextCaretMoved"]
items, = s.ask(CACHE, "Cache", "GetItems")
assert len(items) == len(nodes) + 1
s.end()
middle = {k: statistics.median(v) / 1000 for k, v in times.items()}
record = suite.ROOT / "roadmap/PERF-BASELINE.md"
if "--record" in sys.argv:
    cpu = re.search(r"model name\s*: (.*)", open("/proc/cpuinfo").read())[1]
    record.write_text(f"""# What it costs

Written by `python3 tests/wp25_bench.py --record`, with the program at `-O2`, on one core of an {cpu} with Linux {platform.release()}. The median of {len(times['1,000 changes'])} times or more, in microseconds.

| What an assistive technology makes the application do | |
| :--- | ---: |
| Answer `Cache.GetItems` for {len(nodes):,} things: read the question, write 1.4 MB, and send what the socket takes | {middle['all 5,002 things']:,.0f} |
| Take over an update with 1,000 things that have moved, and say so of each | {middle['1,000 changes']:,.0f} |
| Take over a text of 6,000 letters with one more in it, and say what is new | {middle['a key typed into 6,000 letters']:,.0f} |
| Answer one question: the word at a place of that text | {middle['one question']:,.0f} |

`GetItems` is asked once, when a screen reader meets the application. The plan had 2 ms for writing its answer. Writing takes about 3.5; most of the rest is new memory, of which 2 MiB cost 1.6 ms with Nitpick's runtime, and the socket.
Nobody waits for anybody: what the socket doesn't take stays in the queue, and when that is full the connection ends and begins again.

Without an assistive technology all of this is one call when the application starts.

<!-- {json.dumps(middle)} -->
""")
else:
    known = json.loads(re.search(r"<!-- (\{.*\}) -->", record.read_text())[1])
    for name, us in middle.items():
        assert us <= 4 * known[name] + 100, f"{name}: {us:.0f} us, and it was {known[name]:.0f}"
print("WP-25 PASS: " + "; ".join(f"{name} {us:,.0f} us" for name, us in middle.items()))

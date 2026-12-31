# What was measured

The numbers behind the gates of the [blueprint](../research/NPKBUS-MASTER-BLUEPRINT.md), section 5, on 2026-12-31. Each is asserted by the test that is named; `tests/check_npkbus_plan.py` compares the list of gates with the blueprint.

| Gate | Result | Test |
| :--- | :--- | :--- |
| `AT-BUS-01` | Every file compiles with `--extra-picky=no-wildx`; no C, no `extern`, no floating point | all, `check_npkbus_plan.py` |
| `AT-BUS-02` | The seed and seven harnesses are SAFE, with nothing unproven | `verify_seed.sh`, `wp05_wire.py`, `wp11_parts.py` |
| `AT-BUS-03` to `AT-BUS-06` | 60,039 names and signatures judged as by Python; 3,000 bodies the same bytes; 3,042 messages read, 42 of them by other libraries; 200,000 damaged ones judged alike by both sides | `wp05_wire.py` |
| `AT-BUS-07` | 20,000 lists of addresses as by Python; both ways in, whole, in halves and by single bytes; 16 ways to be turned away | `wp09_connection.py`, `wp10_daemon.py` |
| `AT-BUS-08` | 100 rounds of descriptors that nobody takes and five kinds of wrong ones leave no file open; 200 messages of 9 KB through a queue of 20 KB arrive in order | `wp09_connection.py` |
| `AT-BUS-09`, `AT-BUS-10` | Nine kinds of forged answers do nothing; owners that come late or change are known. The same with a service that `dbus-daemon` starts | `wp09_connection.py`, `wp10_daemon.py` |
| `AT-BUS-11` | 131 roles, 44 states and the members of 11 interfaces are those of at-spi2-core 2.60.4; the tree comes whole, parents first | `wp11_parts.py`, `wp12_atspi.py` |
| `AT-BUS-12` | 1,577 questions with a known answer, 22 requests; after each of 400 random changes somebody who only listens (4,673 signals) knows the tree. libatspi 2.60.4 sees the same 24 things and hears what changes | `wp12_atspi.py`, `wp13_libatspi.py` |
| `AT-BUS-13` | 9 ms for the answer with 5,002 things, 80 µs for a key typed into 6,000 letters; a reader that stops costs a connection and no wait | `wp25_bench.py`, `wp12_atspi.py`, [PERF-BASELINE.md](PERF-BASELINE.md) |
| `AT-BUS-14` | 1,000 of 1,000 answers that were faster than their handle | `wp15_services.py` |
| `AT-BUS-15`, `AT-BUS-16` | Each service as section 5 says. The real portal (xdg-desktop-portal 1.21.1) answers two settings, opens a dialog and takes it back | `wp15_services.py`, `wp16_real.py` |
| `AT-BUS-17` | Deferred | |
| `AT-BUS-18`, `AT-BUS-19` | A session found three ways, devices taken, paused, resumed, gone and given back, with every descriptor counted. No real terminal has been tried | `wp15_services.py` |
| `AT-BUS-20` | Nothing under `src` reads a clock, waits or starts anything | `wp09_connection.py` |
| `AT-BUS-21` | Five ways to have no bus, one that never answers, and one that goes and comes back | `wp15_services.py` |
| `AT-BUS-22` | 905 ways to cut a conversation in two; 3,603 of 4,000 damaged ones end the connection, none the program; 6,000 random questions have an answer each | `wp09_connection.py`, `wp12_atspi.py` |
| `AT-BUS-23` | Three verdicts in the wrong order are told in the right one, with both input methods, whose types are those of ibus-portal 1.5.34 and of fcitx5 5.1.12's source. The real IBus judges two keys; Fcitx itself has not been tried | `wp15_services.py`, `wp16_real.py` |

## Tried by hand

- **Orca 50.3** on a virtual screen, 2026-12-31: it reads the window, a button with its shortcut and explanation, a text at its caret, the second of three items of a list, a cell of a table with the heads of its row and column, a slider and its
  new value, and an announcement. Accerciser and a desktop of GNOME or KDE haven't been tried.

## Found on the way

- libatspi asks for the toolkit's version by the name `Version`, not `ToolkitVersion`.
- at-spi2-core 2.60 has no `Ready` signal in its cache, and GTK's own bridge doesn't answer `GetItems` any more. libatspi asks for it nevertheless where it is there.
- xdg-desktop-portal-gtk 1.15.3 doesn't find its own dialog when it is told to close it, and leaves it open.
- A new block of 2 MiB costs 1.6 ms with Nitpick's runtime. The answer with 5,000 things took 26 ms until its memory was kept from one time to the next.

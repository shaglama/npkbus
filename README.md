# npkbus

[![CI](https://github.com/shaglama/npkbus/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shaglama/npkbus/actions/workflows/ci.yml)

What a Linux desktop has for an application, in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), without a line of C: screen readers, dark mode, file dialogs, notifications, media keys, input methods, and
screens and keyboards without root. It speaks D-Bus itself, from the bytes on the socket up.

- **Screen readers.** The application describes what is on the screen, and Orca and every other user of AT-SPI2 can read it, follow what changes and press what is there. While nobody needs that, it costs one call.
- **The desktop's portal.** Dark or light, accent color, contrast and motion, dialogs for files and folders, and somebody who opens links. A thousand answers that were faster than their handle: none was lost.
- **Notifications, media keys, and a computer that stays awake**, each with another way for desktops that don't have the first one.
- **Input methods** for windows of X11: Fcitx 5 and IBus. The verdicts on keys come in the order of the keys, whatever the input method does.
- **Screens and keyboards from logind**, for a user interface without a desktop and without root.
- **It never waits.** There is no thread, no timer and no clock in it: the application has the loop, and says what time it is.
- **Nobody is believed who wasn't asked.** An answer counts only from whom the call went to, a signal only from whose it is, and descriptors that come along are closed when nobody takes them.
- **The plain protocol, too**: calls, signals, names, and objects that other programs can call and look at.

## Use

Check out this repository and [Nitpick](https://github.com/alternative-intelligence-cp/nitpick) next to each other, and import the one public file by its relative path. This says whether the desktop is dark:

```nitpick
mod:look;
use "../../npkbus/src/api/npkbus_facade.npk".*;

func:now_ns = int64() never fails {
    int64[2]:t = [];
    Result<int64>:r = sys(228i64, 1i64, t[0i64...2i64].ptr);                    // clock_gettime
    if (r.is_error) { pass 0i64; }
    pass (t[0i64] * 1000000000i64) + t[1i64];
};

// One round of the loop, which can have more to wait for: here it is poll, and epoll takes the same numbers.
func:wait = NIL(DesktopBusHub->:h) never fails {
    int64[3]:files = [];                                                        // each a descriptor, and 32 bits further what to wait for
    int64:k = 0i64;
    while (k < HUB_DESCRIPTORS) decreases (HUB_DESCRIPTORS - k) {
        HubDescriptor:d = raw hub_descriptor(h, k);
        files[k] = is (d.file < 0i32) : -1i64 : (d.file => int64) | ((d.events => int64) << 32i64);
        k = k + 1i64;
    }
    int64:left = (raw hub_next_deadline_ns(h)) - (raw now_ns());
    int64:ms = is (left <= 0i64) : 0i64 : (is (left > 1000000000i64) : 1000i64 : (left / 1000000i64) + 1i64);
    Result<int64>:r = sys(7i64, files[0i64...3i64].ptr, HUB_DESCRIPTORS, ms);
    if (r.is_error) { }
    k = 0i64;
    while (k < HUB_DESCRIPTORS) decreases (HUB_DESCRIPTORS - k) {
        int64:ready = (files[k] >> 48i64) & 65535i64;
        if ((files[k] >= 0i64) && (ready != 0i64)) { drop hub_dispatch_ready(h, (files[k] & 4294967295i64) =>! int32, (ready & ~4i64) != 0i64, (ready & 4i64) != 0i64, raw now_ns()); }
        k = k + 1i64;
    }
    if ((raw hub_next_deadline_ns(h)) <= (raw now_ns())) { drop hub_on_tick(h, raw now_ns()); }
    pass NIL;
};

func:main = int32(cstring[]:argv) {
    DesktopAppDesc:app = raw desktop_app("Look", "none", "1");
    DesktopBusHub:h = raw hub_open(@app, DEFAULT_BUS_LIMITS, raw now_ns());     // without a bus it says so, and works on
    int32:answer = -1i32;
    while (answer < 0i32) unbounded {
        DesktopBusEvent:e = raw hub_poll_events(@h);
        pick (e.news) {
            (DesktopNews.Nothing) { drop wait(@h); },
            (DesktopNews.SystemThemeChanged) { Appearance:a = raw hub_appearance(@h); answer = is (a.scheme == ColorScheme.Dark) : 0i32 : 1i32; },
            (DesktopNews.NoBusAvailable, DesktopNews.PortalUnavailable) { answer = 2i32; },
            (*) { }
        }
    }
    drop hub_close(@h);
    exit answer;
};

func:failsafe = int32(Error:e) {
    pick (e) {
        (EBusAddress, EBusAddressTooLong, EBusBadUse, EBusDisconnected, EBusNoBus, EBusPortalUnavailable, EBusSendQueueFull, EBusTooManyPending, EBusTooManyRules) { exit 100i32; },
        (OutOfBounds, IntOverflow, DivByZero, DivOverflow, ShiftRange, LimitViolated, DecreasesViolated) { exit 101i32; },
        (HeapOom, HeapBadRequest, StackExhausted, MachineFault, Unreachable, WildLeak, DriverLeak) { exit 102i32; },
        (*) { exit 103i32; }
    }
    exit 104i32;
};
```

Everything goes through the hub. What is asked for has a number, and `hub_poll_events` tells later what came of it: one plain record for every kind of news.

| | |
| :--- | :--- |
| The loop | `hub_open`, `hub_closed`, `hub_descriptor`, `hub_dispatch_ready`, `hub_next_deadline_ns`, `hub_on_tick`, `hub_poll_events`, `hub_reopen`, `hub_close` |
| Screen readers | `hub_wants_tree`, `hub_publish_tree` with an `AtspiTreeUpdate` of `AtspiNodeDesc`, `hub_force_a11y`. What somebody wants done comes as `A11yActionInvoked` |
| The desktop's look | `hub_appearance`, `hub_read_setting` |
| Dialogs and links | `hub_file_dialog` with a `FileDialogDesc`, `hub_close_dialog`, `hub_open_uri`, `hub_open_file` |
| Notifications | `hub_notify` with a `Notification`, `hub_withdraw` |
| Staying awake | `hub_inhibit`, `hub_let_go` |
| Media keys | `hub_start_player` with an `mpris_player`, `hub_update_player` with a `PlayerState`, `hub_stop_player` |
| Input methods | `hub_ime_key`, `hub_ime_focus`, `hub_ime_cursor`, `hub_ime_surrounding`, `hub_ime_reset` |
| Without a desktop | `hub_logind_open`, `hub_logind_take_control`, `hub_logind_take_device`, `hub_logind_ack_pause`, `hub_logind_release_device`, `hub_logind_switch_to`, `hub_logind_close` |
| What works here | `hub_can` in [`graceful_degrade.npk`](src/api/graceful_degrade.npk): yes, no, or not known yet |

What to know before relying on it:

- **A hub without a bus is a hub.** In a container or over SSH `NoBusAvailable` or `PortalUnavailable` comes, and calls fail with an error of their own. Then the application shows its own dialogs.
- **The tree is wanted only between `A11yActivated` and `A11yDeactivated`**: first all of it, then what has changed. The bridge finds out what is different, and says it in the right order.
- **Places in texts are bytes** of UTF-8; what others count in characters is counted for you. Numbers with a fraction are millionths, and there is no floating point.
- **A descriptor in an event is yours**, and you close it. Those that you give are copied, so you can close yours at once.
- **`VtDevicePaused` wants an answer** when its `c` is 0: draw nothing more, then `hub_logind_ack_pause`. The other terminal waits for it.

To talk to another service, [`bus_connection.npk`](src/transport/bus_connection.npk) has the protocol without the desktop: `conn_open_any`, `call_async`, `add_match_rule`, `watch_name`, `request_name`, `register_object_handler`, `emit_signal`, and
`conn_next_event`. Bodies are written with [`marshaler.npk`](src/wire/marshaler.npk), which notices every value that doesn't fit its type, and read in place with [`values.npk`](src/wire/values.npk).

## How it is tested

Python plays the other side, with a codec of its own that knows nothing of this one; where the real programs are installed, they are asked, too.

| | |
| :--- | :--- |
| The wire | 3,000 random bodies are what Python writes, byte for byte, 42 messages of GLib, libdbus, sd-bus and dbus-daemon are read, and of 200,000 damaged ones both sides say the same |
| Connections | Every way to be let in, forged answers, limits, lost descriptors; a conversation cut in two at each of its 905 bytes; 4,000 damaged ones, none of which leaves a file open |
| A real bus | `dbus-daemon`, a service that it starts, and an object that `gdbus`, `busctl` and `dbus-send` look at |
| Screen readers | 1,577 questions with every answer known, 6,000 random calls; somebody who only listens knows the whole tree after each of 400 random changes |
| libatspi | at-spi2-core's own library, with its registry on a private bus, sees the same tree, presses the button and hears the change. By hand: Orca 50 reads it aloud |
| The desktop | Each service with a scripted other side that has the types of the real one. The real portal opens a dialog, and the real IBus judges two keys |
| Proofs | NIKOS: reading a message, a signature, a value, an address and a line of the bus does no undefined operation and reads nothing outside, for any bytes. Nitpick's own traps are not a part of that |

```sh
scripts/ci.sh                           # every gate
```

It needs Linux on x86-64, LLVM 20.1.8, Python 3.14, `npkc` and `dbus-daemon`. More is tested where at-spi2-core, xdg-desktop-portal and IBus are installed; the tests never touch the bus of your session. The proofs need NIKOS; without it
`NPKBUS_ALLOW_NO_NIKOS=1` leaves them out.

| | |
| :--- | :--- |
| `src/api` | The file to import, and what works right now |
| `src/desktop` | Each service by itself: accessibility, portals, notifications, inhibition and MPRIS, logind, input methods |
| `src/transport` | Addresses, being let in, sockets, and the connection |
| `src/wire` | Signatures, messages and values, and the XML that describes objects |
| [Blueprint](research/NPKBUS-MASTER-BLUEPRINT.md) | The design, the interfaces that others rely on, the work packages and their acceptance tests |
| [Milestones](roadmap/MILESTONES.md), [costs](roadmap/PERF-BASELINE.md) | Where it stands, and what it takes |

Not here: the icon in the tray, screen casts and global shortcuts, which nothing in this stack needs yet.

## License

Apache-2.0. See [LICENSE](LICENSE).

# npkbus

A D-Bus library for the [npkgui](https://github.com/shaglama/npkgui) stack, in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), without C libraries. It speaks the D-Bus protocol itself, as a client and as a server of objects, and will bring the desktop services that an application needs.

**In progress.** The wire format and connections are done: calls, answers, signals, names, descriptors, and objects that others can call. Accessibility, portals and the other desktop services come next. The [execution order](https://github.com/shaglama/npkgui/blob/main/roadmap/EXECUTION-ORDER.md) shows how far everything is.

## What it will do when it is done

- The wire protocol, authentication and file descriptors over Unix sockets, with limits for every message.
- Accessibility for screen readers through AT-SPI2.
- Desktop portals: settings such as dark mode, file dialogs, links and notifications.
- Checks against forged replies and confused senders.

[npkgui](https://github.com/shaglama/npkgui) uses it for accessibility, themes, dialogs and input methods.

## What's here

| | |
|---|---|
| [Blueprint](research/NPKBUS-MASTER-BLUEPRINT.md) | The design, the interfaces that others rely on, the work packages and their acceptance tests |
| [Phase 0](roadmap/PHASE0-CHECKLIST.md) | Where to begin |
| `src/wire` | Signatures, messages and their values: written, read and checked |
| `src/transport` | Addresses, being let in, sockets, and [the connection](src/transport/bus_connection.npk) |
| `src/seed` | Small programs that pin down the riskiest arithmetic of the plan |

`scripts/ci.sh` builds and checks everything. It needs Linux on x86-64, `npkc`, LLVM 20.1.8, Python 3.14, NIKOS for the proofs, and `dbus-daemon`: the tests start one of their own.

## License

Apache-2.0. See [LICENSE](LICENSE).

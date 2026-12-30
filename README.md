# npkbus

A D-Bus library for the [npkgui](https://github.com/shaglama/npkgui) stack, in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), without C libraries. It will speak the D-Bus protocol itself, as a client and as a server of objects, and bring the desktop services that an application needs.

**Planned.** Nothing here can be used yet. The [execution order](https://github.com/shaglama/npkgui/blob/main/roadmap/EXECUTION-ORDER.md) shows what comes before it.

## What it will do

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
| `src/seed` | Small programs that pin down the riskiest arithmetic of the plan |

`scripts/verify_seed.sh` builds the seed with `npkc`, runs it at `-O0` and `-O2`, and has NIKOS check it where that is installed. It
needs Linux on x86-64 and LLVM 20.1.8.

## License

Apache-2.0. See [LICENSE](LICENSE).

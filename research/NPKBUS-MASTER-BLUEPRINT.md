Model: Neon
Date: 2026-12-27
Project: `npkbus` (Zero-C, Zero-Libc, `epoll`-Native D-Bus Wire Protocol, AT-SPI2, XDG Portals & `logind` Library in Nitpick)
Target Repository: `https://github.com/shaglama/npkbus` (initial commit `b0e6b5c83e2b25486e84cbc32333d05f9b0a09bd`, `Apache-2.0`)
Wave: Nitpick GUI Ecosystem Wave `F1` (Desktop OS Services, Accessibility & Rootless Hardware Handoff)
Companion Repositories: `npkgui` (`80aed38`), `npkrender-fb` (`c6fadab`), `npkrender-gui` (`c3dab1e`), `npkimg` (`91ed846`)
Mandate: `safety > correctness > performance > all else` (`100% --extra-picky=no-wildx`, zero `libdbus`/`libsystemd` C FFI, Sans-I/O wire core + non-blocking `epoll` `AF_UNIX` `SCM_RIGHTS` transport, `CVE-2026-143951`/`143952`/`94422` forged-reply immunity, Z3/`npkprove` + NIKOS `SAFE`)

# `npkbus` Master Architecture & Parallel Implementation Blueprint

## 1. Executive Mandate & Why `npkbus` Unlocks Native Linux Desktop Parity

**`shaglama/npkbus`** (`NPKBus -- Bus in Nitpick`, initial commit `b0e6b5c83e2b25486e84cbc32333d05f9b0a09bd`, `Apache-2.0`) is Nitpick's **100% pure, zero-C, zero-libc, `epoll`-native D-Bus wire protocol client, peer, and object-server library**.

On modern Linux systems (Wayland desktops, Flatpak/container sandboxes, GNOME, KDE Plasma, COSMIC, Sway/Hyprland, and `systemd` workstations), linking `libdbus-1.so` or `libsystemd.so` into a safety-critical Nitpick process is both **forbidden by `D-149`** and actively hazardous—as demonstrated in **December 2026** by **`CVE-2026-143951`** (CVSS 8.8 forged-reply privilege escalation in `libdbus`) and **`CVE-2026-143952`** (`dbus-daemon` pending-call poisoning via `SIGNAL` frames carrying `REPLY_SERIAL`). Because D-Bus is a **pure `AF_UNIX` stream + `SCM_RIGHTS` wire protocol** ([D-Bus Specification v0.43](https://dbus.freedesktop.org/doc/dbus-specification.html)), `npkbus` implements the entire protocol directly in verified `--extra-picky=no-wildx` Nitpick over `nsys.npk`, simultaneously unlocking **three mission-critical capabilities** across the Nitpick GUI stack:

1. **Linux Screen-Reader Accessibility (`AT-SPI2` for `npkgui`)**: Bridges `npkgui`'s incremental `AccessTreeUpdate` (`PORT-TK-09`) directly onto the dedicated private accessibility bus (`org.a11y.Bus.GetAddress()` -> `org.a11y.atspi.Registry` / `Cache` / `Accessible` / `Component` / `Action` / `Text` / `Value`), giving `nitpick-ide` (Anvil) and every `npkgui` application full **Orca** screen-reader and assistive-tech support with zero ATK/GTK/GObject dependencies (mirroring `AccessKit`'s pure-Rust `zbus` architecture).
2. **XDG Desktop Portals (`org.freedesktop.portal.Desktop` for `npkgui`)**: Gives sandboxed and native Wayland/X11 `npkgui` apps live system dark/light/high-contrast/accent-color synchronization (`org.freedesktop.portal.Settings` v2), native OS `FileChooser` open/save dialogs, `OpenURI`, desktop `Notification`s, `GlobalShortcuts`, and `ScreenCast` PipeWire fd handoff.
3. **Rootless Hardware DRM/KMS & `evdev` Handoff (`org.freedesktop.login1` for `npkrender-fb` & `npkgui`)**: Speaks `systemd-logind`'s `TakeControl` / `TakeDevice(major, minor)` / `PauseDeviceComplete` protocol over `/run/dbus/system_bus_socket`, receiving privileged `/dev/dri/cardN` (`major 226`) and `/dev/input/event*` (`major 13`) file descriptors via `SCM_RIGHTS` so `npkrender-fb` runs bare-metal fullscreen KMS UIs **without root privileges and without `libseat.so` C FFI**!

---

## 2. Exact D-Bus v0.43 Binary Wire Contract & 2020–2026 Threat Model

### 2.1 Transport Discovery & Line-Oriented SASL Handshake

1. **Bus Socket Discovery**:
   - **Session Bus**: Parse `DBUS_SESSION_BUS_ADDRESS` (`unix:path=/run/user/<uid>/bus` or `unix:abstract=<name>`, falling back to `$XDG_RUNTIME_DIR/bus`). Note Linux abstract UNIX socket rule: `sun_path[0] = '\0'` followed by exact unescaped address bytes (no trailing NUL in `addrlen = 2 + 1 + name.len`).
   - **System Bus**: Parse `DBUS_SYSTEM_BUS_ADDRESS` (defaulting to `unix:path=/run/dbus/system_bus_socket`).
   - **Private Accessibility Bus**: Call `org.a11y.Bus.GetAddress()` on `/org/a11y/bus` over the Session Bus, then open a second `AF_UNIX` `SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK` connection to the returned `unix:path=$XDG_RUNTIME_DIR/at-spi/bus*` address.
2. **Exact SASL Authentication & `UNIX_FD` Negotiation State Machine**:
   - **Step 1**: Write a single leading NUL byte `0x00` (attaching `SCM_CREDENTIALS` `{ pid, uid, gid }` via `sendmsg` on Linux).
   - **Step 2**: Send `AUTH EXTERNAL <lowercase_hex_of_ascii_decimal_euid>\r\n` (e.g., UID `1000` -> ASCII `"1000"` -> hex `"31303030"`, so `AUTH EXTERNAL 31303030\r\n`!).
   - **Step 3**: Expect `OK <32_hex_char_server_guid>\r\n` (on `REJECTED`, fail `EBusAuthRejected`).
   - **Step 4**: Send `NEGOTIATE_UNIX_FD\r\n` -> record `supports_unix_fd = true` on `AGREE_UNIX_FD\r\n` or `false` on `ERROR ...\r\n`.
   - **Step 5**: Send `BEGIN\r\n` -> switch socket parser immediately to binary D-Bus framing (preserving any buffered bytes read after `AGREE_UNIX_FD\r\n`!).
   - **Step 6 (Message Bus Mode)**: Immediately enqueue `METHOD_CALL` serial `1` to destination `"org.freedesktop.DBus"`, path `"/org/freedesktop/DBus"`, interface `"org.freedesktop.DBus"`, member `"Hello"` (no body) -> store returned unique bus name (e.g. `":1.142"`).

### 2.2 Fixed 16-Byte Message Header, Type Alignments & The Empty-Array Padding Rule

Every binary D-Bus message begins on a message boundary with a **16-byte primary header** (`offset 0..15`):
- `[0]` `endian`: `'l'` (`0x6C`, little-endian — always emitted by `npkbus` on x86_64/aarch64; `'B'` `0x42` big-endian supported on inbound demarshaling with explicit byteswap *before* fd/length indexing!).
- `[1]` `msg_type`: `1 = METHOD_CALL`, `2 = METHOD_RETURN`, `3 = ERROR`, `4 = SIGNAL`. `0` is invalid and rejected; an unknown type (`> 4`) must be **ignored**: the frame is still length-checked and skipped, never treated as a protocol error.
- `[2]` `flags`: `0x01 = NO_REPLY_EXPECTED`, `0x02 = NO_AUTO_START`, `0x04 = ALLOW_INTERACTIVE_AUTHORIZATION`.
- `[3]` `proto_version`: Must equal **`1`**.
- `[4..7]` `body_byte_len`: `uint32` exact byte length of body payload (excluding header and header-to-body 8-byte pad).
- `[8..11]` `serial`: Non-zero monotonic `uint32` (`serial == 0` rejected!).
- `[12..15]` `fields_array_byte_len`: `uint32` byte length of header fields `a(yv)` starting at byte `16` (`PATH=1` `o`, `INTERFACE=2` `s`, `MEMBER=3` `s`, `ERROR_NAME=4` `s`, `REPLY_SERIAL=5` `u`, `DESTINATION=6` `s`, `SENDER=7` `s`, `SIGNATURE=8` `g`, `UNIX_FDS=9` `u`).
- **Mandatory 8-Byte Header-to-Body Boundary**: Between `16 + fields_array_byte_len` and the start of the body, `0..7` zero pad bytes **must** be present (even when `body_byte_len == 0`!) so `body_offset = align_up(16 + fields_array_byte_len, 8)`, and every marshaled pad byte is verified `== 0x00` on strict receive.

| Signature Byte | D-Bus Wire Type | Natural Alignment | Exact Wire Encoding & `npkbus` Validation Rule |
| :---: | :--- | :---: | :--- |
| `y` | `BYTE` | `1` B | Raw `uint8`. |
| `b` | `BOOLEAN` | **`4` B** | `uint32` strictly `0` or `1`; **reject any value `>= 2`** (`EBusWireInvalidBool`). |
| `n` / `q` | `INT16` / `UINT16` | `2` B | 2-byte aligned 16-bit integer. |
| `i` / `u` | `INT32` / `UINT32` | `4` B | 4-byte aligned 32-bit integer. |
| `h` | `UNIX_FD` | `4` B | `uint32` 0-based index into message's `SCM_RIGHTS` fd array; **must** satisfy `idx < header_unix_fds <= cmsg_fds_received` (after endianness swap!). |
| `x` / `t` / `d` | `INT64` / `UINT64` / `DOUBLE` | `8` B | 8-byte aligned 64-bit integer or IEEE-754 bit-pattern (`uint64` bits for zero-float determinism where needed). |
| `s` / `o` | `STRING` / `OBJECT_PATH` | `4` B | `uint32` byte len `L` + `L` valid UTF-8 bytes with **zero embedded NULs** + trailing `0x00` (`o` additionally validates `/`-prefixed ASCII `[A-Za-z0-9_]` segments with no trailing `/` except `"/"`!). |
| `g` | `SIGNATURE` | `1` B | `uint8` len `L <= 255` + `L` valid balanced type-code bytes + trailing `0x00`. |
| `a<T>` | `ARRAY` | `4` B (`len`) + **`align(T)`** | `uint32` array payload byte length `B <= 67,108,864` (`64 MiB`), **followed unconditionally by padding to `align(T)` EVEN WHEN `B == 0`**, then `B` bytes of elements (`dbus_array_elements_offset` proven `SAFE` in Section 6!). |
| `(...)` / `{kv}` | `STRUCT` / `DICT_ENTRY` | **`8` B** | **Always 8-byte aligned** regardless of member types! `{kv}` valid strictly inside `a{kv}` where `k` is a basic non-container type. |
| `v` | `VARIANT` | `1` B (`g`) + **`align(val)`** | Single-complete-type `SIGNATURE` `g` + zero-padding to value's natural alignment + value bytes. |

- **Official Spec Caps Enforced**: Total message `<= 134,217,728` B (`128 MiB`, configurable tighter per connection—`npkbus` defaults to `16 MiB` for desktop UI buses!), array `<= 64 MiB`, container nesting `<= 32` array + `<= 32` struct (`64` total, zero recursion via explicit 64-entry cursor stack!).

### 2.3 Seven Real 2020–2026 D-Bus CVEs Neutralized by `npkbus`

| CVE / Incident | Vulnerable Component | Vulnerability Mechanism | How `npkbus` Eliminates It by Construction |
| :--- | :--- | :--- | :--- |
| **`CVE-2026-143951`** *(Dec 2026, CVSS 8.8)* | `libdbus` | Local attacker predicts a pending call's serial and sends a unicast `SIGNAL` carrying that `REPLY_SERIAL`; `libdbus` accepts it as the reply, bypassing polkit/auth checks ([Uptycs Bulletin](https://www.uptycs.com/resources/threat-bulletins/20261214/cve-2026-143951-d-bus-privilege-escalation-via-forged-replies-in-libdbus)). | `validate_dbus_reply_security` requires `msg_type == METHOD_RETURN (2) \|\| msg_type == ERROR (3)`, so a `SIGNAL` never completes a call. As a second check every pending call slot records `(serial, expected_sender)` and rejects a mismatched `SENDER`. The expected sender is the callee's unique name (well-known names resolved via `GetNameOwner`), or `org.freedesktop.DBus` for calls to the bus itself and for `ERROR`s the bus generates (`ServiceUnknown`, `NoReply`, `AccessDenied`). |
| **`CVE-2026-143952`** *(Dec 2026)* | `dbus-daemon --system` | Unicast `SIGNAL` carrying a predicted `REPLY_SERIAL` makes `dbus-daemon` count the expected reply as already received and drop the genuine one: the caller waits until timeout ([Red Hat](https://access.redhat.com/security/cve/CVE-2026-143952)). | The flaw is in the daemon and needs the daemon fix; a client can only bound the damage. Every pending call carries a deadline and fails with `EBusTimeout` instead of hanging, and `SIGNAL (4)` / `METHOD_CALL (1)` frames with `REPLY_SERIAL` never touch the pending-reply table of `npkbus` or of `mock_dbus_broker`. |
| **`CVE-2026-94422`** *(Oct 2026, CVSS 8.7)* | `xdg-dbus-proxy < 0.1.9` | Attaching `REPLY_SERIAL` to `METHOD_CALL`/`SIGNAL` bypassed Flatpak/sandbox filter rules ([SentinelOne](https://www.sentinelone.com/vulnerability-database/cve-2026-94422/)). | Inbound router dispatches strictly on `msg_type` first and ignores `REPLY_SERIAL` on `METHOD_CALL`/`SIGNAL`: the spec requires a well-formed but unexpected header field to be accepted and ignored, so it neither matches a pending call nor drops the connection. |
| **`CVE-2023-34969`** | `dbus-daemon < 1.14.8` | Unreplyable message under `Monitoring` triggers `assert()` crash ([Red Hat](https://access.redhat.com/security/cve/cve-2023-34969)). | Zero `?!` trap-unwraps on untrusted wire bytes (`nbridge` rule: every wire violation returns a typed `Result` error, never crashing the Nitpick process). |
| **`CVE-2022-42010 / 42011 / 42012`** | `libdbus` & `dbus-daemon` | Unbalanced `()`/`{}` signatures (`42010`), array byte-length vs element stride mismatch (`42011`), and foreign-endianness `UNIX_FD` (`h`) byteswap OOB (`42012`) ([RHSA-2022:8977](https://access.redhat.com/errata/RHSA-2022:8977)). | Iterative 64-slot signature validator checks balance & `{kv}` placement upfront, verifies `cursor == array_end` exactly at loop exit, and byteswaps `B`-endian `h` *before* bounds-checking against `SCM_RIGHTS` count. |
| **`CVE-2020-12049`** | `libdbus` / `dbus-daemon` | `DBusServer` leaks the received fds when a message exceeds the per-message fd limit -> local fd-exhaustion DoS ([CVE-2020-12049](https://www.cve.org/CVERecord?id=CVE-2020-12049)). | `recvmsg_fds` inspects `MSG_CTRUNC` and **unconditionally `close()`s every received fd** in a `defer`/cleanup loop whenever frame validation fails or an fd index goes unconsumed! |
| **XDG Portal `Request::Response` Race** | Desktop Portal clients | Fast portal emits `Response` signal *before* client registers `AddMatch` on returned `handle` -> permanent UI dialog hang. | `npkbus::portal` pre-computes `/org/freedesktop/portal/desktop/request/<sanitized_unique_name>/<handle_token>` (stripping `:` and replacing `.` with `_`) and awaits `AddMatch` ack **before** sending `OpenFile`/`SaveFile`/`CreateSession`! |

---

## 3. Repository Layout & Frozen 12-Port Contract (`PORT-BUS-01..12`)

Aligning directly with `research/`, `roadmap/`, and `src/` in `shaglama/npkbus` (`b0e6b5c`):

```
npkbus/
├── LICENSE                                  # Existing Apache-2.0 (commit b0e6b5c)
├── README.md                                # Sans-I/O + epoll D-Bus wire guide, AT-SPI2, XDG Portals & logind manual
├── nitpick.toml                             # 100% pure Nitpick (--extra-picky=no-wildx, nsys stdlib only, zero C!)
├── research/
│   └── NPKBUS-MASTER-BLUEPRINT.md           # This master blueprint
├── roadmap/
│   └── MILESTONES.md                        # Track A..F execution checklist & CVE regression log
├── scripts/
│   ├── build.sh                             # npkc --extra-picky=no-wildx static builder
│   ├── verify_seed.sh                       # Phase-0 seed -O0/-O2 parity + NIKOS SAFE gate
│   └── run_mock_bus_ci.sh                   # Deterministic socketpair mock-broker CI testing SASL, AT-SPI2, Portals & logind fd-passing
├── src/
│   ├── contracts/
│   │   ├── types_errors.npk                 # PORT-BUS-01: BusConnId, SerialId, ObjectPath, InterfaceName, MemberName, SignatureStr, BusLimits, EBus* errors
│   │   └── value_dom.npk                    # PORT-BUS-02: Arena-backed VariantArena / BusValue (Byte..Uint64, DoubleBits, Str, ObjPath, Sig, UnixFdSlot, ArraySlice, StructSlice, DictSlice)
│   ├── wire/
│   │   ├── signature_align.npk              # PORT-BUS-03: Non-recursive depth-64 signature validator, dbus_align_up, dbus_array_elements_offset
│   │   ├── marshaler.npk                    # PORT-BUS-04: Deterministic little-endian D-Bus v0.43 frame encoder (16B header, a(yv) fields, 8B body pad, zero-filled alignment pads, fd index table)
│   │   ├── introspect_xml_gen.npk           # Deterministic D-Bus Introspection XML generator
│   │   └── demarshaler.npk                  # PORT-BUS-05: Strict bounds-checked ('l' & 'B' endian) frame decoder (strict bool 0/1, UTF-8/NUL checks, empty-array pad skip, CVE-2022-42010..12 guards)
│   ├── transport/
│   │   ├── address_sasl.npk                 # PORT-BUS-06: unix:path / unix:abstract address parser + non-blocking SASL state machine (\0 + SCM_CREDENTIALS, AUTH EXTERNAL, NEGOTIATE_UNIX_FD, BEGIN)
│   │   ├── scm_socket.npk                   # PORT-BUS-07: Non-blocking AF_UNIX sendmsg/recvmsg MSG_NOSIGNAL + multi-fd SCM_RIGHTS ring + MSG_CTRUNC & CVE-2020-12049 leak-proof fd closer
│   │   └── bus_connection.npk               # PORT-BUS-08: epoll-ready Sans-I/O + async BusConnection (Hello(), AddMatch/RemoveMatch, CVE-2026-143951/143952 pending-reply table, object-tree method router)
│   ├── desktop/
│   │   ├── atspi2_types_cache.npk           # PORT-BUS-09: AtspiRole & 64-bit AtspiStateSet tables + Cache GetItems a((so)(so)(so)iiassusau), Ready, Add/RemoveAccessible encoders
│   │   ├── atspi2_bridge.npk                # PORT-BUS-09: Two-bus AT-SPI2 server (org.a11y.Bus.GetAddress -> Socket.Embed, Accessible/Component/Action/Text/Value, Event.Object)
│   │   ├── portal_request_core.npk          # PORT-BUS-10: Pre-subscribed Request path builder, AddMatch barrier, Close()
│   │   ├── xdg_portals.npk                  # PORT-BUS-10: XDG Desktop Portals (Settings v2 ReadOne + SettingChanged, FileChooser ay/aay, OpenURI, Notification, ScreenCast, GlobalShortcuts)
│   │   ├── dbus_menu_tray.npk               # StatusNotifierItem + com.canonical.dbusmenu tray icon & menu exporter
│   │   ├── mpris_inhibit.npk                # PORT-BUS-10: Inhibit portal, org.freedesktop.Notifications fallback, MPRIS2 server
│   │   └── logind_session.npk               # PORT-BUS-11: systemd-logind client (GetSessionByPID/GetSession("auto"), TakeControl, TakeDevice -> DRM/evdev SCM_RIGHTS fds, PauseDevice -> PauseDeviceComplete VT switch, ResumeDevice new fd, ReleaseDevice)
│   ├── testing/
│   │   └── mock_dbus_broker.npk             # In-process socketpair mock D-Bus daemon with scriptable AT-SPI2 / Portal / logind peers
│   └── api/
│       ├── graceful_degrade.npk             # NoBusAvailable fallback policy for headless/container hosts
│       └── npkbus_facade.npk                # PORT-BUS-12: Unified NpkBus runtime multiplexer (attaches session, system & a11y bus fds directly into npkgui's epoll EventReactor)
└── tests/
    ├── test_wire_alignment_cve.npk          # Empty arrays a(x)/a{sv}, big-endian 'B' byteswap, strict bool, depth-65 & CVE-2022-42010..12 corpus
    ├── test_reply_spoof_fd_leak.npk         # CVE-2026-143951, CVE-2026-143952, CVE-2026-94422 & CVE-2020-12049 SCM_RIGHTS leak regression tests
    ├── test_atspi2_orca_protocol.npk        # Mock Orca client inspecting Cache.GetItems, numeric AtspiRole, Text caret bounds, & Action.DoAction
    ├── test_demarshaler_fuzz_100k.npk       # 100,000-iteration deterministic PRNG wire-mutation fuzzer
    ├── test_atspi2_unresponsive_guard.npk   # 5,000-node Cache.GetItems responsiveness benchmark
    ├── test_nikos_wire_proofs.sh            # SROA -> ikos-pp -> ikos-analyzer over the wire codec modules
    └── test_portals_logind_mock.npk         # Mock xdg-desktop-portal & systemd-logind over socketpair testing instant Request::Response race & TakeDevice SCM_RIGHTS fd handoff
```

| Port ID | Module Path | Key Exported Contracts | Consumers |
| :--- | :--- | :--- | :--- |
| **`PORT-BUS-01`** | `src/contracts/types_errors.npk` | `BusConnId`, `SerialId`, `ObjectPath`, `SignatureStr`, `BusLimits`, `EBus*` | All `npkbus` tracks & `npkgui` |
| **`PORT-BUS-02`** | `src/contracts/value_dom.npk` | `VariantArena`, `BusValueId`, typed builders & extractors | `PORT-BUS-04..12` |
| **`PORT-BUS-03`** | `src/wire/signature_align.npk` | `validate_signature`, `validate_object_path`, `dbus_align_up`, `dbus_array_elements_offset` | `PORT-BUS-04`, `PORT-BUS-05` |
| **`PORT-BUS-04`** | `src/wire/marshaler.npk` | `FrameEncoder`, `encode_method_call`, `encode_method_return`, `encode_error`, `encode_signal` | `PORT-BUS-08..11` |
| **`PORT-BUS-05`** | `src/wire/demarshaler.npk` | `FrameDecoder`, `validate_dbus_header_body_off`, `decode_message_frame` | `PORT-BUS-08..11` |
| **`PORT-BUS-06`** | `src/transport/address_sasl.npk` | `BusAddress`, `parse_bus_address`, `SaslHandshakeState`, `step_sasl_handshake` | `PORT-BUS-08` |
| **`PORT-BUS-07`** | `src/transport/scm_socket.npk` | `ScmUnixSocket`, `connect_bus_socket`, `sendmsg_with_fds`, `recvmsg_with_fds` (up to `16` fds/msg) | `PORT-BUS-08` |
| **`PORT-BUS-08`** | `src/transport/bus_connection.npk` | `BusConnection`, `validate_dbus_reply_security`, `call_async`, `add_match_rule`, `register_object_handler`, `poll_step` | `PORT-BUS-09..12` |
| **`PORT-BUS-09`** | `src/desktop/atspi2_bridge.npk` | `Atspi2Bridge`, `atspi_connect_a11y_bus`, `atspi_publish_tree_update`, `atspi_poll_requests` | `npkgui` (`PORT-TK-09` `AccessTree`) |
| **`PORT-BUS-10`** | `src/desktop/xdg_portals.npk`, `src/desktop/mpris_inhibit.npk` | `PortalClient`, `portal_read_appearance`, `portal_open_file`, `portal_save_file`, `portal_open_uri`, `portal_notify`, `portal_start_screencast`, `portal_bind_shortcuts`, `portal_inhibit`, `MprisPlayer` | `npkgui`, `nitpick-ide`, `npkterm`, `npkaudio`, `npkvideo` |
| **`PORT-BUS-11`** | `src/desktop/logind_session.npk` | `LogindSession`, `logind_take_control`, `logind_take_device` (DRM `226`, `evdev` `13`), `logind_ack_pause_device`, `logind_release_device`, `logind_switch_to` (`Seat.SwitchTo`) | `npkrender-fb` (`PORT-FB-10`), `npkgui` KMS host |
| **`PORT-BUS-12`** | `src/api/npkbus_facade.npk` | `DesktopBusHub` (`epoll` registration fd list + single `hub_dispatch_ready` tick) | `npkgui::Application` |

---

## 4. Parallel Zero-Collision Work-Package Breakdown (`28` WPs Across 6 Tracks)

After Phase 0 (`WP-BUS-01..02`), **6 parallel worker seats (`Track A..F`)** execute simultaneously with zero shared writable files:

| WP ID | Track | Exclusive Writable File Path(s) | Exact Deliverable & Technical Invariants | Depends On | Gate(s) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **`WP-BUS-01`** | **Phase 0** | `nitpick.toml`, `src/contracts/types_errors.npk`, `src/contracts/value_dom.npk` | Validated newtypes (`ObjectPath`, `InterfaceName`, `MemberName`, `UniqueBusName`), pointer-free `VariantArena`, `BusLimits` (`max_msg = 16 MiB` UI default, `128 MiB` spec ceiling; `max_fds = 16`), zero `DEF-235` banned identifiers. | — | `AT-BUS-01` |
| **`WP-BUS-02`** | **Phase 0** | `scripts/build.sh`, `scripts/verify_seed.sh` | Out-of-tree `--extra-picky=no-wildx` builder + Phase-0 `-O0 == -O2` static ELF & NIKOS `SAFE` verification gate. | `WP-BUS-01` | `AT-BUS-02` |
| **`WP-BUS-03`** | **Track A** *(Wire Codec)* | `src/wire/signature_align.npk` | Non-recursive 64-slot (`32` array + `32` struct) signature parser, strict `ObjectPath` & UTF-8 NUL-free validator, `dbus_align_up`, `dbus_array_elements_offset`. | `WP-BUS-01` | `AT-BUS-03` |
| **`WP-BUS-04`** | **Track A** *(Wire Codec)* | `src/wire/marshaler.npk` | Little-endian `'l'` D-Bus v0.43 encoder: 16-byte primary header, `a(yv)` header fields, mandatory 8-byte zero-padded body boundary, empty-array element-alignment padding, and `UNIX_FD` (`h`) deduplicating index table. | `WP-BUS-03` | `AT-BUS-04` |
| **`WP-BUS-05`** | **Track A** *(Wire Codec)* | `src/wire/demarshaler.npk` | Both `'l'` and `'B'` endianness bounds-checked decoder: `validate_dbus_header_body_off`, strict `BOOLEAN` (`0`/`1`), byteswapped `h` check before fd lookup (`CVE-2022-42012`), exact array-end cursor check (`CVE-2022-42011`). | `WP-BUS-03` | `AT-BUS-05`, `AT-BUS-06` |
| **`WP-BUS-06`** | **Track A** *(Wire Codec)* | `tests/test_wire_alignment_cve.npk` | Round-trip + hostile wire corpus testing empty `a(x)`/`a{sv}` at offsets `0..15`, big-endian `'B'` packets, `bool=2`, unbalanced `{sv`, depth-65 nesting, and truncated strings. | `WP-BUS-04`, `WP-BUS-05` | `AT-BUS-03..06` |
| **`WP-BUS-07`** | **Track B** *(Transport & Conn)* | `src/transport/address_sasl.npk` | `DBUS_SESSION_BUS_ADDRESS` / `SYSTEM` / `XDG_RUNTIME_DIR` address parser (`unix:path`, `unix:abstract`, percent-unescaping) + non-blocking SASL `EXTERNAL` hex-ASCII-UID + `NEGOTIATE_UNIX_FD` + `BEGIN` state machine. | `WP-BUS-01` | `AT-BUS-07` |
| **`WP-BUS-08`** | **Track B** *(Transport & Conn)* | `src/transport/scm_socket.npk` | Non-blocking `AF_UNIX` `SOCK_STREAM \| SOCK_CLOEXEC \| SOCK_NONBLOCK` wrapper using `MSG_NOSIGNAL` (zero `SIGPIPE`!), 16-fd `CMSG_SPACE` `SCM_RIGHTS` send/recv, `MSG_CTRUNC` check, and unconditional excess/error fd `close()` (`CVE-2020-12049` guard). | `WP-BUS-01` | `AT-BUS-08` |
| **`WP-BUS-09`** | **Track B** *(Transport & Conn)* | `src/transport/bus_connection.npk` | Sans-I/O + `epoll` `BusConnection`: `Hello()`, `GetNameOwner`, `AddMatch`/`RemoveMatch` reference-counted table, `validate_dbus_reply_security` pending-call tracker with a per-call deadline (`CVE-2026-143951`/`143952`/`94422` proof), `org.freedesktop.DBus.Introspectable`/`Properties`/`Peer` built-in handlers. | `WP-BUS-04`, `WP-BUS-05`, `WP-BUS-07`, `WP-BUS-08` | `AT-BUS-09`, `AT-BUS-10` |
| **`WP-BUS-10`** | **Track B** *(Transport & Conn)* | `tests/test_reply_spoof_fd_leak.npk` | Injects replies from a mismatched `SENDER`, unicast `SIGNAL`s with `REPLY_SERIAL` (`CVE-2026-143951`, `CVE-2026-143952`), `METHOD_CALL`s with `REPLY_SERIAL` (`CVE-2026-94422`), and 16-fd malformed frames (`CVE-2020-12049`, asserting `/proc/self/fd` count invariant!). | `WP-BUS-09` | `AT-BUS-08..10` |
| **`WP-BUS-11`** | **Track C** *(AT-SPI2 A11y)* | `src/desktop/atspi2_types_cache.npk` | Numeric `AtspiRole` & 64-bit `AtspiStateSet` (`au` two-`uint32` bitmask) tables + `org.a11y.atspi.Cache` `GetItems` (`a((so)(so)(so)iiassusau)`), the `Ready` signal (interface `version` `2`, `at-spi2-core` 2.62+), `AddAccessible`, and `RemoveAccessible` encoders. | `WP-BUS-01`, `WP-BUS-04` | `AT-BUS-11` |
| **`WP-BUS-12`** | **Track C** *(AT-SPI2 A11y)* | `src/desktop/atspi2_bridge.npk` | Full two-bus AT-SPI2 server: queries `org.a11y.Bus.GetAddress()`, opens `$XDG_RUNTIME_DIR` a11y bus, calls `Socket.Embed`, serves `Accessible`, `Application`, `Component` (`GetExtents`), `Action` (`DoAction` -> `npkgui` event queue), `Text` (UTF-8->character offset & caret/selection bounds), `Value`, and emits batched `Event.Object` (`siiva{sv}`) deltas! | `WP-BUS-09`, `WP-BUS-11` | `AT-BUS-12`, `AT-BUS-13` |
| **`WP-BUS-13`** | **Track C** *(AT-SPI2 A11y)* | `tests/test_atspi2_orca_protocol.npk` | Simulated Orca screen-reader session over `socketpair` verifying `GetAddress` -> `Embed` -> `Cache.Ready` -> `GetItems` -> `Text.GetStringAtOffset` (plus the deprecated `GetTextAtOffset`) -> `Action.DoAction` round-trips in `< 0.5 ms`. | `WP-BUS-12` | `AT-BUS-11..13` |
| **`WP-BUS-14`** | **Track D** *(XDG Portals)* | `src/desktop/portal_request_core.npk` | Deterministic `Request` path builder (`/org/freedesktop/portal/desktop/request/<sanitized_sender>/<token>`), pre-invocation `AddMatch` barrier (eliminating the fast-portal `Response` race!), and `Close()` cancellation helper. | `WP-BUS-09` | `AT-BUS-14` |
| **`WP-BUS-15`** | **Track D** *(XDG Portals)* | `src/desktop/xdg_portals.npk` | XDG Desktop Portals client: `Settings` v2 `ReadOne` (single-variant!) + `SettingChanged` (`color-scheme`, `accent-color` `(ddd)`, `contrast`, `reduced-motion` with async backend-attach fallback per `#2234`), `FileChooser` v4 (`OpenFile`/`SaveFile` with `ay` NUL-terminated paths), `OpenURI`, `Notification`, `ScreenCast` (`OpenPipeWireRemote` fd), and `GlobalShortcuts` v2 (`session_handle` `s`/ `o` dual tolerance!). | `WP-BUS-14` | `AT-BUS-15..17` |
| **`WP-BUS-16`** | **Track E** *(logind KMS/Input)* | `src/desktop/logind_session.npk` | `org.freedesktop.login1` client over system bus: `GetSessionByPID(0)` (or `GetSession("auto")`) to obtain the real session object path (signals are never emitted on the `/session/auto` and `/session/self` aliases, so match rules must name the real path), `TakeControl(false)`, `TakeDevice(major, minor)` returning `(fd, inactive)` via `SCM_RIGHTS` (DRM `226`, `evdev` `13`), synchronous `PauseDevice("pause")` -> `PauseDeviceComplete(major, minor)` VT-switch hook (`"force"` and `"gone"` need no reply), `ResumeDevice(major, minor, fd)` (switch to the new fd, close the old one), `ReleaseDevice`. | `WP-BUS-09` | `AT-BUS-18`, `AT-BUS-19` |
| **`WP-BUS-17`** | **Track F** *(Mock Broker & Fuzz)* | `src/testing/mock_dbus_broker.npk` | Self-contained in-process/child-process mock D-Bus daemon over `socketpair` implementing `Hello`, `GetNameOwner`, `AddMatch`, signal routing, and scriptable AT-SPI2 / Portal / `logind` peers for 100% headless CI without a system `dbus-daemon`! | `WP-BUS-04`, `WP-BUS-05`, `WP-BUS-08` | `AT-BUS-20` |
| **`WP-BUS-18`** | **Track F** *(Mock Broker & Fuzz)* | `tests/test_portals_logind_mock.npk`, `scripts/run_mock_bus_ci.sh` | End-to-end headless CI suite running zero-delay `Request::Response` race stress (`1,000` instant `FileChooser` replies -> `0` missed responses!), live `SettingChanged` dark-mode flip, and `logind` `TakeDevice` real `memfd` `SCM_RIGHTS` transfer + VT pause/resume! | `WP-BUS-15..17` | `AT-BUS-14..20` |
| **`WP-BUS-19`** | **Integration** | `src/api/npkbus_facade.npk` | Unified `DesktopBusHub` exposing pollable fds (`session_fd`, `a11y_fd`, optional `system_fd`) and non-blocking `hub_poll_events` returning typed `DesktopBusEvent`s (`SystemThemeChanged`, `FileDialogCompleted`, `A11yActionInvoked`, `VtDevicePaused`, `VtDeviceResumed`, `GlobalShortcutTriggered`). | `WP-BUS-12`, `WP-BUS-15`, `WP-BUS-16` | `AT-BUS-21` |
| **`WP-BUS-20`** | **Integration** | `src/api/graceful_degrade.npk` | Zero-crash headless/container fallback policy: when `DBUS_SESSION_BUS_ADDRESS` or `org.a11y.Bus` or `xdg-desktop-portal` is absent (minimal containers, SSH, bare initramfs), `DesktopBusHub` degrades cleanly to `NoBusAvailable` without blocking startup by even `1 ms`. | `WP-BUS-19` | `AT-BUS-21` |
| **`WP-BUS-21`** | **Polish & Proof** | `src/desktop/dbus_menu_tray.npk` | Optional `org.kde.StatusNotifierItem` / `com.canonical.dbusmenu` pure-wire system-tray icon & menu exporter (with `npkimg` ARGB32 network-byte-order pixmap icon converter) for background `nitpickd` / desktop apps. | `WP-BUS-09` | `AT-BUS-21` |
| **`WP-BUS-22`** | **Polish & Proof** | `src/desktop/mpris_inhibit.npk` | `org.freedesktop.portal.Inhibit` (idle/logout unsaved-files guard for `nitpick-ide`) + `org.freedesktop.Notifications` fallback when outside portal environment + MPRIS2 server (bus name `org.mpris.MediaPlayer2.<app>`, object `/org/mpris/MediaPlayer2`, interfaces `org.mpris.MediaPlayer2` and `org.mpris.MediaPlayer2.Player`) for `npkaudio`/`npkvideo`. | `WP-BUS-15` | `AT-BUS-15` |
| **`WP-BUS-23`** | **Polish & Proof** | `src/wire/introspect_xml_gen.npk` | Deterministic compile-time/init-time D-Bus Introspection XML generator so `busctl introspect` / `d-feet` / `Accerciser` can inspect live `npkgui` apps seamlessly. | `WP-BUS-09`, `WP-BUS-12` | `AT-BUS-12` |
| **`WP-BUS-24`** | **Polish & Proof** | `tests/test_demarshaler_fuzz_100k.npk` | `100,000`-iteration deterministic PRNG wire-mutation fuzzer over valid/corrupt D-Bus headers, signatures, nested variants, and `UNIX_FD` indices (`0` traps, `0` OOB, `0` leaks). | `WP-BUS-05`, `WP-BUS-08` | `AT-BUS-05`, `AT-BUS-22` |
| **`WP-BUS-25`** | **Polish & Proof** | `tests/test_atspi2_unresponsive_guard.npk` | Benchmarks `Cache.GetItems` on a `5,000`-node `nitpick-ide` accessibility tree (`< 2.0 ms` serialization, `0` UI-frame drops under `at-spi2-core 2.60` responsiveness watchdog!). | `WP-BUS-12`, `WP-BUS-19` | `AT-BUS-13`, `AT-BUS-22` |
| **`WP-BUS-26`** | **Polish & Proof** | `tests/test_nikos_wire_proofs.sh` | Runs `SROA -> ikos-pp -> ikos-analyzer` across `signature_align.npk`, `demarshaler.npk`, and `npkbus_seed.npk` (`0` unsafe, `0` warnings). | `WP-BUS-05` | `AT-BUS-02` |
| **`WP-BUS-27`** | **Polish & Proof** | `roadmap/MILESTONES.md` | Complete 28-WP, 12-Port, 22-Gate signoff & CVE regression ledger. | `WP-BUS-18..26` | `AT-BUS-01..22` |
| **`WP-BUS-28`** | **Polish & Proof** | `README.md` | Developer handbook covering Sans-I/O wire encoding, `epoll` integration, AT-SPI2/Orca testing, XDG Portals, and rootless `logind` KMS setup. | `WP-BUS-27` | `AT-BUS-22` |

---

## 5. Machine-Checkable Acceptance Gates (`AT-BUS-01..22`)

1. **`AT-BUS-01` (100% Pure Zero-C Nitpick & Keyword Hygiene)**: Entire repo compiles under `npkc --extra-picky=no-wildx` with `0` C files, `0` `libdbus` links, and `0` `DEF-235` banned keywords.
2. **`AT-BUS-02` (NIKOS Formal Soundness `SAFE`)**: Alignment, header bounds, and reply-security verifiers pass `SROA -> ikos-pp -> ikos-analyzer` with `0` errors and `0` warnings (`SAFE`).
3. **`AT-BUS-03` (Empty-Array Alignment & Depth-64 Invariant)**: `a(x)`, `a{sv}`, and `a(yv)` with `byte_len == 0` emit and consume exact 8-byte element-alignment padding from every starting cursor offset `0..15`; container depth `> 32` array or `> 32` struct rejects cleanly.
4. **`AT-BUS-04` (Zero-Initialized Alignment Padding)**: Every header-to-body and struct/element alignment pad byte emitted by `FrameEncoder` is strictly `0x00` (zero uninitialized memory leak across IPC).
5. **`AT-BUS-05` (Dual-Endian `'l'` & `'B'` Strict Demarshaling)**: Big-endian `'B'` messages decode accurately with `UNIX_FD` (`h`) byteswapped *before* `SCM_RIGHTS` bounds lookup (`CVE-2022-42012`), and non-boolean `b >= 2` or embedded-NUL strings fail cleanly.
6. **`AT-BUS-06` (Array Stride & Signature Balance Defense)**: Mismatched array byte-lengths (`CVE-2022-42011`) and malformed `{kv}`/`()` signatures (`CVE-2022-42010`) reject with `0` panics.
7. **`AT-BUS-07` (Non-Blocking SASL `EXTERNAL` + `UNIX_FD` Handshake)**: Authenticates cleanly against Linux `dbus-daemon`, `dbus-broker`, and `mock_dbus_broker` using hex-encoded ASCII EUID + `\0` credentials byte without blocking on partial reads.
8. **`AT-BUS-08` (Zero-`SIGPIPE` & `CVE-2020-12049` Leak-Free `SCM_RIGHTS`)**: Peer disconnect during `sendmsg` returns `EBusPeerClosed` (`0` `SIGPIPE` signals), and rejected/truncated `SCM_RIGHTS` messages close 100% of received kernel fds immediately.
9. **`AT-BUS-09` (Sender-Verified Replies)**: Method replies whose `SENDER` disagrees with the pending call's expected unique owner are rejected and logged without completing the caller's future, while an `ERROR` generated by the bus (`SENDER` `org.freedesktop.DBus`) completes it.
10. **`AT-BUS-10` (`CVE-2026-143951`, `CVE-2026-143952` & `CVE-2026-94422` `msg_type` Strictness)**: `SIGNAL` and `METHOD_CALL` frames carrying a `REPLY_SERIAL` header never match or cancel pending method calls.
11. **`AT-BUS-11` (`AT-SPI2` `Cache.GetItems` Wire Signature Exactness)**: `/org/a11y/atspi/cache` marshals `a((so)(so)(so)iiassusau)`, gives the application root the registry reference returned by `Socket.Embed` as its parent (a null parent there confuses Orca), encodes any other missing parent as `("", "/org/a11y/atspi/null")`, and emits the `Ready` signal once the cache can be queried.
12. **`AT-BUS-12` (Two-Bus `AT-SPI2` Discovery & `Accerciser`/`Orca` Introspection)**: Connects via `org.a11y.Bus.GetAddress()` to the private `$XDG_RUNTIME_DIR` accessibility bus, embeds via `Socket.Embed`, and answers `Accessible`, `Component`, `Action`, `Text`, and `Value` calls accurately.
13. **`AT-BUS-13` (Sub-2ms `AT-SPI2` Responsiveness Under `at-spi2-core 2.60`)**: Bulk `GetItems` for `5,000` nodes and incremental `Event.Object` (`siiva{sv}`) updates serialize in `< 2.0 ms` with `0` UI-loop stalls.
14. **`AT-BUS-14` (Zero-Race XDG Portal `Request` Pre-Subscription)**: Across `1,000` zero-latency mock portal responses, pre-registered `/org/freedesktop/portal/desktop/request/<sanitized_sender>/<token>` match rules capture `1,000/1,000` `Response` signals (`0` missed callbacks).
15. **`AT-BUS-15` (XDG `Settings` v2 `ReadOne` & Async Backend Attach)**: Reads `org.freedesktop.appearance` (`color-scheme`, `accent-color`, `contrast`, `reduced-motion`) via single-variant `ReadOne` and updates dynamically on `SettingChanged` even if initial boot returned `NotFound` (`xdg-desktop-portal #2234`). On the same private test bus, `WP-BUS-22` takes and releases a portal `Inhibit`, and its MPRIS2 server answers a `PlaybackStatus` `Get` and a `PlayPause` call.
16. **`AT-BUS-16` (XDG `FileChooser` `ay` Path Safety)**: Encodes `current_folder` / `current_file` as NUL-terminated `ay` byte arrays and parses returned `file://` URIs cleanly across non-ASCII paths.
17. **`AT-BUS-17` (`ScreenCast` PipeWire FD & `GlobalShortcuts` v2 Quirk)**: Extracts `OpenPipeWireRemote` `SCM_RIGHTS` fd cleanly and accepts both `s` and `o` `session_handle` variants in `GlobalShortcuts`.
18. **`AT-BUS-18` (Rootless `logind` `TakeDevice` DRM & `evdev` FD Handoff)**: `TakeControl(false)` + `TakeDevice(226, 0)` / `TakeDevice(13, N)` delivers usable `SCM_RIGHTS` descriptors without root privileges.
19. **`AT-BUS-19` (`logind` VT-Switch `PauseDeviceComplete` Handshake)**: Receiving `PauseDevice(226, 0, "pause")` notifies `npkrender-fb` to drop/pause scanout and replies `PauseDeviceComplete(226, 0)` synchronously.
20. **`AT-BUS-20` (Daemon-Free Deterministic `socketpair` CI)**: Full test suite executes reproducibly in minimal sandboxes/containers with no external `dbus-daemon` installed.
21. **`AT-BUS-21` (Zero-Delay Headless Degradation)**: Missing `DBUS_SESSION_BUS_ADDRESS` or portal services degrades gracefully in `< 0.1 ms` without aborting `npkgui` startup.
22. **`AT-BUS-22` (`100,000`-Frame Wire Fuzzer & `-O0 == -O2` Parity)**: 100k mutated frames produce `0` crashes/leaks and identical encoder outputs at `-O0` and `-O2`.

---

## 6. Live-Verified Phase-0 Nitpick Seed (`npkc --extra-picky=no-wildx` + NIKOS `SAFE`)

Compiled and formally verified live on **2026-12-27**:
- **`npkc --extra-picky=no-wildx`** (`3f8b455` and `2ab8d2c`) -> static zero-libc `-O0` and `-O2` ELFs both exited with **`0`**.
- **NIKOS (`opt SROA` -> `ikos-pp -opt=basic` -> `ikos-analyzer -d=var-pack-dbm-congruence -a=boa -a=dbz -a=nullity -a=prover`)** -> **`186` checks: `70` ok, `116` unreachable, `0` errors, `0` warnings**. This covers the calls the harness makes with fixed arguments, not every input, and NIKOS does not model Nitpick traps such as `IntOverflow`; discharge `npkc --obligations` for those.

```nitpick
// Phase-0 Executable Seed & NIKOS Formal Soundness Harness for npkbus (shaglama/npkbus).
mod:npkbus_seed;

pub fixed uint8:DBUS_LITTLE_ENDIAN     = 108u8;       // 'l' = 0x6C
pub fixed uint8:DBUS_BIG_ENDIAN        = 66u8;        // 'B' = 0x42
pub fixed uint8:DBUS_MSG_METHOD_CALL   = 1u8;
pub fixed uint8:DBUS_MSG_METHOD_RETURN = 2u8;
pub fixed uint8:DBUS_MSG_ERROR         = 3u8;
pub fixed uint8:DBUS_MSG_SIGNAL        = 4u8;
pub fixed uint32:DBUS_MAX_MSG_BYTES    = 134217728u32; // 128 MiB per D-Bus v0.43 spec

// 1. Exact D-Bus Natural Alignment & Empty-Array Element-Padding Rule (`a(x)` / `a{sv}` pads to 8B even when byte_len == 0!).
pub func:dbus_align_up = int64(int64:pos, int64:align_b) pure never fails {
    int64:p = is (pos < 0i64) : 0i64 : (is (pos > 134217728i64) : 134217728i64 : pos);
    int64:a = is ((align_b == 2i64) || (align_b == 4i64) || (align_b == 8i64)) : align_b : 1i64;
    if (a == 1i64) { pass p; }
    int64:rem = p % a;
    if (rem == 0i64) { pass p; }
    pass (p + (a - rem));
};

pub func:dbus_array_elements_offset = int64(int64:cursor_pos, int64:elem_align) pure never fails {
    // Array 4-byte byte-length prefix itself is always 4-byte aligned; elements start aligned to `elem_align` even if len == 0!
    int64:len_pos = raw dbus_align_up(cursor_pos, 4i64);
    int64:after_len = len_pos + 4i64;
    pass (raw dbus_align_up(after_len, elem_align));
};

// 2. Validates 16-Byte Fixed D-Bus Header & Computes Exact 8-Byte-Aligned Body Start Offset (`-1` on wire violation).
pub func:validate_dbus_header_body_off = int64(uint8:endian, uint8:mtype, uint8:proto_ver, uint32:body_len, uint32:serial, uint32:fields_arr_len) pure never fails {
    if ((endian != 108u8) && (endian != 66u8)) { pass (0i64 - 1i64); }
    // Type 0 is INVALID. The spec requires unknown types (> 4) to be ignored, not treated as a protocol error:
    // the frame must still be measured so the reader can skip it, and the dispatcher drops it.
    if (mtype == 0u8) { pass (0i64 - 1i64); }
    if (proto_ver != 1u8) { pass (0i64 - 1i64); }
    if (serial == 0u32) { pass (0i64 - 1i64); }
    if (fields_arr_len > 67108864u32) { pass (0i64 - 1i64); }
    if (body_len > 134217728u32) { pass (0i64 - 1i64); }
    int64:hdr_raw_end = 16i64 + (fields_arr_len => int64);
    int64:body_off = raw dbus_align_up(hdr_raw_end, 8i64);
    int64:total_msg = body_off + (body_len => int64);
    if (total_msg > 134217728i64) { pass (0i64 - 1i64); }
    pass body_off;
};

// 3. Defeats CVE-2026-143951 (libdbus forged reply), CVE-2026-143952 (SIGNAL with REPLY_SERIAL), CVE-2026-94422 (proxy bypass),
// and SCM_RIGHTS MSG_CTRUNC / fd-count mismatch attacks!
pub func:validate_dbus_reply_security = bool(uint8:mtype, uint32:reply_serial, uint32:pending_serial, uint64:sender_id, uint64:expected_sender_id, uint32:header_unix_fds, uint32:cmsg_fds_count, bool:msg_ctrunc) pure never fails {
    if (msg_ctrunc) { pass false; }
    // CRITICAL: NEVER accept a SIGNAL (4) or METHOD_CALL (1) carrying REPLY_SERIAL as a method reply!
    if ((mtype != 2u8) && (mtype != 3u8)) { pass false; }
    if ((pending_serial == 0u32) || (reply_serial != pending_serial)) { pass false; }
    if (sender_id != expected_sender_id) { pass false; }
    // Header UNIX_FDS count must not exceed actual descriptors received via SCM_RIGHTS.
    if (header_unix_fds > cmsg_fds_count) { pass false; }
    pass true;
};

pub func:nikos_proof_harness = int32() never fails {
    // 1. Empty `a(x)` (8-byte struct/int64 element) starting at cursor 4: len at 4..8, padded to 8 -> elements offset = 8;
    // starting at cursor 8: len at 8..12, padded to 8 -> elements offset = 16!
    if ((raw dbus_array_elements_offset(4i64, 8i64)) != 8i64) { pass 1i32; }
    if ((raw dbus_array_elements_offset(8i64, 8i64)) != 16i64) { pass 2i32; }

    // 2. Valid little-endian METHOD_CALL with 29 bytes of header fields -> 16 + 29 = 45 -> padded to 48-byte body start!
    if ((raw validate_dbus_header_body_off(108u8, 1u8, 1u8, 32u32, 7u32, 29u32)) != 48i64) { pass 3i32; }
    // Reject serial == 0 and total size > 128 MiB
    if ((raw validate_dbus_header_body_off(108u8, 1u8, 1u8, 32u32, 0u32, 29u32)) != (0i64 - 1i64)) { pass 4i32; }
    if ((raw validate_dbus_header_body_off(108u8, 1u8, 1u8, 134217700u32, 7u32, 64u32)) != (0i64 - 1i64)) { pass 5i32; }
    // Type 0 rejects; unknown type 5 still yields its body offset so it can be skipped
    if ((raw validate_dbus_header_body_off(108u8, 0u8, 1u8, 32u32, 7u32, 29u32)) != (0i64 - 1i64)) { pass 10i32; }
    if ((raw validate_dbus_header_body_off(108u8, 5u8, 1u8, 32u32, 7u32, 29u32)) != 48i64) { pass 11i32; }

    // 3. CVE-2026-143952 / CVE-2026-143951 checks: accept genuine METHOD_RETURN from expected sender; reject SIGNAL with matching serial & wrong sender!
    if (!(raw validate_dbus_reply_security(2u8, 42u32, 42u32, 1001u64, 1001u64, 1u32, 1u32, false))) { pass 6i32; }
    if (raw validate_dbus_reply_security(4u8, 42u32, 42u32, 1001u64, 1001u64, 0u32, 0u32, false)) { pass 7i32; }
    if (raw validate_dbus_reply_security(2u8, 42u32, 42u32, 9999u64, 1001u64, 0u32, 0u32, false)) { pass 8i32; }
    if (raw validate_dbus_reply_security(2u8, 42u32, 42u32, 1001u64, 1001u64, 2u32, 1u32, false)) { pass 9i32; }

    pass 0i32;
};

func:main = int32(cstring[]:argv) {
    if (argv.len < 0i64) { exit 2i32; }
    exit (raw nikos_proof_harness());
};

// Exit codes: nitpick-libs/PLAYBOOK.md section 3 (DriverLeak = 103 is this stack's own; the PLAYBOOK assigns none).
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds)       { exit 94i32; },
        (IntOverflow)       { exit 93i32; },
        (DivByZero)         { exit 97i32; },
        (DivOverflow)       { exit 98i32; },
        (ShiftRange)        { exit 115i32; },
        (LimitViolated)     { exit 109i32; },
        (DecreasesViolated) { exit 108i32; },
        (HeapOom)           { exit 92i32; },
        (HeapBadRequest)    { exit 91i32; },
        (StackExhausted)    { exit 106i32; },
        (MachineFault)      { exit 107i32; },
        (Unreachable)       { exit 95i32; },
        (WildLeak)          { exit 96i32; },
        (DriverLeak)        { exit 103i32; },
        (*)                 { exit 99i32; }
    }
    exit 9i32;
};
```

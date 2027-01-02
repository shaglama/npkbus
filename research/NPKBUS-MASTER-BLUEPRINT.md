Model: Neon
Date: 2026-12-27
Project: `npkbus` (Zero-C, Zero-Libc, `epoll`-Native D-Bus Wire Protocol, AT-SPI2, XDG Portals & `logind` Library in Nitpick)
Target Repository: `https://github.com/shaglama/npkbus` (initial commit `b0e6b5c83e2b25486e84cbc32333d05f9b0a09bd`, `Apache-2.0`)
Wave: Nitpick GUI Ecosystem Wave `F1` (Desktop OS Services, Accessibility & Rootless Hardware Handoff)
Companion Repositories: `npkgui` (`80aed38`), `npkrender-fb` (`c6fadab`), `npkrender-scene` (`c3dab1e`), `npkimg` (`91ed846`)
Mandate: `safety > correctness > performance > all else` (`100% --extra-picky=no-wildx`, zero `libdbus`/`libsystemd` C FFI, Sans-I/O wire core + non-blocking `epoll` `AF_UNIX` `SCM_RIGHTS` transport, `CVE-2026-143951`/`143952`/`94422` forged-reply immunity, Z3/`npkprove` + NIKOS `SAFE`)

# `npkbus` Master Architecture & Parallel Implementation Blueprint

> **This is how it was built.** Sections 2.4, 2.5, 3, 4 and 5 say what is there, and [MILESTONES.md](../roadmap/MILESTONES.md) what was measured. Three things came out otherwise than the first plan had them. Values are read where they lie in
> the message (`src/wire/values.npk`) and not from an arena: whoever reads one knows its type. The bus and everybody on it that the tests talk to are written in Python, with a codec of their own, so that no mistake can be on both sides. And
> what an assistive technology asks for was taken from the running at-spi2-core 2.60.4, whose `Cache` has no `Ready` signal any more.

## 1. Executive Mandate & Why `npkbus` Unlocks Native Linux Desktop Parity

**`shaglama/npkbus`** (`NPKBus -- Bus in Nitpick`, initial commit `b0e6b5c83e2b25486e84cbc32333d05f9b0a09bd`, `Apache-2.0`) is Nitpick's **100% pure, zero-C, zero-libc, `epoll`-native D-Bus wire protocol client, peer, and object-server library**.

On modern Linux systems (Wayland desktops, Flatpak/container sandboxes, GNOME, KDE Plasma, COSMIC, Sway/Hyprland, and `systemd` workstations), linking `libdbus-1.so` or `libsystemd.so` into a safety-critical Nitpick process is both **forbidden by `D-149`** and actively hazardous—as demonstrated in **December 2026** by **`CVE-2026-143951`** (CVSS 8.8 forged-reply privilege escalation in `libdbus`) and **`CVE-2026-143952`** (`dbus-daemon` pending-call poisoning via `SIGNAL` frames carrying `REPLY_SERIAL`). Because D-Bus is a **pure `AF_UNIX` stream + `SCM_RIGHTS` wire protocol** ([D-Bus Specification v0.43](https://dbus.freedesktop.org/doc/dbus-specification.html)), `npkbus` implements the entire protocol directly in verified `--extra-picky=no-wildx` Nitpick over `nsys.npk`, simultaneously unlocking **three mission-critical capabilities** across the Nitpick GUI stack:

1. **Linux Screen-Reader Accessibility (`AT-SPI2` for `npkgui`)**: Bridges `npkgui`'s incremental `AccessTreeUpdate` (`PORT-TK-09`) directly onto the dedicated private accessibility bus (`org.a11y.Bus.GetAddress()` -> `org.a11y.atspi.Registry` / `Cache` / `Accessible` / `Component` / `Action` / `Text` / `Value`), giving `npkforge` (Anvil) and every `npkgui` application full **Orca** screen-reader and assistive-tech support with zero ATK/GTK/GObject dependencies (mirroring `AccessKit`'s pure-Rust `zbus` architecture).
2. **XDG Desktop Portals (`org.freedesktop.portal.Desktop` for `npkgui`)**: Gives sandboxed and native Wayland/X11 `npkgui` apps live system dark/light/high-contrast/accent-color synchronization (`org.freedesktop.portal.Settings` v2), native OS `FileChooser` open/save dialogs, `OpenURI` and desktop `Notification`s. The `GlobalShortcuts` and `ScreenCast` portals are specified but deferred until a repository of the stack needs them (section 2.6).
3. **Rootless Hardware DRM/KMS & `evdev` Handoff (`org.freedesktop.login1` for `npkrender-fb` & `npkgui`)**: Speaks `systemd-logind`'s `TakeControl` / `TakeDevice(major, minor)` / `PauseDeviceComplete` protocol over `/run/dbus/system_bus_socket`, receiving privileged `/dev/dri/cardN` (`major 226`) and `/dev/input/event*` (`major 13`) file descriptors via `SCM_RIGHTS` so `npkrender-fb` runs bare-metal fullscreen KMS UIs **without root privileges and without `libseat.so` C FFI**!

---

## 2. Exact D-Bus v0.43 Binary Wire Contract & 2020–2026 Threat Model

### 2.1 Transport Discovery & Line-Oriented SASL Handshake

1. **Bus Socket Discovery**:
   - **Session Bus**: Parse `DBUS_SESSION_BUS_ADDRESS` (`unix:path=/run/user/<uid>/bus` or `unix:abstract=<name>`, falling back to `$XDG_RUNTIME_DIR/bus`). Note Linux abstract UNIX socket rule: `sun_path[0] = '\0'` followed by exact unescaped address bytes (no trailing NUL in `addrlen = 2 + 1 + name.len`).
   - **Address grammar**: an address value is a `;`-separated list of `transport:key=value,key=value` entries with `%XX` escapes in values. Try the entries in order. Accept `unix:path=`, `unix:abstract=` and `unix:runtime=yes` (`$XDG_RUNTIME_DIR/bus`); skip `tcp:`, `nonce-tcp:`, `unixexec:`, `autolaunch:` and `launchd:` entries without failing the list. Ignore keys the parser does not know. A `guid=` key is kept and compared with the GUID in the server's `OK` line; a mismatch closes the connection as `Rejected`. `sun_path` holds `108` bytes: a path longer than `107` bytes or an abstract name longer than `107` bytes fails `EBusAddressTooLong` before any syscall.
   - **System Bus**: Parse `DBUS_SYSTEM_BUS_ADDRESS` (defaulting to `unix:path=/run/dbus/system_bus_socket`).
   - **Private Accessibility Bus**: Use `AT_SPI_BUS_ADDRESS` when it is set, as `libatspi` does. Otherwise call `org.a11y.Bus.GetAddress()` on `/org/a11y/bus` (bus name `org.a11y.Bus`) over the Session Bus. Open a second `AF_UNIX` `SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK` connection to the returned address, which normally reads `unix:path=$XDG_RUNTIME_DIR/at-spi/bus_N,guid=<32 hex>`. This connection is opened only while an assistive technology is present (section 2.5).
2. **Exact SASL Authentication & `UNIX_FD` Negotiation State Machine**:
   - **Step 1**: Write a single leading NUL byte `0x00` with a plain `sendmsg(MSG_NOSIGNAL)`. On Linux the server reads the peer's identity with `SO_PEERCRED`; no `SCM_CREDENTIALS` message is attached (that is the BSD convention).
   - **Step 2**: Send `AUTH EXTERNAL <lowercase_hex_of_ascii_decimal_euid>\r\n` (e.g., UID `1000` -> ASCII `"1000"` -> hex `"31303030"`, so `AUTH EXTERNAL 31303030\r\n`!).
   - **Step 3**: Expect `OK <32_hex_char_server_guid>\r\n`. On `REJECTED ...\r\n`, retry once with the identity left to the server: send `AUTH EXTERNAL\r\n`, expect `DATA\r\n`, send `DATA\r\n`, expect `OK <guid>\r\n`. This is the form that works inside a user namespace, where the uid the process sees differs from the uid the bus sees. A second `REJECTED` closes the connection as `Rejected`.
   - **Step 4**: Send `NEGOTIATE_UNIX_FD\r\n` -> record `supports_unix_fd = true` on `AGREE_UNIX_FD\r\n` or `false` on `ERROR ...\r\n`.
   - **Step 5**: Send `BEGIN\r\n` -> switch socket parser immediately to binary D-Bus framing (preserving any buffered bytes read after `AGREE_UNIX_FD\r\n`!).
   - **Step 6 (Message Bus Mode)**: Immediately enqueue `METHOD_CALL` serial `1` to destination `"org.freedesktop.DBus"`, path `"/org/freedesktop/DBus"`, interface `"org.freedesktop.DBus"`, member `"Hello"` (no body) -> store returned unique bus name (e.g. `":1.142"`). The bus disconnects a client that sends anything else first, so calls made before the `Hello` reply are held in the send queue.
   - **Bounds**: server lines are ASCII, end in `\r\n`, and the whole handshake may deliver at most `16 KiB` of input and take at most `BusLimits.handshake_ns` (default `5 s`, measured on the caller's clock, section 2.4); a longer line, a non-ASCII byte or an expired deadline closes the connection as `BadHandshake` or `TimedOut`. The state machine is fed whatever bytes `recvmsg` returned, so it must accept each line split at any byte boundary.

### 2.2 Fixed 16-Byte Message Header, Type Alignments & The Empty-Array Padding Rule

Every binary D-Bus message begins on a message boundary with a **16-byte primary header** (`offset 0..15`):
- `[0]` `endian`: `'l'` (`0x6C`, little-endian — always emitted by `npkbus` on x86_64/aarch64; `'B'` `0x42` big-endian supported on inbound demarshaling with explicit byteswap *before* fd/length indexing!).
- `[1]` `msg_type`: `1 = METHOD_CALL`, `2 = METHOD_RETURN`, `3 = ERROR`, `4 = SIGNAL`. `0` is invalid and rejected; an unknown type (`> 4`) must be **ignored**: the frame is still length-checked and skipped, never treated as a protocol error.
- `[2]` `flags`: `0x01 = NO_REPLY_EXPECTED`, `0x02 = NO_AUTO_START`, `0x04 = ALLOW_INTERACTIVE_AUTHORIZATION`.
- `[3]` `proto_version`: Must equal **`1`**.
- `[4..7]` `body_byte_len`: `uint32` exact byte length of body payload (excluding header and header-to-body 8-byte pad).
- `[8..11]` `serial`: Non-zero monotonic `uint32` (`serial == 0` rejected!). The sender's counter skips `0` when it wraps and skips any serial that still has a pending call.
- `[12..15]` `fields_array_byte_len`: `uint32` byte length of header fields `a(yv)` starting at byte `16` (`PATH=1` `o`, `INTERFACE=2` `s`, `MEMBER=3` `s`, `ERROR_NAME=4` `s`, `REPLY_SERIAL=5` `u`, `DESTINATION=6` `s`, `SENDER=7` `s`, `SIGNATURE=8` `g`, `UNIX_FDS=9` `u`).
- **Mandatory 8-Byte Header-to-Body Boundary**: Between `16 + fields_array_byte_len` and the start of the body, `0..7` zero pad bytes **must** be present (even when `body_byte_len == 0`!) so `body_offset = align_up(16 + fields_array_byte_len, 8)`, and every marshaled pad byte is verified `== 0x00` on strict receive.
- **Header-field validity** (a violation is a malformed message: the connection is closed with `WireFault.BadHead`, as the specification requires for malformed input):
  - Required fields: `METHOD_CALL` needs `PATH` and `MEMBER`; `SIGNAL` needs `PATH`, `INTERFACE` and `MEMBER`; `METHOD_RETURN` needs `REPLY_SERIAL`; `ERROR` needs `ERROR_NAME` and `REPLY_SERIAL`.
  - A known field code must carry the variant type listed above and may appear once. Field code `0` is invalid. A field with an unknown code is skipped after its variant has been validated like any other value.
  - Unknown flag bits are ignored. A message without a `SIGNATURE` field has an empty signature and must have `body_byte_len == 0`.
  - A message from a peer whose `PATH` is `/org/freedesktop/DBus/Local` or whose `INTERFACE` is `org.freedesktop.DBus.Local` is rejected: those names are reserved for events a library reports to itself.
  - Names are checked on both send and receive: interface and error names have two or more `.`-separated elements of `[A-Za-z_][A-Za-z0-9_]*`; member names are one such element; bus names are either unique (`:` then elements that may start with a digit) or well-known (elements may also contain `-`); each is at most `255` bytes.

| Signature Byte | D-Bus Wire Type | Natural Alignment | Exact Wire Encoding & `npkbus` Validation Rule |
| :---: | :--- | :---: | :--- |
| `y` | `BYTE` | `1` B | Raw `uint8`. |
| `b` | `BOOLEAN` | **`4` B** | `uint32` strictly `0` or `1`; **reject any value `>= 2`** (`WireFault.BadBool`). |
| `n` / `q` | `INT16` / `UINT16` | `2` B | 2-byte aligned 16-bit integer. |
| `i` / `u` | `INT32` / `UINT32` | `4` B | 4-byte aligned 32-bit integer. |
| `h` | `UNIX_FD` | `4` B | `uint32` 0-based index into the message's descriptors; **must** satisfy `idx < header_unix_fds` (after endianness swap!), and the message's descriptors are the first `header_unix_fds` entries of the connection's received-descriptor queue (rules below the table). |
| `x` / `t` / `d` | `INT64` / `UINT64` / `DOUBLE` | `8` B | 8-byte aligned 64-bit integer or IEEE-754 bit-pattern (`uint64` bits for zero-float determinism where needed). |
| `s` / `o` | `STRING` / `OBJECT_PATH` | `4` B | `uint32` byte len `L` + `L` valid UTF-8 bytes with **zero embedded NULs** + trailing `0x00` (`o` additionally validates `/`-prefixed ASCII `[A-Za-z0-9_]` segments with no trailing `/` except `"/"`!). |
| `g` | `SIGNATURE` | `1` B | `uint8` len `L <= 255` + `L` valid balanced type-code bytes + trailing `0x00`. |
| `a<T>` | `ARRAY` | `4` B (`len`) + **`align(T)`** | `uint32` array payload byte length `B <= 67,108,864` (`64 MiB`), **followed unconditionally by padding to `align(T)` EVEN WHEN `B == 0`**, then `B` bytes of elements (`dbus_array_elements_offset` proven `SAFE` in Section 6!). |
| `(...)` / `{kv}` | `STRUCT` / `DICT_ENTRY` | **`8` B** | **Always 8-byte aligned** regardless of member types! `{kv}` valid strictly inside `a{kv}` where `k` is a basic non-container type. |
| `v` | `VARIANT` | `1` B (`g`) + **`align(val)`** | Single-complete-type `SIGNATURE` `g` + zero-padding to value's natural alignment + value bytes. |

- **Official Spec Caps Enforced**: Total message `<= 134,217,728` B (`128 MiB`, configurable tighter per connection—`npkbus` defaults to `16 MiB` for desktop UI buses!), array `<= 64 MiB`, container nesting `<= 32` array + `<= 32` struct (`64` total, zero recursion via explicit 64-entry cursor stack!). A dict entry counts as a struct. The signature rule alone does not bound a body, because each variant starts a new signature: the decoder therefore also counts every variant it enters against the same 64-entry stack and fails `WireFault.TooDeep` on the 65th open container of any kind.
- **Descriptor passing rules** (`PORT-BUS-07`):
  - Every `recvmsg` passes `MSG_CMSG_CLOEXEC`, so a received descriptor is close-on-exec from the moment it exists. Without it a descriptor from `logind` (a DRM or input device) would be inherited by any child the application spawns, such as a shell in `npkterm`.
  - Received descriptors go to a per-connection FIFO queue. The kernel never merges the ancillary data of two `sendmsg` calls into one `recvmsg`, and a sender must attach a message's descriptors to its first byte, so when a complete message has been decoded its `UNIX_FDS` count of descriptors is at the head of the queue. Fewer queued descriptors than `UNIX_FDS` is a protocol error: close the connection. Control messages other than `SOL_SOCKET`/`SCM_RIGHTS` are ignored.
  - A descriptor that no `h` value of its message refers to, and every descriptor still queued when a message is rejected or the connection closes, is closed by the library. A descriptor that nobody takes with `conn_take_fd` is closed at the next event.
  - On send, descriptors ride on the `sendmsg` that carries the first byte of their message. A non-blocking `sendmsg` may accept only part of the message; the remainder is sent later without the descriptors. The library makes a copy of each descriptor (`F_DUPFD_CLOEXEC`) when the message is queued, so that the caller can close their own at once.
  - `MSG_CTRUNC` on receive means the peer sent more descriptors than the `16`-descriptor control buffer holds; the kernel has discarded the excess, the message cannot be trusted, and the connection is closed after closing what did arrive.

### 2.3 Six D-Bus CVE Groups and One Portal Race Neutralized by `npkbus`

| CVE / Incident | Vulnerable Component | Vulnerability Mechanism | How `npkbus` Eliminates It by Construction |
| :--- | :--- | :--- | :--- |
| **`CVE-2026-143951`** *(Dec 2026, CVSS 8.8)* | `libdbus` | Local attacker predicts a pending call's serial and sends a unicast `SIGNAL` carrying that `REPLY_SERIAL`; `libdbus` accepts it as the reply, bypassing polkit/auth checks ([Uptycs Bulletin](https://www.uptycs.com/resources/threat-bulletins/20261214/cve-2026-143951-d-bus-privilege-escalation-via-forged-replies-in-libdbus)). | `validate_dbus_reply_security` requires `msg_type == METHOD_RETURN (2) \|\| msg_type == ERROR (3)`, so a `SIGNAL` never completes a call. As a second check every pending call slot records `(serial, expected_sender)` and rejects a mismatched `SENDER`. The expected sender is the callee's unique name, or `org.freedesktop.DBus` for calls to the bus itself and for `ERROR`s the bus generates (`ServiceUnknown`, `NoReply`, `AccessDenied`). For a call to a well-known name the expected sender is whatever the connection's name watch (section 2.4) reports as the owner when the reply is processed; a one-off `GetNameOwner` before the call would fail for a service that the call itself activates, which is how `xdg-desktop-portal` normally starts. |
| **`CVE-2026-143952`** *(Dec 2026)* | `dbus-daemon --system` | Unicast `SIGNAL` carrying a predicted `REPLY_SERIAL` makes `dbus-daemon` count the expected reply as already received and drop the genuine one: the caller waits until timeout ([Red Hat](https://access.redhat.com/security/cve/CVE-2026-143952)). | The flaw is in the daemon and needs the daemon fix; a client can only bound the damage. Every pending call carries a deadline and ends with `CallTimedOut` instead of hanging, and `SIGNAL (4)` / `METHOD_CALL (1)` frames with `REPLY_SERIAL` never touch the pending-reply table of `npkbus` or of the mock bus. |
| **`CVE-2026-94422`** *(Oct 2026, CVSS 8.7)* | `xdg-dbus-proxy < 0.1.9` | Attaching `REPLY_SERIAL` to `METHOD_CALL`/`SIGNAL` bypassed Flatpak/sandbox filter rules ([SentinelOne](https://www.sentinelone.com/vulnerability-database/cve-2026-94422/)). | Inbound router dispatches strictly on `msg_type` first and ignores `REPLY_SERIAL` on `METHOD_CALL`/`SIGNAL`: the spec requires a well-formed but unexpected header field to be accepted and ignored, so it neither matches a pending call nor drops the connection. |
| **`CVE-2023-34969`** | `dbus-daemon < 1.14.8` | Unreplyable message under `Monitoring` triggers `assert()` crash ([Red Hat](https://access.redhat.com/security/cve/cve-2023-34969)). | Zero `?!` trap-unwraps on untrusted wire bytes (`nbridge` rule: every wire violation returns a typed `Result` error, never crashing the Nitpick process). |
| **`CVE-2022-42010 / 42011 / 42012`** | `libdbus` & `dbus-daemon` | Unbalanced `()`/`{}` signatures (`42010`), array byte-length vs element stride mismatch (`42011`), and foreign-endianness `UNIX_FD` (`h`) byteswap OOB (`42012`) ([RHSA-2022:8977](https://access.redhat.com/errata/RHSA-2022:8977)). | Iterative 64-slot signature validator checks balance & `{kv}` placement upfront, verifies `cursor == array_end` exactly at loop exit, and byteswaps `B`-endian `h` *before* bounds-checking against `SCM_RIGHTS` count. |
| **`CVE-2020-12049`** | `libdbus` / `dbus-daemon` | `DBusServer` leaks the received fds when a message exceeds the per-message fd limit -> local fd-exhaustion DoS ([CVE-2020-12049](https://www.cve.org/CVERecord?id=CVE-2020-12049)). | `recvmsg_with_fds` inspects `MSG_CTRUNC` and closes every received fd on each path where frame validation fails or an fd index goes unconsumed. The close is written on the error-return paths, not left to a `defer` alone: a trap goes straight to `failsafe` and skips `defer` blocks. |
| **XDG Portal `Request::Response` Race** | Desktop Portal clients | Fast portal emits `Response` signal *before* client registers `AddMatch` on returned `handle` -> permanent UI dialog hang. | `portal_request_core.npk` works out `/org/freedesktop/portal/desktop/request/<sanitized_unique_name>/<handle_token>` (stripping `:` and replacing `.` with `_`) and queues `AddMatch` **before** `OpenFile`/`SaveFile`/`CreateSession` on the same connection; the bus handles one connection's messages in order, so the rule is active before the portal sees the call. Section 2.6 gives the remaining rules (token form, the handle returned by an old portal, who may send the `Response`). |

### 2.4 Connection Contract: No Closures, No Clock, No Blocking (`PORT-BUS-08`, `PORT-BUS-12`)

Nitpick has no closures, and every wait in the language is a task suspension on the executor's own reactor. `npkbus` is therefore a set of state machines that the host drives. It starts no thread and no task, creates no `epoll` instance and no timer, and registers no callbacks: results come back as values from `conn_next_event`.

```nitpick
pub func:conn_open          = BusConnection(BusAddress:a, BusLimits:limits, int64:now_ns);          // or conn_open_any with a list of addresses, or conn_on_socket
pub func:conn_close         = NIL(BusConnection->:c) never fails;                   // closes the socket and every descriptor that waits
pub func:conn_descriptor    = int32(BusConnection->:c) never fails;                 // -1 when it is closed
pub func:conn_wanted_events = int32(BusConnection->:c) never fails;                 // 1 to read, and 4 to write while something waits to be sent
pub func:conn_on_ready      = NIL(BusConnection->:c, bool:readable, bool:writable, int64:now_ns) never fails;
pub func:conn_on_tick       = NIL(BusConnection->:c, int64:now_ns) never fails;     // ends what takes too long; call it when conn_next_deadline has passed
pub func:conn_next_deadline = int64(BusConnection->:c) never fails;                 // absolute monotonic ns; NEVER_NS when nothing is waited for
pub func:conn_next_event    = BusEvent(BusConnection->:c) never fails;              // Nothing when that was all
pub func:conn_flush         = NIL(BusConnection->:c) never fails;
pub func:conn_bytes         = fixed uint8[](BusConnection->:c) never fails;         // the message of the last event, which its spans are parts of
pub func:conn_take_fd       = int32(BusConnection->:c, uint32:h) never fails;       // a descriptor that came with it: whoever takes it closes it
pub func:call_async         = CallId(BusConnection->:c, MessageHead->:h, FrameEncoder->:body, int64:deadline_ns);
pub func:emit_signal        = NIL(BusConnection->:c, MessageHead->:h, FrameEncoder->:body);
pub func:reply_return       = NIL(BusConnection->:c, InboundCallId:call, FrameEncoder->:body);
pub func:reply_error        = NIL(BusConnection->:c, InboundCallId:call, string:name, string:text);
pub func:add_match_rule     = MatchId(BusConnection->:c, MatchRule->:r);
pub func:remove_match_rule  = NIL(BusConnection->:c, MatchId:id) never fails;
pub func:watch_name         = NameWatchId(BusConnection->:c, string:well_known);
pub func:request_name       = CallId(BusConnection->:c, string:well_known, uint32:flags);
pub func:release_name       = CallId(BusConnection->:c, string:well_known);
pub func:register_object_handler = ObjectRegId(BusConnection->:c, string:path, bool:subtree);
pub func:add_object_interface    = NIL(BusConnection->:c, ObjectRegId:id, string:name, string:members);
```

A `BusEvent` is a plain record with a kind: `Connected`, `Reply` (`good`, or an error), `CallTimedOut`, `CallLost`, `Signal`, `MethodCall`, `PropertyGet`, `PropertySet`, `PropertyGetAll`, `NameOwner`, `NameAcquired`, `NameLost`, `MatchRefused` and `Disconnected`.
It has the message as spans of the connection's buffer, and a reader at the first value of its body. They stay until the next call of `conn_next_event`, `conn_on_ready` or `conn_close`.

1. **Time is a parameter.** No function in `src/` reads a clock. Whatever can start or expire a deadline takes `now_ns` (monotonic nanoseconds) from the caller, and `conn_next_deadline` tells the host when to call `conn_on_tick`. The host passes `mono_now()`, a test passes a number it controls, and `npktest-ui` passes its virtual clock; this is the whole of the library's part in the stack's virtual-clock scheme. `AT-BUS-20` checks it by search: `mono_now`, `suspend_until`, `suspend_io`, `io_watch`, `timerfd` and `clock_gettime` do not occur under `src/`.
2. **Pending calls.** The table holds at most `BusLimits.max_pending_calls` entries (default `256`); a call beyond that fails `EBusTooManyPending` without being sent. A call made with `deadline_ns == 0` gets `now_ns + 25 s`, the `libdbus` default. An expired call yields `CallTimedOut` and frees its slot; a reply that arrives afterwards matches nothing and is dropped. A call flagged `NO_REPLY_EXPECTED` takes no slot.
3. **Name watches.** `watch_name` queues `AddMatch` for `NameOwnerChanged` with `arg0='<name>'` and then `GetNameOwner(<name>)`. A `NameHasNoOwner` error means there is no owner yet, which is normal for a service that activation will start. The bus sends `NameOwnerChanged` to a connection before anything from the new owner, so the watch is current whenever a reply or signal from that owner is processed. A call or a match rule that names a well-known destination creates the watch first if it does not exist (at most `32` watches). When the owner goes away the bus already fails each pending call to it with `org.freedesktop.DBus.Error.NoReply`; the `NameOwner` event with no owner is what ends waits for signals, such as a portal `Response`, as `PeerGone`.
4. **Match rules and signal dispatch.** `MatchRule` carries `sender`, `path` or `path_namespace`, `interface`, `member` and `arg0`. The rule string is `type='signal',key='value',...`; an apostrophe inside a value is written `'\''`; a rule longer than `1024` bytes is refused. Identical rules share one `AddMatch` through a reference count and `RemoveMatch` is sent when the count reaches zero. The bus forwards a signal when any rule of the connection matches it, so each inbound signal is matched again against the local table and delivered once per matching subscriber. A rule's `sender` is compared with the signal's `SENDER`, always a unique name, through the name watch. A signal addressed directly to this connection arrives whatever rules exist: it is delivered only if it passes the same local match, including the sender comparison, and is otherwise dropped and counted. The local table holds at most `256` rules, below the `512` per connection that the system bus allows by default.
5. **Name ownership.** `request_name` flags are `ALLOW_REPLACEMENT = 1`, `REPLACE_EXISTING = 2`, `DO_NOT_QUEUE = 4`; the reply is `1` primary owner, `2` in queue, `3` exists, `4` already owner. `NameAcquired` and `NameLost` from the bus become events.
6. **Bounded queues.** A connection's send queue holds at most `BusLimits.max_send_queue_bytes` (default `4 MiB`) and `max_send_queue_msgs` (default `4096`); beyond that `call_async` and `emit_signal` fail `EBusSendQueueFull` and enqueue nothing. `conn_on_ready` decodes at most `BusLimits.max_msgs_per_ready` messages (default `64`) and returns; readiness is level-triggered, so the host calls again and a flooding peer cannot hold a frame.
7. **Disconnection.** End of stream, `ECONNRESET`, `EPIPE` or a malformed message closes the socket, closes every queued descriptor, ends every pending call with `CallLost` and produces one `Disconnected` event. What came before the end of the stream is still told. The connection object is then dead; a new connection is a new object. The hub (`PORT-BUS-12`) does not reconnect the session or system bus by itself, because neither returns within a session; it exposes `hub_reopen(which, now_ns)` for a host that wants to try. It reopens the accessibility bus itself when `org.a11y.Status` asks for it again (section 2.5), at most once every `5 s`.
8. **Codec.** `FrameEncoder` only appends; it follows the signature that a container announces, and notes the first value that doesn't fit it, so that no body with a mistake can be sent. `decode_message` checks every byte of a message before anybody sees it; after that `ValueReader` reads values in place and can't fail. An answer to `Cache.GetItems` is written in one go, into memory that is kept.

### 2.5 Serving Objects and the AT-SPI2 Contract (`PORT-BUS-08`, `PORT-BUS-09`)

1. **Object server.** A registration is an exact object path or a subtree (the path and everything below it); a connection holds at most `64`. AT-SPI uses one subtree registration for `/org/a11y/atspi`, not one per node. An inbound `METHOD_CALL` under a registration becomes a `MethodCall` event for the service module that registered it. Every service module in this library answers within the same `hub_dispatch_ready` call, from state it already holds; no call is left waiting for the application. Errors the server sends itself: `org.freedesktop.DBus.Error.UnknownObject` (no registration), `UnknownInterface`, `UnknownMethod`, `InvalidArgs` (argument signature differs), `UnknownProperty`, `PropertyReadOnly`. A call flagged `NO_REPLY_EXPECTED` is executed and gets no reply, not even an error. Every registered object also answers `org.freedesktop.DBus.Peer` (`Ping`, and `GetMachineId` from `/etc/machine-id`), `org.freedesktop.DBus.Introspectable.Introspect` (XML generated by `introspect_xml_gen.npk` from the same interface tables the dispatcher uses) and `org.freedesktop.DBus.Properties` (`Get`, `GetAll`, `Set`, and the `PropertiesChanged` signal). `org.freedesktop.DBus.ObjectManager` is not implemented: nothing this library serves or calls needs it, since AT-SPI has its own `Cache` and MPRIS uses fixed paths.
2. **Input type.** `npkbus` is built before `npkgui` and imports nothing from it. The bridge's input is `AtspiTreeUpdate`, defined in `atspi2_types_cache.npk`; the `npkgui` side (`WP-F1I-09`) converts its `AccessTreeUpdate` into it and owns the `AccessRole` to `AtspiRole` mapping. An update holds nodes that are new or changed, removed node ids, the focused node, window activation changes and announcements. The first one after `A11yActivated` has everything, and the bridge finds out itself what is different in the later ones. Focus and the active window are said by the update, not by the states of nodes. A node (`AtspiNodeDesc`) holds: a stable `uint64` id, which becomes the object path `/org/a11y/atspi/accessible/<decimal id>` (the application root is `/org/a11y/atspi/accessible/root`); parent id and ordered child ids; `AtspiRole` number; a 64-bit state set; name and description; a bit set of the interfaces it supports; bounds relative to its window in the surface's logical pixels; its window id; action names; for `Value`, minimum, maximum, step and current in millionths (the library has no floating point; what goes over the bus is the nearest double); for `Text`, the UTF-8 content, line start offsets, caret and selection offsets, the caret rectangle and one rectangle per line; and object attributes as key and value strings. The bridge keeps a mirror of these nodes: that mirror is what answers an assistive technology.
3. **Idle until needed.** The bridge is `Dormant`, `Connecting` or `Active`. At start it only reads the properties `IsEnabled` and `ScreenReaderEnabled` of interface `org.a11y.Status` on `/org/a11y/bus` (bus name `org.a11y.Bus`, session bus) and subscribes to their `PropertiesChanged`. While both are false it stays `Dormant`: no accessibility-bus connection exists and the hub has reported `A11yDeactivated`, on which `npkgui` neither builds nor diffs an access tree, so a user without assistive technology pays one method call at start. When either becomes true the hub reports `A11yActivated`, `npkgui` answers with a full `AtspiTreeUpdate`, and the bridge finds the bus (section 2.1), connects, registers and becomes `Active`. When both are false again it unregisters, closes the connection and drops the mirror. If `org.a11y.Bus` has no owner and cannot be activated the bridge stays `Dormant` with a name watch. `atspi_force(Atspi2Bridge->:b, bool:active)` overrides the status for tests and for a user setting.
4. **Registration.** Call `Embed` of interface `org.a11y.atspi.Socket` on bus name `org.a11y.atspi.Registry`, path `/org/a11y/atspi/accessible/root`, with `(own unique name, "/org/a11y/atspi/accessible/root")`. The returned `(so)` is the application root's parent. The registry then sets the root's `Id` property (`org.a11y.atspi.Application`, type `i`, read-write) through `Properties.Set`, which must succeed. The application is embedded only when its tree is there, so that nobody meets an empty one. (`Cache` has no `Ready` signal in at-spi2-core 2.60; its `version` is `1`, like that of all others.) On an orderly exit call `Socket.Unembed`.
5. **Only events somebody listens for.** After `Embed`, call `GetRegisteredEvents` (`a(ss)`: listener bus name, event name) of interface `org.a11y.atspi.Registry` on path `/org/a11y/atspi/registry`, and follow its `EventListenerRegistered` and `EventListenerDeregistered` signals. An `Event.*` signal is sent only when a registered event name matches its class, major and minor parts, an empty part matching anything; the comparison is the one `signal_is_needed` in at-spi2-core's `atk-adaptor` makes. If the call fails, send every event. What the caches of others live from is always sent while `Active`, as at-spi2-core's own bridge does it: `AddAccessible`, `RemoveAccessible`, `ChildrenChanged`, `StateChanged`, and the changes of names, descriptions, roles and parents.
6. **Interfaces served.**

| Node kind | Interfaces beyond `Accessible` and `Component` |
| :--- | :--- |
| Application root | `Application` (`ToolkitName`, `Version` and `ToolkitVersion`, both that of the toolkit, for libatspi reads the first; `AtspiVersion` = `"2.1"`, `InterfaceVersion`, `Id`, `GetLocale`) |
| Window frame, dialog | none; state `ACTIVE` and the `Event.Window` signals below |
| Button, toggle, checkbox, radio, menu item, tab, link, tree-item expander | `Action` (`NActions`, `GetName`, `GetLocalizedName`, `GetDescription`, `GetKeyBinding`, `GetActions`, `DoAction`) |
| Single-line input, code editor, terminal, document text | `Text`; plus `EditableText` when the node has state `EDITABLE` |
| Slider, progress bar, scroll bar, split-pane divider | `Value` (`MinimumValue`, `MaximumValue`, `MinimumIncrement`, `CurrentValue`, `Text`) |
| List, tree, tab list, menu, radio group | `Selection` on the container; children carry `SELECTABLE` and `SELECTED` |
| Tree item | states `EXPANDABLE`, `EXPANDED`; object attributes `level`, `posinset`, `setsize` through `Accessible.GetAttributes`, which is how a screen reader announces depth and position in a virtualized tree |
| Table (`VirtualTable`) | `Table` on the container, `TableCell` on cells, row and column header cells |

   Not served in the first release, and absent from every node's interface list: `Collection`, `Hypertext`, `Hyperlink`, `Document`, `Image`. A link is a child node with role `LINK` and a `jump` action. Key events are not forwarded to `org.a11y.atspi.DeviceEventController`: that path is deprecated, and GTK 4 and AccessKit do not use it either.
7. **Requests from the assistive technology.** `Action.DoAction`, `Component.GrabFocus`, `Component.ScrollTo`, `Text.SetCaretOffset`, `Text.SetSelection`, every `EditableText` method, setting `Value.CurrentValue`, and `Selection.SelectChild` or `DeselectChild` are forwarded to the application as `DesktopBusEvent.A11yActionInvoked` (node id, request kind, arguments) and answered `true` at once. The assistive technology learns the outcome from the events that follow.
8. **Events.** Object events are signals on the node's own path, interface `org.a11y.atspi.Event.Object`, body `siiva{sv}` with an empty dictionary: `StateChanged` (state name, `1` or `0`), `PropertyChange` (`accessible-name`, `accessible-description`, `accessible-value`, `accessible-role`, `accessible-parent`), `ChildrenChanged` (`add` or `remove`, index, child reference), `TextChanged` (`insert` or `delete`, start offset, length, the text; when the first lines of a text of at most `64 KiB` go and others come at its end, those two are what is said, so that somebody hears only what is new; of a terminal at most `4 KiB` of text each time, with the whole length), `TextCaretMoved`, `TextSelectionChanged`, `SelectionChanged`, `ActiveDescendantChanged`, `BoundsChanged`, `VisibleDataChanged` and `Announcement` (the text; politeness `1` polite or `2` assertive). Window events use interface `org.a11y.atspi.Event.Window`: `Create`, `Destroy`, `Activate`, `Deactivate`, `Minimize`, `Maximize`, `Restore`. Orca follows focus only inside the window whose frame last sent `Activate`, so for a window that gains focus the bridge sets `ACTIVE` on the frame and sends `Activate` before the first `StateChanged` for `focused`. Within one update the order is: cache signals, `ChildrenChanged`, properties and states, text, focus.
9. **Coordinates.** `Component` and `Text` geometry calls take a coordinate type: `0` screen, `1` window, `2` parent. Window and parent requests are answered exactly from the node bounds. For a screen request the bridge adds the window's screen origin, which an X11 host supplies in the update and a Wayland host cannot know; without it the answer is the window-relative value, as GTK 4 answers on Wayland. Tools that act on screen coordinates therefore do not work under Wayland, which is a property of the platform.
10. **Text.** AT-SPI offsets count Unicode code points and `npkgui` supplies UTF-8 byte offsets; the bridge converts through an index of the byte offset of every 64th code point per text node. A text node holds at most `BusLimits.max_text_bytes` (default `256 KiB`); the toolkit must give a large document as a window of lines around the caret and report a moved window as a `TextChanged` `delete` and `insert`. `GetStringAtOffset` (and the deprecated `GetTextAtOffset` family) supports character, word, sentence, line and paragraph granularity: lines come from the supplied line starts; words and sentences are split at ASCII white space and punctuation, every other code point counting as a word character, so unspaced scripts are returned a line at a time. `GetCharacterExtents` is exact for the caret offset and returns the line's rectangle for any other offset; `GetRangeExtents` returns the union of the line rectangles.
11. **A slow or stopped reader.** When the accessibility connection's send queue is more than half full, `BoundsChanged`, `VisibleDataChanged` and `TextCaretMoved` are coalesced to the latest per node. When it is full the bridge closes the connection and goes `Dormant`, and tries again after `5 s`. The UI thread never waits for an assistive technology.
12. **Pinned tables.** `AtspiRole` and state numbering come from `atspi/atspi-constants.h`, and member names and signatures from the `xml/` directory, of at-spi2-core 2.60.4. Those files are LGPL and are not copied into this repository: `tests/vectors/atspi.json` has the numbers, names and types as they were read from the running libraries.

### 2.6 Portals, Settings, `logind` and the Other Desktop Services (`PORT-BUS-10`, `11`, `13`)

1. **Portal requests** (bus name `org.freedesktop.portal.Desktop`, path `/org/freedesktop/portal/desktop`, session bus).
   - Each call puts `handle_token` = `npkbus<decimal counter>` in its options, predicts the request path from it (section 2.3) and adds the match `type='signal',sender='org.freedesktop.portal.Desktop',interface='org.freedesktop.portal.Request',member='Response',path='<predicted>'` before the call.
   - The call returns the request handle. If it differs from the prediction (a portal older than `0.9`), subscribe to the returned path as well; only then can the race still occur.
   - `Response` is `(u response, a{sv} results)`: `0` success, `1` cancelled by the user, `2` ended some other way. The match is removed when it arrives.
   - A response has no deadline, since a dialog may stay open for minutes. The request ends early when the application calls `Close` on the handle (interface `org.freedesktop.portal.Request`) or when the portal's owner changes (`PeerGone`).
   - A `Response` is accepted only from the watched owner of `org.freedesktop.portal.Desktop` (section 2.4, rule 4). Without that check any session peer could address a forged `Response`, with a path of its choosing, to a waiting file dialog.
   - `parent_window` is supplied by the caller as a string: `x11:<window id in lowercase hex>`, `wayland:<handle>` where the handle is what `zxdg_exporter_v2.export_toplevel` returns (protocol `xdg-foreign-unstable-v2`), or the empty string. `npkbus` does not speak Wayland. With an empty string the dialog works but is not attached to the window: it may open behind it and is not modal to it.
   - If the name has no owner and cannot be activated, calls fail with `EBusPortalUnavailable` and the hub reports `PortalUnavailable` once; the application falls back to its own dialog.
2. **Settings** (interface `org.freedesktop.portal.Settings`). At start read the `version` property and call `ReadAll(["org.freedesktop.appearance"])`, which returns `a{sa{sv}}` and covers every key in one round trip; subscribe to `SettingChanged(s namespace, s key, v value)`. `ReadOne(namespace, key)` returns the value as `v` and exists from version `2`; on version `1` use `Read`, whose result is a variant holding a variant. A key that is absent stays unset and may still arrive later through `SettingChanged`, when a backend attaches after the portal started.

| Key in `org.freedesktop.appearance` | Type | Meaning |
| :--- | :---: | :--- |
| `color-scheme` | `u` | `0` no preference, `1` prefer dark, `2` prefer light; any other value is `0` |
| `accent-color` | `(ddd)` | sRGB red, green, blue in `[0, 1]`; any component outside that range (or not a number) means no accent color |
| `contrast` | `u` | `0` no preference, `1` higher contrast; any other value is `0` |
| `reduced-motion` | `u` | `0` no preference, `1` reduced motion; any other value is `0` |

   A value of an unexpected type is treated as unset, not as an error. `portal_read_setting(namespace, key)` reads any other key, whose value comes with `SettingRead`; such keys (`org.gnome.desktop.interface` `text-scaling-factor`, `cursor-blink-time` and the like) depend on the desktop, and the toolkit must work without them.
3. **File chooser and opening things.** `OpenFile` and `SaveFile` of `org.freedesktop.portal.FileChooser` take `(parent_window, title, options)`; the options used are `handle_token`, `accept_label`, `modal`, `multiple`, `directory`, `filters` (`a(sa(us))`), `current_filter`, `current_name` (`s`), and `current_folder` and `current_file` (`ay`, NUL-terminated bytes). The result's `uris` (`as`) are percent-decoded to path bytes, which need not be UTF-8. `OpenURI.OpenURI(parent_window, uri, options)` refuses `file:` URIs: a local file is opened with `OpenURI.OpenFile(parent_window, h, options)` and shown in the file manager with `OpenURI.OpenDirectory(parent_window, h, options)`, the descriptor being one the caller opened on the file. The option `activation_token` carries an `xdg_activation_v1` token from the toolkit; without it the handler's window may not be raised.
4. **Notifications.** `org.freedesktop.portal.Notification.AddNotification(id, a{sv})` needs an application id the portal can establish; where it cannot, or no portal exists, fall back to `org.freedesktop.Notifications.Notify` on the session bus. In the fallback the body is markup when the server's `GetCapabilities` lists `body-markup`: `&`, `<` and `>` in the body are then written as entities. The summary is plain text.
5. **Idle and sleep inhibition**, in this order. Portal: `org.freedesktop.portal.Inhibit.Inhibit(parent_window, flags, options)` with flags `1` logout, `2` user switch, `4` suspend, `8` idle; released by `Close` on the returned request handle. Without a portal: `org.freedesktop.ScreenSaver.Inhibit(application, reason)` on the session bus at `/org/freedesktop/ScreenSaver`, returning a cookie for `UnInhibit`. On the bare-KMS console, where neither exists: `org.freedesktop.login1.Manager.Inhibit("idle", who, why, "block")` on the system bus, returning a descriptor whose close releases the lock. `portal_inhibit` returns one number whatever path was taken, `InhibitReady` says whether anybody does it, and all three are released by the service when this process dies.
6. **`logind` session and device handoff** (`PORT-BUS-11`; system bus, bus name `org.freedesktop.login1`).
   - Find the session: `Manager.GetSessionByPID(0)`; if that fails with `NoSessionForPID` (a process outside any session scope), `Manager.GetSession("auto")`, which `logind` resolves to the caller's session or else the user's display session; if that fails too and `XDG_SESSION_ID` is set, `Manager.GetSession(<id>)`; else `SessionFailed`. Both return the real object path. Read the session's `Seat` (`(so)`), `Active` (`b`) and `VTNr` (`u`) properties.
   - Subscribe, on the real session path, to `PauseDevice` and `ResumeDevice` of `org.freedesktop.login1.Session` and to `PropertiesChanged`; and to `SessionRemoved` and `PrepareForSleep` of `org.freedesktop.login1.Manager`.
   - `Session.Activate()`, then `Session.TakeControl(false)`. `logind` puts the VT into graphics mode with the keyboard off and handles VT signals from here on.
   - `Session.TakeDevice(major, minor)` returns `(h, b inactive)`. `inactive` true means the session is in the background: hold the descriptor but do not render or read input.
   - `PauseDevice(major, minor, type)`: for `pause` stop using the device, then call `PauseDeviceComplete(major, minor)`; for `force` the device is already revoked and no reply is expected; for `gone` the device was removed, so close the descriptor and call `ReleaseDevice`. After a pause a DRM descriptor has lost master (ioctls fail with `EACCES`) and an input descriptor has been revoked for good (reads fail with `ENODEV`).
   - `ResumeDevice(major, minor, h)`: for an input device (major `13`) the old descriptor is dead, so close it and use the new one. For DRM (major `226`) the new descriptor is a duplicate of the same open file, master again: the bridge closes the duplicate and reports the original, so the renderer keeps its descriptor.
   - `Seat.SwitchTo(vtnr)` on the session's seat path requests a VT switch (`logind_switch_to`).
   - On exit: `ReleaseDevice` for each device, then `ReleaseControl()` (`logind_release_control`). If the process dies instead, `logind` sees the controller's bus name vanish, revokes the devices and restores the VT itself. Crash safety therefore does not rest on cleanup code, which matters because a Nitpick trap skips `defer` blocks.
   - `logind` restarting does not end the session and needs no action; the name watch reports it.
7. **Real-time scheduling belongs to `npkaudio`.** `npkaudio` (`WP-AUD-24`) makes the `org.freedesktop.RealtimeKit1` and `org.freedesktop.portal.Realtime` requests itself over a plain `BusConnection` (`PORT-BUS-08`), because the direct `sched_setscheduler` attempt and the `RLIMIT_RTTIME` limit that go with them are process matters, not bus matters. This library adds no real-time port. What it owes that consumer is in section 2.4: `conn_open` on the system or session bus outside the hub, `Properties.Get`, and a method call with body `(ttu)`. `tests/peer.py` lets the consumer's test play `RealtimeKit1` in a few lines.
8. **Input methods over the bus** (`PORT-BUS-13`, for an X11 host; on Wayland the compositor's `zwp_text_input_v3` already carries the input method). This is the alternative to implementing the XIM wire protocol in the toolkit, and it is what the GTK and Qt input modules of both engines use. Two engines cover current desktops, both reachable on the session bus without the engine's private socket:
   - Fcitx 5: bus name `org.freedesktop.portal.Fcitx`, path `/org/freedesktop/portal/inputmethod`, `org.fcitx.Fcitx.InputMethod1.CreateInputContext(a(ss))` returning `(o, ay)`. The context (interface `org.fcitx.Fcitx.InputContext1`) has `FocusIn`, `FocusOut`, `Reset`, `SetCapability(t)`, `SetCursorRect(iiii)`, `SetSurroundingText(suu)`, `ProcessKeyEvent(uuubu)` returning `b`, and `DestroyIC`; it sends `CommitString(s)`, `UpdateFormattedPreedit(a(si)i)`, `ForwardKey(uub)` and `DeleteSurroundingText(iu)`.
   - IBus: bus name `org.freedesktop.portal.IBus`, path `/org/freedesktop/IBus`, `org.freedesktop.IBus.Portal.CreateInputContext(s)` returning `o`. The context (interface `org.freedesktop.IBus.InputContext`) has `FocusIn`, `FocusOut`, `Reset`, `SetCapabilities(u)`, `SetCursorLocation(iiii)`, `SetSurroundingText(vuu)` and `ProcessKeyEvent(uuu)` returning `b` (a release sets bit `30` of the state); it sends `CommitText(v)`, `UpdatePreeditText(vub)`, `ShowPreeditText`, `HidePreeditText`, `ForwardKeyEvent(uuu)` and `DeleteSurroundingText(iu)`. Text values are serialized `IBusText` structures, `(sa{sv}sv)`, whose third member is the string.
   - Choice: the engine named by `XMODIFIERS` (`@im=fcitx` or `@im=ibus`) if its name has an owner, else whichever name has an owner, else none.
   - `ProcessKeyEvent` is answered later, so key order needs care: `ime_process_key` returns a ticket, and `ImeEvent.KeyVerdict` (ticket, handled or not) is delivered in ticket order together with the commits and preedit updates that arrived before it. The toolkit holds each key until its verdict. A verdict that has not arrived `100 ms` after the key (caller's clock) is reported as not handled, and a late reply is ignored.
   - Member names and signatures above are to be checked against the pinned Fcitx 5 and IBus sources named in the header of `ime_bus_clients.npk` before the port is frozen.
9. **Deferred until after the first release**, because no repository of the stack consumes them: the `ScreenCast` and `GlobalShortcuts` portals, and the StatusNotifierItem tray with `com.canonical.dbusmenu`. Their rows and gate stay in the tables, marked deferred. `PORT-BUS-13` is optional in a different sense: it is complete as specified, and it is scheduled once `npkgui` chooses it over XIM for its X11 host.

---

## 3. Repository Layout & 13 Ports (`PORT-BUS-01..13`)

```
npkbus/
├── LICENSE
├── README.md
├── nitpick.toml
├── research/
│   └── NPKBUS-MASTER-BLUEPRINT.md
├── roadmap/
│   ├── MILESTONES.md
│   ├── PERF-BASELINE.md
│   └── PHASE0-CHECKLIST.md
├── scripts/
│   ├── build.sh                             # one program at -O0 and -O2
│   ├── ci.sh                                # every gate
│   ├── nikos_gate.py
│   ├── verify_nikos.sh
│   └── verify_seed.sh
├── tools/
│   └── files.npk                            # files and output, for test programs
└── src/
    ├── seed/
    │   └── npkbus_seed.npk
    ├── contracts/
    │   └── types_errors.npk                 # PORT-BUS-01: errors, limits, numbers for things, spans
    ├── wire/
    │   ├── signature_align.npk              # PORT-BUS-03: signatures, names, UTF-8, alignment
    │   ├── marshaler.npk                    # PORT-BUS-04: writing bodies and messages
    │   ├── demarshaler.npk                  # PORT-BUS-05: checking a message, byte for byte
    │   ├── values.npk                       # PORT-BUS-02: reading values where they lie
    │   ├── doubles.npk                      # `d` as millionths, without floating point
    │   └── introspect_xml_gen.npk           # what an interface has, as a text, and the XML of it
    ├── transport/
    │   ├── address_sasl.npk                 # PORT-BUS-06: lists of addresses, and being let in
    │   ├── scm_socket.npk                   # PORT-BUS-07: the only file that calls the system
    │   └── bus_connection.npk               # PORT-BUS-08: calls, answers, names, rules, objects
    ├── desktop/
    │   ├── atspi2_types_cache.npk           # PORT-BUS-09: roles, states, interfaces, and what an application tells
    │   ├── atspi2_text.npk                  # characters, words, sentences and lines
    │   ├── atspi2_bridge.npk                # PORT-BUS-09: the tree, its answers and its events
    │   ├── desktop_events.npk               # what there is to tell, in one queue
    │   ├── portal_request_core.npk          # PORT-BUS-10: requests whose answer comes later
    │   ├── xdg_portals.npk                  # PORT-BUS-10: appearance, dialogs, links
    │   ├── notifications.npk                # PORT-BUS-10: through the portal, or the server
    │   ├── mpris_inhibit.npk                # PORT-BUS-10: staying awake, and MPRIS2
    │   ├── logind_session.npk               # PORT-BUS-11: screens and keyboards without root
    │   ├── ime_bus_clients.npk              # PORT-BUS-13: Fcitx 5 and IBus
    │   └── dbus_menu_tray.npk               # deferred
    └── api/
        ├── npkbus_facade.npk                # PORT-BUS-12: the hub. The file to import
        └── graceful_degrade.npk             # what works right now
```

| Port ID | Module Path | Key Exported Contracts | Consumers |
| :--- | :--- | :--- | :--- |
| **`PORT-BUS-01`** | `src/contracts/types_errors.npk` | `BusLimits`, `DEFAULT_BUS_LIMITS`, `Span`, `span_of`, `CallId`, `InboundCallId`, `MatchId`, `NameWatchId`, `ObjectRegId`, `EBusBadUse`, `EBusDisconnected`, `EBusSendQueueFull` | everything here, `npkgui` |
| **`PORT-BUS-02`** | `src/wire/values.npk` | `ValueReader`, `read_body`, `get_text`, `get_uint32`, `enter_array`, `enter_struct`, `skip_values`, `find_in_dict` | `PORT-BUS-08..13` |
| **`PORT-BUS-03`** | `src/wire/signature_align.npk` | `validate_signature`, `validate_object_path`, `dbus_align_up`, `dbus_array_elements_offset` | `PORT-BUS-04`, `PORT-BUS-05` |
| **`PORT-BUS-04`** | `src/wire/marshaler.npk` | `FrameEncoder`, `frame_encoder`, `put_text`, `open_array`, `open_variant`, `MessageHead`, `encode_message` | `PORT-BUS-08..13` |
| **`PORT-BUS-05`** | `src/wire/demarshaler.npk` | `BusMessage`, `WireFault`, `message_bytes`, `decode_message` | `PORT-BUS-08` |
| **`PORT-BUS-06`** | `src/transport/address_sasl.npk` | `BusAddress`, `BusKind`, `find_bus_address`, `parse_bus_address`, `SaslHandshakeState`, `step_sasl_handshake` | `PORT-BUS-08` |
| **`PORT-BUS-07`** | `src/transport/scm_socket.npk` | `connect_bus_socket`, `sendmsg_with_fds`, `recvmsg_with_fds`, `close_file` | `PORT-BUS-08` |
| **`PORT-BUS-08`** | `src/transport/bus_connection.npk` | `BusConnection`, `BusEvent`, `conn_open`, `conn_open_any`, `conn_on_ready`, `conn_on_tick`, `conn_next_deadline`, `conn_next_event`, `call_async`, `emit_signal`, `reply_return`, `reply_error`, `add_match_rule`, `watch_name`, `request_name`, `register_object_handler`, `add_object_interface` | `PORT-BUS-09..13`, `npkaudio` (`WP-AUD-24`) |
| **`PORT-BUS-09`** | `src/desktop/atspi2_types_cache.npk`, `src/desktop/atspi2_bridge.npk` | `AtspiTreeUpdate`, `AtspiNodeDesc`, `AtspiRole`, `AtspiState`, `AtspiRequest`, `tree_update`, `node_desc`, `Atspi2Bridge`, `atspi_start`, `atspi_publish_tree_update`, `atspi_next_event`, `atspi_force` | `npkgui` (`PORT-TK-09` `AccessTree`, converted by `WP-F1I-09`) |
| **`PORT-BUS-10`** | `src/desktop/portal_request_core.npk`, `src/desktop/xdg_portals.npk`, `src/desktop/notifications.npk`, `src/desktop/mpris_inhibit.npk` | `PortalClient`, `portal_appearance`, `portal_read_setting`, `portal_file_dialog`, `portal_close`, `portal_open_uri`, `portal_open_file`, `notify`, `withdraw`, `portal_inhibit`, `let_go_of`, `MprisPlayer`, `mpris_update` | `npkgui`, `npkforge`, the F3 bridge (`PORT-F3I-07`), and the `npkterm-app` and `npkdocview-app` binaries |
| **`PORT-BUS-11`** | `src/desktop/logind_session.npk` | `LogindSession`, `logind_open`, `logind_take_control`, `logind_take_device`, `logind_ack_pause`, `logind_release_device`, `logind_switch_to`, `logind_close` | `npkrender-fb` (`PORT-FB-10`), `npkgui` KMS host |
| **`PORT-BUS-12`** | `src/api/npkbus_facade.npk`, `src/api/graceful_degrade.npk`, `src/desktop/desktop_events.npk` | `DesktopBusHub`, `hub_open`, `hub_descriptor`, `hub_dispatch_ready`, `hub_next_deadline_ns`, `hub_on_tick`, `hub_poll_events`, `hub_reopen`, `hub_close`, `hub_can`, `DesktopBusEvent`, `DesktopNews` | `npkgui::Application` |
| **`PORT-BUS-13`** | `src/desktop/ime_bus_clients.npk` | `ImeBusClient`, `ime_create_context`, `ime_focus_in`, `ime_focus_out`, `ime_set_cursor_rect`, `ime_set_surrounding_text`, `ime_process_key`, `ime_on_event` | `npkgui` X11 host |

What the tests of others may use: `tests/peer.py` is somebody on a bus, with a `dbus-daemon` of its own, and `tests/player.py` and `tests/desktop.py` have a bus and a whole desktop that say what a test wants.

---

## 4. Work Packages

| WP ID | Track | Files | What it is | Depends On | Gate(s) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **`WP-BUS-01`** | Phase 0 | `src/contracts/types_errors.npk` | Errors with a meaning for the caller, every limit with its default, numbers for calls, rules, watches and objects | — | `AT-BUS-01` |
| **`WP-BUS-02`** | Phase 0 | `scripts/build.sh`, `scripts/verify_seed.sh`, `scripts/verify_nikos.sh`, `scripts/nikos_gate.py`, `src/seed/npkbus_seed.npk`, `tools/files.npk` | One program at `-O0` and `-O2`, the seed, and the proof gate with planted faults | `WP-BUS-01` | `AT-BUS-02` |
| **`WP-BUS-03`** | Wire | `src/wire/signature_align.npk` | Signatures of up to 32 arrays and 32 structs in each other without recursion, paths, names, UTF-8 | `WP-BUS-01` | `AT-BUS-03` |
| **`WP-BUS-04`** | Wire | `src/wire/marshaler.npk`, `src/wire/doubles.npk` | Little-endian messages with blank gaps. Containers are checked against what they announced; a descriptor goes along once | `WP-BUS-03` | `AT-BUS-04` |
| **`WP-BUS-05`** | Wire | `src/wire/demarshaler.npk`, `src/wire/values.npk` | Both byte orders, every rule of section 2.2, up to 64 values in each other counting variants | `WP-BUS-03` | `AT-BUS-05`, `AT-BUS-06` |
| **`WP-BUS-06`** | Wire | `tests/wp05_wire.npk`, `tests/wp05_wire.py` | Bodies as Python writes them; 42 messages of GLib, libdbus, sd-bus, GDBus and dbus-daemon (`tests/vectors`) | `WP-BUS-04`, `WP-BUS-05` | `AT-BUS-03..06`, `AT-BUS-22` |
| **`WP-BUS-07`** | Transport | `src/transport/address_sasl.npk` | Lists of addresses with escapes and `guid`, the three buses, and `EXTERNAL` with its second way for user namespaces | `WP-BUS-01` | `AT-BUS-07` |
| **`WP-BUS-08`** | Transport | `src/transport/scm_socket.npk` | Sockets that never wait, no signal when the other side is gone, descriptors that are closed in programs started later | `WP-BUS-01` | `AT-BUS-08` |
| **`WP-BUS-09`** | Transport | `src/transport/bus_connection.npk` | Section 2.4, and objects that say what they can do | `WP-BUS-04`, `WP-BUS-05`, `WP-BUS-07`, `WP-BUS-08`, `WP-BUS-23` | `AT-BUS-09`, `AT-BUS-10` |
| **`WP-BUS-10`** | Transport | `tests/wp09_player.npk`, `tests/wp09_connection.py`, `tests/wp10_daemon.py` | Forged answers, lost and surplus descriptors, limits, owners that change, a conversation cut at every byte; and the same on a real `dbus-daemon` | `WP-BUS-09`, `WP-BUS-17` | `AT-BUS-08..10` |
| **`WP-BUS-11`** | Accessibility | `src/desktop/atspi2_types_cache.npk`, `src/desktop/atspi2_text.npk`, `tests/wp11_parts.npk`, `tests/wp11_parts.py` | What an application tells; the numbers of 131 roles and 44 states; the members of 11 interfaces; places in texts | `WP-BUS-01`, `WP-BUS-04` | `AT-BUS-11` |
| **`WP-BUS-12`** | Accessibility | `src/desktop/atspi2_bridge.npk` | Section 2.5 | `WP-BUS-09`, `WP-BUS-11` | `AT-BUS-12`, `AT-BUS-13` |
| **`WP-BUS-13`** | Accessibility | `tests/wp12_desktop.npk`, `tests/wp12_atspi.py`, `tests/wp13_libatspi.py` | Every question with a known answer; somebody who only listens; and at-spi2-core's own library as the one who asks | `WP-BUS-12`, `WP-BUS-17` | `AT-BUS-11..13` |
| **`WP-BUS-14`** | Portals | `src/desktop/portal_request_core.npk`, `src/desktop/desktop_events.npk` | The handle is known before the question is asked; only the owner of the portal's name can answer | `WP-BUS-09` | `AT-BUS-14` |
| **`WP-BUS-15`** | Portals | `src/desktop/xdg_portals.npk`, `src/desktop/notifications.npk` | Appearance and other settings of versions 1 and 2, dialogs, links and files, notifications by the portal or the server | `WP-BUS-14` | `AT-BUS-15`, `AT-BUS-16` |
| **`WP-BUS-16`** | logind | `src/desktop/logind_session.npk` | Section 2.6 item 6 | `WP-BUS-09` | `AT-BUS-18`, `AT-BUS-19` |
| **`WP-BUS-17`** | Tests | `tests/player.py`, `tests/desktop.py`, `tests/peer.py`, `tests/dbus.py` | A codec, a bus and a desktop in Python, stepped by the test, with time that only the test moves | `WP-BUS-04`, `WP-BUS-05`, `WP-BUS-08` | `AT-BUS-20` |
| **`WP-BUS-18`** | Tests | `tests/wp15_services.py`, `tests/wp16_real.py`, `scripts/ci.sh` | Each service with its scripted other side, whose types are those of the real ones; and the real portal and IBus where they are installed | `WP-BUS-15..17`, `WP-BUS-22` | `AT-BUS-14..20` |
| **`WP-BUS-19`** | Integration | `src/api/npkbus_facade.npk` | One hub over everything, one queue of news | `WP-BUS-12`, `WP-BUS-15`, `WP-BUS-16` | `AT-BUS-21` |
| **`WP-BUS-20`** | Integration | `src/api/graceful_degrade.npk` | What works right now: yes, no, or not known yet | `WP-BUS-19` | `AT-BUS-21` |
| **`WP-BUS-21`** | Polish | `src/desktop/dbus_menu_tray.npk` | Deferred: no repository of the stack needs it. `org.kde.StatusNotifierItem` with `com.canonical.dbusmenu` | `WP-BUS-09` | `AT-BUS-17` |
| **`WP-BUS-22`** | Polish | `src/desktop/mpris_inhibit.npk` | Staying awake three ways behind one number; an MPRIS2 player | `WP-BUS-15`, `WP-BUS-16` | `AT-BUS-15` |
| **`WP-BUS-23`** | Wire | `src/wire/introspect_xml_gen.npk` | What an interface has, as one text: the checks of calls and the XML both come from it | `WP-BUS-01` | `AT-BUS-12` |
| **`WP-BUS-24`** | Polish | (in `wp05_wire` and `wp09_connection`) | 200,000 damaged messages that both sides judge alike, 4,000 damaged conversations, 1,500 damaged talks before the first message | `WP-BUS-05`, `WP-BUS-07`, `WP-BUS-08` | `AT-BUS-05`, `AT-BUS-22` |
| **`WP-BUS-25`** | Polish | `tests/wp25_bench.py`, `roadmap/PERF-BASELINE.md` | What 5,000 things and 1,000 changes cost | `WP-BUS-12`, `WP-BUS-19` | `AT-BUS-13`, `AT-BUS-22` |
| **`WP-BUS-26`** | Polish | (in `wp05_wire` and `wp11_parts`) | Seven harnesses that are SAFE for any bytes: names, values, a message, a line of the bus, an address, doubles, places in texts | `WP-BUS-05` | `AT-BUS-02` |
| **`WP-BUS-27`** | Polish | `roadmap/MILESTONES.md`, `tests/check_npkbus_plan.py` | What was measured for each gate, and this blueprint against the code | `WP-BUS-18..26`, `WP-BUS-29` | `AT-BUS-01..23` |
| **`WP-BUS-28`** | Polish | `README.md`, `tests/wp28_readme.py` | How to use it, with a program that is tested | `WP-BUS-27` | `AT-BUS-22` |
| **`WP-BUS-29`** | Polish | `src/desktop/ime_bus_clients.npk` | Fcitx 5 and IBus behind one client; verdicts in the order of the keys, after 100 ms at the latest | `WP-BUS-09`, `WP-BUS-17` | `AT-BUS-23` |

---

## 5. Acceptance Gates (`AT-BUS-01..23`)

Every gate runs against a bus that Python plays, with time that only the test moves, at `-O0` and at `-O2`. A real `dbus-daemon` is needed, too, which every distribution has as a package of its own. What a gate says of at-spi2-core, the portal and
IBus runs where they are installed, and says out loud when they aren't.

1. **`AT-BUS-01` (Nitpick alone)**: everything compiles with `--extra-picky=no-wildx`, without C, without `extern`, and without floating point.
2. **`AT-BUS-02` (Proofs)**: reading a signature, a name, values, a message, a line of the bus and an address, and the arithmetic of doubles and places in texts, are SAFE in NIKOS for any input, with nothing left unproven. That is freedom from undefined operations and from access outside, and not from Nitpick's own traps.
3. **`AT-BUS-03` (Alignment)**: arrays without elements have the gap that their elements would have, from every offset, both ways; more than 32 arrays or 32 structs in each other are refused.
4. **`AT-BUS-04` (Blank gaps)**: every byte that isn't said is 0: bodies are those of Python's codec, byte for byte.
5. **`AT-BUS-05` (Reading)**: both byte orders; a truth value above 1, a text with a 0 or without UTF-8, and a descriptor that didn't come along make a message none.
6. **`AT-BUS-06` (Arrays and brackets)**: lengths that don't fit the elements and brackets that don't match are refused (`CVE-2022-42010`, `42011`, `42012`).
7. **`AT-BUS-07` (Being let in)**: by the number of the user, by the second way, with every line a byte at a time; a line of 17 KiB, a wrong `guid`, silence for 5 s and everything that a bus doesn't say end the connection with their reason. And on a `dbus-daemon`.
8. **`AT-BUS-08` (Descriptors)**: no path leaves one open: too many, too few, nobody who takes them, a message that is none, a connection that ends. Each that comes is closed in programs started later. Writing to somebody who is gone is no signal.
9. **`AT-BUS-09` (Who answers)**: only the one who was called, or the bus with an error. For a well-known name that is who has it, or had it when it was called; also when nobody had it and the call started the service.
10. **`AT-BUS-10` (What an answer is)**: a signal or a call with the number of a call is none (`CVE-2026-143951`, `143952`, `94422`).
11. **`AT-BUS-11` (The cache)**: `GetItems` has everything once, parents first, with types and numbers as at-spi2-core 2.60.4 has them; the application's parent is the registry's desktop.
12. **`AT-BUS-12` (Accessibility)**: nothing is said and no second bus opened while nobody needs it. Then every question of every interface has the answer that the test knows, `Introspect` lists exactly what is answered, a window becomes active before anything in it has the keyboard, and what nobody listens to isn't said. Somebody who only listens knows the tree. libatspi sees the same. By hand: Orca reads it.
13. **`AT-BUS-13` (A reader that is slow)**: `GetItems` for 5,000 things is answered in the round in which it was asked, in less than a frame of 16 ms on the reference machine (the plan had 2 ms for writing it alone; see `PERF-BASELINE.md`). When the reader stops, moves and carets are told once, the last; what may not be lost ends the connection when the queue is full, and the application never waits.
14. **`AT-BUS-14` (Fast portals)**: 1,000 answers that come before their handle all arrive. One from somebody else does nothing. An old portal with handles of its own works. When the portal leaves, each open request ends with `PeerGone`.
15. **`AT-BUS-15` (Settings, notifications, awake, media keys)**: every key of section 2.6 with every wrong type and range, a key that comes later, versions 1 and 2. `<` is no markup where a server reads markup. Three ways to stay awake are taken and given back. A player answers, obeys only what it can do, and tells what has changed.
16. **`AT-BUS-16` (Paths are bytes)**: paths of dialogs go out with a 0 behind them and come back as bytes, with any of the 255 values in them; `portal_open_uri` refuses `file:` in any spelling.
17. **`AT-BUS-17` (Deferred)**: the tray, screen casts and global shortcuts. Not a part of this release.
18. **`AT-BUS-18` (logind)**: three ways to find the session; devices come as descriptors that work, and go back before the control does. On a text console it can be tried by hand; no such trial has been made.
19. **`AT-BUS-19` (Another terminal)**: `PauseDeviceComplete` is sent when the host says so, and not before. A keyboard comes back as another file, a screen as the same one, and what is gone is given back.
20. **`AT-BUS-20` (No clock)**: nothing under `src` reads one, waits, or starts anything, and two runs give the same.
21. **`AT-BUS-21` (Without a desktop)**: no bus, a wrong address, a bus that never answers and a bus that goes are news, and no call waits; what needs a bus fails with an error of its own; a bus that comes back can be opened again.
22. **`AT-BUS-22` (Damage)**: 200,000 damaged messages are judged by both sides alike, 4,000 damaged conversations and 6,000 random questions trap nowhere and leave no file open; the same bytes come out at `-O0` and `-O2`.
23. **`AT-BUS-23` (Input methods)**: the one that `XMODIFIERS` names, else whichever is there. Verdicts that come in the wrong order are told in the right one, each after what was typed before it; one that is late counts as not used; without an input method every key is the application's at once.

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

"""The blueprint against itself and against the code: every file is in the file tree and belongs to one work package, each gate belongs to one and has a result, every port has what it offers; and nothing under src has
floating point, calls C, or imports anything from outside."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / "research/NPKBUS-MASTER-BLUEPRINT.md").read_text()


def rows(prefix: str, count: int) -> dict[str, list[str]]:
    """The cells of a table whose first one is `PREFIXnn`"""
    found = {}
    for line in TEXT.splitlines():
        if m := re.match(rf"\| \*\*`({prefix}\d\d)`\*\* \|", line):
            assert m[1] not in found, f"{m[1]} is there twice"
            found[m[1]] = [cell.strip() for cell in line.split(" | ")]
    want = {f"{prefix}{n:02}" for n in range(1, count + 1)}
    assert set(found) == want, f"rows of {prefix}: {sorted(want ^ set(found))}"
    return found


def numbers(prefix: str, text: str, range_mark: str) -> set[str]:
    return {f"{prefix}{n:02}" for a, b in re.findall(rf"{prefix}(\d\d)(?:{range_mark}(\d\d))?", text) for n in range(int(a), int(b or a) + 1)}


# --- Work packages, their files and gates
owner, gated = {}, set()
for wp, cells in rows("WP-BUS-", 29).items():
    for path in re.findall(r"`([^`]+\.\w+)`", re.sub(r"\([^)]*\)", "", cells[2])):
        assert path not in owner, f"{path} belongs to {owner[path]} and {wp}"
        owner[path] = wp
    gates = numbers("AT-BUS-", cells[-1], r"\.\.")
    assert gates, f"{wp} names no gate"
    gated |= gates
gates = set(re.findall(r"^\d+\. \*\*`(AT-BUS-\d\d)`", TEXT, re.M))
assert gates == gated and len(gates) == 23, sorted(gates ^ gated)
for port, cells in rows("PORT-BUS-", 13).items():
    code = "".join((ROOT / name).read_text() for name in re.findall(r"`([^`]+)`", cells[1]))
    gone = [name for name in re.findall(r"`([A-Za-z_]\w*)`", cells[2]) if not re.search(rf"^pub (?:func|struct|enum|error|fixed \w+):{name}\b", code, re.M)]
    assert not gone, f"{port} doesn't have {gone}"

# --- The file tree
start = TEXT.index("```\nnpkbus/")
tree, folders = set(), []
for line in TEXT[start:TEXT.index("\n```", start + 5)].splitlines():
    if m := re.match(r"((?:│   |    )*)[├└]── ([\w./-]+)(?:\s+#.*)?$", line):
        folders[len(m[1]) // 4:] = [m[2].strip("/")]
        if not m[2].endswith("/"):
            tree.add("/".join(folders))
there = {str(p.relative_to(ROOT)) for folder in ("src", "tools", "scripts") for p in (ROOT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts}
assert there <= tree, f"not in the file tree: {sorted(there - tree)}"
assert there <= set(owner), f"without a work package: {sorted(there - set(owner))}"
assert {p for p in tree if not (ROOT / p).exists()} == {"src/desktop/dbus_menu_tray.npk"} == {p for p in owner if not (ROOT / p).exists()}
suites = {f"tests/{p.name}" for p in (ROOT / "tests").glob("wp*")}
assert suites <= set(owner), f"without a work package: {sorted(suites - set(owner))}"
said = numbers("AT-BUS-", "\n".join(re.findall(r"^\| (`AT-BUS-.*?) \|", (ROOT / "roadmap/MILESTONES.md").read_text(), re.M)), "` to `AT-BUS-")
assert said == gates, sorted(said ^ gates)
ci = (ROOT / "scripts/ci.sh").read_text()
assert not numbers("AT-BUS-", ci, "") - gates
assert all(p.name in ci for p in (ROOT / "tests").glob("wp*.py")), "a suite that scripts/ci.sh doesn't run"

# --- What the library may not have
for path in (ROOT / "src").rglob("*.npk"):
    text = re.sub(r"//.*", "", path.read_text())
    assert not re.search(r"\bflt(32|64)\b", text), f"{path} has floating point"
    assert not re.search(r"\bextern\b", text), f"{path} calls C"
    assert "sys(" not in text or path.name == "scm_socket.npk", f"{path} calls the system, which only scm_socket.npk does"
    for name in re.findall(r'use "([^"]*)"', text):
        assert (path.parent / name).resolve().is_relative_to(ROOT / "src"), f"{path} imports {name}"
errors = set(re.findall(r"^pub error:(\w+)", (ROOT / "src/contracts/types_errors.npk").read_text(), re.M))
raised = {e for p in (ROOT / "src").rglob("*.npk") for e in re.findall(r"\bfail (\w+);", p.read_text())}
assert errors == raised, f"errors that nothing raises, or that aren't there: {sorted(errors ^ raised)}"
assert set(re.findall(r"\bEBus\w+", TEXT)) <= errors
print(f"plan PASS: {len(there)} files in {len(set(owner.values()))} work packages, 13 ports with what they offer, {len(gates)} gates with a result")

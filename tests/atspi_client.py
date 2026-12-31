"""What libatspi, which Orca and others see the world through, makes of an application. Run by tests/wp13_libatspi.py with the system's Python, which has gi. A line of JSON for each question on standard input."""

import json
import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib

heard = []


def tell(x) -> None:
    print(json.dumps(x), flush=True)


def look(o) -> dict:
    faces = sorted(o.get_interfaces())
    d = {"name": o.get_name(), "role": o.get_role_name(), "description": o.get_description(), "states": sorted(s.value_nick for s in o.get_state_set().get_states()), "faces": faces, "attributes": o.get_attributes(), "id": o.get_accessible_id(),
         "children": [look(o.get_child_at_index(i)) for i in range(o.get_child_count())], "index": o.get_index_in_parent(), "parent": o.get_parent().get_name() if o.get_parent() else None}
    if "Component" in faces:
        r = o.get_extents(Atspi.CoordType.WINDOW)
        d["box"] = [r.x, r.y, r.width, r.height]
    if "Text" in faces:
        n = Atspi.Text.get_character_count(o)
        line = Atspi.Text.get_string_at_offset(o, Atspi.Text.get_caret_offset(o), Atspi.TextGranularity.LINE)
        d["text"] = [n, Atspi.Text.get_text(o, 0, n), Atspi.Text.get_caret_offset(o), line.content, line.start_offset, line.end_offset]
    if "Action" in faces:
        d["actions"] = [[Atspi.Action.get_action_name(o, i), Atspi.Action.get_action_description(o, i), Atspi.Action.get_key_binding(o, i)] for i in range(Atspi.Action.get_n_actions(o))]
    if "Value" in faces:
        d["value"] = [Atspi.Value.get_minimum_value(o), Atspi.Value.get_maximum_value(o), Atspi.Value.get_minimum_increment(o), Atspi.Value.get_current_value(o)]
    if "Selection" in faces:
        d["selected"] = [Atspi.Selection.get_selected_child(o, i).get_name() for i in range(Atspi.Selection.get_n_selected_children(o))]
    if "Table" in faces:
        cell = Atspi.Table.get_accessible_at(o, 41, 1)
        d["table"] = [Atspi.Table.get_n_rows(o), Atspi.Table.get_n_columns(o), cell.get_name(), Atspi.Table.get_column_header(o, 1).get_name()]
    return d


def find(o, name: str):
    if o.get_name() == name:
        return o
    for i in range(o.get_child_count()):
        if found := find(o.get_child_at_index(i), name):
            return found


def application():
    desktop = Atspi.get_desktop(0)
    return next((a for a in (desktop.get_child_at_index(i) for i in range(desktop.get_child_count())) if a and a.get_name() == "Tested"), None)


def name_of(o) -> str | None:
    try:
        return o.get_name() if o else None
    except GLib.GError:             # it has gone in the meantime
        return None


def hear(e) -> None:
    value = e.any_data
    heard.append([e.type, e.detail1, e.detail2, name_of(value) if isinstance(value, Atspi.Accessible) else value if isinstance(value, (str, int)) else type(value).__name__, name_of(e.source)])


def ask(line: str):
    what, *args = json.loads(line)
    app = application()
    match what:
        case "tree":
            return look(app) if app else None
        case "toolkit":
            return [app.get_toolkit_name(), app.get_toolkit_version(), app.get_atspi_version(), app.get_id()]
        case "listen":
            listener.register(args[0])
            return True
        case "heard":
            out = heard[:]
            heard.clear()
            return out
        case "do":
            return Atspi.Action.do_action(find(app, args[0]), args[1])
        case "focus":
            return Atspi.Component.grab_focus(find(app, args[0]))
        case "caret":
            return Atspi.Text.set_caret_offset(find(app, args[0]), args[1])
        case "insert":
            return Atspi.EditableText.insert_text(find(app, args[0]), args[1], args[2], len(args[2]))
        case "value":
            return Atspi.Value.set_current_value(find(app, args[0]), args[1])
        case "select":
            return Atspi.Selection.select_child(find(app, args[0]), args[1])


def readable(source, condition) -> bool:
    line = sys.stdin.readline()
    if not line:
        loop.quit()
        return False
    try:
        tell(ask(line))
    except Exception as e:
        tell({"error": repr(e)})
    return True


listener = Atspi.EventListener.new(hear)
loop = GLib.MainLoop()
GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, readable)
tell(Atspi.init())
loop.run()

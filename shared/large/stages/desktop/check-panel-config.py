#!/usr/bin/python3 -I
"""check-panel-config.py [--no-logout] FILE: exits 0 when FILE is a complete xfce4-panel
config, 1 and names the problem when it is not. Complete means every plugin id that a panel
lists in its plugin-ids has a plugin-<id> property of its own under plugins, and the file
lists at least one panel. A config that lists a plugin it does not define makes xfce4-panel
show a "Plugin (null)" error dialog on start. With --no-logout the file must also not offer
Log Out: every "actions" plugin in it lists logout and logout-dialog in its items, both
hidden ("-logout"); an actions plugin with no items, or without those two entries, offers it
(the plugin then falls back to its own default list, which shows Log Out).

check-panel-config.py --hide-logout SRC DEST: writes DEST, a copy of the panel config SRC in
which every "actions" plugin hides Log Out: an actions plugin with no items gets the
plugin's whole default list with logout and logout-dialog hidden, one that lists them has
them hidden, one that lacks them gets them added hidden. Everything else is left as it is,
comments too. SRC is read whole before DEST is opened, so SRC and DEST may be the same file.
Standard library only; run by the desktop's session task on the distro's own default panel
and by its test."""
import os
import sys
import xml.etree.ElementTree as ET

LOGOUT = ("logout", "logout-dialog")
# The actions plugin's items when a config sets none, in its order; "+" shows, "-" hides.
DEFAULT_ITEMS = [
    "+lock-screen", "-switch-user", "+separator", "+suspend", "+hibernate", "+hybrid-sleep",
    "+separator", "+shutdown", "+restart", "+separator", "+logout", "+logout-dialog",
]


def actions_plugins(root):
    """The "actions" plugin elements of a panel config."""
    for top in root.findall("property"):
        if top.get("name") == "plugins":
            for p in top.findall("property"):
                if (p.get("name") or "").startswith("plugin-") and p.get("value") == "actions":
                    yield p


def items_of(plugin):
    """The plugin's items property element, or None."""
    for p in plugin.findall("property"):
        if p.get("name") == "items":
            return p
    return None


def hide_logout(root):
    for plugin in actions_plugins(root):
        items = items_of(plugin)
        if items is None:
            items = ET.SubElement(plugin, "property", name="items", type="array")
            for v in DEFAULT_ITEMS:
                ET.SubElement(items, "value", type="string", value=v)
        seen = set()
        for v in items.findall("value"):
            name = (v.get("value") or "").lstrip("+-")
            if name in LOGOUT:
                v.set("value", "-" + name)
                seen.add(name)
        for name in LOGOUT:
            if name not in seen:
                ET.SubElement(items, "value", type="string", value="-" + name)


def logout_problems(root):
    out = []
    for plugin in actions_plugins(root):
        items = items_of(plugin)
        shown = {} if items is None else {
            (v.get("value") or "")[1:]: (v.get("value") or "")[:1] for v in items.findall("value")
        }
        for name in LOGOUT:
            if shown.get(name) != "-":
                out.append(f"{plugin.get('name')} (actions) does not hide {name}")
    return out


def problems(path, no_logout=False):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as e:
        return [f"cannot read {path}: {e}"]
    top = {p.get("name"): p for p in root.findall("property")}
    defined = {
        p.get("name") for p in top["plugins"].findall("property")
    } if "plugins" in top else set()
    # The panels sit under the "panels" property, as panel-<n>.
    panels = {
        p.get("name"): p
        for p in top["panels"].findall("property")
        if (p.get("name") or "").startswith("panel-")
    } if "panels" in top else {}
    if not panels:
        return [f"{path} defines no panel"]
    out = logout_problems(root) if no_logout else []
    for name, panel in panels.items():
        ids = [
            v.get("value")
            for p in panel.findall("property")
            if p.get("name") == "plugin-ids"
            for v in p.findall("value")
        ]
        if not ids:
            out.append(f"{name} lists no plugin-ids")
        for i in ids:
            if f"plugin-{i}" not in defined:
                out.append(f"{name} lists plugin {i}, which the file does not define")
    return out


def hide(src, dest):
    try:
        # insert_comments: keep the file's comments instead of letting the parser drop them.
        tree = ET.parse(src, ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    except (OSError, ET.ParseError) as e:
        print(f"cannot read {src}: {e}", file=sys.stderr)
        return 1
    hide_logout(tree.getroot())
    ET.indent(tree)
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    tree.write(dest, encoding="UTF-8", xml_declaration=True)
    os.chmod(dest, 0o644)
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "--hide-logout":
        sys.exit(hide(args[1], args[2]))
    no_logout = args[:1] == ["--no-logout"]
    if no_logout:
        args = args[1:]
    if len(args) != 1 or args[0].startswith("--"):
        print("usage: check-panel-config.py [--no-logout] FILE | --hide-logout SRC DEST", file=sys.stderr)
        sys.exit(2)
    errs = problems(args[0], no_logout)
    for e in errs:
        print(e, file=sys.stderr)
    sys.exit(1 if errs else 0)

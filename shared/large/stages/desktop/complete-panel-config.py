#!/usr/bin/python3 -I
"""complete-panel-config.py IN OUT: writes the xfce4-panel config IN to OUT with every plugin
id removed from a panel's plugin-ids whose plugin-<id> property is not defined under plugins,
and prints one line per id dropped. Everything else is kept, in order (comments too); the
file is parsed and written again, so its layout is that of ElementTree's writer. Exits 0 once
OUT is written, 1 when IN cannot be read (OUT is not written), 2 on wrong arguments. It does
not judge the result: a config left with no panel or a panel with no ids is for
check-panel-config.py to refuse. A distro default that lists a plugin it does not define
makes xfce4-panel show a "Plugin (null)" error dialog on start (Ubuntu 24.04's does).
Standard library only; run by the desktop's session task on the distro's own default panel
and by its test."""
import sys
import xml.etree.ElementTree as ET


def complete(src, dst):
    """Write src to dst without the undefined plugin ids; return one message per id dropped."""
    try:
        # insert_comments: keep the file's comments instead of letting the parser drop them.
        tree = ET.parse(src, ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    except (OSError, ET.ParseError) as e:
        raise ValueError(f"cannot read {src}: {e}")
    top = {p.get("name"): p for p in tree.getroot().findall("property")}
    defined = {
        p.get("name") for p in top["plugins"].findall("property")
    } if "plugins" in top else set()
    dropped = []
    for panel in top["panels"].findall("property") if "panels" in top else []:
        if not (panel.get("name") or "").startswith("panel-"):
            continue
        for ids in panel.findall("property"):
            if ids.get("name") != "plugin-ids":
                continue
            for v in ids.findall("value"):
                if f"plugin-{v.get('value')}" not in defined:
                    ids.remove(v)
                    dropped.append(
                        f"{panel.get('name')}: dropped plugin {v.get('value')}, which the file does not define"
                    )
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    with open(dst, "a", encoding="UTF-8") as f:
        f.write("\n")
    return dropped


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: complete-panel-config.py IN OUT", file=sys.stderr)
        sys.exit(2)
    try:
        msgs = complete(sys.argv[1], sys.argv[2])
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    for m in msgs:
        print(m)

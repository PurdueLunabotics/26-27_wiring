import csv
import re
import sys
from pathlib import Path

DEFAULT_COLOR = "Black"
DEFAULT_GAUGE = "22"
DEFAULT_DIAMETER = ""
DEFAULT_INSULATION = "0.3"
DEFAULT_BEND_RADIUS = ""

# Default bend radius by wire gauge
GAUGE_BEND_RADIUS = {
    "10": "", #1
    "16": "", #0.75
    "22": "", #0.5
}

# Format: "KEYWORD": (Color, Gauge, Diameter, Insulation, Bend Radius)
# Leave a field as "" to fall back to the default or gauge-based lookup.
NET_RULES = {
    "USB": ("Black", "", "5", "0", "")
}

HEADERS = [
    "Wire ID",
    "From Ref",
    "From Pin",
    "To Ref",
    "To Pin",
    "Net Name",
    "Color",
    "Gauge",
    "Diameter",
    "Insulation",
    "Bend Radius",
]


def parse_sexpr(text: str):
    """Minimal S-expression parser for KiCad .net and .kicad_sch files."""
    token_pattern = re.compile(r'\s*(?:(\()|(\))|("(?:\\.|[^"\\])*")|([^\s()]+))')
    stack = [[]]
    for match in token_pattern.finditer(text):
        lparen, rparen, quoted, atom = match.groups()
        if lparen:
            new_list = []
            stack[-1].append(new_list)
            stack.append(new_list)
        elif rparen:
            if len(stack) > 1:
                stack.pop()
        elif quoted:
            stack[-1].append(quoted[1:-1].replace('\\"', '"'))
        elif atom:
            stack[-1].append(atom)
    return stack[0][0] if stack[0] else []


def find_child(expr, tag: str):
    for item in expr[1:]:
        if isinstance(item, list) and item and item[0] == tag:
            return item
    return None


def get_symbol_positions(sch_path: Path) -> dict:
    """Reads (x, y) coordinates of each symbol from a .kicad_sch file."""
    if not sch_path.exists():
        return {}

    root = parse_sexpr(sch_path.read_text(encoding="utf-8"))
    positions = {}

    for item in root[1:]:
        if not (isinstance(item, list) and item and item[0] == "symbol"):
            continue

        at_node = find_child(item, "at")
        if not at_node or len(at_node) < 3:
            continue

        x, y = float(at_node[1]), float(at_node[2])

        for sub in item[1:]:
            if (
                isinstance(sub, list)
                and len(sub) >= 3
                and sub[0] == "property"
                and sub[1] == "Reference"
            ):
                positions[sub[2]] = (x, y)
                break

    return positions


def extract_wire_metadata(raw_net_name: str):
    """
    Parses optional [Color, Gauge] tags from KiCad net names while
    preserving defaults for Diameter, Insulation, and Bend Radius.
    """
    clean_name = raw_net_name.lstrip("/")
    color = DEFAULT_COLOR
    gauge = DEFAULT_GAUGE
    diameter = DEFAULT_DIAMETER
    insulation = DEFAULT_INSULATION
    bend_radius = DEFAULT_BEND_RADIUS

    # 1. Check automatic rules first (only overwrite if the rule provides a value)
    upper_name = clean_name.upper()
    for keyword, (r_color, r_gauge, r_diam, r_ins, r_bend) in NET_RULES.items():
        if keyword.upper() in upper_name:
            if r_color:
                color = r_color
            if r_gauge:
                gauge = r_gauge
            if r_diam:
                diameter = r_diam
            if r_ins:
                insulation = r_ins
            if r_bend:
                bend_radius = r_bend
            break

    # 2. Override Color and Gauge with explicit [bracketed] tags if present
    match = re.match(r"^(.*?)\s*\[([^\]]+)\]\s*$", clean_name)
    if match:
        clean_name = match.group(1).strip()
        tags = [t.strip() for t in match.group(2).split(",") if t.strip()]
        for tag in tags:
            if re.fullmatch(r"\d+(?:/\d+)?(?:\s*(?:awg|mm2|mm²))?", tag, re.IGNORECASE):
                gauge = re.sub(r"\s*awg$", "", tag, flags=re.IGNORECASE).strip()
            else:
                color = tag

    # 3. Assign Bend Radius from gauge if not already set by a rule (like USB)
    if not bend_radius:
        bend_radius = GAUGE_BEND_RADIUS.get(gauge, DEFAULT_BEND_RADIUS)

    # 4. Safeguard: always fall back to DEFAULT_INSULATION if blank
    insulation = insulation or DEFAULT_INSULATION

    return clean_name, color, gauge, diameter, insulation, bend_radius


def convert_kicad_net_to_csv(net_path: str, csv_path: str) -> None:
    text = Path(net_path).read_text(encoding="utf-8")
    root = parse_sexpr(text)

    nets_section = find_child(root, "nets")
    if not nets_section:
        print("Error: No (nets ...) section found. Make sure you exported using the KiCad tab.")
        sys.exit(1)

    sch_path = Path(net_path).with_suffix(".kicad_sch")
    positions = get_symbol_positions(sch_path)
    if positions:
        print(f"Loaded {len(positions)} symbol positions from {sch_path.name} (sorting right-to-left).")
    else:
        print(f"Note: {sch_path.name} not found; multi-pin nets will use default netlist order.")

    rows = []
    wire_counter = 1
    multi_pin_nets = []

    for item in nets_section[1:]:
        if not (isinstance(item, list) and item and item[0] == "net"):
            continue

        name_node = find_child(item, "name")
        raw_net_name = name_node[1] if name_node and len(name_node) > 1 else f"NET_{wire_counter}"
        net_name, color, gauge, diameter, insulation, bend_radius = extract_wire_metadata(raw_net_name)

        nodes = []
        for sub in item[1:]:
            if isinstance(sub, list) and sub and sub[0] == "node":
                ref_node = find_child(sub, "ref")
                pin_node = find_child(sub, "pin")
                if ref_node and pin_node and len(ref_node) > 1 and len(pin_node) > 1:
                    nodes.append((ref_node[1], pin_node[1]))

        if len(nodes) < 2:
            continue

        if len(nodes) > 2:
            multi_pin_nets.append((net_name, len(nodes)))
            if positions:
                nodes.sort(
                    key=lambda n: (
                        -positions.get(n[0], (0.0, 0.0))[0],  # Right to left (X descending)
                        positions.get(n[0], (0.0, 0.0))[1],   # Top to bottom (Y ascending)
                    )
                )

        for i in range(len(nodes) - 1):
            from_ref, from_pin = nodes[i]
            to_ref, to_pin = nodes[i + 1]
            rows.append([
                f"W{wire_counter:03d}",
                from_ref,
                from_pin,
                to_ref,
                to_pin,
                net_name,
                color,
                gauge,
                diameter,
                insulation,
                bend_radius,
            ])
            wire_counter += 1

    with open(csv_path, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADERS)
        writer.writerows(rows)

    print(f"Success: Wrote {len(rows)} wires to {csv_path}")

    if multi_pin_nets:
        print("\nNote: The following nets have 3 or more pins and were daisy-chained:")
        for name, count in multi_pin_nets:
            print(f"  - {name} ({count} pins)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python kicad_net_to_onshape.py <input.net> [output.csv]")
        sys.exit(1)

    input_file = sys.argv[1]
    output_file = (
        sys.argv[2]
        if len(sys.argv) > 2
        else str(Path(input_file).with_suffix(".csv"))
    )

    convert_kicad_net_to_csv(input_file, output_file)
"""
SIC/XE Absolute Loader and Two-Pass Linking Loader
===================================================
Parses HTE object program files, builds ESTAB,
loads control sections into memory, applies modifications,
and exports results to CSV files.
"""

import csv
import os
from collections import OrderedDict


# ─────────────────────────────────────────
#  Data Structures
# ─────────────────────────────────────────

class ControlSection:
    """Holds all parsed data for one control section."""
    def __init__(self):
        self.name        = ""
        self.start_addr  = 0      # address as given in H record
        self.length      = 0
        self.load_addr   = 0      # assigned by linking loader pass 1
        self.defines     = {}     # symbol -> offset within section
        self.references  = []     # external symbols referenced
        self.text_records = []    # list of (address, byte_count, hex_data)
        self.mod_records  = []    # list of (address, half_bytes, sign, symbol)
        self.exec_addr    = None  # from E record


# ─────────────────────────────────────────
#  1. PARSER
# ─────────────────────────────────────────

def parse_file(filepath: str) -> ControlSection:
    """
    Read one .obj file and return a populated ControlSection.

    Record formats (SIC/XE standard):
      H  name(6) start(6) length(6)
      D  {name(6) addr(6)}...
      R  {name(6)}...
      T  start(6) length(2) data(...)
      M  start(6) halfbytes(2) sign(+/-) symbol(6)
      E  [exec_addr(6)]
    """
    cs = ControlSection()

    with open(filepath, "r") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line:
                continue

            rec_type = line[0].upper()

            # ── Header ──────────────────────────────
            if rec_type == "H":
                cs.name       = line[1:7].strip()
                cs.start_addr = int(line[7:13], 16)
                cs.length     = int(line[13:19], 16)

            # ── Define ──────────────────────────────
            elif rec_type == "D":
                body = line[1:]
                # Each define entry is 12 chars: 6 name + 6 address
                for i in range(0, len(body) - 1, 12):
                    sym  = body[i:i+6].strip()
                    addr = int(body[i+6:i+12], 16)
                    if sym:
                        cs.defines[sym] = addr

            # ── Reference ───────────────────────────
            elif rec_type == "R":
                body = line[1:]
                for i in range(0, len(body) - 1, 6):
                    sym = body[i:i+6].strip()
                    if sym:
                        cs.references.append(sym)

            # ── Text ────────────────────────────────
            elif rec_type == "T":
                addr       = int(line[1:7], 16)
                byte_count = int(line[7:9], 16)
                data       = line[9:9 + byte_count * 2]
                cs.text_records.append((addr, byte_count, data))

            # ── Modification ────────────────────────
            elif rec_type == "M":
                addr      = int(line[1:7], 16)
                halfbytes = int(line[7:9], 16)
                sign      = line[9]          # '+' or '-'
                symbol    = line[10:16].strip()
                cs.mod_records.append((addr, halfbytes, sign, symbol))

            # ── End ─────────────────────────────────
            elif rec_type == "E":
                exec_str = line[1:7].strip()
                if exec_str:
                    cs.exec_addr = int(exec_str, 16)

    return cs


# ─────────────────────────────────────────
#  2. ABSOLUTE LOADER
# ─────────────────────────────────────────

def absolute_loader(sections: list) -> dict:
    """
    Simple absolute loader — loads each section at its stated start address.
    No relocation or linking. Returns a memory dict {address: hex_byte}.
    """
    memory = {}

    for cs in sections:
        load_base = cs.start_addr
        for (addr, byte_count, data) in cs.text_records:
            for i in range(byte_count):
                mem_addr = load_base + addr - cs.start_addr + i
                # If section was written relative to 0, addr IS the offset
                mem_addr = addr + i
                byte_hex = data[i*2 : i*2+2]
                if byte_hex:
                    memory[mem_addr] = byte_hex.upper()

    return memory


# ─────────────────────────────────────────
#  3. LINKING LOADER
# ─────────────────────────────────────────

def linking_loader(sections: list, starting_load_addr: int = 0x004000):
    """
    Two-pass linking loader.

    Pass 1: Assign load addresses; build ESTAB.
    Pass 2: Load text records; apply M records using ESTAB.

    Returns (estab, memory, load_map, mod_log)
    """

    # ── Pass 1 ──────────────────────────────────────────────────────────────
    estab   = OrderedDict()   # symbol -> absolute address
    load_map = []             # list of dicts for CSV export

    current_addr = starting_load_addr

    for cs in sections:
        cs.load_addr = current_addr

        # The control section name itself goes into ESTAB
        estab[cs.name] = current_addr

        # Each defined symbol: absolute addr = load_addr + (define_offset - section_start)
        for sym, offset in cs.defines.items():
            abs_addr = current_addr + (offset - cs.start_addr)
            estab[sym] = abs_addr

        load_map.append({
            "Control Section": cs.name,
            "Object Start":    f"{cs.start_addr:06X}",
            "Load Address":    f"{current_addr:06X}",
            "Length":          f"{cs.length:06X}",
            "Exec Address":    f"{cs.exec_addr:06X}" if cs.exec_addr is not None else "-"
        })

        current_addr += cs.length

    # ── Pass 2 ──────────────────────────────────────────────────────────────
    memory  = {}
    mod_log = []   # for CSV export

    for cs in sections:
        bias = cs.load_addr - cs.start_addr   # relocation bias for this section

        # Load text records
        for (addr, byte_count, data) in cs.text_records:
            load_addr = addr + bias
            for i in range(byte_count):
                byte_hex = data[i*2 : i*2+2]
                if byte_hex:
                    memory[load_addr + i] = byte_hex.upper()

        # Apply modification records
        for (addr, halfbytes, sign, symbol) in cs.mod_records:
            mem_addr = addr + bias

            if symbol not in estab:
                print(f"  [WARNING] Symbol '{symbol}' not found in ESTAB — skipping M record.")
                mod_log.append({
                    "CS":          cs.name,
                    "M Address":   f"{addr:06X}",
                    "Load Addr":   f"{mem_addr:06X}",
                    "Half-Bytes":  halfbytes,
                    "Sign":        sign,
                    "Symbol":      symbol,
                    "Symbol Addr": "N/A",
                    "Status":      "SKIPPED"
                })
                continue

            symbol_value = estab[symbol]

            # Extract current value from memory (halfbytes wide)
            total_bytes  = (halfbytes + 1) // 2
            current_val  = 0
            for i in range(total_bytes):
                b = memory.get(mem_addr + i, "00")
                current_val = (current_val << 8) | int(b, 16)

            # Mask to halfbytes nibbles
            mask = (1 << (halfbytes * 4)) - 1
            current_val &= mask

            # Apply sign
            if sign == "+":
                new_val = (current_val + symbol_value) & mask
            else:
                new_val = (current_val - symbol_value) & mask

            # Write back — full bytes, preserving any high nibble in first byte
            first_byte_addr = mem_addr
            if halfbytes % 2 == 1:
                # Odd number of nibbles: high nibble of first byte is unchanged
                first_byte = memory.get(first_byte_addr, "00")
                high_nibble = int(first_byte, 16) & 0xF0
                # Encode new_val into (halfbytes) nibbles
                new_bytes = f"{new_val:0{halfbytes}X}"
                # First byte: keep high nibble, replace low nibble with new_bytes[0]
                memory[first_byte_addr] = f"{high_nibble | int(new_bytes[0], 16):02X}"
                for i in range(1, len(new_bytes), 2):
                    b = new_bytes[i:i+2]
                    memory[first_byte_addr + 1 + (i-1)//2] = b.upper()
            else:
                new_hex = f"{new_val:0{total_bytes*2}X}"
                for i in range(total_bytes):
                    memory[mem_addr + i] = new_hex[i*2 : i*2+2].upper()

            mod_log.append({
                "CS":          cs.name,
                "M Address":   f"{addr:06X}",
                "Load Addr":   f"{mem_addr:06X}",
                "Half-Bytes":  halfbytes,
                "Sign":        sign,
                "Symbol":      symbol,
                "Symbol Addr": f"{symbol_value:06X}",
                "Status":      "OK"
            })

    return estab, memory, load_map, mod_log


# ─────────────────────────────────────────
#  4. CSV EXPORTERS
# ─────────────────────────────────────────

def memory_to_rows(memory: dict, label: str) -> list:
    """Convert flat memory dict to grouped rows (16 bytes per row)."""
    if not memory:
        return []
    addrs = sorted(memory.keys())
    min_a  = (addrs[0]  // 16) * 16
    max_a  = (addrs[-1] // 16) * 16
    rows   = []
    for base in range(min_a, max_a + 16, 16):
        cols = {"Address": f"{base:06X}"}
        row_has_data = False
        for i in range(16):
            a = base + i
            val = memory.get(a, "..")
            cols[f"+{i:02X}"] = val
            if val != "..":
                row_has_data = True
        if row_has_data:
            rows.append(cols)
    return rows


def export_csv(filepath: str, rows: list, fieldnames: list = None):
    """Write list-of-dicts to a CSV file."""
    if not rows:
        print(f"  [INFO] No data to write for {filepath}")
        return
    if fieldnames is None:
        fieldnames = list(rows[0].keys())
    with open(filepath, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  ✓ Wrote {len(rows)} rows → {filepath}")


# ─────────────────────────────────────────
#  5. PRETTY CONSOLE PRINTS
# ─────────────────────────────────────────

def print_estab(estab: dict):
    print("\n" + "═"*45)
    print("  EXTERNAL SYMBOL TABLE (ESTAB)")
    print("═"*45)
    print(f"  {'Symbol':<12} {'Absolute Address':>16}")
    print("─"*45)
    for sym, addr in estab.items():
        print(f"  {sym:<12} {addr:>16X}")
    print("═"*45)


def print_load_map(load_map: list):
    print("\n" + "═"*65)
    print("  LOAD MAP  (Linking Loader — Pass 1)")
    print("═"*65)
    print(f"  {'CS':<10} {'Obj Start':>10} {'Load Addr':>10} {'Length':>8} {'Exec':>8}")
    print("─"*65)
    for row in load_map:
        print(f"  {row['Control Section']:<10} "
              f"{row['Object Start']:>10} "
              f"{row['Load Address']:>10} "
              f"{row['Length']:>8} "
              f"{row['Exec Address']:>8}")
    print("═"*65)


def print_memory(memory: dict, title: str):
    rows = memory_to_rows(memory, title)
    print(f"\n{'═'*75}")
    print(f"  {title}")
    print(f"{'═'*75}")
    cols = [f"+{i:02X}" for i in range(16)]
    header = f"  {'Address':<8}" + "".join(f" {c:>3}" for c in cols)
    print(header)
    print("─"*75)
    for row in rows:
        line = f"  {row['Address']:<8}" + "".join(f" {row.get(c,'..'):>3}" for c in cols)
        print(line)
    print("═"*75)


# ─────────────────────────────────────────
#  6. MAIN
# ─────────────────────────────────────────

def main():
    INPUT_DIR  = os.path.join(os.path.dirname(__file__), "input")
    OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # ── Parse all .obj files in input/ ──────────────────────────────────────
    obj_files = sorted(
        f for f in os.listdir(INPUT_DIR) if f.endswith(".obj")
    )
    if not obj_files:
        print("No .obj files found in input/")
        return

    print(f"\nFound {len(obj_files)} object file(s): {obj_files}")
    sections = [parse_file(os.path.join(INPUT_DIR, f)) for f in obj_files]
    print(f"Parsed sections: {[cs.name for cs in sections]}")

    # ── Absolute Loader ──────────────────────────────────────────────────────
    print("\n── Absolute Loader ─────────────────────────────────────────")
    abs_memory = absolute_loader(sections)
    print_memory(abs_memory, "ABSOLUTE LOADER — Memory Map")

    abs_mem_rows = memory_to_rows(abs_memory, "absolute")
    mem_fields   = ["Address"] + [f"+{i:02X}" for i in range(16)]
    export_csv(
        os.path.join(OUTPUT_DIR, "absolute_loader_memory.csv"),
        abs_mem_rows,
        fieldnames=mem_fields
    )

    # ── Linking Loader ───────────────────────────────────────────────────────
    print("\n── Linking Loader ──────────────────────────────────────────")
    estab, link_memory, load_map, mod_log = linking_loader(sections, starting_load_addr=0x004000)

    print_estab(estab)
    print_load_map(load_map)
    print_memory(link_memory, "LINKING LOADER — Final Memory Map")

    # Export ESTAB
    estab_rows = [{"Symbol": k, "Absolute Address": f"{v:06X}"} for k, v in estab.items()]
    export_csv(
        os.path.join(OUTPUT_DIR, "estab.csv"),
        estab_rows
    )

    # Export load map
    export_csv(
        os.path.join(OUTPUT_DIR, "load_map.csv"),
        load_map
    )

    # Export modification log
    export_csv(
        os.path.join(OUTPUT_DIR, "modification_records.csv"),
        mod_log
    )

    # Export linked memory
    link_mem_rows = memory_to_rows(link_memory, "linking")
    export_csv(
        os.path.join(OUTPUT_DIR, "linking_loader_memory.csv"),
        link_mem_rows,
        fieldnames=mem_fields
    )

    print("\n✓ All done. CSV files saved to output/")


if __name__ == "__main__":
    main()

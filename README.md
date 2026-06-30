# SIC/XE Loader & Linking Loader

A Python implementation of an **Absolute Loader** and a **Two-Pass Linking Loader** for SIC/XE object programs. Parses HTE record files, builds the External Symbol Table (ESTAB), relocates multiple control sections into memory, resolves external references via modification records, and exports all results to CSV files.

---

## Project Structure

```
sicxe/
├── loader.py          # Main program
├── input/
│   ├── section1.obj   # Control section: MAIN
│   ├── section2.obj   # Control section: RDREC
│   └── section3.obj   # Control section: WRREC
├── output/            # Generated automatically on run
│   ├── estab.csv
│   ├── load_map.csv
│   ├── modification_records.csv
│   ├── absolute_loader_memory.csv
│   └── linking_loader_memory.csv
└── README.md
```

---

## How to Run

```bash
python loader.py
```

No external dependencies — standard library only (`csv`, `os`, `collections`).

---

## Object File Format (HTE Records)

Each `.obj` file represents one control section and follows the standard SIC/XE record format:

| Record | Format | Description |
|--------|--------|-------------|
| `H` | `H name(6) start(6) length(6)` | Header — section name, start address, length |
| `D` | `D {name(6) addr(6)}...` | Define — symbols exported by this section |
| `R` | `R {name(6)}...` | Reference — external symbols used |
| `T` | `T start(6) len(2) data(...)` | Text — object code bytes |
| `M` | `M addr(6) halfbytes(2) sign symbol(6)` | Modification — relocation/linking fixups |
| `E` | `E [exec_addr(6)]` | End — optional execution start address |

### Sample Dataset

Three control sections that mirror the classic SIC/XE textbook example:

- **MAIN** (`section1.obj`) — Main program; references `READ`, `WRITE`, `RETADR`; defines `LISTST`, `ENDFIL`
- **RDREC** (`section2.obj`) — Read record subroutine; defines `READ`, `RETADR`
- **WRREC** (`section3.obj`) — Write record subroutine; defines `WRITE`, `RETADR`

---

## How It Works

### Absolute Loader
Loads each control section at its stated starting address with no relocation. Useful as a baseline to compare against the linked output.

### Two-Pass Linking Loader

**Pass 1 — Build ESTAB**
- Assigns each control section a new load address sequentially starting at `0x004000`
- Adds the section name and all `D`-record symbols to ESTAB with their computed absolute addresses

**Pass 2 — Load & Relocate**
- Loads every `T` record into memory at its relocated address (`original + bias`)
- For every `M` record:
  1. Looks up the target symbol in ESTAB
  2. Extracts the current value at that memory location (masked to `halfbytes` nibbles)
  3. Adds or subtracts the symbol's absolute address
  4. Writes the result back, preserving any untouched high nibble

---

## Output Files

| File | Contents |
|------|----------|
| `estab.csv` | Symbol name → absolute address for every exported symbol |
| `load_map.csv` | Per-section load address, object start, length, exec address |
| `modification_records.csv` | Full log of every M record — address, symbol, sign, result status |
| `absolute_loader_memory.csv` | Memory map produced by the absolute loader (16 bytes/row) |
| `linking_loader_memory.csv` | Final relocated memory map after linking (16 bytes/row) |

---

## Key Concepts

- **ESTAB (External Symbol Table)** — Central table mapping every exported symbol to its absolute address after relocation. Built in Pass 1, consumed in Pass 2.
- **Relocation bias** — `load_address - original_start_address`. Added to every text record address so code runs at its new location.
- **Modification record** — Tells the loader which bytes need patching and by how much, enabling position-independent linking without recompilation.
- **Half-bytes** — M records specify the field width in nibbles (4-bit units), since some SIC/XE address fields are 20 or 24 bits wide and share a byte with an opcode nibble.

---

## One-Line Summary (for vivas)

> This project implements an Absolute Loader and a Two-Pass Linking Loader for SIC/XE object programs: it parses HTE records, constructs the ESTAB, loads multiple control sections into memory, applies relocation and external reference resolution via modification records, and exports the results as CSV files.

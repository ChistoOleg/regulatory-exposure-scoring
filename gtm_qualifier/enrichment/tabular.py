"""Read tabular data from CSV or XLSX using only the standard library.

The SBTi database downloads as .xlsx, and this project has no third-party
dependencies, so rather than force a manual "save as CSV" step this parses xlsx
directly. An .xlsx file is a zip of XML, so zipfile plus xml.etree is enough.

Supported: .csv, .tsv, .txt (delimiter sniffed) and .xlsx (first worksheet, or a
named one). Not supported: legacy .xls (a different, binary format). If a file
is .xls, open it and re-save as .xlsx or .csv.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET

_CELL_REF = re.compile(r"([A-Z]+)(\d+)")


def read_table(path: str, sheet: str | None = None) -> tuple[list, list]:
    """Return (headers, rows) where each row is a dict keyed by header."""
    lower = path.lower()
    if lower.endswith(".xlsx"):
        return _read_xlsx(path, sheet)
    if lower.endswith(".xls"):
        raise ValueError(
            f"{path} is a legacy .xls file, which this reader cannot parse. "
            "Open it and re-save as .xlsx or .csv, then try again."
        )
    return _read_csv(path)


# ---------------- CSV ----------------
def _read_csv(path: str) -> tuple[list, list]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(8192)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        headers = [h for h in (reader.fieldnames or []) if h is not None]
        rows = [dict(r) for r in reader]
    return headers, rows


# ---------------- XLSX ----------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _col_index(ref: str) -> int:
    """'A' -> 0, 'B' -> 1, 'AA' -> 26."""
    m = _CELL_REF.match(ref)
    letters = m.group(1) if m else ref
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _shared_strings(z: zipfile.ZipFile) -> list:
    try:
        raw = z.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    out = []
    for si in ET.fromstring(raw):
        # a shared string is either <t>text</t> or several <r><t>run</t></r>
        parts = [node.text or "" for node in si.iter() if _local(node.tag) == "t"]
        out.append("".join(parts))
    return out


def _sheet_path(z: zipfile.ZipFile, sheet: str | None) -> str:
    names = [n for n in z.namelist()
             if n.startswith("xl/worksheets/") and n.endswith(".xml")]
    if not names:
        raise ValueError("No worksheet found inside the xlsx file")
    if sheet:
        # map visible sheet name -> file via workbook.xml order
        try:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            ordered = [s.get("name") for s in wb.iter() if _local(s.tag) == "sheet"]
            if sheet in ordered:
                idx = ordered.index(sheet)
                target = f"xl/worksheets/sheet{idx + 1}.xml"
                if target in names:
                    return target
        except (KeyError, ET.ParseError):
            pass
        raise ValueError(f"Sheet {sheet!r} not found in {names}")
    names.sort(key=lambda n: (len(n), n))  # sheet1.xml before sheet10.xml
    return names[0]


def _read_xlsx(path: str, sheet: str | None = None) -> tuple[list, list]:
    """Stream the worksheet rather than building the whole XML tree.

    The EEA EU ETS export is 84,000 rows. Parsing that with ET.fromstring held
    roughly 500 MB at once, which is a bad neighbour inside a shared backend.
    iterparse with an explicit clear() keeps peak memory flat regardless of file
    size, at the same speed.
    """
    with zipfile.ZipFile(path) as z:
        shared = _shared_strings(z)
        raw_rows = []
        with z.open(_sheet_path(z, sheet)) as stream:
            for event, elem in ET.iterparse(stream, events=("end",)):
                if _local(elem.tag) != "row":
                    continue
                cells = {}
                for c in elem:
                    if _local(c.tag) != "c":
                        continue
                    ref = c.get("r") or ""
                    ctype = c.get("t")
                    value = ""
                    if ctype == "inlineStr":
                        value = "".join(n.text or "" for n in c.iter()
                                        if _local(n.tag) == "t")
                    else:
                        vnode = next((n for n in c if _local(n.tag) == "v"), None)
                        if vnode is not None and vnode.text is not None:
                            if ctype == "s":
                                try:
                                    value = shared[int(vnode.text)]
                                except (ValueError, IndexError):
                                    value = ""
                            else:
                                value = vnode.text
                    cells[_col_index(ref)] = value.strip()
                if cells:
                    raw_rows.append(cells)
                elem.clear()   # release the row before moving to the next

    if not raw_rows:
        return [], []

    header_cells = raw_rows[0]
    width = max(max(r) for r in raw_rows) + 1
    headers = [header_cells.get(i, f"column_{i + 1}") or f"column_{i + 1}"
               for i in range(width)]

    rows = []
    for cells in raw_rows[1:]:
        row = {headers[i]: cells.get(i, "") for i in range(width)}
        if any(v for v in row.values()):
            rows.append(row)
    return headers, rows

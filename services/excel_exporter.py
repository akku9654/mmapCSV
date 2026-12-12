"""
Streaming OpenXML (.xlsx) writer with automatic multi-sheet splitting.
Writes worksheet XML directly into a ZipFile stream without building an
in-memory DOM, keeping memory flat and removing openpyxl's speed/row bottlenecks.
"""
import zipfile

# Excel hard limit is 1,048,576 rows per sheet (1 row reserved for header)
MAX_ROWS_PER_SHEET = 1_048_000
MAX_EXCEL_CELL_CHARS = 32_767
BATCH_SIZE = 4_000

# Single C-level translation table: escape XML entities and strip illegal XML 1.0 control chars
_XML_TRANS = str.maketrans({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    **{chr(i): None for i in range(32) if i not in (9, 10, 13)},
    "\x7f": None,
})

_SHEET_HEADER = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    b"<sheetData>"
)
_SHEET_FOOTER = b"</sheetData></worksheet>"

_RELS_XML = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    b"</Relationships>"
)

_STYLES_XML = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    b'<fonts count="2">'
    b'<font><sz val="11"/><name val="Calibri"/></font>'
    b'<font><b/><sz val="11"/><name val="Calibri"/></font>'
    b"</fonts>"
    b'<fills count="3">'
    b'<fill><patternFill patternType="none"/></fill>'
    b'<fill><patternFill patternType="gray125"/></fill>'
    b'<fill><patternFill patternType="solid"><fgColor rgb="FFD9E1F2"/><bgColor indexed="64"/></patternFill></fill>'
    b"</fills>"
    b'<borders count="2">'
    b"<border><left/><right/><top/><bottom/><diagonal/></border>"
    b'<border><left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right><top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom><diagonal/></border>'
    b"</borders>"
    b'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    b'<cellXfs count="2">'
    b'<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    b'<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    b"</cellXfs>"
    b'<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    b"</styleSheet>"
)


def _col_index_to_letter(idx):
    letters = []
    idx += 1
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _ensure_col_letters(col_letters, count):
    while len(col_letters) < count:
        col_letters.append(_col_index_to_letter(len(col_letters)))
    return col_letters


def _encode_header_xml(header, col_letters):
    col_letters = _ensure_col_letters(list(col_letters), len(header))
    parts = ['<row r="1">']
    for c_idx, val in enumerate(header):
        val_str = "" if val is None else str(val)
        if len(val_str) > MAX_EXCEL_CELL_CHARS:
            val_str = val_str[:MAX_EXCEL_CELL_CHARS]
        clean = val_str.translate(_XML_TRANS)
        col = col_letters[c_idx]
        if clean and (clean[0] <= " " or clean[-1] <= " "):
            parts.append(f'<c r="{col}1" s="1" t="inlineStr"><is><t xml:space="preserve">{clean}</t></is></c>')
        else:
            parts.append(f'<c r="{col}1" s="1" t="inlineStr"><is><t>{clean}</t></is></c>')
    parts.append("</row>")
    return "".join(parts).encode("utf-8")


def _encode_rows_xml(start_row, rows, col_letters):
    out = []
    append = out.append
    trans = _XML_TRANS
    max_chars = MAX_EXCEL_CELL_CHARS
    num_cols = len(col_letters)

    for offset, row in enumerate(rows):
        r_str = str(start_row + offset)
        append(f'<row r="{r_str}">')
        if len(row) > num_cols:
            col_letters = _ensure_col_letters(list(col_letters), len(row))
            num_cols = len(col_letters)
        for c_idx, val in enumerate(row):
            if val is None or val == "":
                continue
            val_str = val if isinstance(val, str) else str(val)
            if len(val_str) > max_chars:
                val_str = val_str[:max_chars]
            clean = val_str.translate(trans)
            if not clean:
                continue
            col = col_letters[c_idx]
            if clean[0] <= " " or clean[-1] <= " ":
                append(f'<c r="{col}{r_str}" t="inlineStr"><is><t xml:space="preserve">{clean}</t></is></c>')
            else:
                append(f'<c r="{col}{r_str}" t="inlineStr"><is><t>{clean}</t></is></c>')
        append("</row>")

    return "".join(out).encode("utf-8")


def _build_content_types(sheet_count):
    overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    for i in range(1, sheet_count + 1):
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(overrides)
        + "</Types>"
    ).encode("utf-8")


def _build_workbook_xml(sheet_names):
    def esc_attr(s):
        return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")

    sheets = "".join(
        f'<sheet name="{esc_attr(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, name in enumerate(sheet_names, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{sheets}</sheets>"
        "</workbook>"
    ).encode("utf-8")


def _sanitize_sheet_name(name, used_names):
    import re
    cleaned = re.sub(r'[\[\]:*?/\\]', '_', str(name)).strip() or "Sheet"
    base = cleaned[:31]
    candidate = base
    suffix = 2
    while candidate.lower() in used_names:
        tag = f"_{suffix}"
        candidate = base[: 31 - len(tag)] + tag
        suffix += 1
    used_names.add(candidate.lower())
    return candidate


def _build_workbook_rels(sheet_count):
    rels = [
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, sheet_count + 1)
    ]
    rels.append(
        f'<Relationship Id="rId{sheet_count + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    ).encode("utf-8")


def write_streaming_xlsx(output_path, headers, rows_iter, max_rows_per_sheet=MAX_ROWS_PER_SHEET, compresslevel=1):
    """
    Stream headers and rows_iter into an .xlsx file, automatically splitting
    into Sheet1, Sheet2, ... whenever max_rows_per_sheet is exceeded.
    Returns (total_rows_written, sheet_count).
    """
    col_letters = _ensure_col_letters([], max(len(headers), 1))
    header_bytes = _encode_header_xml(headers, col_letters)

    zf = zipfile.ZipFile(
        output_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=compresslevel,
        allowZip64=True,
    )
    sheet_idx = 1
    sheet_stream = zf.open("xl/worksheets/sheet1.xml", "w", force_zip64=True)
    sheet_stream.write(_SHEET_HEADER)
    sheet_stream.write(header_bytes)

    total_rows = 0
    current_sheet_row = 2
    batch = []
    batch_start_row = 2

    try:
        for row in rows_iter:
            if len(row) > len(col_letters):
                col_letters = _ensure_col_letters(col_letters, len(row))

            if current_sheet_row > max_rows_per_sheet:
                if batch:
                    sheet_stream.write(_encode_rows_xml(batch_start_row, batch, col_letters))
                    batch.clear()
                sheet_stream.write(_SHEET_FOOTER)
                sheet_stream.close()

                sheet_idx += 1
                sheet_stream = zf.open(f"xl/worksheets/sheet{sheet_idx}.xml", "w", force_zip64=True)
                sheet_stream.write(_SHEET_HEADER)
                sheet_stream.write(header_bytes)
                current_sheet_row = 2
                batch_start_row = 2

            batch.append(row)
            current_sheet_row += 1
            total_rows += 1

            if len(batch) >= BATCH_SIZE:
                sheet_stream.write(_encode_rows_xml(batch_start_row, batch, col_letters))
                batch.clear()
                batch_start_row = current_sheet_row

        if batch:
            sheet_stream.write(_encode_rows_xml(batch_start_row, batch, col_letters))
            batch.clear()

        sheet_stream.write(_SHEET_FOOTER)
        sheet_stream.close()
        sheet_stream = None

        zf.writestr("xl/styles.xml", _STYLES_XML)
        zf.writestr("xl/workbook.xml", _build_workbook_xml([f"Sheet{i}" for i in range(1, sheet_idx + 1)]))
        zf.writestr("xl/_rels/workbook.xml.rels", _build_workbook_rels(sheet_idx))
        zf.writestr("_rels/.rels", _RELS_XML)
        zf.writestr("[Content_Types].xml", _build_content_types(sheet_idx))
        zf.close()
        zf = None
        return total_rows, sheet_idx
    finally:
        if sheet_stream is not None:
            try:
                sheet_stream.close()
            except Exception:
                pass
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass


def write_multisheet_streaming_xlsx(output_path, sheets_spec, max_rows_per_sheet=MAX_ROWS_PER_SHEET, compresslevel=1):
    """
    Stream multiple (sheet_name, headers, rows_iter) entries into a single .xlsx workbook.
    Auto-splits any sheet that exceeds max_rows_per_sheet.
    Returns (total_rows_written, total_sheets_created).
    """
    zf = zipfile.ZipFile(
        output_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=compresslevel,
        allowZip64=True,
    )
    used_names = set()
    final_sheet_names = []
    sheet_idx = 0
    total_rows = 0
    sheet_stream = None

    try:
        for raw_name, headers, rows_iter in sheets_spec:
            col_letters = _ensure_col_letters([], max(len(headers), 1))
            header_bytes = _encode_header_xml(headers, col_letters)

            sheet_idx += 1
            final_sheet_names.append(_sanitize_sheet_name(raw_name, used_names))
            sheet_stream = zf.open(f"xl/worksheets/sheet{sheet_idx}.xml", "w", force_zip64=True)
            sheet_stream.write(_SHEET_HEADER)
            sheet_stream.write(header_bytes)

            current_sheet_row = 2
            batch = []
            batch_start_row = 2
            part = 1

            for row in rows_iter:
                if len(row) > len(col_letters):
                    col_letters = _ensure_col_letters(col_letters, len(row))

                if current_sheet_row > max_rows_per_sheet:
                    if batch:
                        sheet_stream.write(_encode_rows_xml(batch_start_row, batch, col_letters))
                        batch.clear()
                    sheet_stream.write(_SHEET_FOOTER)
                    sheet_stream.close()

                    part += 1
                    sheet_idx += 1
                    final_sheet_names.append(_sanitize_sheet_name(f"{raw_name}_{part}", used_names))
                    sheet_stream = zf.open(f"xl/worksheets/sheet{sheet_idx}.xml", "w", force_zip64=True)
                    sheet_stream.write(_SHEET_HEADER)
                    sheet_stream.write(header_bytes)
                    current_sheet_row = 2
                    batch_start_row = 2

                batch.append(row)
                current_sheet_row += 1
                total_rows += 1

                if len(batch) >= BATCH_SIZE:
                    sheet_stream.write(_encode_rows_xml(batch_start_row, batch, col_letters))
                    batch.clear()
                    batch_start_row = current_sheet_row

            if batch:
                sheet_stream.write(_encode_rows_xml(batch_start_row, batch, col_letters))
                batch.clear()

            sheet_stream.write(_SHEET_FOOTER)
            sheet_stream.close()
            sheet_stream = None

        zf.writestr("xl/styles.xml", _STYLES_XML)
        zf.writestr("xl/workbook.xml", _build_workbook_xml(final_sheet_names))
        zf.writestr("xl/_rels/workbook.xml.rels", _build_workbook_rels(sheet_idx))
        zf.writestr("_rels/.rels", _RELS_XML)
        zf.writestr("[Content_Types].xml", _build_content_types(sheet_idx))
        zf.close()
        zf = None
        return total_rows, sheet_idx
    finally:
        if sheet_stream is not None:
            try:
                sheet_stream.close()
            except Exception:
                pass
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass

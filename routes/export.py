import csv
import io
import json
import os
import re
import uuid
from flask import Blueprint, Response, jsonify, request

import utils.indexer as indexer_mod
from services.path_guard import is_path_allowed
from utils.indexer import detect_delimiter, get_csv_headers, get_indexing_status

export_bp = Blueprint('export', __name__)


@export_bp.route('/api/export')
def export_dataset():
    """Export the active dataset (full or filtered) to CSV, JSON, or Excel."""
    filepath = request.args.get('filepath', '')
    scope = request.args.get('scope', 'full')
    export_format = request.args.get('format', 'csv')

    query_str = request.args.get('query', '')
    columns_raw = request.args.get('columns', '')
    use_regex = request.args.get('use_regex', 'false').lower() == 'true'

    column_order = request.args.get('column_order', '')
    hidden_columns = request.args.get('hidden_columns', '')

    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404

    allowed, filepath = is_path_allowed(filepath)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
    status = get_indexing_status(filepath)

    if status['status'] == 'completed':
        delimiter = status['metadata']['delimiter']
        headers = status['metadata']['headers']
    else:
        delimiter = detect_delimiter(filepath)
        headers = get_csv_headers(filepath, delimiter)

    col_order_list = [c.strip() for c in column_order.split(',') if c.strip()] if column_order else list(headers)
    hidden_cols_set = set([c.strip() for c in hidden_columns.split(',') if c.strip()]) if hidden_columns else set()

    # Map ordered export headers to unique column indices so duplicate header names don't collide
    used_indices = set()
    export_col_indices = []
    export_headers = []
    for h in col_order_list:
        if h in hidden_cols_set:
            continue
        for idx, orig_h in enumerate(headers):
            if orig_h == h and idx not in used_indices:
                used_indices.add(idx)
                export_col_indices.append(idx)
                export_headers.append(orig_h)
                break

    if scope == 'filtered' and not query_str:
        scope = 'full'

    selected_cols = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None
    col_indices = [headers.index(col) for col in selected_cols if col in headers] if selected_cols else None

    def generate_rows():
        if scope == 'full':
            with open(filepath, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f:
                reader = csv.reader(f, delimiter=delimiter)
                next(reader, None)
                for row in reader:
                    yield row
            return

        regex = None
        if use_regex:
            try:
                regex = re.compile(query_str, re.IGNORECASE | re.MULTILINE)
            except re.error as e:
                raise Exception(f"Invalid regex: {str(e)}")

        query_bytes = query_str.lower().encode('utf-8')

        def line_matches_and_extract(line_str):
            if not line_str.strip():
                return None
            if use_regex:
                if col_indices is None and not regex.search(line_str):
                    return None
            elif query_str.lower() not in line_str.lower():
                return None

            try:
                cells = list(csv.reader([line_str], delimiter=delimiter))[0]
            except Exception:
                cells = line_str.split(delimiter)

            if col_indices is not None:
                matched = any(
                    c_idx < len(cells) and (
                        bool(regex.search(cells[c_idx])) if use_regex else (query_str.lower() in cells[c_idx].lower())
                    )
                    for c_idx in col_indices
                )
                return cells if matched else None
            return cells

        with open(filepath, 'rb') as f:
            f.readline()
            chunk_size = 1024 * 1024
            overlap_size = 2048 if use_regex else max(0, len(query_bytes) - 1)
            leftover = b''

            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                full_chunk = leftover + chunk
                lower_chunk = full_chunk.lower()

                if use_regex:
                    match_in_block = True if col_indices is not None else bool(regex.search(full_chunk.decode('utf-8', errors='ignore')))
                else:
                    match_in_block = query_bytes in lower_chunk

                if match_in_block:
                    lines = full_chunk.split(b'\n')
                    leftover = lines[-1]
                    for line in lines[:-1]:
                        cells = line_matches_and_extract(line.decode('utf-8', errors='ignore'))
                        if cells is not None:
                            yield cells
                else:
                    leftover = full_chunk[-overlap_size:] if overlap_size > 0 else b''

            if leftover:
                cells = line_matches_and_extract(leftover.decode('utf-8', errors='ignore'))
                if cells is not None:
                    yield cells

    filename_base = os.path.splitext(os.path.basename(filepath))[0]

    if export_format == 'csv':
        def sse_csv_generator():
            buf = io.StringIO()
            writer = csv.writer(buf, delimiter=delimiter, lineterminator='\n')

            yield '\ufeff'
            writer.writerow(export_headers)
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

            for row in generate_rows():
                while len(row) < len(headers):
                    row.append('')
                filtered_row = [row[i] for i in export_col_indices]
                writer.writerow(filtered_row)
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)

        return Response(
            sse_csv_generator(),
            mimetype='text/csv',
            headers={"Content-disposition": f"attachment; filename={filename_base}_export.csv"}
        )

    if export_format == 'json':
        def sse_json_generator():
            yield '[\n'
            first = True
            for row in generate_rows():
                while len(row) < len(headers):
                    row.append('')
                filtered_row = [row[i] for i in export_col_indices]
                export_dict = dict(zip(export_headers, filtered_row))

                line = json.dumps(export_dict)
                if not first:
                    yield ',\n' + line
                else:
                    yield line
                    first = False
            yield '\n]'

        return Response(
            sse_json_generator(),
            mimetype='application/json',
            headers={"Content-disposition": f"attachment; filename={filename_base}_export.json"}
        )

    if export_format == 'xlsx':
        import openpyxl

        cache_dir = indexer_mod.CACHE_DIR
        temp_filename = f"export_{uuid.uuid4().hex}.xlsx"
        temp_filepath = os.path.join(cache_dir, temp_filename)
        os.makedirs(cache_dir, exist_ok=True)

        try:
            wb = openpyxl.Workbook(write_only=True)
            ws = wb.create_sheet(title="Exported Data")
            ws.append(export_headers)

            row_count = 0
            max_excel_rows = 150000

            for row in generate_rows():
                if row_count >= max_excel_rows:
                    break
                while len(row) < len(headers):
                    row.append('')
                filtered_row = [row[i] for i in export_col_indices]
                ws.append(filtered_row)
                row_count += 1

            wb.save(temp_filepath)

            with open(temp_filepath, 'rb') as f:
                file_data = f.read()

            try:
                os.remove(temp_filepath)
            except Exception:
                pass

            return Response(
                file_data,
                mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-disposition": f"attachment; filename={filename_base}_export.xlsx"}
            )
        except Exception as e:
            if os.path.exists(temp_filepath):
                try:
                    os.remove(temp_filepath)
                except Exception:
                    pass
            return jsonify({'error': f'Failed to generate Excel: {str(e)}'}), 500

    return jsonify({'error': 'Unsupported format'}), 400

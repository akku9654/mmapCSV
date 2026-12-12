import csv
import io
import json
import os
import re
import uuid
from flask import Blueprint, Response, jsonify, request

import utils.indexer as indexer_mod
from services.path_guard import is_path_allowed
from services.reader_cache import reader_cache
from utils.indexer import detect_delimiter, get_csv_headers, get_indexing_status

export_bp = Blueprint('export', __name__)


@export_bp.route('/api/export', methods=['GET', 'POST'])
def export_dataset():
    """Export the active dataset (full, current page, or filtered) to CSV, JSON, or Excel."""
    payload = (request.get_json(silent=True) or {}) if request.method == 'POST' else {}

    def get_param(key, default=''):
        if request.method == 'POST':
            val = payload.get(key, default)
            return default if val is None else val
        return request.args.get(key, default)

    filepath = str(get_param('filepath', ''))
    scope = str(get_param('scope', 'full'))
    export_format = str(get_param('format', 'csv'))

    query_str = str(get_param('query', ''))
    columns_raw = str(get_param('columns', ''))
    raw_regex = get_param('use_regex', False)
    use_regex = raw_regex if isinstance(raw_regex, bool) else str(raw_regex).lower() == 'true'
    page = max(1, int(get_param('page', 1)))
    limit = max(1, int(get_param('limit', 100)))

    column_order = str(get_param('column_order', ''))
    hidden_columns = str(get_param('hidden_columns', ''))

    raw_edits = payload.get('edits', []) if request.method == 'POST' else []
    raw_deleted_rows = payload.get('deleted_rows', []) if request.method == 'POST' else []
    raw_deleted_cols = payload.get('deleted_cols', []) if request.method == 'POST' else []

    edits_dict = {int(e['row_idx']): list(e['cells']) for e in raw_edits}
    deleted_rows_set = set(int(r) for r in raw_deleted_rows)
    deleted_cols_set = set(str(c) for c in raw_deleted_cols)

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
    excluded_cols_set = hidden_cols_set | deleted_cols_set

    # Map ordered export headers to unique column indices so duplicate header names don't collide
    used_indices = set()
    export_col_indices = []
    export_headers = []
    for h in col_order_list:
        if h in excluded_cols_set:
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

    def row_matches_query(row, regex, q_lower):
        target_indices = col_indices if col_indices is not None else range(len(row))
        return any(
            i < len(row) and (bool(regex.search(row[i])) if use_regex else (q_lower in row[i].lower()))
            for i in target_indices
        )

    def generate_rows():
        if scope == 'page':
            start_row = (page - 1) * limit
            reader = reader_cache.get(filepath)
            page_rows = reader.read_rows(start_row, limit)

            regex = None
            if query_str and use_regex:
                try:
                    regex = re.compile(query_str, re.IGNORECASE | re.MULTILINE)
                except re.error as e:
                    raise Exception(f"Invalid regex: {str(e)}")
            q_lower = query_str.lower()

            for offset, row in enumerate(page_rows):
                row_idx = start_row + offset
                if row_idx in deleted_rows_set:
                    continue
                effective_row = edits_dict.get(row_idx, row)
                if not query_str or row_matches_query(effective_row, regex, q_lower):
                    yield effective_row
            return

        if scope == 'full':
            with open(filepath, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f:
                reader = csv.reader(f, delimiter=delimiter)
                next(reader, None)
                for row_idx, row in enumerate(reader):
                    if row_idx in deleted_rows_set:
                        continue
                    yield edits_dict.get(row_idx, row)
            return

        if edits_dict or deleted_rows_set:
            regex = None
            if use_regex:
                try:
                    regex = re.compile(query_str, re.IGNORECASE | re.MULTILINE)
                except re.error as e:
                    raise Exception(f"Invalid regex: {str(e)}")
            q_lower = query_str.lower()
            with open(filepath, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f:
                reader = csv.reader(f, delimiter=delimiter)
                next(reader, None)
                for row_idx, row in enumerate(reader):
                    if row_idx in deleted_rows_set:
                        continue
                    effective_row = edits_dict.get(row_idx, row)
                    if row_matches_query(effective_row, regex, q_lower):
                        yield effective_row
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
        from services.excel_exporter import write_streaming_xlsx

        cache_dir = indexer_mod.CACHE_DIR
        temp_filename = f"export_{uuid.uuid4().hex}.xlsx"
        temp_filepath = os.path.join(cache_dir, temp_filename)
        os.makedirs(cache_dir, exist_ok=True)

        try:
            def filtered_rows_iter():
                for row in generate_rows():
                    while len(row) < len(headers):
                        row.append('')
                    yield [row[i] for i in export_col_indices]

            write_streaming_xlsx(temp_filepath, export_headers, filtered_rows_iter())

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


@export_bp.route('/api/export-multi', methods=['POST'])
def export_multiple_tabs():
    """Export multiple tabs into a single multi-sheet Excel (.xlsx) workbook."""
    from services.excel_exporter import write_multisheet_streaming_xlsx

    payload = request.get_json(silent=True) or {}
    tabs_spec = payload.get('tabs', [])
    if not tabs_spec:
        return jsonify({'error': 'No tabs provided for export'}), 400

    sheets_spec = []
    for tab_cfg in tabs_spec:
        filepath = str(tab_cfg.get('filepath', ''))
        if not filepath or not os.path.exists(filepath):
            return jsonify({'error': f'File not found: {filepath}'}), 404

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

        col_order = str(tab_cfg.get('column_order', ''))
        hidden_cols = str(tab_cfg.get('hidden_columns', ''))
        deleted_cols_set = set(str(c) for c in tab_cfg.get('deleted_cols', []))
        col_order_list = [c.strip() for c in col_order.split(',') if c.strip()] if col_order else list(headers)
        hidden_cols_set = set([c.strip() for c in hidden_cols.split(',') if c.strip()]) if hidden_cols else set()
        excluded_cols_set = hidden_cols_set | deleted_cols_set

        used_indices = set()
        export_col_indices = []
        export_headers = []
        for h in col_order_list:
            if h in excluded_cols_set:
                continue
            for idx, orig_h in enumerate(headers):
                if orig_h == h and idx not in used_indices:
                    used_indices.add(idx)
                    export_col_indices.append(idx)
                    export_headers.append(orig_h)
                    break

        edits_dict = {int(e['row_idx']): list(e['cells']) for e in tab_cfg.get('edits', [])}
        deleted_rows_set = set(int(r) for r in tab_cfg.get('deleted_rows', []))

        def make_rows_iter(fp=filepath, delim=delimiter, hdr_len=len(headers), col_idxs=export_col_indices, edits=edits_dict, del_rows=deleted_rows_set):
            with open(fp, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f:
                reader = csv.reader(f, delimiter=delim)
                next(reader, None)
                for row_idx, row in enumerate(reader):
                    if row_idx in del_rows:
                        continue
                    effective = list(edits.get(row_idx, row))
                    while len(effective) < hdr_len:
                        effective.append('')
                    yield [effective[i] for i in col_idxs]

        raw_name = tab_cfg.get('sheet_name') or os.path.splitext(os.path.basename(filepath))[0]
        sheets_spec.append((raw_name, export_headers, make_rows_iter()))

    cache_dir = indexer_mod.CACHE_DIR
    temp_filename = f"multi_export_{uuid.uuid4().hex}.xlsx"
    temp_filepath = os.path.join(cache_dir, temp_filename)
    os.makedirs(cache_dir, exist_ok=True)

    try:
        write_multisheet_streaming_xlsx(temp_filepath, sheets_spec)
        with open(temp_filepath, 'rb') as f:
            file_data = f.read()
        try:
            os.remove(temp_filepath)
        except Exception:
            pass

        return Response(
            file_data,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-disposition": "attachment; filename=combined_export.xlsx"}
        )
    except Exception as e:
        if os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except Exception:
                pass
        return jsonify({'error': f'Failed to generate multi-sheet Excel: {str(e)}'}), 500

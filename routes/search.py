import csv
import json
import os
import re
import threading
from flask import Blueprint, Response, jsonify, request

from services.path_guard import is_path_allowed
from utils.indexer import detect_delimiter, get_csv_headers, get_indexing_status
from utils.searcher import stream_global_search

search_bp = Blueprint('search', __name__)

# Active global searches (search_id -> cancel_event)
active_searches = {}


@search_bp.route('/api/global-search')
def global_search():
    """SSE endpoint to stream matching rows across files in a folder."""
    folder_path = request.args.get('folder_path', '')
    query = request.args.get('query', '')
    search_id = request.args.get('search_id', '')

    if not folder_path or not query or not search_id:
        return jsonify({'error': 'Missing required query parameters'}), 400

    allowed, folder_path = is_path_allowed(folder_path)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
    cancel_event = threading.Event()
    active_searches[search_id] = cancel_event

    def event_generator():
        try:
            for result in stream_global_search(folder_path, query, cancel_event):
                yield f"data: {json.dumps(result)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"
        finally:
            active_searches.pop(search_id, None)

    return Response(event_generator(), mimetype='text/event-stream')


@search_bp.route('/api/cancel-search', methods=['POST'])
def cancel_search():
    """Cancel an ongoing global search stream."""
    data = request.json or {}
    search_id = data.get('search_id') or request.args.get('search_id')

    if not search_id:
        return jsonify({'error': 'Missing search_id'}), 400

    if search_id in active_searches:
        active_searches[search_id].set()
        return jsonify({'status': 'canceled'})

    return jsonify({'status': 'not_found'})


@search_bp.route('/api/file-search')
def file_search():
    """Search for a query string inside a single file, with optional column and regex filtering."""
    filepath = request.args.get('filepath', '')
    query_str = request.args.get('query', '')
    columns_raw = request.args.get('columns', '')
    limit = int(request.args.get('limit', 500))
    use_regex = request.args.get('use_regex', 'false').lower() == 'true'

    if not filepath or not os.path.exists(filepath) or not query_str:
        return jsonify({'error': 'Missing parameters'}), 400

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

    selected_cols = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None
    col_indices = None
    if selected_cols:
        col_indices = [headers.index(col) for col in selected_cols if col in headers]

    matches = []
    regex = None
    if use_regex:
        try:
            regex = re.compile(query_str, re.IGNORECASE | re.MULTILINE)
        except re.error as e:
            return jsonify({'error': f'Invalid regex pattern: {str(e)}'}), 400

    query_bytes = query_str.lower().encode('utf-8')

    try:
        with open(filepath, 'rb') as f:
            chunk_size = 1024 * 1024
            leftover = b''
            line_num = 0

            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                full_chunk = leftover + chunk
                lower_chunk = full_chunk.lower()

                last_newline = full_chunk.rfind(b'\n')
                if last_newline == -1:
                    leftover = full_chunk
                    continue

                search_limit = last_newline + 1

                if use_regex:
                    completed_lines_str = full_chunk[:search_limit].decode('utf-8', errors='ignore')
                    if col_indices is not None:
                        for offset, line_str in enumerate(completed_lines_str.splitlines()):
                            current_line_idx = line_num + offset
                            if current_line_idx == 0:
                                continue
                            try:
                                cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                            except Exception:
                                cells = line_str.split(delimiter)
                            if any(c_idx < len(cells) and regex.search(cells[c_idx]) for c_idx in col_indices):
                                while len(cells) < len(headers):
                                    cells.append('')
                                matches.append({
                                    'row_idx': current_line_idx - 1,
                                    'line_num': current_line_idx + 1,
                                    'cells': cells
                                })
                                if len(matches) >= limit:
                                    return jsonify({'status': 'success', 'matches': matches})
                    elif regex.search(completed_lines_str):
                        start_char_pos = 0
                        while True:
                            m = regex.search(completed_lines_str, start_char_pos)
                            if not m:
                                break
                            pos = m.start()

                            line_start = completed_lines_str.rfind('\n', 0, pos)
                            line_start = 0 if line_start == -1 else line_start + 1

                            line_end = completed_lines_str.find('\n', pos)
                            if line_end == -1:
                                line_end = len(completed_lines_str)

                            line_str = completed_lines_str[line_start:line_end]
                            newlines_before = completed_lines_str.count('\n', 0, line_start)
                            current_line_idx = line_num + newlines_before

                            if current_line_idx > 0:
                                try:
                                    cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                                except Exception:
                                    cells = line_str.split(delimiter)
                                while len(cells) < len(headers):
                                    cells.append('')
                                matches.append({
                                    'row_idx': current_line_idx - 1,
                                    'line_num': current_line_idx + 1,
                                    'cells': cells
                                })
                                if len(matches) >= limit:
                                    return jsonify({'status': 'success', 'matches': matches})

                            start_char_pos = line_end + 1
                else:
                    if lower_chunk.find(query_bytes, 0, search_limit) != -1:
                        start_pos = 0
                        while True:
                            pos = lower_chunk.find(query_bytes, start_pos, search_limit)
                            if pos == -1:
                                break

                            line_start = full_chunk.rfind(b'\n', 0, pos)
                            line_start = 0 if line_start == -1 else line_start + 1

                            line_end = full_chunk.find(b'\n', pos, search_limit)
                            if line_end == -1:
                                line_end = search_limit

                            line = full_chunk[line_start:line_end]
                            newlines_before = full_chunk.count(b'\n', 0, line_start)
                            current_line_idx = line_num + newlines_before

                            if current_line_idx > 0:
                                line_str = line.decode('utf-8', errors='ignore')
                                try:
                                    cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                                except Exception:
                                    cells = line_str.split(delimiter)

                                match_found = True
                                if col_indices is not None:
                                    match_found = any(
                                        c_idx < len(cells) and query_str.lower() in cells[c_idx].lower()
                                        for c_idx in col_indices
                                    )

                                if match_found:
                                    while len(cells) < len(headers):
                                        cells.append('')
                                    matches.append({
                                        'row_idx': current_line_idx - 1,
                                        'line_num': current_line_idx + 1,
                                        'cells': cells
                                    })
                                    if len(matches) >= limit:
                                        return jsonify({'status': 'success', 'matches': matches})

                            start_pos = line_end + 1

                line_num += full_chunk.count(b'\n', 0, search_limit)
                leftover = full_chunk[search_limit:]

            if leftover:
                line_str = leftover.decode('utf-8', errors='ignore')
                if use_regex:
                    line_match = True if col_indices is not None else bool(regex.search(line_str))
                else:
                    line_match = query_str.lower() in line_str.lower()

                if line_match:
                    current_line_idx = line_num
                    if current_line_idx > 0:
                        try:
                            cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                        except Exception:
                            cells = line_str.split(delimiter)

                        match_found = True
                        if col_indices is not None:
                            if use_regex:
                                match_found = any(c_idx < len(cells) and regex.search(cells[c_idx]) for c_idx in col_indices)
                            else:
                                match_found = any(c_idx < len(cells) and query_str.lower() in cells[c_idx].lower() for c_idx in col_indices)

                        if match_found:
                            while len(cells) < len(headers):
                                cells.append('')
                            matches.append({
                                'row_idx': current_line_idx - 1,
                                'line_num': current_line_idx + 1,
                                'cells': cells
                            })

        return jsonify({'status': 'success', 'matches': matches})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

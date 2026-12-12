import csv
import os
import re
import shutil
from flask import Blueprint, jsonify, request

from services.path_guard import is_path_allowed
from services.reader_cache import reader_cache
from utils.indexer import build_index, detect_delimiter, get_csv_headers, get_indexing_status

edits_bp = Blueprint('edits', __name__)


@edits_bp.route('/api/save-edits', methods=['POST'])
def save_edits():
    """Apply manual cell edits, row deletions, and column deletions to CSV files."""
    data = request.json or {}
    filepath = data.get('filepath', '')
    dest_filepath = data.get('dest_filepath', filepath)
    edits = data.get('edits', [])
    deleted_rows = data.get('deleted_rows', [])
    deleted_cols = data.get('deleted_cols', [])

    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'Invalid filepath'}), 400

    allowed_src, filepath = is_path_allowed(filepath)
    allowed_dst, dest_filepath = is_path_allowed(dest_filepath)
    if not allowed_src or not allowed_dst:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403

    if filepath == dest_filepath and not edits and not deleted_rows and not deleted_cols:
        return jsonify({'status': 'success', 'message': 'No changes to apply'})

    status = get_indexing_status(filepath)
    if status['status'] == 'completed':
        delimiter = status['metadata']['delimiter']
        original_headers = status['metadata']['headers']
    else:
        delimiter = detect_delimiter(filepath)
        original_headers = get_csv_headers(filepath, delimiter)

    deleted_cols_set = set(deleted_cols)
    keep_col_indices = [i for i, h in enumerate(original_headers) if h not in deleted_cols_set]
    new_headers = [original_headers[i] for i in keep_col_indices]

    deleted_rows_set = set(int(r) for r in deleted_rows)
    edits_dict = {int(e['row_idx']): e['cells'] for e in edits}

    reader_cache.evict(filepath, dest_filepath)

    dest_dir = os.path.dirname(dest_filepath)
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
    temp_filepath = dest_filepath + ".edit.tmp"

    try:
        with open(filepath, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f_in, \
             open(temp_filepath, 'w', encoding='utf-8', newline='') as f_out:
            f_in.readline()

            writer = csv.writer(f_out, delimiter=delimiter, lineterminator='\n')
            writer.writerow(new_headers)

            reader = csv.reader(f_in, delimiter=delimiter)
            line_num = 1

            for row in reader:
                row_idx = line_num - 1
                if row_idx in deleted_rows_set:
                    line_num += 1
                    continue

                cells = edits_dict[row_idx] if row_idx in edits_dict else row
                while len(cells) < len(original_headers):
                    cells.append('')

                new_row = [cells[i] for i in keep_col_indices]
                writer.writerow(new_row)
                line_num += 1

        if os.path.exists(dest_filepath):
            os.remove(dest_filepath)
        shutil.move(temp_filepath, dest_filepath)

        build_index(dest_filepath, delimiter, force=True)

        return jsonify({'status': 'success', 'message': 'Changes saved successfully'})
    except Exception as e:
        if os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except Exception:
                pass
        return jsonify({'error': str(e)}), 500


@edits_bp.route('/api/find-replace', methods=['POST'])
def find_replace():
    """Find and replace text in a file or folder-wide, optionally constrained by columns."""
    data = request.json or {}
    scope = data.get('scope', 'file')
    filepath = data.get('filepath', '')
    folder_path = data.get('folder_path', '')
    find_text = data.get('find_text', '')
    replace_text = data.get('replace_text', '')
    columns_raw = data.get('columns', '')
    use_regex = data.get('use_regex', False)

    if not find_text:
        return jsonify({'error': 'Find text cannot be empty'}), 400

    if use_regex:
        try:
            pattern_re = re.compile(find_text, re.IGNORECASE | re.MULTILINE)
        except re.error as e:
            return jsonify({'error': f'Invalid regex pattern: {str(e)}'}), 400
    else:
        pattern_re = re.compile(re.escape(find_text), re.IGNORECASE)

    files_to_process = []
    if scope == 'file':
        if not filepath or not os.path.exists(filepath):
            return jsonify({'error': 'Invalid filepath'}), 400
        allowed, filepath = is_path_allowed(filepath)
        if not allowed:
            return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
        files_to_process.append(filepath)
    else:
        if not folder_path or not os.path.exists(folder_path):
            return jsonify({'error': 'Invalid folder path'}), 400
        allowed, folder_path = is_path_allowed(folder_path)
        if not allowed:
            return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
        for root, dirs, files in os.walk(folder_path):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for file in files:
                if file.lower().endswith('.csv'):
                    files_to_process.append(os.path.join(root, file))

    if not files_to_process:
        return jsonify({'status': 'success', 'files_updated': 0, 'replacements': 0})

    total_replacements = 0
    updated_files = []

    try:
        for file in files_to_process:
            status = get_indexing_status(file)
            if status['status'] == 'completed':
                delimiter = status['metadata']['delimiter']
                headers = status['metadata']['headers']
            else:
                delimiter = detect_delimiter(file)
                headers = get_csv_headers(file, delimiter)

            selected_cols = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None
            col_indices = None
            if selected_cols:
                col_indices = [headers.index(col) for col in selected_cols if col in headers]

            temp_file = file + ".replace.tmp"
            file_modified = False
            file_replacements = 0
            find_lower = find_text.lower()

            reader_cache.evict(file)

            try:
                with open(file, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f_in, \
                     open(temp_file, 'w', encoding='utf-8', newline='') as f_out:
                    header_line = f_in.readline()
                    f_out.write(header_line)

                    writer = csv.writer(f_out, delimiter=delimiter, lineterminator='\n')

                    while True:
                        line = f_in.readline()
                        if not line:
                            break

                        line_has_match = bool(pattern_re.search(line)) if use_regex else (find_lower in line.lower())

                        if line_has_match:
                            try:
                                cells = list(csv.reader([line.rstrip('\r\n')], delimiter=delimiter))[0]
                            except Exception:
                                cells = line.rstrip('\r\n').split(delimiter)

                            row_modified = False
                            for i in range(len(cells)):
                                if col_indices is not None and i not in col_indices:
                                    continue

                                new_val, count = pattern_re.subn(replace_text, cells[i])
                                if count > 0:
                                    cells[i] = new_val
                                    file_replacements += count
                                    row_modified = True

                            if row_modified:
                                writer.writerow(cells)
                                file_modified = True
                            else:
                                f_out.write(line)
                        else:
                            f_out.write(line)
            except Exception as e:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                raise e

            if file_modified:
                shutil.move(temp_file, file)
                build_index(file, delimiter, force=True)
                total_replacements += file_replacements
                display_name = os.path.relpath(file, folder_path).replace('\\', '/') if folder_path else os.path.basename(file)
                updated_files.append(display_name)
            else:
                if os.path.exists(temp_file):
                    os.remove(temp_file)

        return jsonify({
            'status': 'success',
            'files_updated': len(updated_files),
            'updated_filenames': updated_files,
            'replacements_count': total_replacements
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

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
    added_rows = data.get('added_rows', [])
    added_cols = data.get('added_cols', [])
    renamed_cols = data.get('renamed_cols', {})
    column_order = data.get('column_order', None)
    row_order = data.get('row_order', None)

    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'Invalid filepath'}), 400

    allowed_src, filepath = is_path_allowed(filepath)
    allowed_dst, dest_filepath = is_path_allowed(dest_filepath)
    if not allowed_src or not allowed_dst:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403

    if filepath == dest_filepath and not edits and not deleted_rows and not deleted_cols and not added_rows and not added_cols and not renamed_cols and not column_order and not row_order:
        return jsonify({'status': 'success', 'message': 'No changes to apply'})

    status = get_indexing_status(filepath)
    if status['status'] == 'completed':
        delimiter = status['metadata']['delimiter']
        original_headers = status['metadata']['headers']
    else:
        delimiter = detect_delimiter(filepath)
        original_headers = get_csv_headers(filepath, delimiter)

    renamed_cols_dict = {int(k): str(v) for k, v in renamed_cols.items() if str(v).strip()}
    deleted_cols_set = set(deleted_cols)
    orig_len = len(original_headers)

    # Build unified ordered column plan (original + added columns, excluding deleted)
    total_cols = orig_len + len(added_cols)
    if column_order:
        ordered_indices = [int(i) for i in column_order if 0 <= int(i) < total_cols]
        seen = set(ordered_indices)
        for i in range(total_cols):
            if i not in seen:
                ordered_indices.append(i)
    else:
        ordered_indices = list(range(total_cols))

    final_col_plan = []
    new_headers = []
    for idx in ordered_indices:
        if idx < orig_len:
            orig_name = original_headers[idx]
            eff_name = renamed_cols_dict.get(idx, orig_name)
            if orig_name in deleted_cols_set or eff_name in deleted_cols_set:
                continue
            final_col_plan.append(('orig', idx, None))
            new_headers.append(eff_name)
        else:
            ac = added_cols[idx - orig_len]
            c_name = ac.get('name')
            if not c_name or c_name in deleted_cols_set:
                continue
            final_col_plan.append(('added', idx, ac.get('source_col_idx')))
            new_headers.append(c_name)

    deleted_rows_set = set(int(r) for r in deleted_rows)
    edits_dict = {int(e['row_idx']): list(e['cells']) for e in edits}

    reorder_start = int(row_order['start_row']) if (row_order and 'start_row' in row_order and row_order.get('order')) else None
    reorder_list = [int(r) for r in row_order['order']] if reorder_start is not None else []
    reorder_end = (reorder_start + len(reorder_list)) if reorder_start is not None else None
    reorder_buffer = {}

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

            def project_row(cells, is_edited=False):
                while len(cells) < orig_len:
                    cells.append('')
                out_row = []
                for kind, idx, src_idx in final_col_plan:
                    if kind == 'orig':
                        out_row.append(cells[idx])
                    else:
                        if is_edited and idx < len(cells):
                            out_row.append(cells[idx])
                        else:
                            val = cells[src_idx] if (src_idx is not None and 0 <= src_idx < len(cells)) else ''
                            out_row.append(val)
                return out_row

            def format_added_row(raw_entry):
                r_cells = list(raw_entry.get('cells', raw_entry) if isinstance(raw_entry, dict) else raw_entry)
                while len(r_cells) < total_cols:
                    r_cells.append('')
                return [r_cells[idx] for _, idx, _ in final_col_plan]

            inline_added = {}
            trailing_added = []
            for entry in added_rows:
                after_idx = entry.get('after_row_idx') if isinstance(entry, dict) else None
                if after_idx is not None:
                    inline_added.setdefault(int(after_idx), []).append(entry)
                else:
                    trailing_added.append(entry)

            def flush_reordered_window():
                for target_idx in reorder_list:
                    if target_idx in reorder_buffer:
                        writer.writerow(reorder_buffer[target_idx])
                    if target_idx in inline_added:
                        for entry in inline_added[target_idx]:
                            writer.writerow(format_added_row(entry))

            for row in reader:
                row_idx = line_num - 1
                in_reorder_window = reorder_start is not None and reorder_start <= row_idx < reorder_end

                if row_idx not in deleted_rows_set:
                    is_edited = row_idx in edits_dict
                    cells = list(edits_dict[row_idx]) if is_edited else list(row)
                    projected = project_row(cells, is_edited=is_edited)
                    if in_reorder_window:
                        reorder_buffer[row_idx] = projected
                    else:
                        writer.writerow(projected)

                if not in_reorder_window and row_idx in inline_added:
                    for entry in inline_added[row_idx]:
                        writer.writerow(format_added_row(entry))

                if reorder_end is not None and row_idx == reorder_end - 1:
                    flush_reordered_window()
                    reorder_buffer.clear()

                line_num += 1

            if reorder_buffer:
                flush_reordered_window()

            for entry in trailing_added:
                writer.writerow(format_added_row(entry))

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

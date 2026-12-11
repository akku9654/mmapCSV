import os
import time
import json
import string
import threading
import csv
from flask import Flask, render_template, request, jsonify, Response

from utils.indexer import build_index, get_indexing_status, IndexedCSVReader, detect_delimiter, get_csv_headers
from utils.searcher import stream_global_search

app = Flask(__name__)

# LRU Cache for IndexedCSVReader objects to avoid closing/reopening on page changes
class ReaderCache:
    def __init__(self, max_size=5):
        self.readers = {}
        self.lock = threading.Lock()
        self.max_size = max_size
        
    def get(self, filepath):
        with self.lock:
            # Standardize path
            filepath = os.path.abspath(filepath)
            
            # Check if reader is cached
            if filepath in self.readers:
                # Move to end (LRU)
                reader = self.readers.pop(filepath)
                self.readers[filepath] = reader
                return reader
            
            # Create a new reader
            reader = IndexedCSVReader(filepath)
            
            # Evict oldest if cache limit reached
            if len(self.readers) >= self.max_size:
                oldest_path, oldest_reader = next(iter(self.readers.items()))
                try:
                    oldest_reader.close()
                except Exception as e:
                    print(f"Error closing evicted reader: {e}")
                self.readers.pop(oldest_path)
                
            self.readers[filepath] = reader
            return reader
            
    def clear(self):
        with self.lock:
            for reader in self.readers.values():
                try:
                    reader.close()
                except Exception:
                    pass
            self.readers.clear()

reader_cache = ReaderCache()

# Active global searches (search_id -> cancel_event)
active_searches = {}

def get_drives():
    """Retrieve list of system drives (Windows-specific, fallback to / for POSIX)."""
    drives = []
    if os.name == 'nt':
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for letter in string.ascii_uppercase:
            if bitmask & 1:
                drives.append(f"{letter}:\\")
            bitmask >>= 1
    else:
        drives.append('/')
    return drives

@app.route('/')
def index():
    """Render the single-page application dashboard."""
    return render_template('index.html')

@app.route('/api/browse-dir')
def browse_dir():
    """API for local file system directory browsing."""
    path = request.args.get('path', '')
    
    if not path:
        drives = get_drives()
        return jsonify({
            'current_path': '',
            'parent_path': '',
            'directories': [{'name': d, 'path': d} for d in drives],
            'is_root': True
        })
        
    try:
        path = os.path.abspath(path)
        if not os.path.exists(path) or not os.path.isdir(path):
            return jsonify({'error': 'Directory does not exist'}), 400
            
        items = os.listdir(path)
        directories = []
        
        for item in items:
            full_path = os.path.join(path, item)
            try:
                if os.path.isdir(full_path):
                    if item.startswith('.'):
                        continue
                    directories.append({
                        'name': item,
                        'path': full_path
                    })
            except (PermissionError, FileNotFoundError):
                continue # Skip directories without access permissions
                
        directories.sort(key=lambda x: x['name'].lower())
        
        parent_path = os.path.dirname(path)
        if parent_path == path: # Drive root boundary (e.g. C:\)
            parent_path = ''
            
        return jsonify({
            'current_path': path,
            'parent_path': parent_path,
            'directories': directories,
            'is_root': False
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/select-folder')
def select_folder():
    """List CSV files and their index statuses inside a selected folder recursively."""
    folder_path = request.args.get('path', '')
    if not folder_path or not os.path.exists(folder_path):
        return jsonify({'error': 'Invalid folder path'}), 400
        
    try:
        folder_path = os.path.abspath(folder_path)
        csv_files = []
        
        for root, dirs, files in os.walk(folder_path):
            # Ignore hidden folders
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            
            for file in files:
                if file.lower().endswith('.csv'):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, folder_path)
                    rel_path_display = rel_path.replace('\\', '/')
                    
                    stat = os.stat(full_path)
                    status = get_indexing_status(full_path)
                    metadata = status.get('metadata', {})
                    
                    csv_files.append({
                        'filename': rel_path_display,
                        'filepath': full_path,
                        'size_bytes': stat.st_size,
                        'modified_time': stat.st_mtime,
                        'indexing_status': status['status'],
                        'indexing_progress': status['progress'],
                        'rows_count': status.get('rows_count', None),
                        'delimiter': metadata.get('delimiter', None) if metadata else None,
                        'headers_count': len(metadata.get('headers', [])) if metadata else None
                    })
                
        # Sort files alphabetically by relative filename path
        csv_files.sort(key=lambda x: x['filename'].lower())
        
        return jsonify({
            'folder_path': folder_path,
            'files': csv_files
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/trigger-index', methods=['POST'])
def trigger_index():
    """Trigger background offset indexing for a CSV file."""
    data = request.json or {}
    filepath = data.get('filepath')
    delimiter = data.get('delimiter', None)
    
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404
        
    filepath = os.path.abspath(filepath)
    status = get_indexing_status(filepath)
    
    if status['status'] == 'indexing':
        return jsonify({'status': 'indexing', 'progress': status['progress']})
        
    # Start background indexing thread
    t = threading.Thread(target=build_index, args=(filepath, delimiter, True), daemon=True)
    t.start()
    
    # Tiny pause to let the thread register its status
    time.sleep(0.05)
    return jsonify({'status': 'started'})

@app.route('/api/indexing-status')
def index_status():
    """Fetch index building progress of a file."""
    filepath = request.args.get('filepath', '')
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404
        
    filepath = os.path.abspath(filepath)
    return jsonify(get_indexing_status(filepath))

@app.route('/api/file-preview')
def file_preview():
    """Retrieve metadata and a page of CSV data."""
    filepath = request.args.get('filepath', '')
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 100))
    
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404
        
    filepath = os.path.abspath(filepath)
    status = get_indexing_status(filepath)
    
    if status['status'] != 'completed':
        # If not started, evaluate size and trigger
        if status['status'] in ['not_started', 'failed']:
            file_size = os.path.getsize(filepath)
            # If tiny file (< 5MB), index synchronously for immediate preview
            if file_size < 5 * 1024 * 1024:
                try:
                    build_index(filepath)
                    status = get_indexing_status(filepath)
                except Exception as e:
                    return jsonify({'error': f'Failed to index: {str(e)}'}), 500
            else:
                # Trigger asynchronously
                threading.Thread(target=build_index, args=(filepath,), daemon=True).start()
                time.sleep(0.05)
                return jsonify({
                    'status': 'indexing',
                    'progress': 0,
                    'rows_indexed': 0
                })
        else: # 'indexing'
            return jsonify({
                'status': 'indexing',
                'progress': status['progress'],
                'rows_indexed': status.get('rows_indexed', 0)
            })
            
    # File is indexed, fetch requested rows
    try:
        reader = reader_cache.get(filepath)
        start_row = (page - 1) * limit
        rows = reader.read_rows(start_row, limit)
        
        return jsonify({
            'status': 'success',
            'metadata': reader.metadata,
            'page': page,
            'limit': limit,
            'total_rows': reader.rows_count,
            'headers': reader.headers,
            'rows': rows
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/global-search')
def global_search():
    """SSE endpoint to stream matching rows across files in a folder."""
    folder_path = request.args.get('folder_path', '')
    query = request.args.get('query', '')
    search_id = request.args.get('search_id', '')
    
    if not folder_path or not query or not search_id:
        return jsonify({'error': 'Missing required query parameters'}), 400
        
    folder_path = os.path.abspath(folder_path)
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

@app.route('/api/cancel-search', methods=['POST'])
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

@app.route('/api/update-delimiter', methods=['POST'])
def update_delimiter():
    """Allows manual override of a file's delimiter (will force re-index)."""
    data = request.json or {}
    filepath = data.get('filepath')
    delimiter = data.get('delimiter')
    
    if not filepath or not os.path.exists(filepath) or not delimiter:
        return jsonify({'error': 'Invalid parameters'}), 400
        
    filepath = os.path.abspath(filepath)
    
    # Evict from reader cache to ensure it reloads with the new settings
    with reader_cache.lock:
        if filepath in reader_cache.readers:
            try:
                reader_cache.readers[filepath].close()
            except Exception:
                pass
            reader_cache.readers.pop(filepath)
            
    # Trigger re-indexing
    t = threading.Thread(target=build_index, args=(filepath, delimiter, True), daemon=True)
    t.start()
    
    time.sleep(0.05)
    return jsonify({'status': 'reindexing'})

@app.route('/api/cache-info')
def cache_info():
    """Retrieve size and file count of the on-disk index cache directory."""
    from utils.indexer import CACHE_DIR
    total_size = 0
    file_count = 0
    if os.path.exists(CACHE_DIR):
        for root, dirs, files in os.walk(CACHE_DIR):
            for file in files:
                fp = os.path.join(root, file)
                try:
                    total_size += os.path.getsize(fp)
                    file_count += 1
                except Exception:
                    pass
    return jsonify({
        'size_bytes': total_size,
        'file_count': file_count
    })

@app.route('/api/clear-cache', methods=['POST'])
def clear_cache():
    """Delete all files in the on-disk cache directory and clear in-memory caches."""
    from utils.indexer import CACHE_DIR, indexing_progress, indexing_lock
    
    # 1. Clear memory reader cache
    reader_cache.clear()
    
    # 2. Clear indexing progress
    with indexing_lock:
        indexing_progress.clear()
    
    # 3. Delete files from CACHE_DIR
    files_deleted = 0
    if os.path.exists(CACHE_DIR):
        for root, dirs, files in os.walk(CACHE_DIR):
            for file in files:
                fp = os.path.join(root, file)
                try:
                    os.remove(fp)
                    files_deleted += 1
                except Exception as e:
                    print(f"Error removing cached file {fp}: {e}")
                    
    return jsonify({
        'status': 'success',
        'files_deleted': files_deleted
    })


@app.route('/api/file-search')
def file_search():
    """Search for a query string inside a single file, option to filter by columns."""
    filepath = request.args.get('filepath', '')
    query_str = request.args.get('query', '')
    columns_raw = request.args.get('columns', '') # comma separated column names
    limit = int(request.args.get('limit', 500))
    use_regex = request.args.get('use_regex', 'false').lower() == 'true'
    
    if not filepath or not os.path.exists(filepath) or not query_str:
        return jsonify({'error': 'Missing parameters'}), 400
        
    filepath = os.path.abspath(filepath)
    status = get_indexing_status(filepath)
    
    delimiter = ','
    if status['status'] == 'completed':
        delimiter = status['metadata']['delimiter']
        headers = status['metadata']['headers']
    else:
        delimiter = detect_delimiter(filepath)
        headers = get_csv_headers(filepath, delimiter)
        
    selected_cols = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None
    
    # Map selected columns to indices
    col_indices = None
    if selected_cols:
        col_indices = []
        for col in selected_cols:
            if col in headers:
                col_indices.append(headers.index(col))
                
    matches = []
    
    # Compile regex if enabled
    if use_regex:
        import re
        try:
            regex = re.compile(query_str, re.IGNORECASE | re.MULTILINE)
        except re.error as e:
            return jsonify({'error': f'Invalid regex pattern: {str(e)}'}), 400
            
    query_bytes = query_str.lower().encode('utf-8')
    
    try:
        with open(filepath, 'rb') as f:
            chunk_size = 1024 * 1024 # 1MB chunks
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
                        # Column-scoped regex (e.g. ^Bob$) must test individual cells, not the raw CSV line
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
                            if line_start == -1:
                                line_start = 0
                            else:
                                line_start += 1
                                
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
                            if line_start == -1:
                                line_start = 0
                            else:
                                line_start += 1
                                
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
                                    
                                match_found = False
                                if col_indices is not None:
                                    for c_idx in col_indices:
                                        if c_idx < len(cells):
                                            cell_val = cells[c_idx]
                                            if query_str.lower() in cell_val.lower():
                                                match_found = True
                                                break
                                else:
                                    match_found = True
                                    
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
                
            # Process final leftover line
            if leftover:
                line_str = leftover.decode('utf-8', errors='ignore')
                line_match = False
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
                            
                        match_found = False
                        if col_indices is not None:
                            for c_idx in col_indices:
                                if c_idx < len(cells):
                                    cell_val = cells[c_idx]
                                    if use_regex:
                                        cell_match = bool(regex.search(cell_val))
                                    else:
                                        cell_match = query_str.lower() in cell_val.lower()
                                    if cell_match:
                                        match_found = True
                                        break
                        else:
                            match_found = True
                            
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

@app.route('/api/save-edits', methods=['POST'])
def save_edits():
    """Apply manual edits to CSV rows."""
    data = request.json or {}
    filepath = data.get('filepath', '')
    dest_filepath = data.get('dest_filepath', filepath)
    edits = data.get('edits', [])
    deleted_rows = data.get('deleted_rows', [])
    deleted_cols = data.get('deleted_cols', [])
    
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'Invalid filepath'}), 400
        
    filepath = os.path.abspath(filepath)
    dest_filepath = os.path.abspath(dest_filepath)
    
    if filepath == dest_filepath and not edits and not deleted_rows and not deleted_cols:
        return jsonify({'status': 'success', 'message': 'No changes to apply'})
        
    # Get delimiter from indexing status to handle overrides correctly
    status = get_indexing_status(filepath)
    delimiter = ','
    if status['status'] == 'completed':
        delimiter = status['metadata']['delimiter']
        original_headers = status['metadata']['headers']
    else:
        delimiter = detect_delimiter(filepath)
        original_headers = get_csv_headers(filepath, delimiter)
    
    # Map column deletions to keep correct indices
    deleted_cols_set = set(deleted_cols)
    keep_col_indices = [i for i, h in enumerate(original_headers) if h not in deleted_cols_set]
    new_headers = [original_headers[i] for i in keep_col_indices]
    
    deleted_rows_set = set(int(r) for r in deleted_rows)
    edits_dict = {int(e['row_idx']): e['cells'] for e in edits}
    
    # Evict both source and destination from reader cache to ensure they reload correctly
    with reader_cache.lock:
        for path in [filepath, dest_filepath]:
            if path in reader_cache.readers:
                try:
                    reader_cache.readers[path].close()
                except Exception:
                    pass
                reader_cache.readers.pop(path, None)
                
    dest_dir = os.path.dirname(dest_filepath)
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
    temp_filepath = dest_filepath + ".edit.tmp"
    import shutil
    
    try:
        with open(filepath, 'r', encoding='utf-8-sig', errors='ignore', newline='') as f_in, \
             open(temp_filepath, 'w', encoding='utf-8', newline='') as f_out:
            
            # Read first line of original file to skip its original headers
            f_in.readline()
            
            writer = csv.writer(f_out, delimiter=delimiter, lineterminator='\n')
            writer.writerow(new_headers)
            
            reader = csv.reader(f_in, delimiter=delimiter)
            line_num = 1
            
            for row in reader:
                row_idx = line_num - 1 # 0-indexed data row
                if row_idx in deleted_rows_set:
                    line_num += 1
                    continue
                    
                if row_idx in edits_dict:
                    cells = edits_dict[row_idx]
                else:
                    cells = row
                    
                while len(cells) < len(original_headers):
                    cells.append('')
                    
                new_row = [cells[i] for i in keep_col_indices]
                writer.writerow(new_row)
                line_num += 1
                
        if os.path.exists(dest_filepath):
            os.remove(dest_filepath)
        shutil.move(temp_filepath, dest_filepath)
        
        # Force re-indexing of destination file
        build_index(dest_filepath, delimiter, force=True)
        
        return jsonify({'status': 'success', 'message': 'Changes saved successfully'})
    except Exception as e:
        if os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except Exception:
                pass
        return jsonify({'error': str(e)}), 500


@app.route('/api/find-replace', methods=['POST'])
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
        
    # Compile regex if enabled
    if use_regex:
        import re
        try:
            regex = re.compile(find_text, re.IGNORECASE | re.MULTILINE)
        except re.error as e:
            return jsonify({'error': f'Invalid regex pattern: {str(e)}'}), 400
            
    files_to_process = []
    if scope == 'file':
        if not filepath or not os.path.exists(filepath):
            return jsonify({'error': 'Invalid filepath'}), 400
        files_to_process.append(os.path.abspath(filepath))
    else:
        if not folder_path or not os.path.exists(folder_path):
            return jsonify({'error': 'Invalid folder path'}), 400
        folder_path = os.path.abspath(folder_path)
        for root, dirs, files in os.walk(folder_path):
            # Ignore hidden folders
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for file in files:
                if file.lower().endswith('.csv'):
                    files_to_process.append(os.path.join(root, file))
                
    if not files_to_process:
        return jsonify({'status': 'success', 'files_updated': 0, 'replacements': 0})
        
    import shutil
    total_replacements = 0
    updated_files = []
    
    try:
        for file in files_to_process:
            # Get delimiter from indexing status to handle overrides correctly
            status = get_indexing_status(file)
            delimiter = ','
            if status['status'] == 'completed':
                delimiter = status['metadata']['delimiter']
                headers = status['metadata']['headers']
            else:
                delimiter = detect_delimiter(file)
                headers = get_csv_headers(file, delimiter)
            
            # Map columns to indices
            selected_cols = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None
            col_indices = None
            if selected_cols:
                col_indices = []
                for col in selected_cols:
                    if col in headers:
                        col_indices.append(headers.index(col))
                        
            temp_file = file + ".replace.tmp"
            file_modified = False
            file_replacements = 0
            
            find_lower = find_text.lower()
            
            # Evict from reader cache to avoid stale reads
            with reader_cache.lock:
                if file in reader_cache.readers:
                    try:
                        reader_cache.readers[file].close()
                    except Exception:
                        pass
                    reader_cache.readers.pop(file)
            
            try:
                with open(file, 'r', encoding='utf-8', errors='ignore', newline='') as f_in, \
                     open(temp_file, 'w', encoding='utf-8', newline='') as f_out:
                    # Write header line
                    header_line = f_in.readline()
                    f_out.write(header_line)
                    
                    writer = csv.writer(f_out, delimiter=delimiter, lineterminator='\n')
                    line_num = 1
                    
                    while True:
                        line = f_in.readline()
                        if not line:
                            break
                            
                        # Check if term is in line using fast text check
                        if use_regex:
                            line_has_match = bool(regex.search(line))
                        else:
                            line_has_match = find_lower in line.lower()
                            
                        if line_has_match:
                            # Parse line
                            try:
                                cells = list(csv.reader([line.rstrip('\r\n')], delimiter=delimiter))[0]
                            except Exception:
                                cells = line.rstrip('\r\n').split(delimiter)
                                
                            row_modified = False
                            
                            # Replace in cells
                            for i in range(len(cells)):
                                # If column filter is active, check index
                                if col_indices is not None and i not in col_indices:
                                    continue
                                    
                                val = cells[i]
                                if use_regex:
                                    new_val, count = regex.subn(replace_text, val)
                                else:
                                    import re
                                    pattern = re.escape(find_text)
                                    new_val, count = re.subn(pattern, replace_text, val, flags=re.IGNORECASE)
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
                            
                        line_num += 1
            except Exception as e:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                raise e
                
            if file_modified:
                shutil.move(temp_file, file)
                # Re-index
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

@app.route('/api/export')
def export_dataset():
    """Export the active dataset (full or filtered) to CSV, JSON, or Excel."""
    filepath = request.args.get('filepath', '')
    scope = request.args.get('scope', 'full') # 'full' or 'filtered'
    export_format = request.args.get('format', 'csv') # 'csv', 'json', 'xlsx'
    
    # Search parameters (if scope == 'filtered')
    query_str = request.args.get('query', '')
    columns_raw = request.args.get('columns', '')
    use_regex = request.args.get('use_regex', 'false').lower() == 'true'
    
    # Ordering & Visibility
    column_order = request.args.get('column_order', '')
    hidden_columns = request.args.get('hidden_columns', '')
    
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404
        
    filepath = os.path.abspath(filepath)
    status = get_indexing_status(filepath)
    
    delimiter = ','
    if status['status'] == 'completed':
        delimiter = status['metadata']['delimiter']
        headers = status['metadata']['headers']
    else:
        delimiter = detect_delimiter(filepath)
        headers = get_csv_headers(filepath, delimiter)
        
    col_order_list = [c.strip() for c in column_order.split(',') if c.strip()] if column_order else headers
    hidden_cols_set = set([c.strip() for c in hidden_columns.split(',') if c.strip()]) if hidden_columns else set()
    export_headers = [h for h in col_order_list if h not in hidden_cols_set and h in headers]
    
    # Fallback to full if scope is filtered but search query is blank
    if scope == 'filtered' and not query_str:
        scope = 'full'
        
    # Selected search columns mapping
    selected_cols = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None
    col_indices = None
    if selected_cols:
        col_indices = [headers.index(col) for col in selected_cols if col in headers]
        
    # Helper to generate rows from CSV (returns list of cells)
    def generate_rows():
        if scope == 'full':
            with open(filepath, 'r', encoding='utf-8', errors='ignore', newline='') as f:
                reader = csv.reader(f, delimiter=delimiter)
                next(reader, None) # skip header row
                for row in reader:
                    yield row
        else:
            # Search mode
            if use_regex:
                import re
                try:
                    regex = re.compile(query_str, re.IGNORECASE | re.MULTILINE)
                except re.error as e:
                    raise Exception(f"Invalid regex: {str(e)}")
            
            query_bytes = query_str.lower().encode('utf-8')
            
            with open(filepath, 'rb') as f:
                f.readline() # skip header line
                
                chunk_size = 1024 * 1024
                overlap_size = 2048 if use_regex else len(query_bytes) - 1
                leftover = b''
                
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    full_chunk = leftover + chunk
                    lower_chunk = full_chunk.lower()
                    
                    if use_regex:
                        chunk_str = full_chunk.decode('utf-8', errors='ignore')
                        match_in_block = bool(regex.search(chunk_str))
                    else:
                        match_in_block = query_bytes in lower_chunk
                        
                    if match_in_block:
                        lines = full_chunk.split(b'\n')
                        leftover = lines[-1]
                        lines = lines[:-1]
                        
                        for line in lines:
                            line_str = line.decode('utf-8', errors='ignore')
                            if not line_str.strip():
                                continue
                            
                            if use_regex:
                                line_match = bool(regex.search(line_str))
                            else:
                                line_match = query_str.lower() in line_str.lower()
                                
                            if line_match:
                                try:
                                    cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                                except Exception:
                                    cells = line_str.split(delimiter)
                                    
                                match_found = False
                                if col_indices is not None:
                                    for c_idx in col_indices:
                                        if c_idx < len(cells):
                                            cell_val = cells[c_idx]
                                            if use_regex:
                                                cell_match = bool(regex.search(cell_val))
                                            else:
                                                cell_match = query_str.lower() in cell_val.lower()
                                            if cell_match:
                                                match_found = True
                                                break
                                else:
                                    match_found = True
                                    
                                if match_found:
                                    yield cells
                    else:
                        if overlap_size > 0:
                            leftover = full_chunk[-overlap_size:]
                        else:
                            leftover = b''
                            
                if leftover:
                    line_str = leftover.decode('utf-8', errors='ignore')
                    if line_str.strip():
                        if use_regex:
                            final_match = bool(regex.search(line_str))
                        else:
                            final_match = query_str.lower() in line_str.lower()
                            
                        if final_match:
                            try:
                                cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                            except Exception:
                                cells = line_str.split(delimiter)
                            match_found = False
                            if col_indices is not None:
                                for c_idx in col_indices:
                                    if c_idx < len(cells):
                                        cell_val = cells[c_idx]
                                        if use_regex:
                                            cell_match = bool(regex.search(cell_val))
                                        else:
                                            cell_match = query_str.lower() in cell_val.lower()
                                        if cell_match:
                                            match_found = True
                                            break
                            else:
                                match_found = True
                            if match_found:
                                yield cells

    # Format-specific responses
    filename_base = os.path.splitext(os.path.basename(filepath))[0]
    
    if export_format == 'csv':
        def sse_csv_generator():
            import io
            buf = io.StringIO()
            writer = csv.writer(buf, delimiter=delimiter, lineterminator='\n')
            
            # Excel friendly UTF-8 BOM
            yield '\ufeff'
            
            writer.writerow(export_headers)
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)
            
            for row in generate_rows():
                while len(row) < len(headers):
                    row.append('')
                row_dict = dict(zip(headers, row))
                filtered_row = [row_dict.get(h, '') for h in export_headers]
                writer.writerow(filtered_row)
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)
                
        return Response(
            sse_csv_generator(),
            mimetype='text/csv',
            headers={"Content-disposition": f"attachment; filename={filename_base}_export.csv"}
        )
        
    elif export_format == 'json':
        def sse_json_generator():
            yield '[\n'
            first = True
            for row in generate_rows():
                while len(row) < len(headers):
                    row.append('')
                row_dict = dict(zip(headers, row))
                filtered_row = [row_dict.get(h, '') for h in export_headers]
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
        
    elif export_format == 'xlsx':
        import openpyxl
        import uuid
        from utils.indexer import CACHE_DIR
        
        temp_filename = f"export_{uuid.uuid4().hex}.xlsx"
        temp_filepath = os.path.join(CACHE_DIR, temp_filename)
        os.makedirs(CACHE_DIR, exist_ok=True)
        
        try:
            wb = openpyxl.Workbook(write_only=True)
            ws = wb.create_sheet(title="Exported Data")
            ws.append(export_headers)
            
            row_count = 0
            max_excel_rows = 150000 # safeguard limit
            
            for row in generate_rows():
                if row_count >= max_excel_rows:
                    break
                while len(row) < len(headers):
                    row.append('')
                row_dict = dict(zip(headers, row))
                filtered_row = [row_dict.get(h, '') for h in export_headers]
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
            
    else:
        return jsonify({'error': 'Unsupported format'}), 400

@app.route('/api/shutdown', methods=['POST'])
def shutdown():
    """Shut down the Flask server process gracefully."""
    def kill_process():
        time.sleep(0.5) # Allow response to return to client
        import os
        os._exit(0)
    threading.Thread(target=kill_process, daemon=True).start()
    return jsonify({'status': 'success', 'message': 'Server is shutting down...'})

if __name__ == '__main__':
    # Start on port 5000 (enable debug reloader only when FLASK_DEBUG=1)
    debug_mode = os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true')
    app.run(host='127.0.0.1', port=5000, debug=debug_mode)

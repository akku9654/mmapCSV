import os
import string
import threading
import time
from flask import Blueprint, jsonify, render_template, request

from services.path_guard import is_path_allowed
from services.reader_cache import reader_cache
from utils.indexer import (
    CACHE_DIR,
    build_index,
    get_indexing_status,
    indexing_lock,
    indexing_progress,
)

files_bp = Blueprint('files', __name__)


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


@files_bp.route('/')
def index():
    """Render the single-page application dashboard."""
    return render_template('index.html')


@files_bp.route('/api/browse-dir')
def browse_dir():
    """API for local file system directory browsing."""
    path = request.args.get('path', '')

    if not path:
        root_env = os.environ.get('MMAPCSV_ROOT', '').strip()
        if root_env and os.path.isdir(root_env):
            path = os.path.abspath(root_env)
        else:
            drives = get_drives()
            return jsonify({
                'current_path': '',
                'parent_path': '',
                'directories': [{'name': d, 'path': d} for d in drives],
                'is_root': True
            })

    try:
        allowed, path = is_path_allowed(path)
        if not allowed:
            return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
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
                continue

        directories.sort(key=lambda x: x['name'].lower())

        parent_path = os.path.dirname(path)
        if parent_path == path:
            parent_path = ''

        return jsonify({
            'current_path': path,
            'parent_path': parent_path,
            'directories': directories,
            'is_root': False
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@files_bp.route('/api/select-folder')
def select_folder():
    """List CSV files and their index statuses inside a selected folder recursively."""
    folder_path = request.args.get('path', '')
    include_excel = request.args.get('include_excel', 'false').lower() == 'true'
    if not folder_path or not os.path.exists(folder_path):
        return jsonify({'error': 'Invalid folder path'}), 400

    allowed, folder_path = is_path_allowed(folder_path)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403

    try:
        csv_files = []

        for root, dirs, files in os.walk(folder_path):
            dirs[:] = [d for d in dirs if not d.startswith('.')]

            for file in files:
                lower_name = file.lower()
                if lower_name.endswith('.csv'):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, folder_path)
                    rel_path_display = rel_path.replace('\\', '/')

                    stat = os.stat(full_path)
                    status = get_indexing_status(full_path)
                    metadata = status.get('metadata', {})

                    csv_files.append({
                        'filename': rel_path_display,
                        'filepath': full_path,
                        'is_excel': False,
                        'size_bytes': stat.st_size,
                        'modified_time': stat.st_mtime,
                        'indexing_status': status['status'],
                        'indexing_progress': status['progress'],
                        'rows_count': status.get('rows_count', None),
                        'delimiter': metadata.get('delimiter', None) if metadata else None,
                        'headers_count': len(metadata.get('headers', [])) if metadata else None
                    })
                elif include_excel and lower_name.endswith(('.xlsx', '.xls')) and not file.startswith('~$'):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, folder_path)
                    rel_path_display = rel_path.replace('\\', '/')
                    stat = os.stat(full_path)

                    csv_files.append({
                        'filename': rel_path_display,
                        'filepath': full_path,
                        'is_excel': True,
                        'size_bytes': stat.st_size,
                        'modified_time': stat.st_mtime,
                        'indexing_status': 'excel',
                        'indexing_progress': 100,
                        'rows_count': None,
                        'delimiter': ',',
                        'headers_count': None
                    })

        csv_files.sort(key=lambda x: x['filename'].lower())

        return jsonify({
            'folder_path': folder_path,
            'files': csv_files
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@files_bp.route('/api/open-excel', methods=['POST'])
def open_excel():
    """Convert an Excel workbook (.xlsx/.xls) to cached CSV sheets and return their paths."""
    from services.excel_reader import convert_excel_to_cached_csvs

    data = request.json or {}
    filepath = data.get('filepath', '')
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404

    allowed, filepath = is_path_allowed(filepath)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403

    try:
        sheets = convert_excel_to_cached_csvs(filepath)
        return jsonify({'status': 'success', 'sheets': sheets})
    except Exception as e:
        return jsonify({'error': f'Failed to open Excel file: {str(e)}'}), 500


@files_bp.route('/api/trigger-index', methods=['POST'])
def trigger_index():
    """Trigger background offset indexing for a CSV file."""
    data = request.json or {}
    filepath = data.get('filepath')
    delimiter = data.get('delimiter', None)

    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404

    allowed, filepath = is_path_allowed(filepath)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
    status = get_indexing_status(filepath)

    if status['status'] == 'indexing':
        return jsonify({'status': 'indexing', 'progress': status['progress']})

    t = threading.Thread(target=build_index, args=(filepath, delimiter, True), daemon=True)
    t.start()

    time.sleep(0.05)
    return jsonify({'status': 'started'})


@files_bp.route('/api/indexing-status')
def index_status():
    """Fetch index building progress of a file."""
    filepath = request.args.get('filepath', '')
    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404

    allowed, filepath = is_path_allowed(filepath)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
    return jsonify(get_indexing_status(filepath))


@files_bp.route('/api/file-preview')
def file_preview():
    """Retrieve metadata and a page of CSV data."""
    filepath = request.args.get('filepath', '')
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 100))

    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'File not found'}), 404

    allowed, filepath = is_path_allowed(filepath)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
    status = get_indexing_status(filepath)

    if status['status'] != 'completed':
        if status['status'] in ['not_started', 'failed']:
            file_size = os.path.getsize(filepath)
            if file_size < 5 * 1024 * 1024:
                try:
                    build_index(filepath)
                    status = get_indexing_status(filepath)
                except Exception as e:
                    return jsonify({'error': f'Failed to index: {str(e)}'}), 500
            else:
                threading.Thread(target=build_index, args=(filepath,), daemon=True).start()
                time.sleep(0.05)
                return jsonify({
                    'status': 'indexing',
                    'progress': 0,
                    'rows_indexed': 0
                })
        else:
            return jsonify({
                'status': 'indexing',
                'progress': status['progress'],
                'rows_indexed': status.get('rows_indexed', 0)
            })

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


@files_bp.route('/api/update-delimiter', methods=['POST'])
def update_delimiter():
    """Allow manual override of a file's delimiter (forces re-index)."""
    data = request.json or {}
    filepath = data.get('filepath')
    delimiter = data.get('delimiter')

    if not filepath or not os.path.exists(filepath) or not delimiter:
        return jsonify({'error': 'Invalid parameters'}), 400

    allowed, filepath = is_path_allowed(filepath)
    if not allowed:
        return jsonify({'error': 'Access denied outside MMAPCSV_ROOT'}), 403
    reader_cache.evict(filepath)

    t = threading.Thread(target=build_index, args=(filepath, delimiter, True), daemon=True)
    t.start()

    time.sleep(0.05)
    return jsonify({'status': 'reindexing'})


@files_bp.route('/api/cache-info')
def cache_info():
    """Retrieve size and file count of the on-disk index cache directory."""
    import utils.indexer as indexer_mod

    cache_dir = indexer_mod.CACHE_DIR
    total_size = 0
    file_count = 0
    if os.path.exists(cache_dir):
        for root, dirs, files in os.walk(cache_dir):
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


@files_bp.route('/api/clear-cache', methods=['POST'])
def clear_cache():
    """Delete all files in the on-disk cache directory and clear in-memory caches."""
    import utils.indexer as indexer_mod

    reader_cache.clear()
    with indexing_lock:
        indexing_progress.clear()

    cache_dir = indexer_mod.CACHE_DIR
    files_deleted = 0
    if os.path.exists(cache_dir):
        for root, dirs, files in os.walk(cache_dir):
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


@files_bp.route('/api/shutdown', methods=['POST'])
def shutdown():
    """Shut down the Flask server process gracefully."""
    def kill_process():
        time.sleep(0.5)
        os._exit(0)

    threading.Thread(target=kill_process, daemon=True).start()
    return jsonify({'status': 'success', 'message': 'Server is shutting down...'})

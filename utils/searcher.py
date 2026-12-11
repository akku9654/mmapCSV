import os
import csv
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from .indexer import detect_delimiter, get_indexing_status

def search_file_worker(filepath, rel_path, query_str, delimiter, q, cancel_event, max_matches=100):
    """Worker function to search a single file and put matches into the queue using high-performance C-level seeks."""
    query_bytes = query_str.lower().encode('utf-8')
    matches_count = 0
    filename = rel_path
    
    try:
        with open(filepath, 'rb') as f:
            chunk_size = 1024 * 1024 # 1MB chunks
            leftover = b''
            line_num = 0
            
            while not cancel_event.is_set():
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                    
                full_chunk = leftover + chunk
                lower_chunk = full_chunk.lower()
                
                # Find the last newline in this chunk to define completed lines boundary
                last_newline = full_chunk.rfind(b'\n')
                if last_newline == -1:
                    # No newline, entire block is a single partial line
                    leftover = full_chunk
                    continue
                
                search_limit = last_newline + 1
                
                # Check if query is in the completed lines part
                if lower_chunk.find(query_bytes, 0, search_limit) != -1:
                    # Find and yield all matches in this chunk
                    start_pos = 0
                    while not cancel_event.is_set():
                        pos = lower_chunk.find(query_bytes, start_pos, search_limit)
                        if pos == -1:
                            break
                            
                        # Locate line boundaries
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
                        
                        if current_line_idx > 0: # Skip header row
                            line_str = line.decode('utf-8', errors='ignore')
                            try:
                                cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                            except Exception:
                                cells = line_str.split(delimiter)
                                
                            q.put({
                                'type': 'match',
                                'data': {
                                    'filename': filename,
                                    'filepath': filepath,
                                    'row_idx': current_line_idx - 1,
                                    'line_num': current_line_idx + 1,
                                    'cells': cells
                                }
                            })
                            matches_count += 1
                            if matches_count >= max_matches:
                                return
                                
                        start_pos = line_end + 1
                
                # Update line_num and leftover for the next iteration
                line_num += full_chunk.count(b'\n', 0, search_limit)
                leftover = full_chunk[search_limit:]
                
            # Handle final leftover line if search was not canceled
            if not cancel_event.is_set() and leftover and query_bytes in leftover.lower():
                current_line_idx = line_num
                if current_line_idx > 0:
                    line_str = leftover.decode('utf-8', errors='ignore')
                    try:
                        cells = list(csv.reader([line_str], delimiter=delimiter))[0]
                    except Exception:
                        cells = line_str.split(delimiter)
                    q.put({
                        'type': 'match',
                        'data': {
                            'filename': filename,
                            'filepath': filepath,
                            'row_idx': current_line_idx - 1,
                            'line_num': current_line_idx + 1,
                            'cells': cells
                        }
                    })
                    
    except Exception as e:
        q.put({
            'type': 'error',
            'filename': filename,
            'error': str(e)
        })

def stream_global_search(folder_path, query_str, cancel_event, max_matches_per_file=100):
    """
    Search all CSV files in a folder in parallel.
    Streams results by yielding dict objects.
    """
    # Find all CSV files in the folder recursively
    csv_files = []
    try:
        for root, dirs, files in os.walk(folder_path):
            # Ignore hidden folders
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for file in files:
                if file.lower().endswith('.csv'):
                    csv_files.append(os.path.join(root, file))
    except Exception as e:
        yield {'type': 'error', 'error': f"Failed to list folder contents: {str(e)}"}
        return
        
    if not csv_files:
        yield {'type': 'status', 'message': "No CSV files found in the folder."}
        return
        
    q = queue.Queue()
    num_files = len(csv_files)
    
    # Use ThreadPoolExecutor to run searches in parallel.
    # Limit workers to avoid disk thrashing and GIL congestion.
    max_workers = min(os.cpu_count() or 2, num_files, 4)
    
    yield {
        'type': 'status', 
        'message': f"Searching {num_files} files with {max_workers} parallel workers...",
        'total_files': num_files
    }
    
    # Start the threads inside a thread pool on a background daemon thread
    def run_all_searches():
        try:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = []
                for filepath in csv_files:
                    # Check if we have indexed delimiter, else detect on the fly
                    status = get_indexing_status(filepath)
                    delimiter = ','
                    if status['status'] == 'completed':
                        delimiter = status['metadata']['delimiter']
                    else:
                        delimiter = detect_delimiter(filepath)
                        
                    rel_path = os.path.relpath(filepath, folder_path).replace('\\', '/')
                    futures.append(
                        executor.submit(
                            search_file_worker,
                            filepath, rel_path, query_str, delimiter, q, cancel_event, max_matches_per_file
                        )
                    )
                
                # Wait for all tasks to finish
                for fut in futures:
                    try:
                        fut.result()
                    except Exception:
                        pass
        except Exception as e:
            q.put({'type': 'error', 'error': f"Search pool error: {str(e)}"})
        finally:
            # Put finished sentinel in queue
            q.put(None)

    threading.Thread(target=run_all_searches, daemon=True).start()
    
    # Read from queue and yield to Flask SSE
    while True:
        try:
            # Short timeout to periodically check if cancel_event is set from main thread
            item = q.get(timeout=0.1)
            if item is None:
                break
            yield item
        except queue.Empty:
            if cancel_event.is_set():
                break
            continue
            
    yield {'type': 'status', 'message': "Search completed or stopped."}


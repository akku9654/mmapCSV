import os
import csv
import mmap
import struct
import array
import hashlib
import json
import time
import threading

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.csv_cache')

# Global dict to track background indexing progress
indexing_progress = {}
indexing_lock = threading.Lock()

def get_file_hash(filepath):
    """Generate a unique hash for a file path and its size to use as cache filename."""
    stat = os.stat(filepath)
    key = f"{filepath}_{stat.st_mtime}_{stat.st_size}"
    return hashlib.md5(key.encode('utf-8')).hexdigest()

def detect_delimiter(filepath):
    """Detect the CSV delimiter by checking frequencies and variance of separator characters."""
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            sample = f.read(1024 * 100) # Read first 100KB
    except Exception:
        with open(filepath, 'rb') as f:
            sample = f.read(1024 * 100).decode('utf-8', errors='ignore')
            
    if not sample:
        return ','
        
    candidates = [',', '|', ';', '\t']
    
    # Try Python's built-in CSV sniffer first
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=candidates)
        if dialect.delimiter in candidates:
            return dialect.delimiter
    except Exception:
        pass
        
    # Fallback: Count average occurrences and variance across first 30 lines
    lines = [line for line in sample.splitlines()[:30] if line.strip()]
    if len(lines) < 2:
        # If single line, pick the candidate with highest count
        counts = {c: sample.count(c) for c in candidates}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ','
        
    scores = {}
    for c in candidates:
        counts = [line.count(c) for line in lines]
        avg = sum(counts) / len(counts)
        if avg == 0:
            continue
        # Variance calculation
        variance = sum((x - avg) ** 2 for x in counts) / len(counts)
        # Score favors higher average density and low variance (consistent layout)
        scores[c] = avg / (1.0 + variance)
        
    if scores:
        return max(scores, key=scores.get)
    return ','

def get_csv_headers(filepath, delimiter):
    """Get the headers (first row) of the CSV file."""
    try:
        with open(filepath, 'r', encoding='utf-8-sig', errors='ignore') as f:
            # Read first line
            first_line = f.readline()
            if not first_line:
                return []
            reader = csv.reader([first_line.strip()], delimiter=delimiter)
            headers = next(reader)
            # Clean header names (strip spaces, resolve empty columns)
            headers = [h.strip() if h.strip() else f"Column_{i+1}" for i, h in enumerate(headers)]
            return headers
    except Exception as e:
        print(f"Error reading headers: {e}")
        return []

def get_indexing_status(filepath):
    """Retrieve indexing status for a file."""
    file_hash = get_file_hash(filepath)
    with indexing_lock:
        if file_hash in indexing_progress:
            return dict(indexing_progress[file_hash])
    
    # Check if index already exists in cache
    meta_path = os.path.join(CACHE_DIR, f"{file_hash}.json")
    idx_path = os.path.join(CACHE_DIR, f"{file_hash}.idx")
    if os.path.exists(meta_path) and os.path.exists(idx_path):
        try:
            with open(meta_path, 'r') as f:
                metadata = json.load(f)
            return {
                'status': 'completed',
                'progress': 100,
                'rows_count': metadata['rows_count'],
                'metadata': metadata
            }
        except Exception:
            pass
            
    return {'status': 'not_started', 'progress': 0}

def build_index(filepath, delimiter=None, force=False):
    """
    Build a binary offset index of the CSV file.
    Saves the start byte of each row into a binary file (.idx) containing uint64 values.
    Saves metadata (headers, file size, delimiter) to a JSON file.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    file_hash = get_file_hash(filepath)
    
    meta_path = os.path.join(CACHE_DIR, f"{file_hash}.json")
    idx_path = os.path.join(CACHE_DIR, f"{file_hash}.idx")
    
    # If already indexed, return cached metadata
    if not force and os.path.exists(meta_path) and os.path.exists(idx_path):
        try:
            with open(meta_path, 'r') as f:
                return json.load(f)
        except Exception:
            pass
            
    # Set status
    with indexing_lock:
        indexing_progress[file_hash] = {
            'status': 'indexing',
            'progress': 0,
            'rows_indexed': 0,
            'start_time': time.time()
        }
    
    try:
        file_size = os.path.getsize(filepath)
        if not delimiter:
            delimiter = detect_delimiter(filepath)
            
        headers = get_csv_headers(filepath, delimiter)
        
        # Read file in binary mode and find offset of newlines
        offsets = array.array('Q') # 'Q' is unsigned 64-bit integer
        
        # Row 0 (header) starts at byte 0.
        # But we actually skip the header when fetching rows.
        # So page 1, row 0 on screen is row 1 of the file (starts at byte offset of line 2).
        # We will record offsets of all lines (including the header).
        offsets.append(0)
        
        chunk_size = 1024 * 1024 * 8 # 8MB chunks for very fast reading
        bytes_read = 0
        last_progress_update = 0
        
        with open(filepath, 'rb') as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                    
                start = 0
                while True:
                    pos = chunk.find(b'\n', start)
                    if pos == -1:
                        break
                    offsets.append(bytes_read + pos + 1)
                    start = pos + 1
                    
                bytes_read += len(chunk)
                
                # Throttle progress updates to UI
                pct = int((bytes_read / file_size) * 100) if file_size > 0 else 100
                if pct - last_progress_update >= 2 or bytes_read == file_size:
                    current_rows = len(offsets) - 2 if (len(offsets) > 0 and offsets[-1] == file_size) else len(offsets) - 1
                    with indexing_lock:
                        if file_hash in indexing_progress:
                            indexing_progress[file_hash]['progress'] = pct
                            indexing_progress[file_hash]['rows_indexed'] = max(0, current_rows)
                    last_progress_update = pct
                    
        # Write binary offsets
        with open(idx_path, 'wb') as idx_f:
            offsets.tofile(idx_f)
            
        # Total rows (excluding headers, and excluding trailing empty line if it ends with newline)
        if len(offsets) > 0 and offsets[-1] == file_size:
            total_rows = len(offsets) - 2
        else:
            total_rows = len(offsets) - 1
            
        if total_rows < 0:
            total_rows = 0
            
        metadata = {
            'filepath': filepath,
            'filename': os.path.basename(filepath),
            'file_size': file_size,
            'rows_count': total_rows,
            'headers': headers,
            'delimiter': delimiter,
            'idx_path': idx_path,
            'indexed_at': time.time()
        }
        
        with open(meta_path, 'w') as meta_f:
            json.dump(metadata, meta_f)
            
        with indexing_lock:
            indexing_progress[file_hash] = {
                'status': 'completed',
                'progress': 100,
                'rows_count': total_rows,
                'metadata': metadata
            }
        
        return metadata
        
    except Exception as e:
        with indexing_lock:
            indexing_progress[file_hash] = {
                'status': 'failed',
                'progress': 0,
                'error': str(e)
            }
        raise e

class IndexedCSVReader:
    """Uses mmap and pre-built line offsets to fetch any page of CSV rows in O(1) memory."""
    def __init__(self, filepath):
        self.filepath = filepath
        self.file_hash = get_file_hash(filepath)
        self.meta_path = os.path.join(CACHE_DIR, f"{self.file_hash}.json")
        self.idx_path = os.path.join(CACHE_DIR, f"{self.file_hash}.idx")
        
        if not os.path.exists(self.meta_path) or not os.path.exists(self.idx_path) or os.path.getsize(self.idx_path) == 0:
            # Index it synchronously if missing or corrupted/empty
            self.metadata = build_index(filepath, force=True)
        else:
            with open(self.meta_path, 'r') as f:
                self.metadata = json.load(f)
                
        self.delimiter = self.metadata['delimiter']
        self.headers = self.metadata['headers']
        self.rows_count = self.metadata['rows_count']
        self._lock = threading.Lock()
        self._closed = False
        
        # Mmap the index file (guaranteed non-empty because build_index writes at least 1 uint64 offset)
        self.idx_file = open(self.idx_path, 'rb')
        self.idx_fd = self.idx_file.fileno()
        self.idx_mmap = mmap.mmap(self.idx_fd, 0, access=mmap.ACCESS_READ)
        
        # Open CSV file handle in binary mode
        self.csv_file = open(self.filepath, 'rb')
        self.csv_size = os.path.getsize(filepath)

    def get_row_offset(self, line_num):
        """Get the byte offset of a specific line number (0-indexed, where 0 is header)."""
        total_lines = len(self.idx_mmap) // 8
        if line_num < 0 or line_num >= total_lines:
            return None
        # Unpack the 64-bit integer at line_num * 8
        return struct.unpack_from('<Q', self.idx_mmap, line_num * 8)[0]

    def read_rows(self, start_row, limit=100):
        """
        Read a batch of rows starting from start_row (0-indexed, where row 0 is the first data row).
        Returns a list of parsed row lists.
        """
        if start_row < 0 or start_row >= self.rows_count:
            return []
            
        with self._lock:
            if self._closed:
                return []
            # File line number: data row 0 is line number 1 (line 0 is headers)
            start_line = start_row + 1
            end_line = min(start_line + limit, self.rows_count + 1)
            
            start_offset = self.get_row_offset(start_line)
            if start_offset is None:
                return []
                
            end_offset = self.get_row_offset(end_line)
            if end_offset is None:
                end_offset = self.csv_size # Fallback to EOF
                
            # Read the raw block of bytes in binary mode
            self.csv_file.seek(start_offset)
            raw_bytes = self.csv_file.read(end_offset - start_offset)
        
        # Decode bytes block to string
        raw_data = raw_bytes.decode('utf-8', errors='ignore')
        
        # Splitlines keeps things consistent even if file has mixed newline endings
        lines = raw_data.splitlines()
        
        rows = []
        # Parse each line using standard csv.reader
        # (This is faster and more robust than parsing the entire block at once if it has multiple lines)
        reader = csv.reader(lines, delimiter=self.delimiter)
        for r in reader:
            rows.append(r)
            
        return rows

    def close(self):
        with self._lock:
            self._closed = True
            try:
                self.idx_mmap.close()
                self.idx_file.close()
                self.csv_file.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

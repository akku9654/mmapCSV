import os
import threading

from utils.indexer import IndexedCSVReader


class ReaderCache:
    """Thread-safe LRU cache for IndexedCSVReader instances."""

    def __init__(self, max_size=5):
        self.readers = {}
        self.lock = threading.Lock()
        self.max_size = max_size

    def get(self, filepath):
        with self.lock:
            filepath = os.path.abspath(filepath)

            if filepath in self.readers:
                reader = self.readers.pop(filepath)
                self.readers[filepath] = reader
                return reader

            reader = IndexedCSVReader(filepath)

            if len(self.readers) >= self.max_size:
                oldest_path, oldest_reader = next(iter(self.readers.items()))
                try:
                    oldest_reader.close()
                except Exception as e:
                    print(f"Error closing evicted reader: {e}")
                self.readers.pop(oldest_path)

            self.readers[filepath] = reader
            return reader

    def evict(self, *filepaths):
        """Close and remove one or more filepaths from the cache."""
        with self.lock:
            for path in filepaths:
                if not path:
                    continue
                abs_path = os.path.abspath(path)
                reader = self.readers.pop(abs_path, None)
                if reader is not None:
                    try:
                        reader.close()
                    except Exception:
                        pass

    def clear(self):
        with self.lock:
            for reader in self.readers.values():
                try:
                    reader.close()
                except Exception:
                    pass
            self.readers.clear()


reader_cache = ReaderCache()

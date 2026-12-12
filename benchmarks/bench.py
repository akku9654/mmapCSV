"""
Reproducible performance benchmark for mmapCSV.
Generates a 1,000,000-row CSV in a temporary directory, compiles the binary
.idx offset table, measures O(1) mmap page seek latency, and cleans up.
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import utils.indexer as indexer


def main(num_rows=1_000_000):
    tmp_dir = tempfile.mkdtemp(prefix="mmapcsv_bench_")
    orig_cache = indexer.CACHE_DIR
    indexer.CACHE_DIR = os.path.join(tmp_dir, ".cache")

    try:
        csv_path = os.path.join(tmp_dir, "bench_1m.csv")
        print(f"Generating {num_rows:,}-row CSV...")
        t_gen = time.perf_counter()
        with open(csv_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("id,tag,score,status,payload\n")
            batch = []
            for i in range(1, num_rows + 1):
                batch.append(f"ROW-{i},alpha,{i % 10000},active,value_{i}_data\n")
                if len(batch) >= 10_000:
                    f.writelines(batch)
                    batch.clear()
            if batch:
                f.writelines(batch)
        size_mb = os.path.getsize(csv_path) / (1024 * 1024)
        print(f"Generated {size_mb:.2f} MB in {time.perf_counter() - t_gen:.2f}s")

        t0 = time.perf_counter()
        meta = indexer.build_index(csv_path, delimiter=",")
        t_idx = time.perf_counter() - t0
        print(f"Indexed {meta['rows_count']:,} rows in {t_idx:.3f}s")

        with indexer.IndexedCSVReader(csv_path) as reader:
            for label, start in [("First page (row 0)", 0), ("Middle page", num_rows // 2), ("Last page", num_rows - 100)]:
                t_s = time.perf_counter()
                rows = reader.read_rows(start, 100)
                dt_ms = (time.perf_counter() - t_s) * 1000
                print(f"  {label:22s}: {len(rows)} rows in {dt_ms:.3f} ms")
    finally:
        indexer.CACHE_DIR = orig_cache
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()

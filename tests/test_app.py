import json
import os
import shutil
import tempfile
import threading
import unittest

import app as flask_app
import utils.indexer as indexer
from utils.searcher import stream_global_search


class MmapCSVTestCase(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.cache_dir = tempfile.mkdtemp()
        self.orig_cache_dir = indexer.CACHE_DIR
        indexer.CACHE_DIR = self.cache_dir
        flask_app.reader_cache.clear()
        with indexer.indexing_lock:
            indexer.indexing_progress.clear()

        self.client = flask_app.app.test_client()

        # Sample comma CSV with UTF-8 BOM
        self.comma_csv = os.path.join(self.test_dir, 'users.csv')
        with open(self.comma_csv, 'w', encoding='utf-8-sig', newline='\n') as f:
            f.write('id,name,role\n')
            f.write('1,Alice,Engineer\n')
            f.write('2,Bob,Designer\n')
            f.write('3,Charlie,Manager\n')

        # Sample pipe CSV
        self.pipe_csv = os.path.join(self.test_dir, 'items.csv')
        with open(self.pipe_csv, 'w', encoding='utf-8', newline='\n') as f:
            f.write('sku|title|price\n')
            f.write('A1|Widget|10\n')
            f.write('B2|Gadget|25\n')

    def tearDown(self):
        flask_app.reader_cache.clear()
        with indexer.indexing_lock:
            indexer.indexing_progress.clear()
        indexer.CACHE_DIR = self.orig_cache_dir
        shutil.rmtree(self.test_dir, ignore_errors=True)
        shutil.rmtree(self.cache_dir, ignore_errors=True)

    def test_detect_delimiter_and_bom_stripped_headers(self):
        self.assertEqual(indexer.detect_delimiter(self.comma_csv), ',')
        self.assertEqual(indexer.detect_delimiter(self.pipe_csv), '|')
        headers = indexer.get_csv_headers(self.comma_csv, ',')
        self.assertEqual(headers, ['id', 'name', 'role'])

    def test_build_index_and_mmap_read_rows(self):
        meta = indexer.build_index(self.comma_csv)
        self.assertEqual(meta['rows_count'], 3)
        self.assertEqual(meta['headers'], ['id', 'name', 'role'])

        with indexer.IndexedCSVReader(self.comma_csv) as reader:
            self.assertEqual(reader.read_rows(0, 2), [['1', 'Alice', 'Engineer'], ['2', 'Bob', 'Designer']])
            self.assertEqual(reader.read_rows(2, 5), [['3', 'Charlie', 'Manager']])
            self.assertEqual(reader.read_rows(10, 5), [])

    def test_empty_idx_recovers_safely(self):
        meta = indexer.build_index(self.comma_csv)
        with open(meta['idx_path'], 'wb') as f:
            f.write(b'')

        with indexer.IndexedCSVReader(self.comma_csv) as reader:
            self.assertEqual(reader.read_rows(0, 1), [['1', 'Alice', 'Engineer']])

    def test_stream_global_search(self):
        cancel_event = threading.Event()
        events = list(stream_global_search(self.test_dir, 'Gadget', cancel_event))
        matches = [e['data'] for e in events if e.get('type') == 'match']
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]['filename'], 'items.csv')
        self.assertEqual(matches[0]['cells'], ['B2', 'Gadget', '25'])

    def test_flask_endpoints_preview_edit_replace_export(self):
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)

        res = self.client.get(f'/api/select-folder?path={self.test_dir}')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.get_json()['files']), 2)

        res = self.client.get(f'/api/file-preview?filepath={self.comma_csv}&page=1&limit=2')
        self.assertEqual(res.status_code, 200)
        payload = res.get_json()
        self.assertEqual(payload['total_rows'], 3)
        self.assertEqual(len(payload['rows']), 2)

        # File search (plain & regex)
        res = self.client.get(f'/api/file-search?filepath={self.comma_csv}&query=Designer&columns=role')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.get_json()['matches']), 1)

        res = self.client.get(f'/api/file-search?filepath={self.comma_csv}&query=^Bob$&columns=name&use_regex=true')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.get_json()['matches']), 1)

        # Save edits: modify row 0, delete row 1, delete column 'role'
        res = self.client.post('/api/save-edits', json={
            'filepath': self.comma_csv,
            'dest_filepath': self.comma_csv,
            'edits': [{'row_idx': 0, 'cells': ['1', 'Alicia', 'Engineer']}],
            'deleted_rows': [1],
            'deleted_cols': ['role'],
        })
        self.assertEqual(res.status_code, 200)

        res = self.client.get(f'/api/file-preview?filepath={self.comma_csv}&page=1&limit=10')
        payload = res.get_json()
        self.assertEqual(payload['headers'], ['id', 'name'])
        self.assertEqual(payload['rows'], [['1', 'Alicia'], ['3', 'Charlie']])

        # Find & replace
        res = self.client.post('/api/find-replace', json={
            'scope': 'file',
            'filepath': self.comma_csv,
            'folder_path': self.test_dir,
            'find_text': 'Alicia',
            'replace_text': 'Alice',
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['replacements_count'], 1)

        # Export CSV, JSON, XLSX
        for fmt in ('csv', 'json', 'xlsx'):
            res = self.client.get(f'/api/export?filepath={self.comma_csv}&format={fmt}&scope=full')
            self.assertEqual(res.status_code, 200)
            self.assertGreater(len(res.data), 0)
            if fmt == 'json':
                parsed = json.loads(res.data.decode('utf-8'))
                self.assertEqual(parsed[0]['name'], 'Alice')

    def test_mmapcsv_root_confinement(self):
        outside_dir = tempfile.mkdtemp()
        try:
            os.environ['MMAPCSV_ROOT'] = self.test_dir
            res_ok = self.client.get(f'/api/select-folder?path={self.test_dir}')
            self.assertEqual(res_ok.status_code, 200)

            res_blocked = self.client.get(f'/api/select-folder?path={outside_dir}')
            self.assertEqual(res_blocked.status_code, 403)
        finally:
            os.environ.pop('MMAPCSV_ROOT', None)
            shutil.rmtree(outside_dir, ignore_errors=True)

    def test_export_preserves_duplicate_column_headers(self):
        dup_csv = os.path.join(self.test_dir, 'dup_headers.csv')
        with open(dup_csv, 'w', encoding='utf-8', newline='\n') as f:
            f.write('val,other,val\n')
            f.write('first,mid,second\n')

        res = self.client.get(f'/api/export?filepath={dup_csv}&format=csv&scope=full')
        self.assertEqual(res.status_code, 200)
        lines = res.data.decode('utf-8-sig').strip().splitlines()
        self.assertEqual(lines[0], 'val,other,val')
        self.assertEqual(lines[1], 'first,mid,second')


if __name__ == '__main__':
    unittest.main()

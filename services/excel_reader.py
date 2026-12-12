"""
Converts .xlsx / .xls workbooks into cached CSV files so mmapCSV can index,
search, paginate, and export Excel sheets with its constant-memory engine.
Uses python-calamine (Rust) when available, falling back to openpyxl / pandas.
"""
import csv
import json
import os
import re

import utils.indexer as indexer_mod
from utils.indexer import get_file_hash


def _clean_cell(val):
    if val is None:
        return ""
    if isinstance(val, float):
        if val != val:  # NaN
            return ""
        if val.is_integer():
            return int(val)
    return val


def _safe_sheet_filename(sheet_name):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", sheet_name).strip()
    return cleaned or "Sheet"


def convert_excel_to_cached_csvs(excel_path):
    """
    Convert all sheets of excel_path into cached CSVs under CACHE_DIR/excel_imports/<hash>/.
    Returns a list of dicts: [{'sheet_name': str, 'csv_path': str, 'display_name': str}, ...].
    """
    excel_path = os.path.abspath(excel_path)
    file_hash = get_file_hash(excel_path)
    out_dir = os.path.join(indexer_mod.CACHE_DIR, "excel_imports", file_hash)
    manifest_path = os.path.join(out_dir, "manifest.json")

    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached and all(os.path.exists(item["csv_path"]) for item in cached):
                return cached
        except Exception:
            pass

    os.makedirs(out_dir, exist_ok=True)
    base_name = os.path.splitext(os.path.basename(excel_path))[0]
    sheets_meta = []

    # 1. Try fast Rust-based Calamine reader first
    try:
        from python_calamine import CalamineWorkbook
        wb = CalamineWorkbook.from_object(excel_path)
        sheet_names = wb.sheet_names
        for s_name in sheet_names:
            sheet = wb.get_sheet_by_name(s_name)
            safe_s = _safe_sheet_filename(s_name)
            csv_filename = f"{base_name}__{safe_s}.csv" if len(sheet_names) > 1 else f"{base_name}.csv"
            csv_path = os.path.join(out_dir, csv_filename)
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f, lineterminator="\n")
                for row in sheet.to_python():
                    writer.writerow([_clean_cell(c) for c in row])
            display_name = f"{os.path.basename(excel_path)} [{s_name}]" if len(sheet_names) > 1 else os.path.basename(excel_path)
            sheets_meta.append({"sheet_name": s_name, "csv_path": csv_path, "display_name": display_name})
    except Exception:
        sheets_meta = []

    # 2. Fallback to openpyxl (streaming read_only) for .xlsx / .xlsm
    if not sheets_meta and excel_path.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(excel_path, read_only=True, data_only=True)
        try:
            sheet_names = wb.sheetnames
            for s_name in sheet_names:
                ws = wb[s_name]
                safe_s = _safe_sheet_filename(s_name)
                csv_filename = f"{base_name}__{safe_s}.csv" if len(sheet_names) > 1 else f"{base_name}.csv"
                csv_path = os.path.join(out_dir, csv_filename)
                with open(csv_path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f, lineterminator="\n")
                    for row in ws.iter_rows(values_only=True):
                        writer.writerow([_clean_cell(c) for c in row])
                display_name = f"{os.path.basename(excel_path)} [{s_name}]" if len(sheet_names) > 1 else os.path.basename(excel_path)
                sheets_meta.append({"sheet_name": s_name, "csv_path": csv_path, "display_name": display_name})
        finally:
            wb.close()

    # 3. Fallback to pandas for legacy .xls
    if not sheets_meta:
        import pandas as pd
        xls = pd.ExcelFile(excel_path)
        sheet_names = xls.sheet_names
        for s_name in sheet_names:
            df = pd.read_excel(excel_path, sheet_name=s_name)
            safe_s = _safe_sheet_filename(s_name)
            csv_filename = f"{base_name}__{safe_s}.csv" if len(sheet_names) > 1 else f"{base_name}.csv"
            csv_path = os.path.join(out_dir, csv_filename)
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(df.columns.tolist())
                for row in df.itertuples(index=False):
                    writer.writerow([_clean_cell(c) for c in row])
            display_name = f"{os.path.basename(excel_path)} [{s_name}]" if len(sheet_names) > 1 else os.path.basename(excel_path)
            sheets_meta.append({"sheet_name": s_name, "csv_path": csv_path, "display_name": display_name})

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(sheets_meta, f)

    return sheets_meta

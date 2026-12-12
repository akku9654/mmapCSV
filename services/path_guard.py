import os


def is_path_allowed(target_path):
    """
    If MMAPCSV_ROOT is configured, ensure target_path resolves inside that root.
    Returns (allowed: bool, resolved_path: str).
    """
    resolved = os.path.abspath(target_path)
    root = os.environ.get('MMAPCSV_ROOT', '').strip()
    if not root:
        return True, resolved

    root_abs = os.path.abspath(root)
    try:
        if os.path.commonpath([root_abs, resolved]) == root_abs:
            return True, resolved
        # Allow cached Excel-to-CSV imports derived from files inside MMAPCSV_ROOT
        import utils.indexer as indexer_mod
        excel_cache = os.path.abspath(os.path.join(indexer_mod.CACHE_DIR, "excel_imports"))
        if os.path.commonpath([excel_cache, resolved]) == excel_cache:
            return True, resolved
        return False, resolved
    except ValueError:
        return False, resolved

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
        common = os.path.commonpath([root_abs, resolved])
        return common == root_abs, resolved
    except ValueError:
        return False, resolved

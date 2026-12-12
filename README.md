# mmapCSV (High-Performance & Memory-Efficient)

[![CI](https://github.com/akku9654/mmapCSV/actions/workflows/ci.yml/badge.svg)](https://github.com/akku9654/mmapCSV/actions/workflows/ci.yml)

A lightweight, extremely fast desktop-grade single-page web application (SPA) for browsing, indexing, searching, and editing massive CSV files containing millions of rows. 

Built with **Python Flask** on the backend and **Vanilla JS & CSS** on the frontend, this app is engineered to run on consumer hardware with a constant, tiny memory footprint regardless of file size.

![Application Logo](csv_viewer_icon.png)

---

## 📸 Screenshots & Demo

![mmapCSV Demo](docs/screenshots/demo.gif)

### Dark Mode (1,000,000-row CSV)
![mmapCSV Dark Mode](docs/screenshots/dark-mode.png)

### Light Mode
![mmapCSV Light Mode](docs/screenshots/light-mode.png)

### Global Folder Search (SSE Streaming)
![mmapCSV Global Search](docs/screenshots/global-search.png)

### Scoped Find & Replace
![mmapCSV Find & Replace](docs/screenshots/find-replace.png)

---

## 🚀 The Problem & The Solution

**The Problem:** Traditional spreadsheet applications (Excel, Google Sheets) or basic web readers load entire CSV datasets into system memory (RAM). When dealing with large CSV files (e.g., 50MB to 5GB+), this leads to high memory utilization, browser freezing, lag, and crashes.

**The Solution:** This app compiles a lightweight binary index (`.idx` file containing byte offset locations) on the first load of a CSV. It then uses **Memory-Mapping (`mmap`)** to seek and parse only the specific range of bytes required for the requested page.

### 📈 Performance Benchmarks

#### Tier 1: Standard Dataset (1,000,000 rows | ~50MB)
*   **Indexing Speed:** **~0.52 seconds** (one-time index compilation).
*   **Page Seek & Render Latency:** **< 0.35 milliseconds** (constant time $O(1)$ seeking).
*   **Memory Footprint:** Flat at **~30 MB** (does not scale with file size).
*   **Folder-Wide Search:** Scans **1,000,000+ rows** across files in **~0.46 seconds**.

#### Tier 2: Extreme Scaling (20,000,000 rows | 755 columns | 3.0GB)
*   **Memory Footprint:** Flat at **~30 MB** (constant RAM usage; completely bypasses memory limits of Excel or Pandas).
*   **Page Seek Latency:** **< 1.0 millisecond** (instantaneous page loading using memory-mapped offsets).
*   **UI Grid Performance:** Silky smooth navigation and scroll speed enabled by **Dynamic Page Scaling** (capping wide datasets to 15 rows to limit DOM cells).
*   **Data Exporting:** Support for streaming 3GB datasets chunk-by-chunk to CSV/JSON without server RAM spikes.

---

## 🌟 Key Features

### 1. High-Performance Core Engine
*   **Offset Indexer:** Scans CSV files to build a compact binary index of row start positions.
*   **$O(1)$ Memory Page Seeking:** Uses memory-mapped file handles (`mmap`) to instantly seek to any row index without loading preceding rows.
*   **Folder-Wide Global Search:** Streams matching rows from multiple CSV files in a folder simultaneously using **Server-Sent Events (SSE)**.
*   **Automatic Delimiter Detection:** Dynamically detects delimiters (commas, pipes, semicolons, tabs) based on frequency variance, with manual UI overrides.

### 2. Premium User Interface & Customizations
*   **Draggable Columns & Rows:** Reorder columns and rows via native Drag-and-Drop (saveable to disk), with sticky vertical and horizontal headers.
*   **Column Visibility Toggle:** Show or hide columns dynamically through a checkable dropdown.
*   **Wide Dataset Auto-Scaling:** Automatically adjusts page limits (down to 15 rows) for wide CSVs (e.g., 700+ columns) to avoid browser rendering lag.
*   **Column Search Filters:** Quick search filters inside dropdowns for effortlessly managing hundreds of columns.
*   **Light & Dark Themes + Full Screen:** One-click Light/Dark theme toggle (`localStorage` persisted), Full Screen view, and a collapsible Engine & Cache sidebar footer.
*   **Keyboard Shortcuts:** `Ctrl+F` / `Cmd+F` to focus the active tab or global search bar, and `Esc` to close open modals.

### 3. Inline Editing, Excel Interoperability & Flexible Exports
*   **Full Grid Editing:** Edit cells and rename column headers inline; **Add, Duplicate, Delete, and Reorder** rows and columns (with inline placement) and review changes in a side-by-side **Diff Preview Modal** before **Save (Overwrite)** or **Save As**.
*   **Scoped Search & Replace:** Search via plain text or **Regular Expressions (Regex)**, and run bulk Find-and-Replace scoped to specific columns, files, or folder-wide.
*   **Optional Excel Import (`+ Excel`):** Toggle `+ Excel` in the sidebar to open `.xlsx`/`.xls` workbooks (1 tab per sheet via cached CSV conversion).
*   **Streaming Multi-Sheet & Multi-Tab Exports:** Export **Full File**, **Visible Rows (Current Page)**, or **Filtered Search Results** (with optional **unsaved edits & deletions**) to CSV, JSON, or **streaming OpenXML `.xlsx`** (auto-splitting at `1,048,000` rows/sheet), or combine **multiple open tabs into a single multi-sheet `.xlsx` workbook**.

### 4. Seamless Silent Desktop Integration
*   **Silent Launcher (`run_csv_viewer.vbs`)**: Launches the Flask backend silently in the background and opens the default browser without opening any console windows.
*   **Graceful Termination**: A red **"Shutdown Server"** button in the sidebar footer allows shutting down the background Python process programmatically.

---

## 🛠️ Architecture & Tech Stack

```mermaid
graph TD
    Client[Web Browser SPA] <-->|JSON / SSE Stream| Server[Flask API Server]
    Server <-->|mmap Offset Seeker| Indexer[utils.indexer]
    Indexer <-->|Reads/Writes| LocalDisk[Local CSV File]
    Indexer -->|Generates| IndexCache[.csv_cache/*.idx]
```

*   **Backend:** Python 3, Flask (standard library utilities: `mmap`, `threading`, `csv`, `ctypes`)
*   **Frontend:** HTML5, Vanilla JavaScript (ES6), Vanilla CSS (Custom dark theme, grid-layouts, smooth animations)
*   **Launcher:** Windows Script Host (VBScript), Windows Command Batch

---

## 💻 Local Installation & Setup

1.  **Clone the Repository:**
    ```bash
    git clone https://github.com/akku9654/mmapCSV.git
    cd mmapCSV
    ```

2.  **Install Python Dependencies:**
    This app relies primarily on Python's standard library (`mmap`, `csv`, `struct`, `array`, `threading`). External dependencies (`Flask`, `openpyxl`, `Pillow`) are listed in `requirements.txt`:
    ```bash
    pip install -r requirements.txt
    ```

3.  **Run the App:**
    *   **Silent Launch (Windows):** Double-click `run_csv_viewer.vbs` (or `run_csv_viewer.bat`) to launch the server silently in the background.
    *   **Manual Terminal Run:**
        ```bash
        python app.py
        ```
        Open your browser and navigate to `http://127.0.0.1:5000`. (Set `FLASK_DEBUG=1` if you want the Flask reloader during development.)

4.  **Run Tests:**
    ```bash
    python -m unittest discover -s tests -v
    ```

5.  **Run Benchmark (1M Rows):**
    ```bash
    python benchmarks/bench.py
    ```

---

## 📝 Design Notes & Limitations
*   **How `mmap` is used:** `build_index` compiles a binary `uint64` offset table (`.idx`). `IndexedCSVReader` memory-maps the `.idx` file for $O(1)$ offset lookups and seeks directly to the requested byte range in the CSV file.
*   **Workspace confinement (optional):** Set `MMAPCSV_ROOT=/path/to/data` to restrict all file browsing, search, editing, and export endpoints to a single root directory.
*   **Row assumption:** Offset indexing scans raw `\n` byte boundaries, assuming single-line CSV records (quoted fields containing embedded newlines are not supported).

---

## 📄 License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

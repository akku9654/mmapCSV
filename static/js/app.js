// mmapCSV App Logic

document.addEventListener('DOMContentLoaded', () => {
    // STATE MANAGEMENT
    const state = {
        currentFolderPath: '',
        files: [],
        openTabs: [], // array of { filepath, filename, currentPage, limit, totalRows, headers, delimiter, data, loading }
        activeTabPath: null, // filepath of active tab or 'search' or null
        modalCurrentPath: '',
        activeSearchId: null,
        searchEventSource: null
    };

    let activeExportTab = null;

    // DOM ELEMENTS
    const el = {
        workspacePathInput: document.getElementById('workspace-path-input'),
        browseFolderBtn: document.getElementById('browse-folder-btn'),
        sidebarBrowseBtn: document.getElementById('sidebar-browse-btn'),
        welcomeBrowseBtn: document.getElementById('welcome-browse-btn'),
        refreshFilesBtn: document.getElementById('refresh-files-btn'),
        noFilesMsg: document.getElementById('no-files-msg'),
        csvFilesList: document.getElementById('csv-files-list'),
        tabsBar: document.getElementById('tabs-bar'),
        noTabsMsg: document.getElementById('no-tabs-msg'),
        emptyWorkspace: document.getElementById('empty-workspace'),
        tabsContentContainer: document.getElementById('tabs-content-container'),
        
        // Folder Explorer Modal
        folderExplorerModal: document.getElementById('folder-explorer-modal'),
        closeModalBtn: document.getElementById('close-modal-btn'),
        cancelFolderSelection: document.getElementById('cancel-folder-selection'),
        confirmFolderSelection: document.getElementById('confirm-folder-selection'),
        currentDirDisplay: document.getElementById('current-dir-display'),
        dirList: document.getElementById('dir-list'),
        dirUpBtn: document.getElementById('dir-up-btn'),
        toggleSidebarBtn: document.getElementById('toggle-sidebar-btn'),
        themeToggleBtn: document.getElementById('theme-toggle-btn'),
        themeIconSun: document.getElementById('theme-icon-sun'),
        themeIconMoon: document.getElementById('theme-icon-moon'),
        sidebarPanel: document.getElementById('sidebar-panel'),
        fileSearchInput: document.getElementById('file-search-input'),
        
        // Find & Replace Modal
        findReplaceModalBtn: document.getElementById('find-replace-modal-btn'),
        findReplaceModal: document.getElementById('find-replace-modal'),
        closeFindReplaceBtn: document.getElementById('close-find-replace-btn'),
        cancelFrBtn: document.getElementById('cancel-fr-btn'),
        submitFrBtn: document.getElementById('submit-fr-btn'),
        frScope: document.getElementById('fr-scope'),
        frFind: document.getElementById('fr-find'),
        frReplace: document.getElementById('fr-replace'),
        frColsBtn: document.getElementById('fr-cols-btn'),
        frColsDropdown: document.getElementById('fr-cols-dropdown'),
        
        // Diff Summary Modal
        diffSummaryModal: document.getElementById('diff-summary-modal'),
        closeDiffBtn: document.getElementById('close-diff-btn'),
        cancelDiffBtn: document.getElementById('cancel-diff-btn'),
        confirmSaveBtn: document.getElementById('confirm-save-btn'),
        diffSummaryBody: document.getElementById('diff-summary-body'),
        
        // Global Search
        globalSearchTabBtn: document.getElementById('global-search-tab-btn'),
        globalSearchPanel: document.getElementById('global-search-panel'),
        closeSearchPanelBtn: document.getElementById('close-search-panel-btn'),
        globalSearchForm: document.getElementById('global-search-form'),
        globalSearchQuery: document.getElementById('global-search-query'),
        startSearchBtn: document.getElementById('start-search-btn'),
        cancelSearchBtn: document.getElementById('cancel-search-btn'),
        searchProgressBar: document.getElementById('search-progress-bar'),
        searchStatusText: document.getElementById('search-status-text'),
        searchEmptyState: document.getElementById('search-empty-state'),
        searchResultsTableContainer: document.getElementById('search-results-table-container'),
        searchResultsBody: document.getElementById('search-results-body'),
        cacheSizeDisplay: document.getElementById('cache-size-display'),
        clearCacheBtn: document.getElementById('clear-cache-btn'),
        shutdownServerBtn: document.getElementById('shutdown-server-btn'),
        
        // Export Modal
        exportModal: document.getElementById('export-modal'),
        closeExportBtn: document.getElementById('close-export-btn'),
        cancelExportBtn: document.getElementById('cancel-export-btn'),
        submitExportBtn: document.getElementById('submit-export-btn'),
        exportFormat: document.getElementById('export-format'),
        exportScope: document.getElementById('export-scope'),
        exportScopeFilteredOpt: document.getElementById('export-scope-filtered-opt')
    };

    const PAGE_LIMIT = 100;

    function getFileLimit(filepath) {
        const tab = state.openTabs.find(t => t.filepath === filepath);
        if (tab && tab.limit) return tab.limit;
        
        const file = state.files.find(f => f.filepath === filepath);
        if (file && file.headers_count) {
            const hc = file.headers_count;
            if (hc > 200) return 15;
            if (hc > 100) return 30;
            if (hc > 50) return 50;
        }
        return PAGE_LIMIT;
    }
    const POLLING_INTERVAL = 1000; // 1s for progress polling
    let activePolls = new Set(); // Set of filepaths currently polling

    // INITIALIZATION
    function init() {
        initTheme();
        registerEvents();
        loadWorkspaceFromLocalStorage();
        fetchCacheInfo();
    }

    // THEME MANAGEMENT
    function applyTheme(theme) {
        const isLight = theme === 'light';
        document.body.classList.toggle('light-theme', isLight);
        document.body.classList.toggle('dark-theme', !isLight);
        if (el.themeIconSun && el.themeIconMoon) {
            el.themeIconSun.classList.toggle('hidden', isLight);
            el.themeIconMoon.classList.toggle('hidden', !isLight);
        }
        if (el.themeToggleBtn) {
            el.themeToggleBtn.title = isLight ? 'Switch to Dark Theme' : 'Switch to Light Theme';
        }
        localStorage.setItem('mmapcsv_theme', isLight ? 'light' : 'dark');
    }

    function initTheme() {
        const savedTheme = localStorage.getItem('mmapcsv_theme') || 'dark';
        applyTheme(savedTheme);
    }

    // LOCAL STORAGE HANDLING
    function saveWorkspaceToLocalStorage(path) {
        localStorage.setItem('mmapcsv_last_folder', path);
    }

    function loadWorkspaceFromLocalStorage() {
        const lastFolder = localStorage.getItem('mmapcsv_last_folder') || localStorage.getItem('aerocsv_last_folder');
        if (lastFolder) {
            selectFolder(lastFolder);
        }
    }

    // EVENT REGISTRATION
    function registerEvents() {
        // Folder Selection
        el.browseFolderBtn.addEventListener('click', () => openFolderModal());
        el.sidebarBrowseBtn.addEventListener('click', () => openFolderModal());
        el.welcomeBrowseBtn.addEventListener('click', () => openFolderModal());
        el.refreshFilesBtn.addEventListener('click', () => {
            if (state.currentFolderPath) selectFolder(state.currentFolderPath);
        });

        // Folder Modal Navigation
        el.closeModalBtn.addEventListener('click', closeFolderModal);
        el.cancelFolderSelection.addEventListener('click', closeFolderModal);
        el.confirmFolderSelection.addEventListener('click', confirmFolderChoice);
        el.dirUpBtn.addEventListener('click', navigateDirUp);
        
        // Workspace path Enter key pasting
        el.workspacePathInput.removeAttribute('readonly');
        
        function handlePathSubmit() {
            let path = el.workspacePathInput.value.trim();
            // Strip leading/trailing quotes (helps when copying path in Windows)
            path = path.replace(/^["']|["']$/g, '');
            el.workspacePathInput.value = path;
            if (path) {
                selectFolder(path);
            }
        }
        
        el.workspacePathInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                handlePathSubmit();
            }
        });
        
        el.workspacePathInput.addEventListener('change', () => {
            handlePathSubmit();
        });

        el.workspacePathInput.addEventListener('paste', (e) => {
            const pastedData = (e.clipboardData || window.clipboardData).getData('text');
            if (pastedData) {
                const cleanPath = pastedData.trim().replace(/^["']|["']$/g, '');
                el.workspacePathInput.value = cleanPath;
                e.preventDefault();
                selectFolder(cleanPath);
            }
        });

        // Sidebar collapse toggle
        if (el.toggleSidebarBtn) {
            el.toggleSidebarBtn.addEventListener('click', () => {
                el.sidebarPanel.classList.toggle('collapsed');
            });
        }

        // Light / Dark theme toggle
        if (el.themeToggleBtn) {
            el.themeToggleBtn.addEventListener('click', () => {
                const isCurrentlyLight = document.body.classList.contains('light-theme');
                applyTheme(isCurrentlyLight ? 'dark' : 'light');
            });
        }

        // Sidebar file filtering
        if (el.fileSearchInput) {
            el.fileSearchInput.addEventListener('input', () => {
                renderFilesList();
            });
        }

        // Find & Replace Modal Events
        if (el.findReplaceModalBtn) {
            el.findReplaceModalBtn.addEventListener('click', openFindReplaceModal);
            el.closeFindReplaceBtn.addEventListener('click', closeFindReplaceModal);
            el.cancelFrBtn.addEventListener('click', closeFindReplaceModal);
            el.submitFrBtn.addEventListener('click', executeFindReplace);
            el.frColsBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                el.frColsDropdown.classList.toggle('hidden');
                if (!el.frColsDropdown.classList.contains('hidden')) {
                    const searchInput = el.frColsDropdown.querySelector('.cols-search-input');
                    if (searchInput) {
                        searchInput.value = '';
                        searchInput.dispatchEvent(new Event('input'));
                        setTimeout(() => searchInput.focus(), 50);
                    }
                }
            });
            el.frColsDropdown.addEventListener('click', (e) => {
                e.stopPropagation();
            });
            
            // Close dropdowns on document click
            document.addEventListener('click', () => {
                el.frColsDropdown.classList.add('hidden');
            });
        }
        
        // Diff Modal Events
        if (el.diffSummaryModal) {
            el.closeDiffBtn.addEventListener('click', () => el.diffSummaryModal.classList.add('hidden'));
            el.cancelDiffBtn.addEventListener('click', () => el.diffSummaryModal.classList.add('hidden'));
            
            // Toggle Save As path container
            const saveModeRadios = document.getElementsByName('save-mode');
            const saveAsContainer = document.getElementById('saveas-path-container');
            saveModeRadios.forEach(radio => {
                radio.addEventListener('change', () => {
                    if (radio.value === 'saveas') {
                        saveAsContainer.classList.remove('hidden');
                    } else {
                        saveAsContainer.classList.add('hidden');
                    }
                });
            });
        }

        // Global Search View
        el.globalSearchTabBtn.addEventListener('click', showGlobalSearchTab);
        el.closeSearchPanelBtn.addEventListener('click', closeGlobalSearchTab);
        el.globalSearchForm.addEventListener('submit', triggerGlobalSearch);
        el.cancelSearchBtn.addEventListener('click', cancelGlobalSearch);

        // Clear Index Cache Button
        if (el.clearCacheBtn) {
            el.clearCacheBtn.addEventListener('click', async () => {
                if (!confirm('Are you sure you want to clear the index cache? This will close all open tabs and reset the workspace files list.')) {
                    return;
                }
                
                try {
                    const res = await fetch('/api/clear-cache', { method: 'POST' });
                    if (!res.ok) throw new Error('Clear cache failed');
                    
                    const result = await res.json();
                    alert(`Cache cleared successfully! Deleted ${result.files_deleted} index files.`);
                    
                    // Clear UI tabs state
                    state.openTabs = [];
                    state.activeTabPath = null;
                    
                    // Close search panels
                    el.globalSearchPanel.classList.add('hidden');
                    el.globalSearchTabBtn.classList.remove('active');
                    
                    // Redraw tab bars and contents
                    renderTabsBar();
                    
                    // Refresh workspace files list if a folder is selected
                    if (state.currentFolderPath) {
                        selectFolder(state.currentFolderPath);
                    }
                    
                    fetchCacheInfo();
                } catch (err) {
                    alert(`Failed to clear cache: ${err.message}`);
                }
            });
        }

        // Shutdown Server Button
        if (el.shutdownServerBtn) {
            el.shutdownServerBtn.addEventListener('click', async () => {
                if (!confirm('Are you sure you want to shut down the mmapCSV server? This will terminate the Python background process and close the app.')) {
                    return;
                }
                
                try {
                    // Send request to shutdown server
                    const res = await fetch('/api/shutdown', { method: 'POST' });
                    if (res.ok) {
                        document.body.innerHTML = `
                            <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; background: #0b0d16; color: #f8fafc; font-family: sans-serif; gap: 16px;">
                                <svg viewBox="0 0 24 24" fill="none" stroke="#f43f5e" stroke-width="2" style="width: 64px; height: 64px;">
                                    <path d="M18.36 6.64a9 9 0 1 1-12.73 0M12 2v10"/>
                                </svg>
                                <h2 style="margin: 0;">Server Shutdown Complete</h2>
                                <p style="color: #94a3b8; margin: 0;">The Python background process has exited. You can now close this tab.</p>
                            </div>
                        `;
                    } else {
                        throw new Error('Shutdown failed');
                    }
                } catch (err) {
                    alert(`Failed to shut down server: ${err.message}`);
                }
            });
        }
        
        // Export Modal Events
        if (el.exportModal) {
            el.closeExportBtn.addEventListener('click', closeExportModal);
            el.cancelExportBtn.addEventListener('click', closeExportModal);
            el.submitExportBtn.addEventListener('click', executeExport);
        }

        // Global Keyboard Shortcuts (Esc to close modals, Ctrl+F to focus search)
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                if (el.folderExplorerModal && !el.folderExplorerModal.classList.contains('hidden')) {
                    closeFolderModal();
                } else if (el.findReplaceModal && !el.findReplaceModal.classList.contains('hidden')) {
                    closeFindReplaceModal();
                } else if (el.diffSummaryModal && !el.diffSummaryModal.classList.contains('hidden')) {
                    el.diffSummaryModal.classList.add('hidden');
                } else if (el.exportModal && !el.exportModal.classList.contains('hidden')) {
                    closeExportModal();
                }
            } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
                if (state.activeTabPath === 'search' && el.globalSearchQuery) {
                    e.preventDefault();
                    el.globalSearchQuery.focus();
                    el.globalSearchQuery.select();
                } else if (state.activeTabPath) {
                    const panel = document.getElementById(`panel-${getSafeId(state.activeTabPath)}`);
                    const searchInput = panel ? panel.querySelector('.tab-search-input') : null;
                    if (searchInput) {
                        e.preventDefault();
                        searchInput.focus();
                        searchInput.select();
                    }
                }
            }
        });
    }

    // UTILITIES
    async function fetchCacheInfo() {
        try {
            const res = await fetch('/api/cache-info');
            if (!res.ok) throw new Error();
            const data = await res.json();
            if (el.cacheSizeDisplay) {
                el.cacheSizeDisplay.textContent = `${formatBytes(data.size_bytes)} (${data.file_count} files)`;
            }
        } catch (err) {
            if (el.cacheSizeDisplay) {
                el.cacheSizeDisplay.textContent = 'Error';
            }
        }
    }

    function formatBytes(bytes, decimals = 2) {
        if (bytes === 0) return '0 Bytes';
        const k = 1024;
        const dm = decimals < 0 ? 0 : decimals;
        const sizes = ['Bytes', 'KB', 'MB', 'GB', 'TB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
    }

    function generateUUID() {
        return 'search_' + Math.random().toString(36).substr(2, 9) + '_' + Date.now();
    }

    // ==========================================
    // LOCAL DIRECTORY NAVIGATOR (MODAL)
    // ==========================================

    async function openFolderModal() {
        el.folderExplorerModal.classList.remove('hidden');
        // Start listing from empty string (will retrieve logical drives on Win, root on Linux)
        await loadDirectory(state.currentFolderPath || '');
    }

    function closeFolderModal() {
        el.folderExplorerModal.classList.add('hidden');
    }

    async function loadDirectory(path) {
        try {
            const res = await fetch(`/api/browse-dir?path=${encodeURIComponent(path)}`);
            if (!res.ok) throw new Error('Directory access failed');
            
            const data = await res.json();
            state.modalCurrentPath = data.current_path;
            
            // Render explorer bar
            el.currentDirDisplay.textContent = data.current_path || 'Logical Drives';
            
            if (data.is_root) {
                el.dirUpBtn.disabled = true;
            } else {
                el.dirUpBtn.disabled = false;
            }

            // Render directory list
            el.dirList.innerHTML = '';
            
            data.directories.forEach(dir => {
                const li = document.createElement('li');
                li.className = 'dir-item';
                li.innerHTML = `
                    <svg class="dir-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
                    </svg>
                    <span class="dir-name">${dir.name}</span>
                `;
                li.addEventListener('click', () => loadDirectory(dir.path));
                el.dirList.appendChild(li);
            });
            
            if (data.directories.length === 0) {
                el.dirList.innerHTML = '<div class="empty-state-msg"><p>Folder is empty</p></div>';
            }
        } catch (err) {
            alert(`Error reading folder: ${err.message}. Showing system root instead.`);
            loadDirectory('');
        }
    }

    function navigateDirUp() {
        // Browse parent
        const parts = state.modalCurrentPath.split(/[\\/]/).filter(Boolean);
        if (parts.length <= 1) {
            loadDirectory(''); // Go to drives list
        } else {
            // Find parent path
            let separator = state.modalCurrentPath.includes('\\') ? '\\' : '/';
            // Handle windows drive letters (e.g. C:\)
            if (state.modalCurrentPath.match(/^[A-Z]:[\\/]$/i)) {
                loadDirectory('');
            } else {
                const parent = state.modalCurrentPath.substring(0, state.modalCurrentPath.lastIndexOf(separator));
                loadDirectory(parent || separator);
            }
        }
    }

    function confirmFolderChoice() {
        if (state.modalCurrentPath) {
            selectFolder(state.modalCurrentPath);
            closeFolderModal();
        } else {
            alert('Please navigate into a directory first.');
        }
    }

    // ==========================================
    // SIDEBAR FILES LOADING
    // ==========================================

    async function selectFolder(path) {
        try {
            const res = await fetch(`/api/select-folder?path=${encodeURIComponent(path)}`);
            if (!res.ok) throw new Error('Failed to query folder contents.');
            
            const data = await res.json();
            state.currentFolderPath = data.folder_path;
            state.files = data.files;
            
            // Save state
            el.workspacePathInput.value = data.folder_path;
            saveWorkspaceToLocalStorage(data.folder_path);

            renderFilesList();
        } catch (err) {
            alert(`Failed to load directory: ${err.message}`);
        }
    }

    function renderFilesList() {
        el.csvFilesList.innerHTML = '';
        
        const filterVal = el.fileSearchInput ? el.fileSearchInput.value.toLowerCase().trim() : '';
        const filteredFiles = state.files.filter(f => f.filename.toLowerCase().includes(filterVal));
        
        // Update total files count badge in sidebar header
        const totalFilesEl = document.getElementById('total-files-count');
        if (totalFilesEl) {
            if (filterVal) {
                totalFilesEl.textContent = `${filteredFiles.length} / ${state.files.length}`;
            } else {
                totalFilesEl.textContent = state.files.length;
            }
        }
        
        if (filteredFiles.length === 0) {
            el.noFilesMsg.classList.remove('hidden');
            return;
        }
        
        el.noFilesMsg.classList.add('hidden');

        filteredFiles.forEach(file => {
            const li = document.createElement('li');
            li.id = `file-item-${getSafeId(file.filepath)}`;
            li.className = 'csv-file-item';
            if (state.activeTabPath === file.filepath) {
                li.classList.add('active');
            }

            let badgeHtml = '';
            let rowsHtml = '';
            
            if (file.indexing_status === 'completed') {
                badgeHtml = `<span class="indexing-badge badge-ready">Search Ready</span>`;
                rowsHtml = `<span>Rows: <b>${file.rows_count.toLocaleString()}</b></span>`;
            } else if (file.indexing_status === 'indexing') {
                badgeHtml = `<span class="indexing-badge badge-indexing">Scanning: ${file.indexing_progress}%</span>`;
                rowsHtml = `<span>Scanning offsets...</span>`;
                li.classList.add('indexing');
                pollIndexingStatus(file.filepath);
            } else {
                badgeHtml = `<span class="indexing-badge badge-pending">Needs Scan</span>`;
                rowsHtml = `<span>Not indexed</span>`;
            }

            li.innerHTML = `
                <div class="file-info-header">
                    <span class="file-title" title="${file.filename}">${file.filename}</span>
                    <span class="file-size">${formatBytes(file.size_bytes)}</span>
                </div>
                <div class="file-meta-row">
                    ${rowsHtml}
                    ${badgeHtml}
                </div>
                <div class="file-progress-track">
                    <div class="file-progress-fill" style="width: ${file.indexing_progress || 0}%"></div>
                </div>
            `;

            // Open tab on click
            li.addEventListener('click', () => openFileTab(file.filepath, file.filename));
            el.csvFilesList.appendChild(li);
        });
    }

    function getSafeId(path) {
        const bytes = new TextEncoder().encode(path);
        let bin = '';
        bytes.forEach(b => { bin += String.fromCharCode(b); });
        return btoa(bin).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
    }

    // ==========================================
    // POLLING BACKGROUND INDEXING STATUS
    // ==========================================

    function pollIndexingStatus(filepath) {
        if (activePolls.has(filepath)) return;
        activePolls.add(filepath);

        const safeId = getSafeId(filepath);
        const fileItem = document.getElementById(`file-item-${safeId}`);
        
        const intervalId = setInterval(async () => {
            try {
                const res = await fetch(`/api/indexing-status?filepath=${encodeURIComponent(filepath)}`);
                if (!res.ok) throw new Error();
                
                const data = await res.json();
                
                // Update file object in state
                const fileIndex = state.files.findIndex(f => f.filepath === filepath);
                if (fileIndex !== -1) {
                    state.files[fileIndex].indexing_status = data.status;
                    state.files[fileIndex].indexing_progress = data.progress;
                    state.files[fileIndex].rows_count = data.rows_count;
                    if (data.metadata) {
                        state.files[fileIndex].delimiter = data.metadata.delimiter;
                    }
                }

                // If tab is open for this file, update its status
                const tab = state.openTabs.find(t => t.filepath === filepath);
                if (tab) {
                    tab.totalRows = data.rows_count || 0;
                    if (data.metadata) {
                        tab.headers = data.metadata.headers;
                        tab.delimiter = data.metadata.delimiter;
                    }
                    
                    // If active tab is current, re-render its content loader
                    if (state.activeTabPath === filepath) {
                        updateActiveTabUIProgress(data.status, data.progress);
                    }
                }

                // Update DOM elements inside sidebar item
                if (fileItem) {
                    const badge = fileItem.querySelector('.indexing-badge');
                    const progressFill = fileItem.querySelector('.file-progress-fill');
                    const metaRow = fileItem.querySelector('.file-meta-row');
                    
                    if (data.status === 'completed') {
                        clearInterval(intervalId);
                        activePolls.delete(filepath);
                        fileItem.classList.remove('indexing');
                        
                        // Redraw files list to update completely
                        renderFilesList();
                        
                        // If this was the active tab, load the data now
                        if (state.activeTabPath === filepath) {
                            loadTabData(filepath);
                        }
                        fetchCacheInfo();
                    } else if (data.status === 'failed') {
                        clearInterval(intervalId);
                        activePolls.delete(filepath);
                        fileItem.classList.remove('indexing');
                        alert(`Index generation failed for file: ${filepath}. Error: ${data.error}`);
                        renderFilesList();
                    } else {
                        // Keep updating progress
                        if (badge) {
                            badge.className = 'indexing-badge badge-indexing';
                            badge.textContent = `Scanning: ${data.progress}%`;
                        }
                        if (progressFill) {
                            progressFill.style.width = `${data.progress}%`;
                        }
                    }
                }
            } catch (err) {
                clearInterval(intervalId);
                activePolls.delete(filepath);
            }
        }, POLLING_INTERVAL);
    }

    function updateActiveTabUIProgress(status, progress) {
        const panel = document.getElementById(`panel-${getSafeId(state.activeTabPath)}`);
        if (!panel) return;
        
        const loader = panel.querySelector('.loader-overlay');
        if (!loader) return;
        
        const progressFill = loader.querySelector('.modal-progress-fill');
        const text = loader.querySelector('p');
        
        if (progressFill) progressFill.style.width = `${progress}%`;
        if (text) text.textContent = `Preparing fast offsets... ${progress}%`;
    }

    // ==========================================
    // TABS SYSTEM & CSV PAGE RENDERER
    // ==========================================

    function openFileTab(filepath, filename) {
        // Clear global search panel active view
        el.globalSearchPanel.classList.add('hidden');
        el.globalSearchTabBtn.classList.remove('active');

        // Check if tab already open
        let tab = state.openTabs.find(t => t.filepath === filepath);
        
        if (!tab) {
            tab = {
                filepath: filepath,
                filename: filename,
                currentPage: 1,
                limit: getFileLimit(filepath),
                totalRows: 0,
                headers: [],
                delimiter: ',',
                data: [],
                loading: true,
                modifiedRows: {},
                deletedRows: [],
                deletedCols: []
            };
            state.openTabs.push(tab);
            createTabPanelDOM(tab);
        }
        
        setActiveTab(filepath);
    }

    function setActiveTab(filepath) {
        state.activeTabPath = filepath;
        
        // Hide welcome dashboard
        el.emptyWorkspace.classList.add('hidden');
        el.tabsContentContainer.classList.remove('hidden');
        
        // Update active sidebar file list highlight
        const sidebarItems = el.csvFilesList.querySelectorAll('.csv-file-item');
        sidebarItems.forEach(item => {
            if (item.id === `file-item-${getSafeId(filepath)}`) {
                item.classList.add('active');
            } else {
                item.classList.remove('active');
            }
        });

        renderTabsBar();
        renderTabPanels();
        
        // Trigger data load for active tab
        loadTabData(filepath);
    }

    function renderTabsBar() {
        el.tabsBar.innerHTML = '';
        el.noTabsMsg.classList.add('hidden');

        if (state.openTabs.length === 0) {
            el.noTabsMsg.classList.remove('hidden');
            el.emptyWorkspace.classList.remove('hidden');
            el.tabsContentContainer.classList.add('hidden');
            state.activeTabPath = null;
            return;
        }

        state.openTabs.forEach(tab => {
            const div = document.createElement('div');
            div.className = 'tab-item';
            if (state.activeTabPath === tab.filepath) {
                div.classList.add('active');
            }
            
            div.innerHTML = `
                <span class="tab-title" title="${tab.filename}">${tab.filename}</span>
                <button class="tab-close-btn" title="Close Tab">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
                    </svg>
                </button>
            `;
            
            // Tab switch
            div.addEventListener('click', (e) => {
                if (e.target.closest('.tab-close-btn')) {
                    e.stopPropagation();
                    closeTab(tab.filepath);
                } else {
                    setActiveTab(tab.filepath);
                }
            });

            el.tabsBar.appendChild(div);
        });
    }

    function closeTab(filepath) {
        const tab = state.openTabs.find(t => t.filepath === filepath);
        if (!tab) return;
        
        const hasUnsavedChanges = Object.keys(tab.modifiedRows || {}).length > 0 ||
            (tab.deletedRows && tab.deletedRows.length > 0) ||
            (tab.deletedCols && tab.deletedCols.length > 0);
        if (hasUnsavedChanges) {
            if (!confirm('You have unsaved changes in this tab. Closing the tab will discard them. Proceed?')) {
                return;
            }
        }
        
        const index = state.openTabs.indexOf(tab);
        state.openTabs.splice(index, 1);
        
        // Remove panel from DOM
        const panel = document.getElementById(`panel-${getSafeId(filepath)}`);
        if (panel) panel.remove();
        
        // Determine new active tab
        if (state.activeTabPath === filepath) {
            if (state.openTabs.length > 0) {
                const nextActiveIdx = Math.min(index, state.openTabs.length - 1);
                setActiveTab(state.openTabs[nextActiveIdx].filepath);
            } else {
                renderTabsBar();
            }
        } else {
            renderTabsBar();
        }
    }

    function createTabPanelDOM(tab) {
        const safeId = getSafeId(tab.filepath);
        const panel = document.createElement('div');
        panel.id = `panel-${safeId}`;
        panel.className = 'file-preview-panel hidden';
        
        panel.innerHTML = `
            <!-- Control bar -->
            <div class="file-control-bar">
                <div class="left-controls">
                    <div class="meta-stats">
                        File: <span class="file-name-meta">${tab.filename}</span> | Rows: <span class="rows-meta">Loading...</span>
                    </div>
                    <div class="delimiter-picker">
                        Delimiter: 
                        <select class="select-input delimiter-select">
                            <option value=",">Comma (,)</option>
                            <option value="|">Pipe (|)</option>
                            <option value=";">Semicolon (;)</option>
                            <option value="\\t">Tab (\\t)</option>
                        </select>
                    </div>
                    
                    <button type="button" class="btn btn-secondary btn-sm edit-mode-toggle-btn" style="margin-left: 12px;">
                        <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px;height:12px;margin-right:4px;">
                            <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/>
                            <path d="M18.5 2.5a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>
                        </svg>
                        Allow Editing
                    </button>
                    
                    <button type="button" class="btn btn-secondary btn-sm export-btn" style="margin-left: 8px;">
                        <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px;height:12px;margin-right:4px;">
                            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
                            <polyline points="7 10 12 15 17 10"/>
                            <line x1="12" y1="15" x2="12" y2="3"/>
                        </svg>
                        Export
                    </button>
                </div>
                
                <div class="pagination-controls">
                    <button class="btn-icon-only pag-first" title="First Page">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <polygon points="11 19 2 12 11 5 11 19"/><polygon points="22 19 13 12 22 5 22 19"/>
                        </svg>
                    </button>
                    <button class="btn-icon-only pag-prev" title="Previous Page">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <polygon points="19 20 9 12 19 4 19 20"/>
                        </svg>
                    </button>
                    <div class="page-status">
                        Page <input type="number" class="page-input" min="1" value="1"> of <span class="total-pages">1</span>
                    </div>
                    <button class="btn-icon-only pag-next" title="Next Page">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <polygon points="5 4 15 12 5 20 5 4"/>
                        </svg>
                    </button>
                    <button class="btn-icon-only pag-last" title="Last Page">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <polygon points="13 19 22 12 13 5 13 19"/><polygon points="2 19 11 12 2 5 2 19"/>
                        </svg>
                    </button>
                    
                    <div class="limit-selector" style="margin-left: 12px; display: flex; align-items: center; gap: 4px; font-size: 12px; color: var(--text-secondary);">
                        <span>Show:</span>
                        <select class="select-input pag-limit-select" style="padding: 2px 4px; height: 26px; font-size: 11px; border-radius: var(--radius-sm);">
                            <option value="15">15</option>
                            <option value="30">30</option>
                            <option value="50">50</option>
                            <option value="100">100</option>
                            <option value="All">All</option>
                        </select>
                    </div>
                </div>
            </div>

            <!-- Scoped Search Sub-bar -->
            <div class="file-search-bar">
                <div class="search-field-group">
                    <input type="text" class="tab-search-input" placeholder="Search in this file/page...">
                    
                    <label class="regex-toggle-label" title="Use Regular Expressions">
                        <input type="checkbox" class="tab-search-regex-chk"> Regex
                    </label>

                    <div class="search-mode-toggle">
                        <button type="button" class="toggle-mode-btn active" data-mode="page">Page</button>
                        <button type="button" class="toggle-mode-btn" data-mode="file">File</button>
                    </div>
                    
                    <div class="columns-filter-container">
                        <button type="button" class="btn btn-secondary btn-sm cols-dropdown-btn">
                            Columns (All)
                            <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;">
                                <polyline points="6 9 12 15 18 9"/>
                            </svg>
                        </button>
                        <div class="cols-dropdown-content hidden">
                            <!-- Dynamic checklist of columns -->
                        </div>
                    </div>

                    <div class="columns-visibility-container">
                        <button type="button" class="btn btn-secondary btn-sm cols-visibility-btn">
                            Visibility (All)
                            <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;">
                                <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
                                <line x1="9" y1="3" x2="9" y2="21"/>
                            </svg>
                        </button>
                        <div class="cols-visibility-dropdown cols-dropdown-content hidden">
                            <!-- Dynamic checklist of columns to show/hide -->
                        </div>
                    </div>
                    
                    <button type="button" class="btn btn-primary btn-sm tab-search-submit-btn">Find</button>
                    <button type="button" class="btn btn-secondary btn-sm tab-search-clear-btn hidden">Clear</button>
                    <span class="tab-search-info-text"></span>
                </div>
            </div>
            
            <!-- Table Viewport -->
            <div class="table-viewport">
                <!-- Loader Overlay -->
                <div class="loader-overlay">
                    <div class="spinner"></div>
                    <h3>Processing File</h3>
                    <p>Building binary row offsets...</p>
                    <div class="modal-progress-track">
                        <div class="modal-progress-fill"></div>
                    </div>
                </div>
                <table class="spreadsheet-table">
                    <thead>
                        <!-- Dynamic Headers -->
                    </thead>
                    <tbody>
                        <!-- Dynamic Cells -->
                    </tbody>
                </table>
            </div>

            <!-- Floating Edits Save Bar -->
            <div class="edits-floating-bar hidden">
                <span class="bar-text">You have unsaved changes (<b>0</b> rows modified)</span>
                <button type="button" class="btn btn-sm save-overwrite-btn" style="background: linear-gradient(135deg, var(--accent-green) 0%, #047857 100%); color: white; box-shadow: 0 0 12px var(--accent-green-glow); border: 1px solid transparent; font-family: var(--font-heading); cursor: pointer; border-radius: var(--radius-md); padding: 4px 10px; font-size: 12px; margin-right: 4px;">Save (Overwrite)</button>
                <button type="button" class="btn btn-primary btn-sm save-edits-btn">Save As / Review</button>
                <button type="button" class="btn btn-secondary btn-sm cancel-edits-btn">Cancel</button>
            </div>
        `;
        
        // Setup control events
        const delimiterSelect = panel.querySelector('.delimiter-select');
        const pageInput = panel.querySelector('.page-input');
        const btnFirst = panel.querySelector('.pag-first');
        const btnPrev = panel.querySelector('.pag-prev');
        const btnNext = panel.querySelector('.pag-next');
        const btnLast = panel.querySelector('.pag-last');

        // Scoped Search Controls
        const searchInput = panel.querySelector('.tab-search-input');
        const modePageBtn = panel.querySelector('.toggle-mode-btn[data-mode="page"]');
        const modeFileBtn = panel.querySelector('.toggle-mode-btn[data-mode="file"]');
        const colsDropdownBtn = panel.querySelector('.cols-dropdown-btn');
        const colsDropdownContent = panel.querySelector('.cols-dropdown-content');
        const searchSubmitBtn = panel.querySelector('.tab-search-submit-btn');
        const searchClearBtn = panel.querySelector('.tab-search-clear-btn');
        const searchInfoText = panel.querySelector('.tab-search-info-text');

        // Editable controls
        const editModeToggleBtn = panel.querySelector('.edit-mode-toggle-btn');
        const floatingBar = panel.querySelector('.edits-floating-bar');
        const saveOverwriteBtn = panel.querySelector('.save-overwrite-btn');
        const saveEditsBtn = panel.querySelector('.save-edits-btn');
        const cancelEditsBtn = panel.querySelector('.cancel-edits-btn');
        
        // Export button control
        const exportBtn = panel.querySelector('.export-btn');
        if (exportBtn) {
            exportBtn.addEventListener('click', () => {
                openExportModal(tab);
            });
        }

        let editModeActive = false;
        tab.modifiedRows = {};
        tab.deletedRows = [];
        tab.deletedCols = [];

        // Table row/column deletion listeners
        const tableElement = panel.querySelector('.spreadsheet-table');
        if (tableElement) {
            tableElement.addEventListener('click', (e) => {
                if (!editModeActive) return;
                
                // Row delete button
                const rowDelBtn = e.target.closest('.row-delete-btn');
                if (rowDelBtn) {
                    e.stopPropagation();
                    const rowIdx = parseInt(rowDelBtn.dataset.rowIdx);
                    if (!tab.deletedRows) tab.deletedRows = [];
                    const idx = tab.deletedRows.indexOf(rowIdx);
                    if (idx > -1) {
                        tab.deletedRows.splice(idx, 1);
                    } else {
                        tab.deletedRows.push(rowIdx);
                    }
                    renderTableGrid(panel, tab, tab.currentPage, tab.limit);
                    updateFloatingBar(tab, panel);
                    return;
                }
                
                // Column delete button
                const colDelBtn = e.target.closest('.col-delete-btn');
                if (colDelBtn) {
                    e.stopPropagation();
                    const colName = colDelBtn.dataset.colName;
                    if (!tab.deletedCols) tab.deletedCols = [];
                    const idx = tab.deletedCols.indexOf(colName);
                    if (idx > -1) {
                        tab.deletedCols.splice(idx, 1);
                    } else {
                        tab.deletedCols.push(colName);
                    }
                    renderTableGrid(panel, tab, tab.currentPage, tab.limit);
                    updateFloatingBar(tab, panel);
                    return;
                }
            });
        }

        editModeToggleBtn.addEventListener('click', () => {
            editModeActive = !editModeActive;
            if (editModeActive) {
                editModeToggleBtn.classList.add('active');
                editModeToggleBtn.classList.remove('btn-secondary');
                editModeToggleBtn.classList.add('btn-primary');
                editModeToggleBtn.innerHTML = `
                    <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px;height:12px;margin-right:4px;">
                        <polyline points="20 6 9 17 4 12"/>
                    </svg>
                    Editing Active
                `;
                enableTableEditing(panel, tab);
                updateFloatingBar(tab, panel);
            } else {
                const totalChanges = Object.keys(tab.modifiedRows).length + (tab.deletedRows ? tab.deletedRows.length : 0) + (tab.deletedCols ? tab.deletedCols.length : 0);
                if (totalChanges > 0) {
                    if (!confirm('Discard all unsaved edits?')) {
                        editModeActive = true;
                        return;
                    }
                }
                editModeActive = false;
                disableTableEditing(panel);
                discardEdits(tab, panel);
            }
        });

        function enableTableEditing(panel, tab) {
            const table = panel.querySelector('.spreadsheet-table');
            if (table) table.classList.add('edit-active');

            const tbody = panel.querySelector('.spreadsheet-table tbody');
            const trs = tbody.querySelectorAll('tr');
            
            trs.forEach((tr, trIdx) => {
                if (tr.children.length <= 1) return;
                
                const cells = tr.querySelectorAll('td');
                const rowIdx = parseInt(tr.dataset.rowIdx);
                
                const visibleColIndices = tab.columnOrder.filter(idx => !tab.hiddenColumns.has(tab.headers[idx]));
                
                for (let vIdx = 0; vIdx < visibleColIndices.length; vIdx++) {
                    const cellColIdx = visibleColIndices[vIdx];
                    const cell = cells[vIdx + 1];
                    if (!cell) continue;
                    
                    cell.setAttribute('contenteditable', 'true');
                    
                    // Prevent duplicate blur bindings
                    const newCell = cell.cloneNode(true);
                    cell.parentNode.replaceChild(newCell, cell);
                    
                    newCell.addEventListener('blur', () => {
                        handleCellChange(newCell, rowIdx, cellColIdx, tab, panel);
                    });
                }
            });
        }

        function disableTableEditing(panel) {
            const table = panel.querySelector('.spreadsheet-table');
            if (table) table.classList.remove('edit-active');

            editModeToggleBtn.classList.remove('active');
            editModeToggleBtn.classList.add('btn-secondary');
            editModeToggleBtn.classList.remove('btn-primary');
            editModeToggleBtn.innerHTML = `
                <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px;height:12px;margin-right:4px;">
                    <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/>
                    <path d="M18.5 2.5a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>
                </svg>
                Allow Editing
            `;
            
            const tbody = panel.querySelector('.spreadsheet-table tbody');
            const cells = tbody.querySelectorAll('td[contenteditable="true"]');
            cells.forEach(cell => {
                cell.removeAttribute('contenteditable');
            });
        }
        
        panel.enableTableEditing = enableTableEditing;
        panel.disableTableEditing = disableTableEditing;

        function handleCellChange(cell, rowIdx, cellColIdx, tab, panel) {
            const newValue = cell.textContent;
            const pageOffset = rowIdx % tab.limit;
            const originalRow = tab.data[pageOffset];
            if (!originalRow) return;
            
            const originalValue = originalRow[cellColIdx] !== undefined ? originalRow[cellColIdx] : '';
            
            if (newValue !== originalValue) {
                cell.classList.add('cell-modified');
            } else {
                cell.classList.remove('cell-modified');
            }
            
            let updatedCellsValues = tab.modifiedRows[rowIdx];
            if (!updatedCellsValues) {
                updatedCellsValues = [...originalRow];
            }
            updatedCellsValues[cellColIdx] = newValue;
            
            let rowModified = false;
            for (let i = 0; i < originalRow.length; i++) {
                const origVal = originalRow[i] !== undefined ? originalRow[i] : '';
                if (updatedCellsValues[i] !== origVal) {
                    rowModified = true;
                    break;
                }
            }
            
            if (rowModified) {
                tab.modifiedRows[rowIdx] = updatedCellsValues;
            } else {
                delete tab.modifiedRows[rowIdx];
            }
            
            updateFloatingBar(tab, panel);
        }

        function updateFloatingBar(tab, panel) {
            const editCount = Object.keys(tab.modifiedRows).length;
            const delRowCount = tab.deletedRows ? tab.deletedRows.length : 0;
            const delColCount = tab.deletedCols ? tab.deletedCols.length : 0;
            const totalChanges = editCount + delRowCount + delColCount;
            
            if (editModeActive) {
                floatingBar.classList.remove('hidden');
                if (totalChanges > 0) {
                    let changeStr = '';
                    if (editCount > 0) changeStr += `<b>${editCount}</b> rows modified`;
                    if (delRowCount > 0) {
                        if (changeStr) changeStr += ', ';
                        changeStr += `<b>${delRowCount}</b> rows deleted`;
                    }
                    if (delColCount > 0) {
                        if (changeStr) changeStr += ', ';
                        changeStr += `<b>${delColCount}</b> columns deleted`;
                    }
                    floatingBar.querySelector('.bar-text').innerHTML = `You have unsaved changes (${changeStr})`;
                    saveOverwriteBtn.disabled = false;
                    saveOverwriteBtn.style.opacity = '1';
                    saveOverwriteBtn.style.cursor = 'pointer';
                    saveEditsBtn.disabled = false;
                    saveEditsBtn.style.opacity = '1';
                    saveEditsBtn.style.cursor = 'pointer';
                } else {
                    floatingBar.querySelector('.bar-text').innerHTML = `No changes made yet`;
                    saveOverwriteBtn.disabled = true;
                    saveOverwriteBtn.style.opacity = '0.5';
                    saveOverwriteBtn.style.cursor = 'not-allowed';
                    saveEditsBtn.disabled = true;
                    saveEditsBtn.style.opacity = '0.5';
                    saveEditsBtn.style.cursor = 'not-allowed';
                }
            } else {
                floatingBar.classList.add('hidden');
            }
        }

        function discardEdits(tab, panel) {
            tab.modifiedRows = {};
            tab.deletedRows = [];
            tab.deletedCols = [];
            updateFloatingBar(tab, panel);
            loadTabData(tab.filepath);
        }

        cancelEditsBtn.addEventListener('click', () => {
            if (confirm('Discard all unsaved changes?')) {
                editModeActive = false;
                disableTableEditing(panel);
                discardEdits(tab, panel);
            }
        });

        if (saveOverwriteBtn) {
            saveOverwriteBtn.addEventListener('click', async () => {
                const editCount = Object.keys(tab.modifiedRows).length;
                const delRowCount = tab.deletedRows ? tab.deletedRows.length : 0;
                const delColCount = tab.deletedCols ? tab.deletedCols.length : 0;
                const totalChanges = editCount + delRowCount + delColCount;
                
                if (totalChanges === 0) return;
                
                if (!confirm(`Are you sure you want to overwrite the original file "${tab.filename}" with your changes?`)) {
                    return;
                }
                
                const loader = panel.querySelector('.loader-overlay');
                loader.classList.remove('hidden');
                loader.querySelector('h3').textContent = 'Saving Changes';
                loader.querySelector('p').textContent = 'Rewriting original file rows...';
                
                const modifiedKeys = Object.keys(tab.modifiedRows).map(Number).sort((a, b) => a - b);
                const editsList = modifiedKeys.map(rowIdx => ({
                    row_idx: rowIdx,
                    cells: tab.modifiedRows[rowIdx]
                }));
                
                try {
                    const res = await fetch('/api/save-edits', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            filepath: tab.filepath,
                            dest_filepath: tab.filepath,
                            edits: editsList,
                            deleted_rows: tab.deletedRows || [],
                            deleted_cols: tab.deletedCols || []
                        })
                    });
                    
                    if (!res.ok) throw new Error('Overwrite failed');
                    
                    loader.classList.add('hidden');
                    alert('Changes saved successfully!');
                    
                    tab.modifiedRows = {};
                    tab.deletedRows = [];
                    tab.deletedCols = [];
                    floatingBar.classList.add('hidden');
                    disableTableEditing(panel);
                    editModeActive = false;
                    
                    loadTabData(tab.filepath);
                    selectFolder(state.currentFolderPath);
                } catch (err) {
                    loader.classList.add('hidden');
                    alert(`Error overwriting edits: ${err.message}`);
                }
            });
        }

        saveEditsBtn.addEventListener('click', () => {
            showEditsDiffSummary(tab, panel, floatingBar, disableTableEditing, () => editModeActive = false);
        });

        let searchMode = 'page';

        modePageBtn.addEventListener('click', () => {
            searchMode = 'page';
            modePageBtn.classList.add('active');
            modeFileBtn.classList.remove('active');
        });
        modeFileBtn.addEventListener('click', () => {
            searchMode = 'file';
            modeFileBtn.classList.add('active');
            modePageBtn.classList.remove('active');
        });

        colsDropdownBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            colsDropdownContent.classList.toggle('hidden');
            if (!colsDropdownContent.classList.contains('hidden')) {
                const searchInput = colsDropdownContent.querySelector('.cols-search-input');
                if (searchInput) {
                    searchInput.value = '';
                    searchInput.dispatchEvent(new Event('input'));
                    setTimeout(() => searchInput.focus(), 50);
                }
            }
        });

        document.addEventListener('click', () => {
            colsDropdownContent.classList.add('hidden');
            const visibilityDropdown = panel.querySelector('.cols-visibility-dropdown');
            if (visibilityDropdown) visibilityDropdown.classList.add('hidden');
        });
        colsDropdownContent.addEventListener('click', (e) => {
            e.stopPropagation();
        });

        searchSubmitBtn.addEventListener('click', async () => {
            const query = searchInput.value.trim();
            if (!query) return;

            const colChks = colsDropdownContent.querySelectorAll('.col-chk');
            const checkedCols = Array.from(colChks).filter(c => c.checked).map(c => c.value);

            searchClearBtn.classList.remove('hidden');

            const useRegex = panel.querySelector('.tab-search-regex-chk').checked;
            let regex = null;
            if (useRegex) {
                try {
                    regex = new RegExp(query, 'i');
                } catch (e) {
                    searchInfoText.innerHTML = `<span style="color: var(--accent-red); font-size: 11px;">Invalid Regex: ${escapeHtml(e.message)}</span>`;
                    return;
                }
            }

            if (searchMode === 'page') {
                const searchIndices = checkedCols.map(c => tab.headers.indexOf(c)).filter(idx => idx !== -1);
                const tbody = panel.querySelector('.spreadsheet-table tbody');
                const trs = tbody.querySelectorAll('tr');

                const visibleColIndices = tab.columnOrder.filter(idx => !tab.hiddenColumns.has(tab.headers[idx]));

                let matchCount = 0;
                trs.forEach(tr => {
                    if (tr.children.length <= 1) return;
                    let rowMatch = false;
                    const cells = Array.from(tr.querySelectorAll('td')).slice(1);

                    if (searchIndices.length > 0) {
                        for (let vIdx = 0; vIdx < visibleColIndices.length; vIdx++) {
                            const origColIdx = visibleColIndices[vIdx];
                            if (searchIndices.includes(origColIdx)) {
                                const cellVal = cells[vIdx] ? cells[vIdx].textContent : '';
                                const isMatch = useRegex ? regex.test(cellVal) : cellVal.toLowerCase().includes(query.toLowerCase());
                                if (isMatch) {
                                    rowMatch = true;
                                    break;
                                }
                            }
                        }
                    }

                    if (rowMatch) {
                        tr.style.display = '';
                        matchCount++;
                    } else {
                        tr.style.display = 'none';
                    }
                });

                searchInfoText.innerHTML = `Found <b>${matchCount}</b> matches on this page.`;
            } else {
                // File mode search - deactivate edit mode if running
                if (editModeActive) {
                    disableTableEditing(panel);
                    discardEdits(tab, panel);
                    editModeActive = false;
                }
                editModeToggleBtn.classList.add('hidden');

                const loader = panel.querySelector('.loader-overlay');
                loader.classList.remove('hidden');
                loader.querySelector('h3').textContent = 'Searching File';
                loader.querySelector('p').textContent = `Searching for "${query}" across all rows...`;

                try {
                    const colsParam = checkedCols.length === colChks.length ? '' : checkedCols.join(',');
                    const res = await fetch(`/api/file-search?filepath=${encodeURIComponent(tab.filepath)}&query=${encodeURIComponent(query)}&columns=${encodeURIComponent(colsParam)}&use_regex=${useRegex}`);
                    if (!res.ok) {
                        const errData = await res.json().catch(() => ({}));
                        throw new Error(errData.error || 'Search request failed');
                    }

                    const result = await res.json();
                    loader.classList.add('hidden');

                    if (result.status === 'success') {
                        const matches = result.matches;
                        searchInfoText.innerHTML = `Found <b>${matches.length}</b> matches in file.`;

                        const tbody = panel.querySelector('.spreadsheet-table tbody');
                        let tbodyHtml = '';
                        matches.forEach(m => {
                            tbodyHtml += `<tr><td>${m.line_num}</td>`;
                            tab.columnOrder.forEach(colIdx => {
                                const hName = tab.headers[colIdx];
                                if (tab.hiddenColumns.has(hName)) return; // skip hidden
                                const cellVal = m.cells[colIdx] !== undefined ? m.cells[colIdx] : '';
                                tbodyHtml += `<td title="${escapeHtml(cellVal)}">${escapeHtml(cellVal)}</td>`;
                            });
                            tbodyHtml += '</tr>';
                        });

                        const visibleColsCount = tab.columnOrder.filter(idx => !tab.hiddenColumns.has(tab.headers[idx])).length;
                        if (matches.length === 0) {
                            tbodyHtml = `<tr><td colspan="${visibleColsCount + 1}" style="text-align: center; color: var(--text-muted); font-style: italic;">No matches found in file</td></tr>`;
                        }
                        tbody.innerHTML = tbodyHtml;
                    }
                } catch (err) {
                    loader.classList.add('hidden');
                    alert(`Search failed: ${err.message}`);
                }
            }
        });

        searchClearBtn.addEventListener('click', () => {
            searchInput.value = '';
            searchClearBtn.classList.add('hidden');
            searchInfoText.innerHTML = '';
            editModeToggleBtn.classList.remove('hidden');
            loadTabData(tab.filepath);
        });
        
        // Delimiter override change handler
        delimiterSelect.addEventListener('change', async (e) => {
            const newDelimiter = e.target.value;
            panel.querySelector('.loader-overlay').classList.remove('hidden');
            try {
                const res = await fetch('/api/update-delimiter', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ filepath: tab.filepath, delimiter: newDelimiter })
                });
                if (!res.ok) throw new Error();
                
                // Show scanner details and start polling
                tab.loading = true;
                tab.currentPage = 1;
                
                // Clear any search filters
                searchInput.value = '';
                searchClearBtn.classList.add('hidden');
                searchInfoText.innerHTML = '';
                
                // Re-poll this file's indexing status
                pollIndexingStatus(tab.filepath);
            } catch (err) {
                alert('Failed to override delimiter.');
            }
        });

        // Pagination buttons handlers
        btnFirst.addEventListener('click', () => changePage(tab, 1));
        btnPrev.addEventListener('click', () => changePage(tab, tab.currentPage - 1));
        btnNext.addEventListener('click', () => changePage(tab, tab.currentPage + 1));
        btnLast.addEventListener('click', () => {
            const totalPages = Math.max(1, Math.ceil(tab.totalRows / tab.limit));
            changePage(tab, totalPages);
        });

        // Input page handle
        pageInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                let requestedPage = parseInt(pageInput.value);
                const totalPages = Math.max(1, Math.ceil(tab.totalRows / tab.limit));
                if (isNaN(requestedPage) || requestedPage < 1) requestedPage = 1;
                if (requestedPage > totalPages) requestedPage = totalPages;
                changePage(tab, requestedPage);
            }
        });

        // Page limit select handler
        const limitSelect = panel.querySelector('.pag-limit-select');
        if (limitSelect) {
            limitSelect.addEventListener('change', async () => {
                const val = limitSelect.value;
                if (val === 'All') {
                    if (tab.totalRows > 15000) {
                        const confirmLoad = confirm(`Warning: Displaying more than 15,000 rows (total: ${tab.totalRows.toLocaleString()}) may cause the browser to freeze or crash. Do you want to proceed?`);
                        if (!confirmLoad) {
                            // Revert select dropdown
                            limitSelect.value = tab.userLimit || (tab.limit === tab.totalRows ? 'All' : tab.limit.toString());
                            return;
                        }
                    }
                }
                
                // Discard local edits state if they switch page limits
                const editCount = Object.keys(tab.modifiedRows || {}).length;
                const delRowCount = tab.deletedRows ? tab.deletedRows.length : 0;
                const delColCount = tab.deletedCols ? tab.deletedCols.length : 0;
                if (editCount + delRowCount + delColCount > 0) {
                    if (!confirm('You have unsaved changes. Changing the page view will discard them. Proceed?')) {
                        limitSelect.value = tab.userLimit || (tab.limit === tab.totalRows ? 'All' : tab.limit.toString());
                        return;
                    }
                }
                
                tab.modifiedRows = {};
                tab.deletedRows = [];
                tab.deletedCols = [];
                panel.querySelector('.edits-floating-bar').classList.add('hidden');
                
                tab.userLimit = val;
                tab.currentPage = 1; // Reset to page 1
                await loadTabData(tab.filepath);
            });
        }

        el.tabsContentContainer.appendChild(panel);
    }

    function renderTabPanels() {
        const panels = el.tabsContentContainer.querySelectorAll('.file-preview-panel');
        panels.forEach(panel => {
            if (panel.id === `panel-${getSafeId(state.activeTabPath)}`) {
                panel.classList.remove('hidden');
            } else {
                panel.classList.add('hidden');
            }
        });
    }

    async function changePage(tab, newPage) {
        const hasUnsavedChanges = Object.keys(tab.modifiedRows || {}).length > 0 ||
            (tab.deletedRows && tab.deletedRows.length > 0) ||
            (tab.deletedCols && tab.deletedCols.length > 0);
        if (hasUnsavedChanges) {
            if (!confirm('You have unsaved edits on this page. Switching pages will discard them. Proceed?')) {
                return;
            }
        }
        
        const totalPages = Math.max(1, Math.ceil(tab.totalRows / tab.limit));
        if (newPage < 1 || newPage > totalPages || newPage === tab.currentPage) return;
        
        // Discard local edits state
        tab.modifiedRows = {};
        tab.deletedRows = [];
        tab.deletedCols = [];
        const panel = document.getElementById(`panel-${getSafeId(tab.filepath)}`);
        if (panel) {
            panel.querySelector('.page-input').value = newPage;
            panel.querySelector('.edits-floating-bar').classList.add('hidden');
            const editModeToggleBtn = panel.querySelector('.edit-mode-toggle-btn');
            if (editModeToggleBtn.classList.contains('active')) {
                editModeToggleBtn.classList.remove('active');
                editModeToggleBtn.classList.add('btn-secondary');
                editModeToggleBtn.classList.remove('btn-primary');
                editModeToggleBtn.innerHTML = `
                    <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px;height:12px;margin-right:4px;">
                        <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/>
                        <path d="M18.5 2.5a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>
                    </svg>
                    Allow Editing
                `;
            }
        }
        
        tab.currentPage = newPage;
        await loadTabData(tab.filepath);
    }

    async function loadTabData(filepath) {
        const tab = state.openTabs.find(t => t.filepath === filepath);
        if (!tab) return;
        
        const panel = document.getElementById(`panel-${getSafeId(filepath)}`);
        if (!panel) return;
        
        const loader = panel.querySelector('.loader-overlay');
        const rowsMeta = panel.querySelector('.rows-meta');
        const delimiterSelect = panel.querySelector('.delimiter-select');
        const totalPagesEl = panel.querySelector('.total-pages');
        const pageInput = panel.querySelector('.page-input');

        loader.classList.remove('hidden');
        
        // 1. Determine target limit before fetching
        let targetLimit = PAGE_LIMIT;
        if (tab.userLimit) {
            if (tab.userLimit === 'All') {
                targetLimit = tab.totalRows || 100;
            } else {
                targetLimit = parseInt(tab.userLimit);
            }
        }
        tab.limit = targetLimit;
        
        try {
            let res = await fetch(`/api/file-preview?filepath=${encodeURIComponent(filepath)}&page=${tab.currentPage}&limit=${tab.limit}`);
            if (!res.ok) throw new Error('Data load failed');
            
            let result = await res.json();
            
            if (result.status === 'indexing') {
                // Background process is compiling the index offsets.
                // Keep showing loader and ensure we register polling
                loader.querySelector('h3').textContent = 'Indexing In Progress';
                loader.querySelector('p').textContent = `Preparing fast offsets... ${result.progress}%`;
                loader.querySelector('.modal-progress-fill').style.width = `${result.progress}%`;
                
                pollIndexingStatus(filepath);
                return;
            }
            
            tab.loading = false;
            tab.totalRows = result.total_rows;
            tab.headers = result.headers;
            tab.delimiter = result.metadata.delimiter;
            
            // If user selected 'All' and we fetched with outdated count, fetch again with the actual count
            if (tab.userLimit === 'All' && tab.limit !== result.total_rows) {
                tab.limit = result.total_rows;
                res = await fetch(`/api/file-preview?filepath=${encodeURIComponent(filepath)}&page=${tab.currentPage}&limit=${tab.limit}`);
                if (!res.ok) throw new Error('Data load failed');
                result = await res.json();
            } else if (!tab.userLimit) {
                // Apply dynamic scaling based on column count only if user hasn't set a limit override
                let dynamicLimit = PAGE_LIMIT;
                const colCount = result.headers.length;
                if (colCount > 200) {
                    dynamicLimit = 15;
                } else if (colCount > 100) {
                    dynamicLimit = 30;
                } else if (colCount > 50) {
                    dynamicLimit = 50;
                }
                if (dynamicLimit !== tab.limit) {
                    tab.limit = dynamicLimit;
                    if (tab.targetRowHighlight !== undefined) {
                        const recalculatedPage = Math.floor(tab.targetRowHighlight / dynamicLimit) + 1;
                        if (recalculatedPage !== tab.currentPage) {
                            tab.currentPage = recalculatedPage;
                            res = await fetch(`/api/file-preview?filepath=${encodeURIComponent(filepath)}&page=${tab.currentPage}&limit=${tab.limit}`);
                            if (!res.ok) throw new Error('Data load failed');
                            result = await res.json();
                        }
                    }
                }
            }
            
            // Slice rows in case server returned more rows than our limit
            tab.data = result.rows.slice(0, tab.limit);
            
            // Initialize columnOrder and hiddenColumns state
            if (!tab.columnOrder || tab.columnOrder.length !== result.headers.length) {
                tab.columnOrder = Array.from({length: result.headers.length}, (_, i) => i);
            }
            if (!tab.hiddenColumns) {
                tab.hiddenColumns = new Set();
            }
            
            // Hide Loader
            loader.classList.add('hidden');
            fetchCacheInfo();
            
            // Populate columns dropdown checklist
            populateColumnsDropdown(tab, panel);
            
            // Populate visibility dropdown checklist
            populateVisibilityDropdown(tab, panel);
            
            // Update metadata bar details
            rowsMeta.textContent = result.total_rows.toLocaleString();
            delimiterSelect.value = result.metadata.delimiter;
            
            // Sync page limit select
            const limitSelect = panel.querySelector('.pag-limit-select');
            if (limitSelect) {
                limitSelect.value = tab.userLimit || (tab.limit === result.total_rows ? 'All' : tab.limit.toString());
            }
            
            const totalPages = Math.max(1, Math.ceil(result.total_rows / tab.limit));
            totalPagesEl.textContent = totalPages.toLocaleString();
            pageInput.value = tab.currentPage;
            
            // Draw Table
            renderTableGrid(panel, tab, tab.currentPage, tab.limit);
            
            // If there's an initial search query from Open & Jump, populate and filter
            if (tab.initialSearchQuery) {
                const searchInput = panel.querySelector('.tab-search-input');
                if (searchInput) {
                    searchInput.value = tab.initialSearchQuery;
                    panel.querySelector('.tab-search-clear-btn').classList.remove('hidden');
                    panel.querySelector('.tab-search-submit-btn').click();
                }
                delete tab.initialSearchQuery;
            }
            
            // Highlight a target row if set in session state
            if (tab.targetRowHighlight !== undefined) {
                highlightRowInTable(panel, tab.targetRowHighlight);
                // Clear highlight to prevent repeated triggers
                delete tab.targetRowHighlight;
            }
            
        } catch (err) {
            loader.querySelector('h3').textContent = 'Error Loading File';
            loader.querySelector('p').textContent = err.message;
            loader.querySelector('.modal-progress-fill').style.backgroundColor = 'var(--accent-red)';
        }
    }

    function renderTableGrid(panel, tab, pageNum, limitVal) {
        const thead = panel.querySelector('.spreadsheet-table thead');
        const tbody = panel.querySelector('.spreadsheet-table tbody');
        const headers = tab.headers;
        const rows = tab.data;
        
        if (!tab.columnOrder || tab.columnOrder.length !== headers.length) {
            tab.columnOrder = Array.from({length: headers.length}, (_, i) => i);
        }
        if (!tab.hiddenColumns) {
            tab.hiddenColumns = new Set();
        }
        if (!tab.deletedRows) tab.deletedRows = [];
        if (!tab.deletedCols) tab.deletedCols = [];
        
        // 1. Draw Headers with drag & drop support
        let headersHtml = '<tr><th>#</th>';
        tab.columnOrder.forEach(colIdx => {
            const hName = headers[colIdx];
            if (tab.hiddenColumns.has(hName)) return; // skip hidden
            
            const isColDeleted = tab.deletedCols.includes(hName);
            const colDelClass = isColDeleted ? 'col-deleted' : '';
            
            headersHtml += `<th draggable="true" data-col-idx="${colIdx}" class="col-header-cell ${colDelClass}" style="position: relative;">
                <span class="col-name">${escapeHtml(hName)}</span>
                <button type="button" class="col-delete-btn" title="Delete Column" data-col-name="${escapeHtml(hName)}" style="position: absolute; right: 4px; top: 50%; transform: translateY(-50%);">&times;</button>
            </th>`;
        });
        headersHtml += '</tr>';
        thead.innerHTML = headersHtml;
        
        // 2. Draw Rows
        let tbodyHtml = '';
        const startingIndex = (pageNum - 1) * limitVal + 1;
        
        rows.forEach((row, i) => {
            const rowIndex = startingIndex + i;
            const rowDataIdx = rowIndex - 1; // original file row index
            const isRowDeleted = tab.deletedRows.includes(rowDataIdx);
            const rowDelClass = isRowDeleted ? 'row-deleted' : '';
            
            tbodyHtml += `<tr id="tr-idx-${rowIndex}" data-row-idx="${rowDataIdx}" class="${rowDelClass}">
                <td class="row-index-cell">
                    <span class="row-num">${rowIndex.toLocaleString()}</span>
                    <button type="button" class="row-delete-btn" title="Delete Row" data-row-idx="${rowDataIdx}">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px;height:12px;">
                            <polyline points="3 6 5 6 21 6"></polyline>
                            <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                        </svg>
                    </button>
                </td>`;
            
            tab.columnOrder.forEach(colIdx => {
                const hName = headers[colIdx];
                if (tab.hiddenColumns.has(hName)) return; // skip hidden
                
                const isColDeleted = tab.deletedCols.includes(hName);
                const colDelClass = isColDeleted ? 'col-deleted' : '';
                
                const cellVal = row[colIdx] !== undefined ? row[colIdx] : '';
                tbodyHtml += `<td title="${escapeHtml(cellVal)}" class="${colDelClass}">${escapeHtml(cellVal)}</td>`;
            });
            tbodyHtml += '</tr>';
        });
        
        const visibleColsCount = tab.columnOrder.filter(idx => !tab.hiddenColumns.has(headers[idx])).length;
        if (rows.length === 0) {
            tbodyHtml = `<tr><td colspan="${visibleColsCount + 1}" style="text-align: center; color: var(--text-muted); font-style: italic;">No rows on this page</td></tr>`;
        }
        
        tbody.innerHTML = tbodyHtml;
        
        setupHeaderDragAndDrop(panel, tab);
        
        const editModeToggleBtn = panel.querySelector('.edit-mode-toggle-btn');
        if (editModeToggleBtn && editModeToggleBtn.classList.contains('active')) {
            if (typeof panel.enableTableEditing === 'function') {
                panel.enableTableEditing(panel, tab);
            }
        }
    }

    let dragSrcElement = null;
    
    function setupHeaderDragAndDrop(panel, tab) {
        const ths = panel.querySelectorAll('.spreadsheet-table th[draggable="true"]');
        
        ths.forEach(th => {
            th.addEventListener('dragstart', (e) => {
                dragSrcElement = th;
                th.classList.add('dragging');
                e.dataTransfer.effectAllowed = 'move';
                e.dataTransfer.setData('text/plain', th.dataset.colIdx);
            });
            
            th.addEventListener('dragover', (e) => {
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                
                const rect = th.getBoundingClientRect();
                const relX = e.clientX - rect.left;
                if (relX < rect.width / 2) {
                    th.classList.add('drag-over-left');
                    th.classList.remove('drag-over-right');
                } else {
                    th.classList.add('drag-over-right');
                    th.classList.remove('drag-over-left');
                }
            });
            
            th.addEventListener('dragleave', () => {
                th.classList.remove('drag-over-left', 'drag-over-right');
            });
            
            th.addEventListener('drop', (e) => {
                e.stopPropagation();
                e.preventDefault();
                
                th.classList.remove('drag-over-left', 'drag-over-right');
                if (dragSrcElement && dragSrcElement !== th) {
                    const srcIdx = parseInt(dragSrcElement.dataset.colIdx);
                    const destIdx = parseInt(th.dataset.colIdx);
                    
                    const srcVisualIdx = tab.columnOrder.indexOf(srcIdx);
                    const destVisualIdx = tab.columnOrder.indexOf(destIdx);
                    
                    const rect = th.getBoundingClientRect();
                    const relX = e.clientX - rect.left;
                    let targetVisualIdx = destVisualIdx;
                    if (relX >= rect.width / 2) {
                        targetVisualIdx += 1;
                    }
                    
                    tab.columnOrder.splice(srcVisualIdx, 1);
                    
                    let adjustedTargetIdx = targetVisualIdx;
                    if (srcVisualIdx < targetVisualIdx) {
                        adjustedTargetIdx -= 1;
                    }
                    
                    tab.columnOrder.splice(adjustedTargetIdx, 0, srcIdx);
                    
                    renderTableGrid(panel, tab, tab.currentPage, tab.limit);
                }
            });
            
            th.addEventListener('dragend', () => {
                th.classList.remove('dragging');
                ths.forEach(item => item.classList.remove('drag-over-left', 'drag-over-right'));
            });
        });
    }

    function populateVisibilityDropdown(tab, panel) {
        const visibilityDropdown = panel.querySelector('.cols-visibility-dropdown');
        const visibilityBtn = panel.querySelector('.cols-visibility-btn');
        if (!visibilityDropdown) return;
        
        // Check if we need to rebuild the visibility dropdown checklist
        const currentChks = visibilityDropdown.querySelectorAll('.col-vis-chk');
        let needsRebuild = currentChks.length !== tab.headers.length;
        if (!needsRebuild) {
            for (let i = 0; i < tab.headers.length; i++) {
                if (currentChks[i].value !== tab.headers[i]) {
                    needsRebuild = true;
                    break;
                }
            }
        }
        
        if (!needsRebuild) {
            // Sync check states with tab.hiddenColumns and update button text
            const showAllChk = visibilityDropdown.querySelector('.visibility-all-chk');
            
            currentChks.forEach(chk => {
                chk.checked = !tab.hiddenColumns.has(chk.value);
            });
            
            const hiddenCount = tab.hiddenColumns.size;
            const visibleCount = tab.headers.length - hiddenCount;
            
            if (hiddenCount === 0) {
                visibilityBtn.innerHTML = `Visibility (All) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`;
                if (showAllChk) showAllChk.checked = true;
            } else if (visibleCount === 0) {
                visibilityBtn.innerHTML = `Visibility (None) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`;
                if (showAllChk) showAllChk.checked = false;
            } else {
                visibilityBtn.innerHTML = `Visibility (${visibleCount} visible) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`;
                if (showAllChk) showAllChk.checked = false;
            }
            return;
        }
        
        visibilityDropdown.innerHTML = '';
        
        // Add search input wrapper at the top
        const searchWrapper = document.createElement('div');
        searchWrapper.className = 'cols-search-wrapper';
        searchWrapper.style.paddingBottom = '6px';
        searchWrapper.style.borderBottom = '1px solid var(--border-color)';
        searchWrapper.style.marginBottom = '6px';
        searchWrapper.innerHTML = `<input type="text" placeholder="Search columns..." class="cols-search-input" style="width: 100%; background: var(--bg-main); border: 1px solid var(--border-color); color: var(--text-primary); border-radius: var(--radius-sm); padding: 3px 6px; font-size: 11px; outline: none;">`;
        visibilityDropdown.appendChild(searchWrapper);
        
        const showAllLabel = document.createElement('label');
        showAllLabel.innerHTML = `<input type="checkbox" checked class="visibility-all-chk"> <b>[Show All]</b>`;
        visibilityDropdown.appendChild(showAllLabel);
        
        tab.headers.forEach(h => {
            const label = document.createElement('label');
            label.innerHTML = `<input type="checkbox" value="${escapeHtml(h)}" checked class="col-vis-chk"> ${escapeHtml(h)}`;
            visibilityDropdown.appendChild(label);
        });
        
        const showAllChk = showAllLabel.querySelector('input');
        const colChks = visibilityDropdown.querySelectorAll('.col-vis-chk');
        
        function updateBtnText() {
            const hiddenCount = tab.hiddenColumns.size;
            const visibleCount = tab.headers.length - hiddenCount;
            
            if (hiddenCount === 0) {
                visibilityBtn.innerHTML = `Visibility (All) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`;
                showAllChk.checked = true;
            } else if (visibleCount === 0) {
                visibilityBtn.innerHTML = `Visibility (None) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`;
                showAllChk.checked = false;
            } else {
                visibilityBtn.innerHTML = `Visibility (${visibleCount} visible) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`;
                showAllChk.checked = false;
            }
        }
        
        showAllChk.addEventListener('change', () => {
            const state = showAllChk.checked;
            // Only select visible checkboxes if a search filter is active
            const visibleChks = Array.from(visibilityDropdown.querySelectorAll('label'))
                .filter(lbl => lbl.style.display !== 'none')
                .map(lbl => lbl.querySelector('.col-vis-chk'))
                .filter(chk => chk !== null);
                
            visibleChks.forEach(c => {
                c.checked = state;
                if (state) {
                    tab.hiddenColumns.delete(c.value);
                } else {
                    tab.hiddenColumns.add(c.value);
                }
            });
            updateBtnText();
            renderTableGrid(panel, tab, tab.currentPage, tab.limit);
        });
        
        colChks.forEach(chk => {
            chk.checked = !tab.hiddenColumns.has(chk.value);
            
            chk.addEventListener('change', () => {
                if (chk.checked) {
                    tab.hiddenColumns.delete(chk.value);
                } else {
                    tab.hiddenColumns.add(chk.value);
                }
                updateBtnText();
                renderTableGrid(panel, tab, tab.currentPage, tab.limit);
            });
        });
        
        // Implement filter typing behavior
        const searchInput = searchWrapper.querySelector('.cols-search-input');
        searchInput.addEventListener('input', () => {
            const query = searchInput.value.toLowerCase().trim();
            const labels = visibilityDropdown.querySelectorAll('label');
            labels.forEach(lbl => {
                if (lbl.querySelector('.visibility-all-chk')) return;
                
                const text = lbl.textContent.toLowerCase();
                if (text.includes(query)) {
                    lbl.style.display = 'flex';
                } else {
                    lbl.style.display = 'none';
                }
            });
        });
        
        if (!visibilityBtn.dataset.listenerAttached) {
            visibilityBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                visibilityDropdown.classList.toggle('hidden');
                if (!visibilityDropdown.classList.contains('hidden')) {
                    const sInput = visibilityDropdown.querySelector('.cols-search-input');
                    if (sInput) {
                        sInput.value = '';
                        sInput.dispatchEvent(new Event('input'));
                        setTimeout(() => sInput.focus(), 50);
                    }
                }
            });
            
            visibilityDropdown.addEventListener('click', (e) => {
                e.stopPropagation();
            });
            visibilityBtn.dataset.listenerAttached = 'true';
        }
        
        updateBtnText();
    }

    function escapeHtml(str) {
        if (typeof str !== 'string') return str;
        return str
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    }

    function highlightRowInTable(panel, targetRowIdx) {
        // targetRowIdx is 0-indexed data row index
        const fileRowIdx = targetRowIdx + 1 + 1; // offset header line
        const targetTrId = `tr-idx-${targetRowIdx + 1}`; // spreadsheet rows display index
        
        setTimeout(() => {
            const tr = panel.querySelector(`#${targetTrId}`);
            if (tr) {
                // Clear any previous highlights
                panel.querySelectorAll('.spreadsheet-table tr').forEach(r => r.classList.remove('highlighted-row'));
                // Highlight row
                tr.classList.add('highlighted-row');
                // Scroll into view inside viewport
                tr.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
        }, 150);
    }

    // ==========================================
    // PARALLEL STREAMING GLOBAL SEARCH (SSE)
    // ==========================================

    function showGlobalSearchTab() {
        // Deselect tabs in tabsBar
        const tabItems = el.tabsBar.querySelectorAll('.tab-item');
        tabItems.forEach(item => item.classList.remove('active'));
        
        // Hide file panels
        const panels = el.tabsContentContainer.querySelectorAll('.file-preview-panel');
        panels.forEach(p => p.classList.add('hidden'));
        
        // Show Search Panel
        el.globalSearchPanel.classList.remove('hidden');
        el.globalSearchTabBtn.classList.add('active');
        state.activeTabPath = 'search';
    }

    function closeGlobalSearchTab() {
        el.globalSearchPanel.classList.add('hidden');
        el.globalSearchTabBtn.classList.remove('active');
        
        // Restore active tab if we have one
        if (state.openTabs.length > 0) {
            // Find last active or default to index 0
            const activeTab = state.openTabs.find(t => t.active) || state.openTabs[0];
            setActiveTab(activeTab.filepath);
        } else {
            el.emptyWorkspace.classList.remove('hidden');
            el.tabsContentContainer.classList.add('hidden');
            state.activeTabPath = null;
        }
    }

    function triggerGlobalSearch(e) {
        e.preventDefault();
        
        if (!state.currentFolderPath) {
            alert('Please select a workspace folder first!');
            return;
        }

        const query = el.globalSearchQuery.value.trim();
        if (!query) return;

        // Cancel existing search stream if active
        if (state.searchEventSource) {
            cancelGlobalSearch();
        }

        // Configure Search State
        state.activeSearchId = generateUUID();
        
        // Toggle view states
        el.searchEmptyState.classList.add('hidden');
        el.searchResultsTableContainer.classList.remove('hidden');
        el.searchProgressBar.classList.remove('hidden');
        el.cancelSearchBtn.classList.remove('hidden');
        el.startSearchBtn.classList.add('hidden');
        
        // Reset Progress UI
        const progressFill = el.searchProgressBar.querySelector('.progress-fill');
        progressFill.className = 'progress-fill indet'; // Reset to indeterminate animation
        el.searchStatusText.textContent = 'Searching...';
        el.searchResultsBody.innerHTML = '';

        // Start SSE Connection
        const url = `/api/global-search?folder_path=${encodeURIComponent(state.currentFolderPath)}&query=${encodeURIComponent(query)}&search_id=${state.activeSearchId}`;
        state.searchEventSource = new EventSource(url);
        
        let matchCount = 0;

        state.searchEventSource.onmessage = (event) => {
            const response = JSON.parse(event.data);
            
            if (response.type === 'status') {
                el.searchStatusText.textContent = response.message;
            } else if (response.type === 'match') {
                matchCount++;
                renderSearchMatchRow(response.data);
            } else if (response.type === 'error') {
                el.searchStatusText.textContent = `Error in file: ${response.filename} (${response.error})`;
            }
        };

        state.searchEventSource.onerror = (err) => {
            // SSE closed by server or connection dropped
            closeSSEConnection();
            el.searchStatusText.textContent = `Search completed. Total matches: ${matchCount}`;
            progressFill.className = 'progress-fill';
            progressFill.style.width = '100%';
            
            el.cancelSearchBtn.classList.add('hidden');
            el.startSearchBtn.classList.remove('hidden');
        };
    }

    async function cancelGlobalSearch() {
        if (!state.activeSearchId) return;

        const originalSearchId = state.activeSearchId;
        closeSSEConnection();
        
        // Reset Search buttons
        el.cancelSearchBtn.classList.add('hidden');
        el.startSearchBtn.classList.remove('hidden');
        
        el.searchStatusText.textContent = 'Canceling backend workers...';
        
        try {
            await fetch('/api/cancel-search', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ search_id: originalSearchId })
            });
            el.searchStatusText.textContent = 'Search canceled.';
        } catch (err) {
            console.error('Failed to cancel search:', err);
            el.searchStatusText.textContent = 'Search halted.';
        }
        
        const progressFill = el.searchProgressBar.querySelector('.progress-fill');
        progressFill.className = 'progress-fill';
        progressFill.style.width = '0%';
    }

    function closeSSEConnection() {
        if (state.searchEventSource) {
            state.searchEventSource.close();
            state.searchEventSource = null;
        }
    }

    function renderSearchMatchRow(match) {
        const tr = document.createElement('tr');
        
        // Format snippet cells
        const maxCellsShow = 5;
        let snippet = match.cells.slice(0, maxCellsShow).join(' | ');
        if (match.cells.length > maxCellsShow) snippet += ' ...';
        
        tr.innerHTML = `
            <td><b>${escapeHtml(match.filename)}</b></td>
            <td>Row ${match.line_num.toLocaleString()}</td>
            <td class="match-cell" title="${escapeHtml(match.cells.join(', '))}">
                ${escapeHtml(snippet)}
            </td>
            <td>
                <button class="btn btn-sm btn-primary jump-to-row-btn">
                    Open & Jump
                </button>
            </td>
        `;
        
        // Open & Jump button handler
        tr.querySelector('.jump-to-row-btn').addEventListener('click', () => {
            jumpToSearchResult(match);
        });
        
        el.searchResultsBody.appendChild(tr);
    }

    function jumpToSearchResult(match) {
        // Escape Global Search Window
        el.globalSearchPanel.classList.add('hidden');
        el.globalSearchTabBtn.classList.remove('active');

        // Calculate the page containing the match row
        const rowIdx = match.row_idx; // 0-indexed data row
        const fileLimit = getFileLimit(match.filepath);
        const targetPage = Math.floor(rowIdx / fileLimit) + 1;
        
        const queryVal = el.globalSearchQuery.value.trim();
        
        // Open/find tab
        let tab = state.openTabs.find(t => t.filepath === match.filepath);
        
        if (!tab) {
            // Register target row and page for initialization
            tab = {
                filepath: match.filepath,
                filename: match.filename,
                currentPage: targetPage,
                limit: fileLimit,
                totalRows: 0,
                headers: [],
                delimiter: ',',
                data: [],
                loading: true,
                targetRowHighlight: rowIdx, // Custom state property
                initialSearchQuery: queryVal // Custom query property
            };
            state.openTabs.push(tab);
            createTabPanelDOM(tab);
            setActiveTab(match.filepath);
        } else {
            // Tab already exists. Update page, query, and highlight target before activating
            tab.targetRowHighlight = rowIdx;
            tab.initialSearchQuery = queryVal;
            if (tab.currentPage !== targetPage) {
                tab.currentPage = targetPage;
                tab.modifiedRows = {};
                tab.deletedRows = [];
                tab.deletedCols = [];
            }
            
            // Switch tab (triggers loadTabData once for the target page)
            setActiveTab(match.filepath);
        }
    }

    function populateColumnsDropdown(tab, panel) {
        const colsDropdownContent = panel.querySelector('.cols-dropdown-content');
        const colsDropdownBtn = panel.querySelector('.cols-dropdown-btn');
        if (!colsDropdownContent) return;
        
        // Check if we need to rebuild the columns dropdown checklist
        const currentChks = colsDropdownContent.querySelectorAll('.col-chk');
        let needsRebuild = currentChks.length !== tab.headers.length;
        if (!needsRebuild) {
            for (let i = 0; i < tab.headers.length; i++) {
                if (currentChks[i].value !== tab.headers[i]) {
                    needsRebuild = true;
                    break;
                }
            }
        }
        
        if (!needsRebuild) {
            // Just update button text to ensure it's correct
            const selectAllChk = colsDropdownContent.querySelector('.select-all-cols-chk');
            const checkedCount = Array.from(currentChks).filter(c => c.checked).length;
            if (checkedCount === currentChks.length) {
                colsDropdownBtn.innerHTML = `Columns (All) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                if (selectAllChk) selectAllChk.checked = true;
            } else if (checkedCount === 0) {
                colsDropdownBtn.innerHTML = `Columns (None) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                if (selectAllChk) selectAllChk.checked = false;
            } else {
                colsDropdownBtn.innerHTML = `Columns (${checkedCount} selected) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                if (selectAllChk) selectAllChk.checked = false;
            }
            return;
        }
        
        colsDropdownContent.innerHTML = '';
        
        // Add search input wrapper at the top
        const searchWrapper = document.createElement('div');
        searchWrapper.className = 'cols-search-wrapper';
        searchWrapper.style.paddingBottom = '6px';
        searchWrapper.style.borderBottom = '1px solid var(--border-color)';
        searchWrapper.style.marginBottom = '6px';
        searchWrapper.innerHTML = `<input type="text" placeholder="Search columns..." class="cols-search-input" style="width: 100%; background: var(--bg-main); border: 1px solid var(--border-color); color: var(--text-primary); border-radius: var(--radius-sm); padding: 3px 6px; font-size: 11px; outline: none;">`;
        colsDropdownContent.appendChild(searchWrapper);
        
        const selectAllLabel = document.createElement('label');
        selectAllLabel.innerHTML = `<input type="checkbox" checked class="select-all-cols-chk"> <b>[Select All]</b>`;
        colsDropdownContent.appendChild(selectAllLabel);
        
        tab.headers.forEach(h => {
            const label = document.createElement('label');
            label.innerHTML = `<input type="checkbox" value="${escapeHtml(h)}" checked class="col-chk"> ${escapeHtml(h)}`;
            colsDropdownContent.appendChild(label);
        });
        
        const selectAllChk = selectAllLabel.querySelector('input');
        const colChks = colsDropdownContent.querySelectorAll('.col-chk');
        
        function updateBtnText() {
            const checkedCount = Array.from(colChks).filter(c => c.checked).length;
            if (checkedCount === colChks.length) {
                colsDropdownBtn.innerHTML = `Columns (All) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                selectAllChk.checked = true;
            } else if (checkedCount === 0) {
                colsDropdownBtn.innerHTML = `Columns (None) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                selectAllChk.checked = false;
            } else {
                colsDropdownBtn.innerHTML = `Columns (${checkedCount} selected) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                selectAllChk.checked = false;
            }
        }
        
        selectAllChk.addEventListener('change', () => {
            const state = selectAllChk.checked;
            // Only select visible checkboxes if a search filter is active
            const visibleChks = Array.from(colsDropdownContent.querySelectorAll('label'))
                .filter(lbl => lbl.style.display !== 'none')
                .map(lbl => lbl.querySelector('.col-chk'))
                .filter(chk => chk !== null);
                
            visibleChks.forEach(c => c.checked = state);
            updateBtnText();
        });
        
        colChks.forEach(chk => {
            chk.addEventListener('change', () => {
                updateBtnText();
            });
        });
        
        // Implement filter typing behavior
        const searchInput = searchWrapper.querySelector('.cols-search-input');
        searchInput.addEventListener('input', () => {
            const query = searchInput.value.toLowerCase().trim();
            const labels = colsDropdownContent.querySelectorAll('label');
            labels.forEach(lbl => {
                if (lbl.querySelector('.select-all-cols-chk')) return;
                
                const text = lbl.textContent.toLowerCase();
                if (text.includes(query)) {
                    lbl.style.display = 'flex';
                } else {
                    lbl.style.display = 'none';
                }
            });
        });
        
        updateBtnText();
    }

    function openFindReplaceModal() {
        if (!state.currentFolderPath) {
            alert('Please select a workspace folder first!');
            return;
        }
        el.findReplaceModal.classList.remove('hidden');
        
        const activeTab = state.openTabs.find(t => t.filepath === state.activeTabPath);
        el.frColsDropdown.innerHTML = '';
        
        if (activeTab) {
            el.frScope.value = 'file';
            el.frScope.querySelector('option[value="file"]').disabled = false;
            el.frColsBtn.disabled = false;
            
            // Add search input wrapper at the top
            const searchWrapper = document.createElement('div');
            searchWrapper.className = 'cols-search-wrapper';
            searchWrapper.style.paddingBottom = '6px';
            searchWrapper.style.borderBottom = '1px solid var(--border-color)';
            searchWrapper.style.marginBottom = '6px';
            searchWrapper.innerHTML = `<input type="text" placeholder="Search columns..." class="cols-search-input" style="width: 100%; background: var(--bg-main); border: 1px solid var(--border-color); color: var(--text-primary); border-radius: var(--radius-sm); padding: 3px 6px; font-size: 11px; outline: none;">`;
            el.frColsDropdown.appendChild(searchWrapper);
            
            // Populate columns dropdown in Find & Replace modal
            const selectAllLabel = document.createElement('label');
            selectAllLabel.innerHTML = `<input type="checkbox" checked class="fr-select-all-cols-chk"> <b>[Select All]</b>`;
            el.frColsDropdown.appendChild(selectAllLabel);
            
            activeTab.headers.forEach(h => {
                const label = document.createElement('label');
                label.innerHTML = `<input type="checkbox" value="${escapeHtml(h)}" checked class="fr-col-chk"> ${escapeHtml(h)}`;
                el.frColsDropdown.appendChild(label);
            });
            
            const selectAllChk = selectAllLabel.querySelector('input');
            const colChks = el.frColsDropdown.querySelectorAll('.fr-col-chk');
            
            function updateBtnText() {
                const checkedCount = Array.from(colChks).filter(c => c.checked).length;
                if (checkedCount === colChks.length) {
                    el.frColsBtn.innerHTML = `Columns (All) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                    selectAllChk.checked = true;
                } else if (checkedCount === 0) {
                    el.frColsBtn.innerHTML = `Columns (None) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                    selectAllChk.checked = false;
                } else {
                    el.frColsBtn.innerHTML = `Columns (${checkedCount} selected) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
                    selectAllChk.checked = false;
                }
            }
            
            selectAllChk.addEventListener('change', () => {
                const state = selectAllChk.checked;
                // Only select visible checkboxes if search filter is active
                const visibleChks = Array.from(el.frColsDropdown.querySelectorAll('label'))
                    .filter(lbl => lbl.style.display !== 'none')
                    .map(lbl => lbl.querySelector('.fr-col-chk'))
                    .filter(chk => chk !== null);
                    
                visibleChks.forEach(c => c.checked = state);
                updateBtnText();
            });
            
            colChks.forEach(chk => {
                chk.addEventListener('change', updateBtnText);
            });
            
            // Implement filter typing behavior
            const searchInput = searchWrapper.querySelector('.cols-search-input');
            searchInput.addEventListener('input', () => {
                const query = searchInput.value.toLowerCase().trim();
                const labels = el.frColsDropdown.querySelectorAll('label');
                labels.forEach(lbl => {
                    if (lbl.querySelector('.fr-select-all-cols-chk')) return;
                    
                    const text = lbl.textContent.toLowerCase();
                    if (text.includes(query)) {
                        lbl.style.display = 'flex';
                    } else {
                        lbl.style.display = 'none';
                    }
                });
            });
            
            updateBtnText();
        } else {
            el.frScope.value = 'folder';
            el.frScope.querySelector('option[value="file"]').disabled = true;
            el.frColsBtn.disabled = true;
            el.frColsBtn.innerHTML = `Columns (N/A) <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:10px;height:10px;margin-left:4px;"><polyline points="6 9 12 15 18 9"/></svg>`;
        }
    }
    
    function closeFindReplaceModal() {
        el.findReplaceModal.classList.add('hidden');
        el.frColsDropdown.classList.add('hidden');
    }
    
    async function executeFindReplace() {
        const scope = el.frScope.value;
        const findText = el.frFind.value.trim();
        const replaceText = el.frReplace.value;
        const useRegex = document.getElementById('fr-regex').checked;
        
        if (!findText) {
            alert('Find Text cannot be empty!');
            return;
        }
        
        const colChks = el.frColsDropdown.querySelectorAll('.fr-col-chk');
        const checkedCols = Array.from(colChks).filter(c => c.checked).map(c => c.value);
        const columns = checkedCols.length === colChks.length ? '' : checkedCols.join(',');
        
        const confirmMsg = scope === 'file' 
            ? `Are you sure you want to replace "${findText}" with "${replaceText}" in the active file?`
            : `WARNING: This will replace "${findText}" with "${replaceText}" across ALL CSV files in the folder "${state.currentFolderPath}". Are you sure you want to proceed?`;
            
        if (!confirm(confirmMsg)) return;
        
        closeFindReplaceModal();
        
        let loader = null;
        const activeTab = state.openTabs.find(t => t.filepath === state.activeTabPath);
        if (activeTab) {
            const panel = document.getElementById(`panel-${getSafeId(activeTab.filepath)}`);
            if (panel) {
                loader = panel.querySelector('.loader-overlay');
                if (loader) {
                    loader.classList.remove('hidden');
                    loader.querySelector('h3').textContent = 'Executing Find & Replace';
                    loader.querySelector('p').textContent = 'Applying changes to files...';
                }
            }
        }
        
        try {
            const res = await fetch('/api/find-replace', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    scope: scope,
                    filepath: state.activeTabPath || '',
                    folder_path: state.currentFolderPath,
                    find_text: findText,
                    replace_text: replaceText,
                    columns: columns,
                    use_regex: useRegex
                })
            });
            
            if (!res.ok) {
                const errData = await res.json().catch(() => ({}));
                throw new Error(errData.error || 'Find & Replace failed');
            }
            const result = await res.json();
            
            if (loader) loader.classList.add('hidden');
            
            alert(`Find & Replace Complete!\nUpdated ${result.files_updated} file(s) with ${result.replacements_count} replacement(s).`);
            
            // Refresh list of files to show updated sizes and row counts
            selectFolder(state.currentFolderPath);
            
            // Reload active tab data if its file was modified
            if (activeTab && result.updated_filenames.includes(activeTab.filename)) {
                loadTabData(activeTab.filepath);
            }
        } catch (err) {
            if (loader) loader.classList.add('hidden');
            alert(`Error during Find & Replace: ${err.message}`);
        }
    }

    function showEditsDiffSummary(tab, panel, floatingBar, disableTableEditing, clearEditModeActive) {
        el.diffSummaryBody.innerHTML = '';
        
        const modifiedKeys = Object.keys(tab.modifiedRows).map(Number).sort((a, b) => a - b);
        
        // 1. Render cell modifications
        modifiedKeys.forEach(rowIdx => {
            const newRowValues = tab.modifiedRows[rowIdx];
            const pageOffset = rowIdx % tab.limit;
            const originalRow = tab.data[pageOffset];
            
            newRowValues.forEach((newVal, colIdx) => {
                const origVal = originalRow[colIdx] !== undefined ? originalRow[colIdx] : '';
                if (newVal !== origVal) {
                    const tr = document.createElement('tr');
                    const colName = tab.headers[colIdx] || `Col ${colIdx + 1}`;
                    
                    tr.innerHTML = `
                        <td>Line ${rowIdx + 2}</td> <!-- 1-indexed file line: data row + header line + 1 -->
                        <td><b>${escapeHtml(colName)}</b></td>
                        <td class="diff-cell-removed">${escapeHtml(origVal)}</td>
                        <td class="diff-cell-added">${escapeHtml(newVal)}</td>
                    `;
                    el.diffSummaryBody.appendChild(tr);
                }
            });
        });

        // 2. Render row deletions
        if (tab.deletedRows && tab.deletedRows.length > 0) {
            tab.deletedRows.forEach(rowIdx => {
                const tr = document.createElement('tr');
                const pageOffset = rowIdx % tab.limit;
                const originalRow = tab.data[pageOffset] || [];
                const rowPreview = originalRow.slice(0, 3).join(', ') + (originalRow.length > 3 ? '...' : '');
                
                tr.innerHTML = `
                    <td>Line ${rowIdx + 2}</td>
                    <td><span style="background: rgba(244,63,94,0.15); color: #fda4af; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 500;">Row Deletion</span></td>
                    <td class="diff-cell-removed">${escapeHtml(rowPreview)}</td>
                    <td style="color: var(--accent-red); font-weight: 600;">[Row Deleted]</td>
                `;
                el.diffSummaryBody.appendChild(tr);
            });
        }

        // 3. Render column deletions
        if (tab.deletedCols && tab.deletedCols.length > 0) {
            tab.deletedCols.forEach(colName => {
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td>-</td>
                    <td><span style="background: rgba(244,63,94,0.15); color: #fda4af; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 500;">Column Deletion</span></td>
                    <td class="diff-cell-removed">${escapeHtml(colName)}</td>
                    <td style="color: var(--accent-red); font-weight: 600;">[Column Deleted]</td>
                `;
                el.diffSummaryBody.appendChild(tr);
            });
        }
        
        // 4. Reset save destination controls
        const saveModeRadios = document.getElementsByName('save-mode');
        const saveAsContainer = document.getElementById('saveas-path-container');
        const saveAsInput = document.getElementById('saveas-filepath-input');
        
        saveModeRadios.forEach(radio => {
            if (radio.value === 'overwrite') {
                radio.checked = true;
            }
        });
        if (saveAsContainer) saveAsContainer.classList.add('hidden');
        if (saveAsInput) {
            const currentPath = tab.filepath;
            const extIdx = currentPath.lastIndexOf('.');
            let suggestedPath = currentPath;
            if (extIdx !== -1) {
                suggestedPath = currentPath.substring(0, extIdx) + '_edited' + currentPath.substring(extIdx);
            } else {
                suggestedPath = currentPath + '_edited.csv';
            }
            saveAsInput.value = suggestedPath;
        }

        el.diffSummaryModal.classList.remove('hidden');
        
        // 5. Bind Save Confirmation handler
        const confirmSaveBtn = document.getElementById('confirm-save-btn');
        const newConfirmSaveBtn = confirmSaveBtn.cloneNode(true);
        confirmSaveBtn.parentNode.replaceChild(newConfirmSaveBtn, confirmSaveBtn);
        
        newConfirmSaveBtn.addEventListener('click', async () => {
            const selectedSaveMode = document.querySelector('input[name="save-mode"]:checked').value;
            const destFilepath = selectedSaveMode === 'saveas' ? saveAsInput.value.trim() : tab.filepath;
            
            if (selectedSaveMode === 'saveas' && !destFilepath) {
                alert('Please enter a valid destination file path.');
                return;
            }
            
            el.diffSummaryModal.classList.add('hidden');
            
            const loader = panel.querySelector('.loader-overlay');
            loader.classList.remove('hidden');
            loader.querySelector('h3').textContent = 'Saving Changes';
            loader.querySelector('p').textContent = 'Rewriting file rows...';
            
            const editsList = modifiedKeys.map(rowIdx => ({
                row_idx: rowIdx,
                cells: tab.modifiedRows[rowIdx]
            }));
            
            try {
                const res = await fetch('/api/save-edits', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        filepath: tab.filepath,
                        dest_filepath: destFilepath,
                        edits: editsList,
                        deleted_rows: tab.deletedRows || [],
                        deleted_cols: tab.deletedCols || []
                    })
                });
                
                if (!res.ok) throw new Error('Save edits failed');
                
                loader.classList.add('hidden');
                alert('Changes saved successfully!');
                
                // Clear local modifications
                const isOverwrite = (destFilepath === tab.filepath);
                
                tab.modifiedRows = {};
                tab.deletedRows = [];
                tab.deletedCols = [];
                floatingBar.classList.add('hidden');
                disableTableEditing(panel);
                clearEditModeActive();
                
                if (isOverwrite) {
                    loadTabData(tab.filepath);
                } else {
                    loadTabData(tab.filepath); // reload current tab original state
                    // Open newly saved file
                    const newFilename = destFilepath.substring(destFilepath.lastIndexOf('\\') + 1) || destFilepath.substring(destFilepath.lastIndexOf('/') + 1);
                    openFileTab(destFilepath, newFilename);
                }
                selectFolder(state.currentFolderPath);
            } catch (err) {
                loader.classList.add('hidden');
                alert(`Error saving edits: ${err.message}`);
            }
        });
    }

    // ==========================================
    // EXPORT DATASET HANDLING
    // ==========================================
    function openExportModal(tab) {
        activeExportTab = tab;
        el.exportModal.classList.remove('hidden');
        
        const panel = document.getElementById(`panel-${getSafeId(tab.filepath)}`);
        const searchClearBtn = panel.querySelector('.tab-search-clear-btn');
        const searchInput = panel.querySelector('.tab-search-input');
        const isFiltered = searchClearBtn && !searchClearBtn.classList.contains('hidden') && searchInput && searchInput.value.trim() !== '';
        
        if (isFiltered) {
            el.exportScopeFilteredOpt.disabled = false;
            el.exportScopeFilteredOpt.style.display = 'block';
            el.exportScope.value = 'filtered'; // default to filtered if active
        } else {
            el.exportScopeFilteredOpt.disabled = true;
            el.exportScopeFilteredOpt.style.display = 'none';
            el.exportScope.value = 'full';
        }
    }
    
    function closeExportModal() {
        el.exportModal.classList.add('hidden');
        activeExportTab = null;
    }
    
    async function executeExport() {
        if (!activeExportTab) return;
        
        const tab = activeExportTab;
        const format = el.exportFormat.value;
        const scope = el.exportScope.value;
        
        const panel = document.getElementById(`panel-${getSafeId(tab.filepath)}`);
        const searchInput = panel.querySelector('.tab-search-input');
        const query = (scope === 'filtered' && searchInput) ? searchInput.value.trim() : '';
        
        const colChks = panel.querySelectorAll('.cols-dropdown-content .col-chk');
        const checkedCols = Array.from(colChks).filter(c => c.checked).map(c => c.value);
        // If all columns are selected, we send empty to denote "all", otherwise comma-separated list
        const isAllColsChecked = checkedCols.length === colChks.length;
        const colsParam = isAllColsChecked ? '' : checkedCols.join(',');
        
        const useRegexChk = panel.querySelector('.tab-search-regex-chk');
        const useRegex = (scope === 'filtered' && useRegexChk) ? useRegexChk.checked : false;
        
        // Column order
        const colOrderParam = tab.columnOrder.map(idx => tab.headers[idx]).join(',');
        
        // Hidden columns
        const hiddenColsParam = Array.from(tab.hiddenColumns).join(',');
        
        // Build URL
        let url = `/api/export?filepath=${encodeURIComponent(tab.filepath)}&format=${format}&scope=${scope}`;
        if (scope === 'filtered') {
            url += `&query=${encodeURIComponent(query)}&columns=${encodeURIComponent(colsParam)}&use_regex=${useRegex}`;
        }
        url += `&column_order=${encodeURIComponent(colOrderParam)}&hidden_columns=${encodeURIComponent(hiddenColsParam)}`;
        
        // Perform download via virtual link
        const link = document.createElement('a');
        link.href = url;
        link.download = ''; // Let server specify filename
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        
        closeExportModal();
    }

    // App Initialization trigger
    init();
});

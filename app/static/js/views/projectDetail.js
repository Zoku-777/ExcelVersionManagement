/** Project detail: overview, in-browser grid editing, versions and logs. */
import { api, download, pickFile, upload } from '../api.js';
import { formatDate, t, unitLabel, versionLabel } from '../i18n.js';
import {
    actionLabel,
    badge,
    bindMultiSelect,
    bindSearch,
    btn,
    bytes,
    columnLabel,
    confirmDialog,
    emptyState,
    esc,
    field,
    filterField,
    icon,
    linkBtn,
    logDetailBody,
    logItem,
    modal,
    multiSelect,
    multiSelectSummary,
    noteText,
    promptComment,
    searchBox,
    select,
    setBusy,
    sourceKind,
    sourceLabel,
    spinner,
    textarea,
    toast,
    toastError,
} from '../ui.js';

const XLSX = ['.xlsx', '.xlsm'];
const LOG_PAGE_SIZE = 20;
const VERSION_PAGE_SIZE = 20;
const DEFAULT_GRID_PAGE_SIZE = 500;
const GRID_PAGE_SIZES = [100, 500, 1000, 2000];
/** How many leading rows the "freeze rows" picker offers (sheets can have 10k+). */
const FREEZE_ROW_LIMIT = 10;

/** Version numbers are always shown as `v0001` — min. 4 digits, zero padded. */
function vlabel(version) {
    return version.label || versionLabel(version.version_no);
}

/** Same, for a project payload (its field is `current_version_label`). */
function currentLabel(project) {
    return project.current_version_label || versionLabel(project.current_version_no);
}

const state = {
    projectId: null,
    project: null,
    canEdit: false,
    canDelete: false,
    // ``canEdit`` is the permission, ``canWrite`` additionally requires the
    // project to be active; every mutation is gated on the latter.
    canWrite: false,
    tab: 'overview',
    sheetId: null,
    sheet: null,
    sheetRevision: null,
    rows: [],
    original: [],
    filter: '',
    gridSearching: false,
    gridPage: 1,
    gridPageSize: DEFAULT_GRID_PAGE_SIZE,
    // Grid view preferences. They only affect what is drawn, never the data, and
    // they are per worksheet: switching sheets starts from the defaults again.
    hiddenCols: new Set(),
    frozenCols: new Set(),
    freezeRows: 1,
    versions: [],
    versionsTotal: 0,
    versionsOffset: 0,
    logs: [],
    logsTotal: 0,
    logsOffset: 0,
    // Log tab filters: `logsQuery` searches the changed cell content, while
    // `logsComment` searches only the comment attached to each version.
    logsQuery: '',
    logsComment: '',
    logsUserId: '',
    logsUsers: [],
    logsSearching: false,
    loading: true,
    loadedSheetId: null,
    mount: null,
    ctx: null,
};

export async function render(mount, ctx, params) {
    state.projectId = Number(params[0]);
    state.tab = state.tab || 'overview';
    state.filter = '';
    state.gridSearching = false;
    state.gridPage = 1;
    state.gridPageSize = DEFAULT_GRID_PAGE_SIZE;
    state.rows = [];
    state.original = [];
    state.sheet = null;
    state.sheetRevision = null;
    state.loadedSheetId = null;
    state.versions = [];
    state.versionsTotal = 0;
    state.versionsOffset = 0;
    state.logsQuery = '';
    state.logsComment = '';
    state.logsUserId = '';
    state.logsUsers = [];
    state.logsSearching = false;
    state.logsOffset = 0;
    state.mount = mount;
    state.ctx = ctx;
    mount.innerHTML = spinner();
    await reload(mount, ctx, { keepTab: true });
}

async function reload(mount, ctx, { keepTab = false } = {}) {
    if (!keepTab) state.tab = 'overview';
    try {
        const project = await api.getProject(state.projectId);
        state.project = project;
        state.canEdit = !!project.can_edit;
        // An archived project stays readable but rejects every write, so the
        // editable UI is gated on ``canWrite`` rather than ``canEdit`` alone.
        state.canWrite = !!project.can_write;
        // Deleting is its own permission: an account may be allowed to remove
        // a project without being allowed to change it, or the other way round.
        state.canDelete = !!project.can_delete;
        state.versions = project.versions || [];

        if (!state.sheetId || !(project.sheets || []).some((s) => s.id === state.sheetId)) {
            state.sheetId = project.sheets && project.sheets.length ? project.sheets[0].id : null;
        }
        if (state.tab === 'data' && state.sheetId) await loadSheet(state.sheetId);
        else if (state.tab === 'logs') await loadLogs(state.logsOffset);
        else if (state.tab === 'versions') await loadVersions(state.versionsOffset);
        paint(mount, ctx);
    } catch (error) {
        toastError(error);
        state.project = null;
        paint(mount, ctx);
    }
}

async function loadSheet(sheetId) {
    const previous = state.loadedSheetId;
    const sheet = await api.getSheet(state.projectId, sheetId);
    state.sheetId = sheet.id;
    state.loadedSheetId = sheet.id;
    state.rows = (sheet.rows || []).map((row) => row.slice());
    state.original = (sheet.rows || []).map((row) => row.slice());
    state.sheet = sheet;
    state.sheetRevision = sheet.revision || null;
    state.filter = '';
    state.gridSearching = false;
    state.gridPage = 1;
    // Hidden columns and frozen panes belong to the worksheet they were chosen
    // on, so a different sheet starts from the defaults: only the header row
    // is pinned by default, not the first data column.
    if (previous !== sheet.id) {
        state.hiddenCols = new Set();
        state.frozenCols = new Set();
        state.freezeRows = 1;
    }
}

/* ------------------------------------------------------------------ paint */

function paint(mount, ctx) {
    if (!state.project) {
        mount.innerHTML = `${emptyState(t('error.project.not_found'), `<a class="btn btn--ghost" href="#/projects">${esc(t('common.back'))}</a>`)}`;
        return;
    }
    const project = state.project;

    mount.innerHTML = `
    <div class="page-head">
      <div class="page-head__text">
        <div style="display:flex;align-items:center;gap:9px;flex-wrap:wrap">
          <a class="btn btn--ghost btn--sm" href="#/projects">${icon('back', 13)}${esc(t('common.back'))}</a>
          <h1>${esc(project.name)}</h1>
          ${badge(currentLabel(project), 'brand')}
          ${badge(statusLabel(project.status), project.status === 'archived' ? 'warn' : 'success')}
          ${!state.canEdit ? badge(t('common.readonly'), 'neutral') : ''}
        </div>
        <p>${esc(project.description || t('projects.subtitle'))}</p>
        ${!state.canWrite && state.canEdit
            ? `<p class="notice notice--warn" data-archived-notice>${icon('info', 13)}<span>${esc(t('projects.archivedNotice'))}</span></p>`
            : ''
        }
      </div>
      <div class="page-head__actions">
        ${btn(t('common.refresh'), { icon: 'refresh', attrs: 'data-action="refresh"' })}
        ${btn(t('common.export'), { icon: 'download', attrs: 'data-action="export"' })}
        ${state.canWrite
            ? `${btn(t('common.upload'), { icon: 'upload', attrs: 'data-action="import"' })}`
            : ''
        }
        ${state.canEdit
            ? btn(t('project.editProject'), { icon: 'edit', attrs: 'data-action="edit-project"' })
            : ''
        }
        ${state.canDelete
            ? btn(t('common.delete'), { icon: 'trash', kind: 'danger-ghost', attrs: 'data-action="delete-project"' })
            : ''
        }
      </div>
    </div>

    <div class="card">
      <div class="tabs">
        ${tabButton('overview', t('project.overview'), undefined, 'folder')}
        ${tabButton('data', t('project.dataTab'), project.sheet_count, 'table')}
        ${tabButton('versions', t('project.versions'), currentLabel(project), 'history')}
        ${tabButton('logs', t('project.logs'), project.log_count, 'file')}
      </div>
      <div data-panel></div>
    </div>
  `;

    const panel = mount.querySelector('[data-panel]');
    if (state.tab === 'overview') panel.innerHTML = overviewHtml();
    else if (state.tab === 'data') panel.innerHTML = dataHtml();
    else if (state.tab === 'versions') panel.innerHTML = versionsHtml();
    else panel.innerHTML = logsHtml();

    if (state.tab === 'data') afterDataPaint(panel, mount, ctx);
    bind(mount, ctx);
}

function tabButton(key, label, count, iconName = '') {
    return `<button class="tab ${state.tab === key ? 'is-active' : ''}" data-action="tab" data-tab="${key}">
    ${iconName ? icon(iconName, 13) : ''}${esc(label)}${count !== undefined && count !== null ? `<span class="tab__count">${count}</span>` : ''}
  </button>`;
}

function overviewHtml() {
    const project = state.project;
    return `
    <div class="card__body">
      <div class="stat-grid">
        <div class="stat">
          <div class="stat__label">${icon('history', 13)}${esc(t('common.version'))}</div>
          <div class="stat__value">${esc(currentLabel(project))}</div>
        </div>
        <div class="stat">
          <div class="stat__label">${icon('table', 13)}${esc(t('common.sheets'))}</div>
          <div class="stat__value">${project.sheet_count || 0}</div>
        </div>
        <div class="stat">
          <div class="stat__label">${icon('file', 13)}${esc(t('projects.dataRows'))}</div>
          <div class="stat__value">${project.row_count || 0}</div>
        </div>
        <div class="stat">
          <div class="stat__label">${icon('users', 13)}${esc(t('common.owner'))}</div>
          <div class="stat__value" style="font-size:15px;padding-top:7px">${esc(project.owner_name || '—')}</div>
        </div>
      </div>

      <div style="margin-top:18px" class="cell-muted">
        ${esc(t('common.createdAt'))}: ${esc(formatDate(project.created_at))} ·
        ${esc(t('common.updatedAt'))}: ${esc(formatDate(project.updated_at))}
      </div>
    </div>

    <div class="card__body card__body--flush" style="border-top:1px solid var(--border)">
      <div class="card__head">
        <div>
          <h3>${esc(t('projects.activityTitle'))}</h3>
          <p>${esc(t('projects.activitySubtitle', { n: 5 }))}</p>
        </div>
        ${linkBtn(t('logs.openFull'), '#/logs', { icon: 'history', sm: true })}
      </div>
      ${(project.logs || []).length
            ? `<div class="log-list">${project.logs.map((log) => logItem(log, { compact: true })).join('')}</div>
             ${project.log_count > project.logs.length
                ? `<div class="log-more">${icon('history', 13)}${esc(t('common.andMore', { n: project.log_count - project.logs.length }))}</div>`
                : ''}`
            : emptyState(t('project.noLogs'))
        }
    </div>
  `;
}

/* ------------------------------------------------------------- data panel */

/**
 * Human readable label for ``projects.status``.  The backend stores the raw
 * enum, every locale renders it through these two keys.
 */
function statusLabel(status) {
    return status === 'archived' ? t('projects.statusArchived') : t('projects.statusActive');
}

function dataHtml() {
    const sheets = state.project.sheets || [];
    if (!sheets.length) {
        return `<div class="card__body">
      ${emptyState(
            t('project.noData'),
            state.canWrite ? btn(t('project.uploadInitial'), { icon: 'upload', kind: 'primary', attrs: 'data-action="import"' }) : ''
        )}
    </div>`;
    }

    return `
    ${sheetBar(sheets)}
    ${gridToolbar()}
    <div data-grid></div>
    <div class="pagination" data-pending-bar>
      <span class="pagination__info" data-pending>${esc(t('project.pendingChanges', { n: pendingCount() }))}</span>
      <div class="pagination__controls grid-pager">
        <div class="grid-pager__actions">
          ${state.canWrite
              ? `${btn(t('project.discard'), { icon: 'close', sm: true, attrs: `data-action="discard" ${pendingCount() ? '' : 'disabled'}` })}
                 ${btn(t('project.saveChanges'), { icon: 'save', kind: 'primary', sm: true, attrs: `data-action="save-sheet" ${pendingCount() ? '' : 'disabled'}` })}`
              : ''
          }
        </div>
        <div class="grid-pager__nav">
          <label class="grid-pager__size">
            <span>${esc(t('project.rowsPerPage'))}</span>
            <select class="input grid-page-size" data-grid-page-size aria-label="${esc(t('project.rowsPerPage'))}">
              ${GRID_PAGE_SIZES.map(
                  (size) =>
                      `<option value="${size}" ${size === state.gridPageSize ? 'selected' : ''}>${esc(
                          t('project.rowsPerPageOption', { n: size })
                      )}</option>`
              ).join('')}
            </select>
          </label>
          ${btn(t('common.firstPage'), { icon: 'last-page', sm: true, attrs: 'data-action="grid-first-page" data-flip-icon="1"' })}
          ${btn(t('common.prev'), { icon: 'back', sm: true, attrs: 'data-action="grid-prev-page"' })}
          <span class="pagination__page" data-grid-page-info></span>
          ${btn(t('common.next'), { icon: 'chevron', sm: true, attrs: 'data-action="grid-next-page"' })}
          ${btn(t('common.lastPage'), { icon: 'last-page', sm: true, attrs: 'data-action="grid-last-page"' })}
        </div>
      </div>
    </div>
  `;
}

/**
 * Worksheet picker. A project can hold dozens of sheets, which made the old
 * scrolling tab strip unusable, so the sheet is now chosen from a dropdown that
 * also advertises how many rows each one has.
 */
function sheetBar(sheets) {
    const options = sheets
        .map((sheet) => {
            const rows = Math.max((sheet.row_count || 0) - 1, 0);
            return `<option value="${sheet.id}" ${sheet.id === state.sheetId ? 'selected' : ''}>${esc(sheet.name)} (${rows} ${esc(
                unitLabel(rows, 'common.rowOne', 'common.rows')
            )})</option>`;
        })
        .join('');
    const rows = Math.max(state.rows.length - 1, 0);
    const cols = gridWidth();
    const meta = state.sheet
        ? `${rows} ${unitLabel(rows, 'common.rowOne', 'common.rows')} × ${cols} ${unitLabel(cols, 'common.colOne', 'common.cols')}`
        : t(sheets.length === 1 ? 'project.sheetTotalOne' : 'project.sheetTotal', { n: sheets.length });
    return `
    <div class="sheet-bar">
      ${filterField(t('project.sheet'), `<select class="input" data-sheet-select ${sheets.length > 1 ? '' : 'disabled'}>${options}</select>`, {
        inline: true,
    })}
      <span class="cell-muted">${esc(meta)}</span>
      <div class="grid-toolbar__spacer"></div>
      ${state.canWrite
            ? `${btn(t('project.deleteSheet'), {
                icon: 'trash',
                kind: 'danger-ghost',
                sm: true,
                attrs: `data-action="delete-sheet"${sheets.length > 1 ? '' : ' disabled'}`,
            })}
           <button class="sheet-add" data-action="add-sheet">${icon('plus', 12)}${esc(t('project.addSheet'))}</button>`
            : ''}
    </div>
  `;
}

function gridToolbar() {
    const columns = allColumns();
    const visible = visibleColumns();
    return `
    <div class="grid-toolbar">
      <div class="grid-toolbar__group">
        ${state.canWrite
            ? `${btn(t('project.addRow'), { icon: 'plus', sm: true, attrs: 'data-action="add-row"' })}
           ${btn(t('project.addColumn'), { icon: 'plus', sm: true, attrs: 'data-action="add-column"' })}
           ${btn(t('project.renameSheet'), { icon: 'edit', sm: true, attrs: 'data-action="rename-sheet"' })}
           ${btn(t('project.importSheet'), { icon: 'upload', sm: true, attrs: 'data-action="import-sheet"' })}`
            : ''}
        ${btn(t('project.exportSheet'), {
                icon: 'download',
                sm: true,
                attrs: `data-action="export-sheet"${state.sheetId ? '' : ' disabled'}`,
            })}
      </div>
      <div class="grid-toolbar__group grid-toolbar__group--end">
        ${filterField(
                t('project.visibleColumns'),
                multiSelect({
                    name: 'visible-columns',
                    glyph: 'eye',
                    summary: columnsSummary(visible.length, columns.length),
                    options: columns,
                    selected: visible.map(String),
                }),
                { inline: true }
            )}
        ${filterField(
                t('project.frozenColumns'),
                multiSelect({
                    name: 'frozen-columns',
                    glyph: 'pin',
                    summary: state.frozenCols.size
                        ? t('project.pinnedColumns', { n: state.frozenCols.size })
                        : t('project.pinnedColumnsNone'),
                    options: columns,
                    selected: [...state.frozenCols].map(String),
                }),
                { inline: true }
            )}
        ${filterField(t('project.freezeRows'), freezeRowsSelect(), { inline: true })}
        ${filterField(
                t('common.search'),
                searchBox({
                    value: state.filter,
                    placeholder: t('project.searchCells'),
                    attrs: 'data-grid-search',
                }),
                { inline: true }
            )}
      </div>
    </div>
    <div class="grid-hint">
      <span data-match-info></span>
      <span data-hidden-info>${state.hiddenCols.size ? esc(t('project.hiddenColumns', { n: state.hiddenCols.size })) : ''}</span>
    </div>
  `;
}

/** Row-freeze choices: `n` leading rows stay visible, the header row being the first. */
function freezeRowsSelect() {
    const available = Math.min(Math.max(state.rows.length, 1), FREEZE_ROW_LIMIT);
    const options = [{ value: '0', label: t('project.freezeRowsNone') }];
    for (let n = 1; n <= available; n += 1) {
        options.push({
            value: String(n),
            label: n === 1 ? t('project.freezeRowsHeader') : t('project.freezeRowsCount', { n: n - 1 }),
        });
    }
    return `<select class="input" data-freeze-rows>${options
        .map(
            (option) =>
                `<option value="${option.value}" ${Number(option.value) === state.freezeRows ? 'selected' : ''}>${esc(option.label)}</option>`
        )
        .join('')}</select>`;
}

/** All column indexes of the current sheet, as `{ value, label }` options. */
function allColumns() {
    return Array.from({ length: gridWidth() }, (_, col) => ({ value: String(col), label: columnLabel(col) }));
}

/** Column indexes that are currently shown in the grid. */
function visibleColumns() {
    return allColumns()
        .map((option) => Number(option.value))
        .filter((col) => !state.hiddenCols.has(col));
}

function columnsSummary(visible, total) {
    return visible === total ? t('project.allColumnsSelected', { n: total }) : t('project.columnsSelected', { n: visible, total });
}

function updateHiddenInfo() {
    const node = state.mount && state.mount.querySelector('[data-hidden-info]');
    if (node) node.textContent = state.hiddenCols.size ? t('project.hiddenColumns', { n: state.hiddenCols.size }) : '';
}

function gridHtml(indexes, pageInfo) {
    const rows = state.rows;
    const columns = visibleColumns();
    if (!columns.length) return `<div class="grid-shell">${emptyState(t('project.noVisibleColumns'))}</div>`;
    if (!rows.length) return `<div class="grid-shell">${emptyState(t('project.noData'))}</div>`;
    const filter = normalizedFilter();
    const canEdit = state.canWrite;
    const columnCount = columns.length + (canEdit ? 2 : 1);

    const letters = columns.map((col) => `<th>${columnLabel(col)}</th>`).join('');
    const headerRow = rows.length
        ? `<tr><th class="grid-corner">${esc(t('project.header'))}</th>${cellsHtml(0, rows[0], columns, true, filter)}${canEdit ? '<th></th>' : ''}</tr>`
        : '';

    // Filtering keeps only rows that contain a match. Original row numbers are
    // preserved for editing, deletion and dirty-state tracking, and each
    // matching cell keeps its `is-match` highlight.
    const body = [];
    for (const rowIndex of indexes.slice(pageInfo.start, pageInfo.end)) {
        const row = rows[rowIndex];
        body.push(`<tr>
        <th>${rowIndex}</th>
        ${cellsHtml(rowIndex, row, columns, false, filter)}
        ${canEdit ? `<td class="grid-actions">${btn(t('common.delete'), { icon: 'trash', kind: 'danger-ghost', sm: true, attrs: `data-action="delete-row" data-row="${rowIndex}"` })}</td>` : ''}
      </tr>`);
    }
    if (filter && !indexes.length) {
        body.push(`<tr><td class="grid-empty-row" colspan="${columnCount}">${esc(t('project.noMatches'))}</td></tr>`);
    }

    return `
    <div class="grid-shell">
      <table class="grid">
        <thead>
          <tr>
            <th class="grid-corner">#</th>
            ${letters}
            ${canEdit ? '<th></th>' : ''}
          </tr>
          ${headerRow}
        </thead>
        <tbody>${body.join('')}</tbody>
      </table>
    </div>
  `;
}

function normalizedFilter() {
    return state.filter.trim().toLowerCase();
}

function searchableText(value) {
    return displayCell(value).toLowerCase();
}

function rowMatches(row, filter) {
    return row.some((value) => !isBlankValue(value) && searchableText(value).includes(filter));
}

/** Body-row indexes that survive the current search (includes every row without a search). */
function gridBodyIndexes() {
    const filter = normalizedFilter();
    const indexes = [];
    for (let rowIndex = 1; rowIndex < state.rows.length; rowIndex += 1) {
        if (!filter || rowMatches(state.rows[rowIndex], filter)) indexes.push(rowIndex);
    }
    return indexes;
}

/** Clamp the current page against the current row count / page size. */
function gridPageMeta(totalItems) {
    const pageSize = GRID_PAGE_SIZES.includes(Number(state.gridPageSize))
        ? Number(state.gridPageSize)
        : DEFAULT_GRID_PAGE_SIZE;
    const pages = Math.max(1, Math.ceil(totalItems / pageSize));
    const page = Math.min(Math.max(1, Number(state.gridPage) || 1), pages);
    state.gridPage = page;
    const start = (page - 1) * pageSize;
    return {
        page,
        pages,
        pageSize,
        total: totalItems,
        start,
        end: Math.min(start + pageSize, totalItems),
    };
}

function updateGridPager(mount, pageInfo) {
    const info = mount.querySelector('[data-grid-page-info]');
    if (info) {
        info.textContent = t('project.gridPageInfo', {
            page: pageInfo.page,
            pages: pageInfo.pages,
            total: pageInfo.total,
        });
    }
    const prev = mount.querySelector('[data-action="grid-prev-page"]');
    if (prev) prev.disabled = pageInfo.page <= 1;
    const next = mount.querySelector('[data-action="grid-next-page"]');
    if (next) next.disabled = pageInfo.page >= pageInfo.pages;
    const first = mount.querySelector('[data-action="grid-first-page"]');
    if (first) first.disabled = pageInfo.page <= 1;
    const last = mount.querySelector('[data-action="grid-last-page"]');
    if (last) last.disabled = pageInfo.page >= pageInfo.pages;
    const size = mount.querySelector('[data-grid-page-size]');
    if (size && Number(size.value) !== state.gridPageSize) size.value = String(state.gridPageSize);
}

function cellsHtml(rowIndex, row, columns, isHeaderRow, filter) {
    let out = '';
    for (const col of columns) {
        const value = col < row.length ? row[col] : null;
        const type = cellType(value);
        const blank = isBlankValue(value);
        const match = filter && !blank && searchableText(value).includes(filter);
        out += `<td class="grid-cell is-type-${type}${isHeaderRow ? ' is-header' : ''}${blank ? ' is-empty' : ''}${state.canWrite ? ' is-editable' : ''
            }${match ? ' is-match' : ''}${isDirty(rowIndex, col) ? ' is-dirty' : ''}"
      data-row="${rowIndex}" data-col="${col}" data-sheet-cell="1">${esc(displayCell(value))}</td>`;
    }
    return out;
}

function afterDataPaint(_panel, mount) {
    refreshGrid(mount);
}

/**
 * Pin the chosen columns to the left and the leading rows to the top.
 *
 * Sticky offsets cannot be written in CSS: only the laid-out table knows how
 * wide a column is. Pinning does not change the layout, so measuring once after
 * every render is enough.
 */
function applySticky(mount) {
    const table = mount.querySelector('table.grid');
    if (!table || !state.rows.length) return;
    const headRows = [...table.querySelectorAll('thead tr')];
    const letterRow = headRows[0];
    if (!letterRow) return;
    const headerRow = headRows[1] || null;
    const bodyRows = [...table.querySelectorAll('tbody tr')].filter(
        (row) => !row.querySelector('.grid-empty-row')
    );
    const columns = visibleColumns();

    if (state.frozenCols.size) {
        const headCells = [...letterRow.children];
        // The row-number column is pinned by CSS already, so the first frozen
        // column starts after it.
        let left = headCells[0] ? headCells[0].getBoundingClientRect().width : 0;
        columns.forEach((col, position) => {
            const head = headCells[position + 1];
            const width = head ? head.getBoundingClientRect().width : 0;
            if (state.frozenCols.has(col)) {
                const offset = `${Math.round(left)}px`;
                [...headRows, ...bodyRows].forEach((row) => {
                    const cell = row.children[position + 1];
                    if (!cell) return;
                    cell.classList.add('is-frozen-col');
                    cell.style.position = 'sticky';
                    cell.style.left = offset;
                });
            }
            left += width;
        });
    }

    // `freezeRows` counts the table rows themselves, so 1 = the header row and
    // 2 = the header row plus the first data row.
    const depth = Math.min(state.freezeRows, bodyRows.length + 1);
    if (depth > 0) {
        let top = letterRow.getBoundingClientRect().height;
        [headerRow, ...bodyRows.slice(0, depth - 1)].filter(Boolean).forEach((row) => {
            const offset = `${Math.round(top)}px`;
            [...row.children].forEach((cell, index) => {
                cell.classList.add('is-frozen-row');
                cell.style.position = 'sticky';
                cell.style.top = offset;
                // The "#" column has to stay pinned to the left too.
                if (index === 0) cell.style.left = '0';
            });
            top += row.getBoundingClientRect().height;
        });
    }

    if (state.frozenCols.size || state.freezeRows > 0) {
        [...table.querySelectorAll('th, td')].forEach((cell) => {
            const layer = stickyLayer(cell);
            if (layer) cell.style.zIndex = String(layer);
        });
    }
}

/**
 * Sticky cells overlap each other, so the paint order has to be spelled out: the
 * "#" column wins over everything that slides under it, a pinned column covers
 * un-pinned cells, and a frozen row covers the rows below it.
 *
 * Returns `0` when the cell already has the right level in CSS: the letter band
 * (2 / 3) and the ordinary row numbers (1) must keep those values, otherwise a
 * row number scrolling up would paint over the "#" of the letter band.
 */
function stickyLayer(cell) {
    const rowNumber = cell.tagName === 'TH' && cell.cellIndex === 0;
    const col = cell.classList.contains('is-frozen-col');
    const row = cell.classList.contains('is-frozen-row');
    if (rowNumber) return row ? 9 : 0;
    if (col && row) return 8;
    if (row) return 6;
    if (col) return cell.closest('thead') ? 5 : 4;
    return 0;
}

// Sticky offsets are pixel values, so a resized window invalidates them.
window.addEventListener('resize', () => {
    if (state.tab === 'data' && state.mount) applySticky(state.mount);
});

function updateMatchInfo(matchCount = null) {
    const node = document.querySelector('[data-match-info]');
    if (!node) return;
    const filter = normalizedFilter();
    if (!filter) {
        node.textContent = state.canWrite ? t('project.editingHint') : '';
        return;
    }
    const count = matchCount === null ? gridBodyIndexes().length : matchCount;
    node.textContent = t('project.filtered', { n: count });
}

/* --------------------------------------------------------- versions panel */

function versionsHtml() {
    if (!state.versions.length) return `<div class="card__body">${emptyState(t('project.noVersions'))}</div>`;
    const current = state.project.current_version_no;
    const total = state.versionsTotal || state.versions.length;
    const pages = Math.max(1, Math.ceil(total / VERSION_PAGE_SIZE));
    const page = Math.min(Math.max(1, Math.floor(state.versionsOffset / VERSION_PAGE_SIZE) + 1), pages);
    return `<div>${state.versions
        .map((version) => {
            const isCurrent = version.version_no === current;
            const label = vlabel(version);
            return `
      <div class="version-row">
        <div class="version-row__no">${esc(label)}</div>
        <div class="version-row__body">
          <div class="version-row__title">
            <span>${esc(version.user_name || '—')}</span>
            ${badge(sourceLabel(version.source), sourceKind(version.source))}
            <span class="cell-muted">${esc(actionLabel(version.action))}</span>
            ${isCurrent ? badge(t('project.current'), 'brand') : ''}
          </div>
          <div class="version-row__meta">
            <span>${esc(formatDate(version.created_at))}</span>
            <span>${version.sheet_count || 0} ${esc(
                unitLabel(version.sheet_count || 0, 'common.sheetOne', 'common.sheets')
            )}</span>
            <span>${version.row_count || 0} ${esc(
                unitLabel(version.row_count || 0, 'common.rowOne', 'common.rows')
            )}</span>
            <span>${esc(bytes(version.file_size))}</span>
            ${noteText(version) ? `<span class="truncate">${esc(noteText(version))}</span>` : ''}
          </div>
        </div>
        <div class="cell-actions">
          ${btn(t('common.download'), { icon: 'download', sm: true, attrs: `data-action="download-version" data-version="${version.id}" data-no="${label}"` })}
          ${state.canWrite && !isCurrent
                    ? btn(t('common.restore'), { icon: 'history', sm: true, attrs: `data-action="restore-version" data-version="${version.id}" data-no="${label}"` })
                    : ''
                }
        </div>
      </div>`;
        })
        .join('')}
      <div class="pagination">
        <span class="pagination__info">${esc(t('common.total', { n: total }))}</span>
        <div class="pagination__controls">
          ${btn(t('common.firstPage'), {
              icon: 'last-page',
              sm: true,
              attrs: `data-action="versions-first" data-flip-icon="1" ${page <= 1 ? 'disabled' : ''}`,
          })}
          ${btn(t('common.prev'), {
              icon: 'back',
              sm: true,
              attrs: `data-action="versions-prev" ${page <= 1 ? 'disabled' : ''}`,
          })}
          <span class="pagination__page">${page} / ${pages}</span>
          ${btn(t('common.next'), {
              icon: 'chevron',
              sm: true,
              attrs: `data-action="versions-next" ${page >= pages ? 'disabled' : ''}`,
          })}
          ${btn(t('common.lastPage'), {
              icon: 'last-page',
              sm: true,
              attrs: `data-action="versions-last" ${page >= pages ? 'disabled' : ''}`,
          })}
        </div>
      </div>
    </div>`;
}

/* ------------------------------------------------------------- logs panel */

/**
 * The log tab filters on the modifier, the modified cell content and the
 * comment attached to each version, mirroring the filters of the global log
 * page.
 */
function logsFilterBar() {
    const userOptions = [
        `<option value="">${esc(t('logs.allUsers'))}</option>`,
        ...state.logsUsers.map(
            (user) =>
                `<option value="${user.id}" ${String(user.id) === String(state.logsUserId) ? 'selected' : ''
                }>${esc(user.display_name ? `${user.display_name} (@${user.username})` : user.username)}</option>`
        ),
    ].join('');
    return `
    <div class="toolbar">
      ${filterField(t('logs.modifier'), `<select class="input" data-logs-user>${userOptions}</select>`)}
      ${filterField(
        t('logs.content'),
        searchBox({
            value: state.logsQuery,
            placeholder: t('logs.contentPlaceholder'),
            attrs: 'data-logs-search',
        })
    )}
      ${filterField(
        t('logs.comment'),
        searchBox({
            value: state.logsComment,
            placeholder: t('logs.commentPlaceholder'),
            attrs: 'data-logs-comment',
        })
    )}
      <span data-logs-reset>${logsResetButton()}</span>
      <div class="toolbar__spacer" style="flex:1"></div>
      <span class="cell-muted" data-logs-total>${esc(t('common.total', { n: state.logsTotal }))}</span>
    </div>
  `;
}

/** The reset button only shows while a filter is active. */
function logsResetButton() {
    const dirty = Boolean(state.logsUserId || state.logsQuery || state.logsComment);
    return dirty ? btn(t('common.reset'), { icon: 'close', sm: true, attrs: 'data-action="logs-reset"' }) : '';
}

function logsHtml() {
    return `${logsFilterBar()}<div data-logs-body>${logsBodyHtml()}</div>`;
}

function logsBodyHtml() {
    if (!state.logs.length) {
        return `<div class="card__body">${emptyState(t('project.noLogs'))}</div>`;
    }
    return `
    <div class="log-list">${state.logs.map((log) => logItem(log)).join('')}</div>
    <div class="pagination">
      <span class="pagination__info">${esc(t('common.total', { n: state.logsTotal }))}</span>
      <div class="pagination__controls">
        ${btn(t('common.prev'), { icon: 'back', sm: true, attrs: `data-action="logs-prev" ${state.logsOffset <= 0 ? 'disabled' : ''}` })}
        <span class="pagination__page">${Math.floor(state.logsOffset / LOG_PAGE_SIZE) + 1} / ${Math.max(Math.ceil(state.logsTotal / LOG_PAGE_SIZE), 1)}</span>
        ${btn(t('common.next'), { icon: 'chevron', sm: true, attrs: `data-action="logs-next" ${state.logsOffset + LOG_PAGE_SIZE >= state.logsTotal ? 'disabled' : ''}` })}
      </div>
    </div>
  `;
}

/* ------------------------------------------------------------------ cells */

function cellType(value) {
    if (typeof value === 'boolean') return 'bool';
    if (typeof value === 'number') return 'number';
    return 'text';
}

function isBlankValue(value) {
    return value === null || value === undefined || value === '';
}

function sameValue(a, b) {
    if (a === b) return true;
    return isBlankValue(a) && isBlankValue(b);
}

function displayCell(value) {
    if (isBlankValue(value)) return '';
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    // Tagged temporal cells ({$type: 'date', value: '...'}).  The text shown here
    // is also what an edit sends back, and the server coerces it to the current
    // cell type again, so date cells survive being opened in the editor.
    if (typeof value === 'object' && value.$type) return String(value.value ?? '');
    return String(value);
}

function getCell(row, col) {
    const line = state.rows[row];
    return line && col < line.length ? line[col] : null;
}

function setCell(row, col, raw) {
    while (state.rows.length <= row) state.rows.push([]);
    const line = state.rows[row];
    while (line.length <= col) line.push(null);
    line[col] = raw === '' ? null : raw;
}

function isDirty(row, col) {
    const original = state.original[row];
    const value = getCell(row, col);
    const reference = original && col < original.length ? original[col] : null;
    return !sameValue(value, reference);
}

function maxColumns(rows) {
    return rows.reduce((width, row) => Math.max(width, row.length), 0);
}

function pendingCount() {
    let count = 0;
    const height = Math.max(state.rows.length, state.original.length);
    for (let row = 0; row < height; row += 1) {
        const a = state.rows[row] || [];
        const b = state.original[row] || [];
        const width = Math.max(a.length, b.length);
        for (let col = 0; col < width; col += 1) {
            if (!sameValue(a[col], b[col])) count += 1;
        }
    }
    // Blank rows/columns still change the sheet shape even though every cell
    // compares equal to its missing counterpart. Count dimensions as well, so
    // "add row/column" enables Save and Discard immediately.
    count += Math.abs(state.rows.length - state.original.length);
    count += Math.abs(maxColumns(state.rows) - maxColumns(state.original));
    return count;
}

function updatePendingBar() {
    const node = document.querySelector('[data-pending]');
    if (node) node.textContent = t('project.pendingChanges', { n: pendingCount() });
    document.querySelectorAll('[data-action="save-sheet"], [data-action="discard"]').forEach((button) => {
        button.disabled = pendingCount() === 0;
    });
}

function startEdit(cell, mount, ctx) {
    if (!state.canWrite || cell.querySelector('input')) return;
    const row = Number(cell.dataset.row);
    const col = Number(cell.dataset.col);
    const original = getCell(row, col);
    const input = document.createElement('input');
    input.className = 'grid-input';
    input.value = displayCell(original);
    cell.textContent = '';
    cell.appendChild(input);
    input.focus();
    input.select();

    let done = false;
    const restore = (value) => {
        cell.textContent = displayCell(value);
        cell.classList.toggle('is-empty', isBlankValue(value));
    };

    const commit = (refreshFilterNow = false) => {
        if (done) return;
        done = true;
        setCell(row, col, input.value);
        const value = getCell(row, col);
        restore(value);
        cell.classList.toggle('is-dirty', isDirty(row, col));
        updatePendingBar();
        if (!state.filter) {
            updateMatchInfo();
        } else if (refreshFilterNow) {
            refreshGrid(mount);
        } else {
            scheduleGridFilterRefresh(mount);
        }
    };
    const cancel = () => {
        if (done) return;
        done = true;
        restore(original);
    };

    input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
            event.preventDefault();
            commit(true);
            moveEdit(row, col + 1, mount, ctx);
        } else if (event.key === 'Escape') {
            event.preventDefault();
            cancel();
        } else if (event.key === 'Tab') {
            event.preventDefault();
            commit(true);
            moveEdit(row, col + (event.shiftKey ? -1 : 1), mount, ctx);
        }
    });
    input.addEventListener('blur', () => commit());
}

function moveEdit(row, col, mount, ctx) {
    const next = mount.querySelector(`[data-sheet-cell][data-row="${row}"][data-col="${col}"]`);
    if (next && state.canWrite) startEdit(next, mount, ctx);
}

/* ------------------------------------------------------------------ wiring */

function bind(mount, ctx) {
    if (mount.__clickHandler) mount.removeEventListener('click', mount.__clickHandler);
    mount.__clickHandler = (event) => {
        const logButton = event.target.closest('[data-log-detail]');
        if (logButton) {
            const id = logButton.dataset.logDetail;
            const log = (state.logs || []).find((item) => String(item.id) === id) ||
                (state.project && (state.project.logs || []).find((item) => String(item.id) === id));
            if (log) {
                modal({
                    title: t('project.logDetail'),
                    size: 'wide',
                    body: logDetailBody(log),
                    buttons: [{ label: t('common.close'), value: null, kind: 'ghost' }],
                });
            }
            return;
        }
        const actionNode = event.target.closest('[data-action]');
        if (actionNode) {
            handleAction(actionNode, mount, ctx, event);
            return;
        }
        const cell = event.target.closest('[data-sheet-cell]');
        if (cell) startEdit(cell, mount, ctx);
    };
    mount.addEventListener('click', mount.__clickHandler);

    // Two selects live outside the click delegation: the worksheet picker and
    // the row-freeze picker.
    if (mount.__changeHandler) mount.removeEventListener('change', mount.__changeHandler);
    mount.__changeHandler = (event) => {
        const sheetSelect = event.target.closest('[data-sheet-select]');
        if (sheetSelect) {
            switchSheet(Number(sheetSelect.value), mount, ctx);
            return;
        }
        if (event.target.closest('[data-freeze-rows]')) {
            state.freezeRows = Number(event.target.value);
            refreshGrid(mount);
            return;
        }
        if (event.target.closest('[data-grid-page-size]')) {
            state.gridPageSize = Number(event.target.value);
            state.gridPage = 1;
            refreshGrid(mount);
            return;
        }
        if (event.target.closest('[data-logs-user]')) {
            state.logsUserId = event.target.value;
            const wrap = mount.querySelector('.card');
            setBusy(wrap, true, t('common.loading'));
            refreshLogList(mount)
                .catch((error) => toastError(error))
                .finally(() => setBusy(wrap, false));
            return;
        }
    };
    mount.addEventListener('change', mount.__changeHandler);

    bindMultiSelect(mount, { onChange: (box, chosen) => applyColumnChoice(mount, box, chosen) });

    // Searches run only on magnifier click / Enter. The worksheet scan is
    // deliberately not tied to typing, because filtering large sheets can take
    // long enough to make every keystroke feel stuck.
    bindSearch(mount, (input) => {
        if (input.matches('[data-grid-search]')) {
            submitGridSearch(mount, input);
            return;
        }
        if (input.matches('[data-logs-search], [data-logs-comment]')) {
            const content = mount.querySelector('[data-logs-search]');
            const comment = mount.querySelector('[data-logs-comment]');
            if (content) state.logsQuery = content.value.trim();
            if (comment) state.logsComment = comment.value.trim();
            submitLogsSearch(mount);
        }
    });
}

/**
 * React to the column multi-selects: "show / hide" rebuilds the hidden set and
 * "freeze" decides which columns stay pinned while scrolling sideways. Both
 * only touch view state, so nothing is sent to the server.
 */
function applyColumnChoice(mount, box, chosen) {
    if (box.dataset.multiselect === 'visible-columns') {
        const total = gridWidth();
        const kept = new Set(chosen.map(Number));
        state.hiddenCols = new Set(Array.from({ length: total }, (_, col) => col).filter((col) => !kept.has(col)));
        multiSelectSummary(box, columnsSummary(chosen.length, total));
    } else if (box.dataset.multiselect === 'frozen-columns') {
        state.frozenCols = new Set(chosen.map(Number));
        multiSelectSummary(
            box,
            chosen.length ? t('project.pinnedColumns', { n: chosen.length }) : t('project.pinnedColumnsNone')
        );
    }
    refreshGrid(mount);
}

async function switchSheet(sheetId, mount, ctx) {
    const card = mount.querySelector('.card');
    setBusy(card, true, t('common.loading'));
    try {
        await loadSheet(sheetId);
    } catch (error) {
        toastError(error);
        return;
    } finally {
        setBusy(card, false);
    }
    paint(mount, ctx);
}

async function handleAction(node, mount, ctx, event) {
    const action = node.dataset.action;
    const project = state.project;

    switch (action) {
        case 'tab': {
            state.tab = node.dataset.tab;
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.loading'));
            try {
                if (state.tab === 'data' && state.sheetId && state.loadedSheetId !== state.sheetId) {
                    await loadSheet(state.sheetId);
                }
                if (state.tab === 'logs') await loadLogs(0);
                if (state.tab === 'versions') await loadVersions();
            } catch (error) {
                toastError(error);
            }
            paint(mount, ctx);
            return;
        }
        case 'switch-sheet': {
            await switchSheet(Number(node.dataset.sheet), mount, ctx);
            return;
        }
        case 'refresh': {
            mount.innerHTML = spinner();
            await reload(mount, ctx, { keepTab: true });
            return;
        }
        case 'export': {
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.exporting'));
            try {
                await download(`/projects/${project.id}/export`, `${project.name}.xlsx`);
                toast(t('common.export'), 'success');
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(card, false);
            }
            return;
        }
        case 'import':
            openUpload();
            return;
        case 'edit-project':
            editProject(mount, ctx);
            return;
        case 'delete-project': {
            const ok = await confirmDialog(
                t('project.deleteProject'),
                t('project.deleteProjectConfirm', { name: project.name })
            );
            if (!ok) return;
            try {
                await api.deleteProject(project.id);
                toast(t('common.deleted'), 'success');
                location.hash = '#/projects';
            } catch (error) {
                toastError(error);
            }
            return;
        }
        case 'add-row': {
            const width = gridWidth();
            const previous = state.rows[state.rows.length - 1] || [];
            state.rows.push(new Array(Math.max(width, previous.length)).fill(null));
            // Jump to the last page so the newly appended row is visible.
            state.gridPage = Math.max(1, Math.ceil(Math.max(state.rows.length - 1, 0) / state.gridPageSize));
            // A full repaint: the toolbar's column / row-freeze choices and the
            // sheet summary all describe the shape we just changed.
            paint(mount, ctx);
            return;
        }
        case 'add-column': {
            state.rows.forEach((row) => row.push(null));
            if (!state.rows.length) state.rows.push([null]);
            paint(mount, ctx);
            return;
        }
        case 'delete-row': {
            state.rows.splice(Number(node.dataset.row), 1);
            refreshGrid(mount);
            return;
        }
        case 'add-sheet':
            addSheet(mount, ctx);
            return;
        case 'rename-sheet': {
            const name = await modal({
                title: t('project.renameSheet'),
                body: field({ label: t('project.sheetName'), name: 'name', value: currentSheetName(), required: true }),
                buttons: [
                    { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
                    {
                        label: t('common.confirm'),
                        value: null,
                        kind: 'primary',
                        icon: 'check',
                        onClick: async (overlay) => {
                            const value = overlay.querySelector('[name=name]').value.trim();
                            if (!value) return false;
                            try {
                                await api.renameSheet(project.id, state.sheetId, value);
                                toast(t('common.saved'), 'success');
                                await reload(mount, ctx, { keepTab: true });
                            } catch (error) {
                                toastError(error);
                            }
                            return true;
                        },
                    },
                ],
            });
            void name;
            return;
        }
        case 'delete-sheet': {
            const ok = await confirmDialog(
                t('project.deleteSheet'),
                t('project.deleteSheetConfirm', { name: currentSheetName() })
            );
            if (!ok) return;
            try {
                await api.deleteSheet(project.id, state.sheetId);
                state.sheetId = null;
                state.rows = [];
                state.original = [];
                toast(t('common.deleted'), 'success');
                await reload(mount, ctx, { keepTab: true });
            } catch (error) {
                toastError(error);
            }
            return;
        }
        case 'import-sheet':
            openSheetImport();
            return;
        case 'export-sheet': {
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.exporting'));
            try {
                await download(
                    `/projects/${project.id}/sheets/${state.sheetId}/export`,
                    `${project.name}_${currentSheetName()}.xlsx`
                );
                // `common.export` is the project-wide "export the workbook"
                // wording, which would be wrong for a single worksheet.
                toast(t('project.exportSheet'), 'success');
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(card, false);
            }
            return;
        }
        case 'discard': {
            state.rows = state.original.map((row) => row.slice());
            refreshGrid(mount);
            updatePendingBar();
            return;
        }
        case 'save-sheet':
            await saveSheet(mount, ctx);
            return;
        case 'download-version': {
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.exporting'));
            try {
                await download(
                    `/projects/${project.id}/versions/${node.dataset.version}/download`,
                    `${project.name}_${node.dataset.no}.xlsx`
                );
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(card, false);
            }
            return;
        }
        case 'restore-version': {
            // Restoring writes a version too, so it takes a comment as well. Left
            // empty the server stores the `vN` marker and the log reads
            // "restored from v0004".
            const comment = await promptComment({
                title: t('project.restore'),
                message: t('project.restoreConfirm', { n: node.dataset.no }),
                confirmLabel: t('project.restore'),
                icon: 'history',
                kind: 'danger',
            });
            if (comment === null) return;
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.restoring'));
            try {
                const result = await api.restoreVersion(
                    project.id,
                    Number(node.dataset.version),
                    { note: comment }
                );
                toast(t('project.saved', { n: vlabel(result.version) }), 'success');
                state.rows = [];
                state.original = [];
                await reload(mount, ctx, { keepTab: true });
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(card, false);
            }
            return;
        }
        case 'logs-prev':
        case 'logs-next': {
            const wrap = mount.querySelector('.card');
            const offset = action === 'logs-prev'
                ? Math.max(state.logsOffset - LOG_PAGE_SIZE, 0)
                : state.logsOffset + LOG_PAGE_SIZE;
            setBusy(wrap, true, t('common.loading'));
            try {
                await loadLogs(offset);
                paint(mount, ctx);
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(wrap, false);
            }
            return;
        }
        case 'logs-reset': {
            state.logsUserId = '';
            state.logsQuery = '';
            state.logsComment = '';
            const wrap = mount.querySelector('.card');
            setBusy(wrap, true, t('common.loading'));
            try {
                await loadLogs(0);
                paint(mount, ctx);
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(wrap, false);
            }
            return;
        }
        case 'versions-first':
            await navigateVersions(0, mount, ctx);
            return;
        case 'versions-prev':
            await navigateVersions(
                Math.max(0, state.versionsOffset - VERSION_PAGE_SIZE),
                mount,
                ctx
            );
            return;
        case 'versions-next': {
            const pages = Math.max(1, Math.ceil(state.versionsTotal / VERSION_PAGE_SIZE));
            const page = Math.floor(state.versionsOffset / VERSION_PAGE_SIZE) + 1;
            if (page < pages) {
                await navigateVersions(
                    state.versionsOffset + VERSION_PAGE_SIZE,
                    mount,
                    ctx
                );
            }
            return;
        }
        case 'versions-last': {
            const pages = Math.max(1, Math.ceil(state.versionsTotal / VERSION_PAGE_SIZE));
            await navigateVersions((pages - 1) * VERSION_PAGE_SIZE, mount, ctx);
            return;
        }
        case 'grid-prev-page': {
            state.gridPage = Math.max(1, state.gridPage - 1);
            refreshGrid(mount);
            return;
        }
        case 'grid-first-page': {
            state.gridPage = 1;
            refreshGrid(mount);
            return;
        }
        case 'grid-next-page': {
            state.gridPage += 1;
            refreshGrid(mount);
            return;
        }
        case 'grid-last-page': {
            state.gridPage = gridPageMeta(gridBodyIndexes().length).pages;
            refreshGrid(mount);
            return;
        }
        default:
            return;
    }
    void event;
}

function currentSheetName() {
    const sheet = (state.project.sheets || []).find((s) => s.id === state.sheetId);
    return sheet ? sheet.name : '';
}

function gridWidth() {
    return Math.max(state.sheet ? state.sheet.col_count || 0 : 0, ...state.rows.map((r) => r.length), 1);
}

function refreshGrid(mount) {
    if (mount.__filterRefreshTimer) {
        clearTimeout(mount.__filterRefreshTimer);
        mount.__filterRefreshTimer = null;
    }
    const indexes = gridBodyIndexes();
    const pageInfo = gridPageMeta(indexes.length);
    const gridHost = mount.querySelector('[data-grid]');
    if (gridHost) gridHost.innerHTML = gridHtml(indexes, pageInfo);
    applySticky(mount);
    updatePendingBar();
    updateMatchInfo(pageInfo.total);
    updateHiddenInfo();
    updateGridPager(mount, pageInfo);
}

/**
 * After editing inside a filtered grid, wait until the user leaves the cell
 * (or finishes moving between cells) before rebuilding the filtered rows. This
 * keeps click-to-edit from losing its click while still keeping counts, pages
 * and visible rows in sync once editing pauses.
 */
function scheduleGridFilterRefresh(mount) {
    if (mount.__filterRefreshTimer) clearTimeout(mount.__filterRefreshTimer);
    mount.__filterRefreshTimer = setTimeout(() => {
        mount.__filterRefreshTimer = null;
        if (!mount.isConnected || state.tab !== 'data' || !state.filter) return;
        if (mount.querySelector('.grid-input')) {
            scheduleGridFilterRefresh(mount);
            return;
        }
        refreshGrid(mount);
    }, 120);
}

/** Give the browser one frame to paint the busy overlay before heavy work. */
function nextPaint() {
    return new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(resolve));
    });
}

async function submitGridSearch(mount, input) {
    if (state.gridSearching) return;
    const next = input.value.trim();
    if (next === state.filter.trim()) return;

    state.gridSearching = true;
    const card = mount.querySelector('.card');
    const button = input.closest('.search-box')?.querySelector('[data-search-submit]');
    if (button) button.disabled = true;
    setBusy(card, true, t('common.searching'));
    try {
        await nextPaint();
        if (!mount.isConnected) return;
        state.filter = next;
        state.gridPage = 1;
        refreshGrid(mount);
    } catch (error) {
        toastError(error);
    } finally {
        if (button) button.disabled = false;
        setBusy(card, false);
        state.gridSearching = false;
    }
}

async function submitLogsSearch(mount) {
    if (state.logsSearching) return;
    state.logsSearching = true;
    const card = mount.querySelector('.card');
    setBusy(card, true, t('common.searching'));
    try {
        await refreshLogList(mount);
    } catch (error) {
        toastError(error);
    } finally {
        setBusy(card, false);
        state.logsSearching = false;
    }
}

async function loadLogs(offset) {
    const payload = await api.listLogs(state.projectId, {
        limit: LOG_PAGE_SIZE,
        offset,
        q: state.logsQuery,
        comment: state.logsComment,
        user_id: state.logsUserId,
    });
    state.logs = payload.items;
    state.logsTotal = payload.total;
    state.logsOffset = offset;
    state.logsUsers = payload.user_options || [];
    if (
        state.logsUserId &&
        !state.logsUsers.some((user) => String(user.id) === String(state.logsUserId))
    ) {
        // The selected account may have been removed; fall back to everyone.
        state.logsUserId = '';
        return loadLogs(0);
    }
}

/** Re-run the log query and swap only the list, keeping the toolbar in place. */
async function refreshLogList(mount) {
    await loadLogs(0);
    const body = mount.querySelector('[data-logs-body]');
    if (body) body.innerHTML = logsBodyHtml();
    const reset = mount.querySelector('[data-logs-reset]');
    if (reset) reset.innerHTML = logsResetButton();
    const total = mount.querySelector('[data-logs-total]');
    if (total) total.textContent = t('common.total', { n: state.logsTotal });
    // ``loadLogs()`` falls back to everyone when the chosen account vanished.
    const userSelect = mount.querySelector('[data-logs-user]');
    if (userSelect) userSelect.value = state.logsUserId;
}

async function loadVersions(offset = 0) {
    const payload = await api.listVersions(state.projectId, {
        limit: VERSION_PAGE_SIZE,
        offset,
    });
    state.versions = payload.items;
    state.versionsTotal = payload.total;
    state.versionsOffset = offset;
}

async function navigateVersions(offset, mount, ctx) {
    const card = mount.querySelector('.card');
    setBusy(card, true, t('common.loading'));
    try {
        await loadVersions(offset);
        paint(mount, ctx);
    } catch (error) {
        toastError(error);
    } finally {
        setBusy(card, false);
    }
}

/* ---------------------------------------------------------------- actions */

async function saveSheet(mount, ctx) {
    const pending = pendingCount();
    if (!pending) {
        toast(t('project.noChanges'), 'info');
        return;
    }
    // Creating a version is the moment the user can describe *why* -- the same
    // role the commit message plays for `git push`.
    const comment = await promptComment({
        title: t('project.saveChanges'),
        message: t('project.pendingChanges', { n: pending }),
        confirmLabel: t('project.saveChanges'),
        icon: 'save',
    });
    if (comment === null) return;
    const card = mount.querySelector('.card');
    setBusy(card, true, t('common.saving'));
    try {
        const result = await api.saveSheet(state.projectId, state.sheetId, {
            rows: state.rows,
            note: comment,
            base_revision: state.sheetRevision,
        });
        if (!result.changed) {
            toast(t('project.noChanges'), 'info');
        } else {
            toast(t('project.saved', { n: result.version ? vlabel(result.version) : versionLabel(0) }), 'success');
        }
        state.rows = [];
        state.original = [];
        await reload(mount, ctx, { keepTab: true });
    } catch (error) {
        toastError(error);
    } finally {
        setBusy(card, false);
    }
}

async function openUpload() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.xlsx,.xlsm';
    input.style.display = 'none';
    document.body.appendChild(input);
    input.addEventListener('change', async (event) => {
        try {
            const file = await pickFile(event, XLSX);
            const initial = !state.project.sheet_count;
            const comment = await promptComment({
                title: initial ? t('project.uploadInitial') : t('project.uploadCommentTitle'),
                message: t('project.uploadCommentFile', { name: file.name }),
                confirmLabel: t(initial ? 'project.uploadInitial' : 'project.uploadReplace'),
                icon: 'upload',
                hint: t('project.valuesOnlyHint'),
            });
            if (comment === null) return;
            const card = state.mount.querySelector('.card');
            setBusy(card, true, t('common.uploading'));
            try {
                const result = await upload(`/projects/${state.projectId}/upload`, file, {
                    fields: { note: comment },
                });
                toast(t('project.saved', { n: result.version ? vlabel(result.version) : versionLabel(1) }), 'success');
                state.rows = [];
                state.original = [];
                state.sheetId = null;
                await reload(state.mount, state.ctx, { keepTab: true });
            } finally {
                setBusy(card, false);
            }
        } catch (error) {
            toastError(error);
        } finally {
            input.remove();
        }
    });
    input.click();
}

/**
 * Sheet import / export
 * ---------------------
 * `openSheetImport()` picks a workbook first and then asks, in a dialog, how
 * the worksheet inside should land: overwriting the sheet on screen, or as an
 * extra sheet next to it.  Only the *first* worksheet of the file is ever used.
 */
function openSheetImport() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.xlsx,.xlsm';
    input.style.display = 'none';
    document.body.appendChild(input);
    input.addEventListener('change', async (event) => {
        try {
            const file = await pickFile(event, XLSX);
            importSheetDialog(file);
        } catch (error) {
            toastError(error);
        } finally {
            input.remove();
        }
    });
    input.click();
}

function importSheetDialog(file) {
    const project = state.project;
    const pending = pendingCount();
    const target = currentSheetName();
    modal({
        title: t('project.importSheet'),
        body: `
      <div class="form-stack" data-import-form>
        <p class="modal__text">${esc(t('project.importSheetHint'))}</p>
        <p class="cell-muted">${esc(file.name)}</p>
        ${select({
            label: t('project.importSheetMode'),
            name: 'mode',
            value: 'replace',
            options: [
                { value: 'replace', label: t('project.importSheetReplace', { name: target }) },
                { value: 'new', label: t('project.importSheetNew') },
            ],
        })}
        ${field({
            label: t('project.importSheetName'),
            name: 'name',
            hint: t('project.importSheetNameHint'),
            attrs: 'data-import-name',
        })}
        ${textarea({
            label: t('project.comment'),
            name: 'note',
            rows: 2,
            placeholder: t('project.commentPlaceholder'),
            hint: t('project.commentHint'),
            attrs: 'data-import-comment',
        })}
        ${pending ? `<p class="modal__text modal__text--warn" data-import-warn>${esc(t('project.importSheetPending', { n: pending }))}</p>` : ''}
      </div>
    `,
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: t('common.import'),
                value: null,
                kind: 'primary',
                icon: 'upload',
                onClick: async (overlay) => {
                    const form = overlay.querySelector('[data-import-form]');
                    const mode = form.querySelector('[name="mode"]').value;
                    const name = form.querySelector('[data-import-name]').value.trim();
                    const comment = form.querySelector('[data-import-comment]').value.trim();
                    setBusy(overlay, true, t('common.uploading'));
                    try {
                        const result = await upload(
                            `/projects/${project.id}/sheets/import`,
                            file,
                            {
                                fields: {
                                    mode,
                                    sheet_id: mode === 'replace' ? state.sheetId : '',
                                    name,
                                    note: comment,
                                },
                            }
                        );
                        if (!result.changed) {
                            toast(t('project.noChanges'), 'info');
                        } else {
                            toast(
                                t('project.importSheetDone', {
                                    name: result.sheet ? result.sheet.name : target,
                                    version: result.version ? vlabel(result.version) : versionLabel(0),
                                }),
                                'success'
                            );
                        }
                        if (result.sheet) state.sheetId = result.sheet.id;
                        state.rows = [];
                        state.original = [];
                        // The imported matrix may have a completely different
                        // shape, so the column / row-freeze choices start over.
                        state.loadedSheetId = null;
                        await reload(state.mount, state.ctx, { keepTab: true });
                    } catch (error) {
                        toastError(error);
                        // Keep the dialog open: another mode may still work.
                        return false;
                    } finally {
                        setBusy(overlay, false);
                    }
                    return true;
                },
            },
        ],
        onMount: (overlay) => {
            // `data-import-form` is a plain `<div>`, so the named access that
            // `<form>` gives (`form.mode`) is unavailable here.
            const form = overlay.querySelector('[data-import-form]');
            const modeSelect = form.querySelector('[name="mode"]');
            const wrapper = form.querySelector('[data-import-name]').closest('.field');
            const warn = form.querySelector('[data-import-warn]');
            const sync = () => {
                const adding = modeSelect.value === 'new';
                wrapper.hidden = !adding;
                // Only the replace mode can throw unsaved edits away.
                if (warn) warn.hidden = adding;
            };
            modeSelect.addEventListener('change', sync);
            sync();
        },
    });
}

function editProject(mount, ctx) {
    const project = state.project;
    modal({
        title: t('project.editProject'),
        body: `
      <form data-project-form class="form-stack">
        ${field({ label: t('common.name'), name: 'name', value: project.name, required: true })}
        ${textarea({ label: t('common.description'), name: 'description', value: project.description || '', rows: 3 })}
        ${select({
            label: t('common.status'),
            name: 'status',
            value: project.status,
            options: [
                { value: 'active', label: t('projects.statusActive') },
                { value: 'archived', label: t('projects.statusArchived') },
            ],
        })}
      </form>
    `,
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: t('common.save'),
                value: null,
                kind: 'primary',
                icon: 'save',
                onClick: async (overlay) => {
                    const form = overlay.querySelector('[data-project-form]');
                    try {
                        await api.updateProject(project.id, {
                            name: form.name.value.trim(),
                            description: form.description.value.trim(),
                            status: form.status.value,
                        });
                        toast(t('common.updated'), 'success');
                        await reload(mount, ctx, { keepTab: true });
                    } catch (error) {
                        toastError(error);
                    }
                    return true;
                },
            },
        ],
    });
}

function addSheet(mount, ctx) {
    modal({
        title: t('project.addSheet'),
        body: field({ label: t('project.sheetName'), name: 'name', required: true }),
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: t('common.create'),
                value: null,
                kind: 'primary',
                icon: 'plus',
                onClick: async (overlay) => {
                    const value = overlay.querySelector('[name=name]').value.trim();
                    if (!value) return false;
                    try {
                        const sheet = await api.addSheet(state.projectId, { name: value });
                        state.sheetId = sheet.id;
                        state.rows = [];
                        state.original = [];
                        await reload(mount, ctx, { keepTab: true });
                    } catch (error) {
                        toastError(error);
                    }
                    return true;
                },
            },
        ],
    });
}

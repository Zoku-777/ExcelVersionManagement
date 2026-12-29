/** Project list: the project table with a name search and an owner filter. */
import { api, download, pickFile, upload } from '../api.js';
import { formatDate, t, versionLabel } from '../i18n.js';
import {
    actionLabel,
    badge,
    bindSearch,
    btn,
    confirmDialog,
    emptyState,
    esc,
    field,
    filterField,
    modal,
    pagination,
    promptComment,
    searchBox,
    setBusy,
    sourceKind,
    sourceLabel,
    spinner,
    statsText,
    textarea,
    toast,
    toastError,
} from '../ui.js';

const XLSX = ['.xlsx', '.xlsm'];
const PAGE_SIZE = 12;

/** Human readable label for ``projects.status``. */
function statusLabel(status) {
    return status === 'archived' ? t('projects.statusArchived') : t('projects.statusActive');
}

/** Archived projects must stand out from the ones that still accept edits. */
function statusKind(status) {
    return status === 'archived' ? 'warn' : 'success';
}

const state = {
    page: 1,
    q: '',
    ownerId: '',
    status: '',
    items: [],
    total: 0,
    pages: 1,
    owners: [],
    canEdit: false,
    canSeeAll: false,
    searching: false,
};

export async function render(mount, ctx) {
    Object.assign(state, {
        page: 1,
        q: '',
        ownerId: '',
        status: '',
        owners: [],
        searching: false,
        canEdit: ctx.user.permissions.includes('project.edit'),
        canSeeAll:
            ctx.user.permissions.includes('project.view_all') ||
            ctx.user.permissions.includes('project.edit_all'),
    });

    mount.innerHTML = spinner();
    state.owners = state.canSeeAll ? await api.userOptions().catch(() => []) : [];
    await load(mount, ctx);
}

async function load(mount, ctx) {
    try {
        const list = await api.listProjects({
            page: state.page,
            size: PAGE_SIZE,
            q: state.q,
            owner_id: state.ownerId,
            status: state.status,
        });
        state.items = list.items;
        state.total = list.total;
        state.pages = Math.max(Math.ceil(list.total / PAGE_SIZE), 1);
    } catch (error) {
        toastError(error);
        state.items = [];
        state.total = 0;
        state.pages = 1;
    }
    paint(mount, ctx);
}

function paint(mount, ctx) {
    const ownerOptions = [
        { value: '', label: t('common.all') },
        ...state.owners.map((owner) => ({
            value: owner.id,
            label: owner.display_name || owner.username,
        })),
    ];
    const statusOptions = [
        { value: '', label: t('projects.statusAll') },
        { value: 'active', label: t('projects.statusActive') },
        { value: 'archived', label: t('projects.statusArchived') },
    ];

    mount.innerHTML = `
    <div class="page-head">
      <div class="page-head__text">
        <h1>${esc(t('projects.title'))}</h1>
        <p>${esc(t('projects.subtitle'))}</p>
      </div>
      <div class="page-head__actions">
        ${btn(t('common.refresh'), { icon: 'refresh', attrs: 'data-action="refresh"' })}
        ${state.canEdit ? btn(t('projects.new'), { icon: 'plus', kind: 'primary', attrs: 'data-action="create"' }) : ''}
      </div>
    </div>

    <div class="card">
      <div class="toolbar">
        ${filterField(
        t('projects.searchLabel'),
        searchBox({
            value: state.q,
            placeholder: t('projects.searchPlaceholder'),
            attrs: 'data-search',
        })
    )}
        ${state.canSeeAll && state.owners.length
            ? filterField(
                t('common.owner'),
                `<select class="input" data-owner>${ownerOptions
                    .map(
                        (option) =>
                            `<option value="${esc(option.value)}" ${String(option.value) === String(state.ownerId) ? 'selected' : ''
                            }>${esc(option.label)}</option>`
                    )
                    .join('')}</select>`
            )
            : ''
        }
        ${filterField(
            t('projects.statusFilter'),
            `<select class="input" data-status>${statusOptions
                .map(
                    (option) =>
                        `<option value="${esc(option.value)}" ${option.value === state.status ? 'selected' : ''}>${esc(option.label)}</option>`
                )
                .join('')}</select>`
        )}
        <div class="toolbar__spacer" style="flex:1"></div>
        <span class="cell-muted">${esc(t('common.total', { n: state.total }))}</span>
      </div>
      ${state.items.length ? projectsTable() : emptyState(t('projects.empty'))}
      ${state.total > PAGE_SIZE
            ? `<div data-pagination></div>`
            : ''
        }
    </div>
  `;

    if (state.total > PAGE_SIZE) {
        mount
            .querySelector('[data-pagination]')
            .appendChild(
                pagination({
                    page: state.page,
                    pages: state.pages,
                    total: state.total,
                    onPage: async (page) => {
                        state.page = page;
                        mount.innerHTML = spinner();
                        await load(mount, ctx);
                    },
                })
            );
    }

    bind(mount, ctx);
}

function projectsTable() {
    return `
    <div class="table-wrap">
      <table class="table">
        <thead>
          <tr>
            <th>${esc(t('common.name'))}</th>
            <th>${esc(t('common.status'))}</th>
            <th>${esc(t('common.owner'))}</th>
            <th class="num">${esc(t('projects.sheetCount'))}</th>
            <th class="num">${esc(t('projects.dataRows'))}</th>
            <th>${esc(t('projects.lastChange'))}</th>
            <th style="text-align:right">${esc(t('common.actions'))}</th>
          </tr>
        </thead>
        <tbody>
          ${state.items.map(row).join('')}
        </tbody>
      </table>
    </div>
  `;
}

function row(project) {
    const latest = project.latest_log;
    const extra = Math.max((project.log_count || 0) - 1, 0);
    const latestCell = latest
        ? `<div class="cell-stack">
         <div class="log-item__line">
           <span class="log-item__actor">${esc(latest.user_name || '—')}</span>
           <span class="log-item__action">${esc(actionLabel(latest.action))}</span>
           ${badge(sourceLabel(latest.source), sourceKind(latest.source))}
         </div>
         <div class="cell-muted">
           ${esc(statsText(latest.stats) || '')}${formatDate(latest.created_at) ? ` · ${esc(formatDate(latest.created_at))}` : ''}
           ${extra ? ` · ${esc(t('common.andMore', { n: extra }))}` : ''}
         </div>
       </div>`
        : `<span class="cell-muted">${esc(t('projects.noChange'))}</span>`;

    return `
    <tr>
      <td>
        <div class="cell-stack">
          <a class="cell-strong" href="#/projects/${project.id}">${esc(project.name)}</a>
          ${project.description ? `<span class="cell-muted truncate">${esc(project.description)}</span>` : ''}
        </div>
      </td>
      <td>${badge(statusLabel(project.status), statusKind(project.status))}</td>
      <td><span class="cell-muted">${esc(project.owner_name || project.owner_username || '—')}</span></td>
      <td class="num">${project.sheet_count || 0}</td>
      <td class="num">${project.row_count || 0}</td>
      <td>${latestCell}</td>
      <td>
        <div class="cell-actions">
          ${btn(t('common.details'), { icon: 'chevron', sm: true, attrs: `data-open="${project.id}"` })}
          ${btn(t('common.export'), { icon: 'download', sm: true, attrs: `data-export="${project.id}"` })}
          ${project.can_write
            ? btn(t('common.upload'), {
                icon: 'upload',
                sm: true,
                title: t('projects.importHint'),
                attrs: `data-import="${project.id}"`,
            })
            : ''
        }
          ${project.can_delete
            ? btn(t('common.delete'), {
                icon: 'trash',
                kind: 'danger-ghost',
                sm: true,
                attrs: `data-delete="${project.id}"`,
            })
            : ''
        }
        </div>
      </td>
    </tr>
  `;
}

function bind(mount, ctx) {
    if (mount.__clickHandler) mount.removeEventListener('click', mount.__clickHandler);
    bindSearch(mount, async (input) => {
        if (!input.matches('[data-search]') || state.searching) return;
        state.searching = true;
        state.q = input.value.trim();
        state.page = 1;
        setBusy(mount.querySelector('.card'), true, t('common.searching'));
        try {
            await load(mount, ctx);
        } finally {
            state.searching = false;
        }
    });

    /* -------------------------------------------------------------- filters */

    const owner = mount.querySelector('[data-owner]');
    if (owner) {
        owner.addEventListener('change', async () => {
            state.ownerId = owner.value;
            state.page = 1;
            mount.innerHTML = spinner();
            await load(mount, ctx);
        });
    }

    const status = mount.querySelector('[data-status]');
    if (status) {
        status.addEventListener('change', async () => {
            state.status = status.value;
            state.page = 1;
            mount.innerHTML = spinner();
            await load(mount, ctx);
        });
    }

    mount.__clickHandler = async (event) => {
        const openButton = event.target.closest('[data-open]');
        if (openButton) {
            location.hash = `#/projects/${openButton.dataset.open}`;
            return;
        }

        const exportButton = event.target.closest('[data-export]');
        if (exportButton) {
            const project = state.items.find((item) => String(item.id) === exportButton.dataset.export);
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.exporting'));
            try {
                await download(`/projects/${exportButton.dataset.export}/export`, `${project ? project.name : 'export'}.xlsx`);
                toast(t('common.export'), 'success');
            } catch (error) {
                toastError(error);
            } finally {
                setBusy(card, false);
            }
            return;
        }

        const importButton = event.target.closest('[data-import]');
        if (importButton) {
            importInto(importButton.dataset.import, mount);
            return;
        }

        const deleteButton = event.target.closest('[data-delete]');
        if (deleteButton) {
            await removeProject(deleteButton.dataset.delete, mount, ctx);
            return;
        }

        if (event.target.closest('[data-action="refresh"]')) {
            mount.innerHTML = spinner();
            await load(mount, ctx);
            return;
        }

        if (event.target.closest('[data-action="create"]')) {
            createProject(ctx, mount);
        }
    };
    mount.addEventListener('click', mount.__clickHandler);
}

/* ---------------------------------------------------------------- actions */

/** Deleting is its own permission, so it is offered next to — not instead of — upload. */
async function removeProject(projectId, mount, ctx) {
    const project = state.items.find((item) => String(item.id) === String(projectId));
    const ok = await confirmDialog(
        t('project.deleteProject'),
        t('project.deleteProjectConfirm', { name: project ? project.name : '' })
    );
    if (!ok) return;
    try {
        await api.deleteProject(projectId);
        toast(t('common.deleted'), 'success');
        // The current page may have emptied out; step back if so.
        if (state.items.length === 1 && state.page > 1) state.page -= 1;
        await load(mount, ctx);
    } catch (error) {
        toastError(error);
    }
}

function createProject(ctx, mount) {
    return modal({
        title: t('projects.new'),
        body: `
      <form data-create-form class="form-stack">
        ${field({ label: t('common.name'), name: 'name', required: true, placeholder: t('common.name') })}
        ${textarea({ label: t('common.description'), name: 'description', rows: 2 })}
        <label class="field">
          <span class="field__label">${esc(t('project.uploadInitial'))} <span class="field__hint">(${esc(t('common.optional'))})</span></span>
          <input class="input" type="file" name="file" accept=".xlsx,.xlsm" />
          <span class="field__hint">${esc(t('project.uploadInitialHint'))}</span>
        </label>
        ${textarea({
            label: t('project.comment'),
            name: 'note',
            rows: 2,
            placeholder: t('project.commentPlaceholder'),
            hint: t('project.commentHint'),
        })}
        <p class="field__hint" data-error hidden></p>
      </form>
    `,
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: t('common.create'),
                value: null,
                kind: 'primary',
                icon: 'plus',
                onClick: async (overlay) => {
                    const form = overlay.querySelector('[data-create-form]');
                    const errorNode = overlay.querySelector('[data-error]');
                    const name = form.name.value.trim();
                    if (!name) {
                        errorNode.textContent = t('common.required');
                        errorNode.hidden = false;
                        return false;
                    }
                    errorNode.hidden = true;
                    const file = form.file.files && form.file.files[0];
                    const comment = form.note.value.trim();
                    setBusy(overlay, true, file ? t('common.uploading') : t('common.processing'));
                    try {
                        /* The comment is spent on the initial upload when a file
                           is attached; without one it lands on the creation log
                           so a typed comment is never silently dropped. */
                        const project = await api.createProject({
                            name,
                            description: form.description.value.trim(),
                            note: file ? undefined : comment,
                        });
                        if (file) {
                            try {
                                await upload(`/projects/${project.id}/upload`, file, {
                                    fields: { note: comment },
                                });
                                toast(t('project.saved', { n: versionLabel(1) }), 'success');
                            } catch (error) {
                                toastError(error);
                            }
                        } else {
                            toast(t('common.created'), 'success');
                        }
                        state.page = 1;
                        await load(mount, ctx);
                    } catch (error) {
                        toastError(error);
                        errorNode.textContent = error.text;
                        errorNode.hidden = false;
                        return false;
                    } finally {
                        setBusy(overlay, false);
                    }
                    return true;
                },
            },
        ],
    });
}

function importInto(projectId, mount) {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.xlsx,.xlsm';
    input.style.display = 'none';
    document.body.appendChild(input);
    input.addEventListener('change', async (event) => {
        let file;
        try {
            file = await pickFile(event, XLSX);
        } catch (error) {
            toastError(error);
            input.remove();
            return;
        }
        try {
            const comment = await promptComment({
                title: t('project.uploadCommentTitle'),
                message: t('project.uploadCommentFile', { name: file.name }),
                confirmLabel: t('common.import'),
                icon: 'upload',
                hint: t('project.valuesOnlyHint'),
            });
            if (comment === null) return;
            const card = mount.querySelector('.card');
            setBusy(card, true, t('common.uploading'));
            try {
                const result = await upload(`/projects/${projectId}/upload`, file, {
                    fields: { note: comment },
                });
                toast(t('project.saved', { n: result.version ? versionLabel(result.version.version_no) : versionLabel(1) }), 'success');
                location.hash = `#/projects/${projectId}`;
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

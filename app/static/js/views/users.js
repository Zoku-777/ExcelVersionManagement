/** User management: list, create, edit, reset password, delete. */
import { api } from '../api.js';
import { formatDate, t } from '../i18n.js';
import {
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
    passwordField,
    roleLabel,
    searchBox,
    select,
    setBusy,
    spinner,
    toast,
    toastError,
} from '../ui.js';

const PAGE_SIZE = 15;
const FIXED_ROLE_ORDER = ['manager', 'editor', 'viewer'];

const state = {
    page: 1,
    q: '',
    roleId: '',
    isActive: '',
    items: [],
    total: 0,
    pages: 1,
    roles: [],
    canEdit: false,
    currentUserId: null,
    searching: false,
};

export async function render(mount, ctx) {
    Object.assign(state, {
        page: 1,
        q: '',
        roleId: '',
        isActive: '',
        searching: false,
        canEdit: ctx.user.permissions.includes('user.edit'),
        currentUserId: ctx.user.id,
    });

    mount.innerHTML = spinner();
    try {
        state.roles = await api.listRoles();
    } catch (error) {
        toastError(error);
        state.roles = [];
    }
    await load(mount, ctx);
}

async function load(mount, ctx) {
    try {
        const payload = await api.listUsers({
            page: state.page,
            size: PAGE_SIZE,
            q: state.q,
            role_id: state.roleId,
            is_active: state.isActive,
        });
        const lastPage = Math.max(Math.ceil(payload.total / PAGE_SIZE), 1);
        if (!payload.items.length && state.page > lastPage) {
            state.page = lastPage;
            return load(mount, ctx);
        }
        state.items = payload.items;
        state.total = payload.total;
        state.pages = Math.max(Math.ceil(payload.total / PAGE_SIZE), 1);
    } catch (error) {
        toastError(error);
        state.items = [];
        state.total = 0;
        state.pages = 1;
    }
    paint(mount, ctx);
}

function roleOptions({ includeEmpty = true } = {}) {
    const options = FIXED_ROLE_ORDER.map((name) =>
        state.roles.find((role) => role.name === name)
    )
        .filter(Boolean)
        .map((role) => ({ value: role.id, label: roleLabel(role.name) }));
    return includeEmpty ? [{ value: '', label: t('common.all') }, ...options] : options;
}

/** Role preselected for a brand new user — the least-privileged viewer. */
function defaultRoleId() {
    const viewer = state.roles.find((role) => role.name === 'viewer');
    if (viewer) return viewer.id;
    return state.roles.length ? state.roles[0].id : '';
}

function paint(mount, ctx) {
    mount.innerHTML = `
    <div class="page-head">
      <div class="page-head__text">
        <h1>${esc(t('users.title'))}</h1>
        <p>${esc(t('users.subtitle'))}</p>
      </div>
      <div class="page-head__actions">
        ${btn(t('common.refresh'), { icon: 'refresh', attrs: 'data-action="refresh"' })}
        ${state.canEdit ? btn(t('users.new'), { icon: 'plus', kind: 'primary', attrs: 'data-action="create"' }) : ''}
      </div>
    </div>

    <div class="card">
      <div class="toolbar">
        ${filterField(
        t('users.searchLabel'),
        searchBox({
            value: state.q,
            placeholder: t('users.searchPlaceholder'),
            attrs: 'data-search',
        })
    )}
        ${filterField(
        t('users.role'),
        `<select class="input" data-role>${roleOptions()
            .map(
                (option) =>
                    `<option value="${esc(option.value)}" ${String(option.value) === String(state.roleId) ? 'selected' : ''
                    }>${esc(option.label)}</option>`
            )
            .join('')}</select>`
    )}
        ${filterField(
        t('users.state'),
        `<select class="input" data-state>
          <option value="" ${state.isActive === '' ? 'selected' : ''}>${esc(t('common.all'))}</option>
          <option value="true" ${state.isActive === 'true' ? 'selected' : ''}>${esc(t('users.active'))}</option>
          <option value="false" ${state.isActive === 'false' ? 'selected' : ''}>${esc(t('users.inactive'))}</option>
        </select>`
    )}
        <div style="flex:1"></div>
        <span class="cell-muted">${esc(t('common.total', { n: state.total }))}</span>
      </div>
      ${state.items.length ? table() : emptyState(t('common.empty'))}
      ${state.total > PAGE_SIZE ? '<div data-pagination></div>' : ''}
    </div>
  `;

    if (state.total > PAGE_SIZE) {
        mount.querySelector('[data-pagination]').appendChild(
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

function table() {
    return `
    <div class="table-wrap">
      <table class="table">
        <thead>
          <tr>
            <th>${esc(t('users.username'))}</th>
            <th>${esc(t('users.email'))}</th>
            <th>${esc(t('users.role'))}</th>
            <th>${esc(t('users.state'))}</th>
            <th>${esc(t('auth.lastLogin'))}</th>
            <th style="text-align:right">${esc(t('common.actions'))}</th>
          </tr>
        </thead>
        <tbody>
          ${state.items
            .map((user) => {
                const self = user.id === state.currentUserId;
                return `
              <tr>
                <td>
                  <div class="cell-stack">
                    <span class="cell-strong">${esc(user.display_name || user.username)}</span>
                    <span class="cell-muted">@${esc(user.username)}${self ? ` · ${esc(t('auth.loggedInAs'))}` : ''}</span>
                  </div>
                </td>
                <td><span class="cell-muted">${esc(user.email || '—')}</span></td>
                <td>${user.role_name ? badge(roleLabel(user.role_name), 'brand') : `<span class="cell-muted">${esc(t('users.noRole'))}</span>`}</td>
                <td>${user.is_active ? badge(t('users.active'), 'success') : badge(t('users.inactive'), 'danger')}</td>
                <td><span class="cell-muted">${esc(formatDate(user.last_login_at))}</span></td>
                <td>
                  <div class="cell-actions">
                    ${state.canEdit
                        ? `${btn(t('common.edit'), {
                            icon: 'edit',
                            sm: true,
                            attrs: `data-edit="${user.id}"`,
                        })}
                           ${btn(user.is_active ? t('users.disable') : t('users.enable'), {
                            icon: user.is_active ? 'close' : 'check',
                            kind: user.is_active ? 'danger-ghost' : 'ghost',
                            sm: true,
                            attrs: `data-toggle="${user.id}" ${user.is_system || self ? 'disabled' : ''}`,
                        })}
                           ${btn(t('users.resetPassword'), {
                            icon: 'shield',
                            sm: true,
                            attrs: `data-password="${user.id}"`,
                        })}
                           ${btn(t('common.delete'), {
                            icon: 'trash',
                            kind: 'danger-ghost',
                            sm: true,
                            attrs: `data-delete="${user.id}" ${user.is_system || self ? 'disabled' : ''}`,
                        })}`
                        : ''
                    }
                  </div>
                </td>
              </tr>`;
            })
            .join('')}
        </tbody>
      </table>
    </div>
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

    mount.querySelector('[data-role]').addEventListener('change', async (event) => {
        state.roleId = event.target.value;
        state.page = 1;
        mount.innerHTML = spinner();
        await load(mount, ctx);
    });

    mount.querySelector('[data-state]').addEventListener('change', async (event) => {
        state.isActive = event.target.value;
        state.page = 1;
        mount.innerHTML = spinner();
        await load(mount, ctx);
    });

    mount.__clickHandler = async (event) => {
        if (event.target.closest('[data-action="refresh"]')) {
            mount.innerHTML = spinner();
            await load(mount, ctx);
            return;
        }
        if (event.target.closest('[data-action="create"]')) {
            userForm(mount, ctx, null);
            return;
        }
        const editButton = event.target.closest('[data-edit]');
        if (editButton) {
            const user = state.items.find((item) => String(item.id) === editButton.dataset.edit);
            if (user) userForm(mount, ctx, user);
            return;
        }
        const toggleButton = event.target.closest('[data-toggle]');
        if (toggleButton) {
            const user = state.items.find((item) => String(item.id) === toggleButton.dataset.toggle);
            if (!user) return;
            try {
                await api.updateUser(user.id, { is_active: !user.is_active });
                toast(t('common.updated'), 'success');
                await load(mount, ctx);
            } catch (error) {
                toastError(error);
            }
            return;
        }
        const passwordButton = event.target.closest('[data-password]');
        if (passwordButton) {
            const user = state.items.find((item) => String(item.id) === passwordButton.dataset.password);
            if (user) resetPassword(mount, ctx, user);
            return;
        }
        const deleteButton = event.target.closest('[data-delete]');
        if (deleteButton) {
            const user = state.items.find((item) => String(item.id) === deleteButton.dataset.delete);
            if (!user) return;
            const ok = await confirmDialog(
                t('users.deleteTitle'),
                t('users.deleteConfirm', { name: user.display_name || user.username })
            );
            if (!ok) return;
            try {
                await api.deleteUser(user.id);
                toast(t('common.deleted'), 'success');
                await load(mount, ctx);
            } catch (error) {
                toastError(error);
            }
        }
    };
    mount.addEventListener('click', mount.__clickHandler);
}

function userForm(mount, ctx, user) {
    const isNew = !user;
    const locked = Boolean(user && user.is_system);
    // "No role" is never offered as a choice — only shown when a legacy row
    // really has none — and new accounts start on the viewer role.
    const roleChoices = [
        ...(user && !user.role_id ? [{ value: '', label: t('users.noRole') }] : []),
        ...roleOptions({ includeEmpty: false }),
    ];
    modal({
        title: isNew ? t('users.new') : t('users.edit'),
        body: `
      <form data-user-form class="form-stack">
        ${isNew
                ? `<div class="form-grid">
                 ${field({
                     label: t('users.username'),
                     name: 'username',
                     required: true,
                     hint: t('users.usernameHint'),
                     attrs: 'autocomplete="off" minlength="3" maxlength="64" pattern="[A-Za-z0-9_.-]+"',
                 })}
                 ${passwordField({
                     label: t('auth.password'),
                     name: 'password',
                     required: true,
                     autocomplete: 'new-password',
                     minlength: 6,
                     maxlength: 256,
                     hint: t('users.passwordHint'),
                 })}
                 ${passwordField({
                     label: t('users.confirmPassword'),
                     name: 'confirm_password',
                     required: true,
                     autocomplete: 'new-password',
                     minlength: 6,
                     maxlength: 256,
                 })}
               </div>`
                : ''
            }
        ${!isNew && locked
                ? field({
                    label: t('users.username'),
                    name: 'username',
                    value: user.username,
                    attrs: 'disabled',
                    hint: t('users.adminUsernameLocked', { name: user.username }),
                })
                : ''
            }
        <div class="form-grid">
          ${field({ label: t('users.displayName'), name: 'display_name', value: user ? user.display_name || '' : '' })}
          ${field({ label: t('users.email'), name: 'email', type: 'email', value: user && user.email ? user.email : '' })}
        </div>
        <div class="form-grid">
          ${select({
                label: t('users.role'),
                name: 'role_id',
                value: user ? user.role_id ?? '' : defaultRoleId(),
                options: roleChoices,
                attrs: locked ? 'disabled' : '',
                hint: locked ? t('users.protectedHint') : t('users.roleHint'),
            })}
        </div>
        <p class="field__hint" data-error hidden></p>
      </form>
    `,
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: isNew ? t('common.create') : t('common.save'),
                value: null,
                kind: 'primary',
                icon: isNew ? 'plus' : 'save',
                onClick: async (overlay) => {
                    const form = overlay.querySelector('[data-user-form]');
                    const errorNode = overlay.querySelector('[data-error]');
                    errorNode.hidden = true;
                    const username = isNew ? form.username.value.trim() : '';
                    const password = isNew ? form.password.value : '';
                    const confirmation = isNew ? form.confirm_password.value : '';
                    if (isNew) {
                        if (!/^[A-Za-z0-9_.-]{3,64}$/.test(username)) {
                            errorNode.textContent = t('users.usernameInvalid');
                            errorNode.hidden = false;
                            return false;
                        }
                        if (password.length < 6 || password.length > 256) {
                            errorNode.textContent = t('auth.passwordLengthInvalid');
                            errorNode.hidden = false;
                            return false;
                        }
                        if (password !== confirmation) {
                            errorNode.textContent = t('auth.passwordMismatch');
                            errorNode.hidden = false;
                            return false;
                        }
                    }
                    const payload = {
                        display_name: form.display_name.value.trim(),
                        email: form.email.value.trim() || null,
                        role_id: form.role_id.value ? Number(form.role_id.value) : null,
                    };
                    try {
                        if (isNew) {
                            await api.createUser({
                                ...payload,
                                username,
                                password,
                                // New accounts are enabled right away; the state
                                // is toggled from the list instead.
                                is_active: true,
                            });
                        } else {
                            await api.updateUser(user.id, payload);
                        }
                        toast(isNew ? t('common.created') : t('common.updated'), 'success');
                        await load(mount, ctx);
                    } catch (error) {
                        toastError(error);
                        errorNode.textContent = error.text;
                        errorNode.hidden = false;
                        return false;
                    }
                    return true;
                },
            },
        ],
    });
}

function resetPassword(mount, ctx, user) {
    modal({
        title: t('users.resetPasswordFor', { name: user.display_name || user.username }),
        body: `
      <form data-password-form class="form-stack">
        ${passwordField({ label: t('auth.newPassword'), name: 'password', required: true, autocomplete: 'new-password', minlength: 6, maxlength: 256 })}
        ${passwordField({ label: t('users.confirmPassword'), name: 'confirm_password', required: true, autocomplete: 'new-password', minlength: 6, maxlength: 256 })}
        <p class="field__hint" data-error hidden></p>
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
                    const form = overlay.querySelector('[data-password-form]');
                    const errorNode = overlay.querySelector('[data-error]');
                    errorNode.hidden = true;
                    const password = form.password.value;
                    if (password.length < 6 || password.length > 256) {
                        errorNode.textContent = t('auth.passwordLengthInvalid');
                        errorNode.hidden = false;
                        return false;
                    }
                    if (password !== form.confirm_password.value) {
                        errorNode.textContent = t('auth.passwordMismatch');
                        errorNode.hidden = false;
                        return false;
                    }
                    try {
                        await api.resetUserPassword(user.id, password);
                        toast(t('auth.passwordChanged'), 'success');
                        await load(mount, ctx);
                    } catch (error) {
                        toastError(error);
                        errorNode.textContent = error.text;
                        errorNode.hidden = false;
                        return false;
                    }
                    return true;
                },
            },
        ],
    });
}

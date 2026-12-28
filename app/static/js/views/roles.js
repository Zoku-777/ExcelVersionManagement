/** Role & permission management. */
import { api } from '../api.js';
import { t } from '../i18n.js';
import { groupedPermissions, implicationMap, permLabel, permissionChips } from '../perms.js';
import {
    badge,
    btn,
    confirmDialog,
    emptyState,
    esc,
    field,
    modal,
    spinner,
    textarea,
    toast,
    toastError,
} from '../ui.js';

const state = {
    roles: [],
    permissions: [],
    canEdit: false,
};

const BUILTIN_ROLES = ['manager', 'editor', 'viewer'];

export async function render(mount, ctx) {
    state.canEdit = ctx.user.permissions.includes('user.edit');
    mount.innerHTML = spinner();
    try {
        const [roles, permissions] = await Promise.all([api.listRoles(), api.listPermissions()]);
        state.roles = roles;
        state.permissions = permissions;
    } catch (error) {
        toastError(error);
        state.roles = [];
        state.permissions = [];
    }
    paint(mount, ctx);
}

function paint(mount, ctx) {
    mount.innerHTML = `
    <div class="page-head">
      <div class="page-head__text">
        <h1>${esc(t('roles.title'))}</h1>
        <p>${esc(t('roles.subtitle'))}</p>
      </div>
      <div class="page-head__actions">
        ${btn(t('common.refresh'), { icon: 'refresh', attrs: 'data-action="refresh"' })}
        ${state.canEdit ? btn(t('roles.new'), { icon: 'plus', kind: 'primary', attrs: 'data-action="create"' }) : ''}
      </div>
    </div>

    <div class="card">
      ${state.roles.length ? grid() : emptyState(t('common.empty'))}
    </div>
  `;
    bind(mount, ctx);
}

function grid() {
    return `
    <div class="table-wrap">
      <table class="table">
        <thead>
          <tr>
            <th>${esc(t('common.name'))}</th>
            <th>${esc(t('roles.permissions'))}</th>
            <th>${esc(t('roles.userCount'))}</th>
            <th style="text-align:right">${esc(t('common.actions'))}</th>
          </tr>
        </thead>
        <tbody>
          ${state.roles
            .map(
                (role) => `
            <tr>
              <td>
                <div class="cell-stack">
                  <span class="cell-strong">${esc(role.name)}${role.is_system ? ` ${badge(t('roles.system'), 'violet')}` : ''}</span>
                  <span class="cell-muted">${esc(roleDescription(role))}</span>
                </div>
              </td>
              <td>
                <div class="chip-row">
                  ${permissionChips(role.permissions, state.permissions)}
                </div>
              </td>
              <td><span class="cell-muted">${role.user_count ?? 0}</span></td>
              <td>
                <div class="cell-actions">
                  ${state.canEdit
                        ? `${btn(t('common.edit'), {
                            icon: 'edit',
                            sm: true,
                            attrs: `data-edit="${role.id}"`,
                        })}
                         ${btn(t('common.delete'), {
                            icon: 'trash',
                            kind: 'danger-ghost',
                            sm: true,
                            attrs: `data-delete="${role.id}" ${role.is_system ? 'disabled' : ''}`,
                        })}`
                        : ''
                    }
                </div>
              </td>
            </tr>`
            )
            .join('')}
        </tbody>
      </table>
    </div>
  `;
}

/** Built-in role descriptions are seeded in English; show them in the UI language. */
function roleDescription(role) {
    if (role.is_system || BUILTIN_ROLES.includes(role.name)) {
        const key = `roles.desc.${role.name}`;
        const translated = t(key);
        if (translated !== key) return translated;
    }
    return role.description || '—';
}

function permissionGrid(selected, disabled = false) {
    const chosen = new Set(selected || []);
    return groupedPermissions(state.permissions)
        .map(
            ([group, items]) => `
      <div class="perm-group">
        <div class="perm-group__title">${esc(t(`roles.group.${group}`))}</div>
        <div class="perm-grid">
          ${items
                    .map(
                        (permission) => `
            <label class="checkbox">
              <input type="checkbox" name="perm" value="${esc(permission.code)}" ${chosen.has(permission.code) ? 'checked' : ''} ${disabled ? 'disabled' : ''} />
              <span class="checkbox__text">
                <span class="checkbox__label">${esc(permLabel(permission.code))}</span>
                <span class="checkbox__code">${esc(permission.code)}</span>
                <span class="checkbox__implied" hidden>${esc(t('roles.implied'))}</span>
              </span>
            </label>`
                    )
                    .join('')}
        </div>
      </div>`
        )
        .join('');
}

function bind(mount, ctx) {
    if (mount.__clickHandler) mount.removeEventListener('click', mount.__clickHandler);
    mount.__clickHandler = async (event) => {
        if (event.target.closest('[data-action="refresh"]')) {
            await render(mount, ctx);
            return;
        }
        if (event.target.closest('[data-action="create"]')) {
            roleForm(mount, ctx, null);
            return;
        }
        const editButton = event.target.closest('[data-edit]');
        if (editButton) {
            const role = state.roles.find((item) => String(item.id) === editButton.dataset.edit);
            if (role) roleForm(mount, ctx, role);
            return;
        }
        const deleteButton = event.target.closest('[data-delete]');
        if (deleteButton) {
            const role = state.roles.find((item) => String(item.id) === deleteButton.dataset.delete);
            if (!role) return;
            const ok = await confirmDialog(t('roles.deleteTitle'), t('roles.deleteConfirm', { name: role.name }));
            if (!ok) return;
            try {
                await api.deleteRole(role.id);
                toast(t('common.deleted'), 'success');
                await render(mount, ctx);
            } catch (error) {
                toastError(error);
            }
        }
    };
    mount.addEventListener('click', mount.__clickHandler);
}

function roleForm(mount, ctx, role) {
    const isNew = !role;
    const locked = !!role && role.is_system;
    modal({
        title: isNew ? t('roles.new') : t('roles.edit'),
        size: 'wide',
        body: `
      <form data-role-form class="form-stack">
        ${field({ label: t('common.name'), name: 'name', value: role ? role.name : '', required: true, attrs: locked ? 'disabled' : '' })}
        ${textarea({ label: t('common.description'), name: 'description', value: role ? role.description || '' : '', rows: 2, attrs: locked ? 'disabled' : '' })}
        <div class="field">
          <span class="field__label">${esc(t('roles.permissions'))}</span>
          <div data-perms>${permissionGrid(role ? role.permissions : [], locked)}</div>
          <span class="field__hint">${esc(locked ? t('roles.systemLocked') : t('roles.impliedHint'))}</span>
        </div>
        <p class="field__hint" data-error hidden></p>
      </form>
    `,
        onMount: (overlay) => wireImplications(overlay),
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: isNew ? t('common.create') : t('common.save'),
                value: null,
                kind: 'primary',
                icon: isNew ? 'plus' : 'save',
                onClick: async (overlay) => {
                    const form = overlay.querySelector('[data-role-form]');
                    const errorNode = overlay.querySelector('[data-error]');
                    const permissions = [...overlay.querySelectorAll('input[name=perm]:checked')].map((box) => box.value);
                    const payload = {
                        name: form.name.value.trim(),
                        description: form.description.value.trim(),
                        permissions,
                    };
                    try {
                        if (isNew) await api.createRole(payload);
                        else await api.updateRole(role.id, payload);
                        toast(isNew ? t('common.created') : t('common.updated'), 'success');
                        await render(mount, ctx);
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

/**
 * Make the permission grid follow the implication rules while it is edited.
 *
 * Only the boxes the operator ticks by hand are remembered; every other tick is
 * derived from those. That gives two properties for free:
 *
 * * an incoherent combination cannot be expressed — ticking "edit" always shows
 *   "view" as ticked too, so a role is never saved granting edit without read;
 * * unticking a box undoes exactly what ticking it did, so the matrix returns to
 *   where it was instead of leaving orphaned ticks behind.
 *
 * The rules come from the same catalogue `GET /api/permissions` serves, so the
 * dialog and the back end can never disagree about e.g. "edit implies view".
 *
 * Boxes that are only ticked because something else asked for them are marked,
 * so "chosen" and "came along" stay visually distinct.
 */
function wireImplications(overlay) {
    const boxes = [...overlay.querySelectorAll('input[name=perm]')];
    const grants = implicationMap(state.permissions);

    // Reverse edges: code -> the codes that require it.
    const requires = new Map();
    grants.forEach((implied, code) => {
        implied.forEach((next) => requires.set(next, [...(requires.get(next) || []), code]));
    });

    /** Everything reachable from *seeds* along *edges* (inclusive). */
    const closure = (seeds, edges) => {
        const out = new Set();
        const pending = [...seeds];
        while (pending.length) {
            const code = pending.pop();
            if (out.has(code)) continue;
            out.add(code);
            (edges.get(code) || []).forEach((next) => pending.push(next));
        }
        return out;
    };

    // The only state the operator controls. Seeded from whatever the role
    // already had, so editing one starts from its current rights.
    const manual = new Set(boxes.filter((box) => box.checked).map((box) => box.value));

    const paint = () => {
        const granted = closure(manual, grants);
        boxes.forEach((box) => {
            if (box.disabled) return;
            box.checked = granted.has(box.value);
            // Ticked, but not because the operator asked for it directly.
            const others = [...manual].filter((code) => code !== box.value);
            const derived = box.checked && closure(others, grants).has(box.value);
            const node = box.closest('.checkbox');
            node.classList.toggle('checkbox--implied', derived);
            const tag = node.querySelector('.checkbox__implied');
            if (tag) tag.hidden = !derived;
        });
    };

    overlay.querySelector('[data-perms]')?.addEventListener('change', (event) => {
        const box = event.target.closest('input[name=perm]');
        if (!box || box.disabled) return;
        if (box.checked) {
            manual.add(box.value);
        } else {
            // Dropping a right drops what it needs and what needs it: neither
            // "edit without view" nor "view that edit still requires" survives.
            manual.delete(box.value);
            closure([box.value], requires).forEach((code) => manual.delete(code));
        }
        paint();
    });

    paint();
}

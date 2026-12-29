/** Profile: account summary, change password, own projects. */
import { api, setToken } from '../api.js';
import { formatDate, t, versionLabel } from '../i18n.js';
import { permissionChips } from '../perms.js';
import {
    badge,
    emptyState,
    esc,
    icon,
    modal,
    passwordField,
    roleLabel,
    spinner,
    toast,
    toastError,
} from '../ui.js';

const state = { projects: [], permissions: [], catalogue: [] };

export async function render(mount, ctx) {
    mount.innerHTML = spinner();
    try {
        const [projects, catalogue] = await Promise.all([
            api.userProjects(ctx.user.id),
            api.listPermissions(),
        ]);
        state.projects = projects;
        state.catalogue = catalogue;
    } catch (error) {
        toastError(error);
        state.projects = [];
        state.catalogue = [];
    }
    state.permissions = ctx.user.permissions || [];
    paint(mount, ctx);
}

function paint(mount, ctx) {
    const user = ctx.user;
    const initials = (user.display_name || user.username || '?').slice(0, 2).toUpperCase();
    mount.innerHTML = `
    <div class="page-head">
      <div class="page-head__text">
        <h1>${esc(t('nav.profile'))}</h1>
        <p>${esc(user.email || t('app.tagline'))}</p>
      </div>
      <div class="page-head__actions">
        <button class="btn btn--ghost" data-action="change-password">${icon('shield')}${esc(t('auth.changePassword'))}</button>
      </div>
    </div>

    <div class="card">
      <div class="card__body">
        <div class="profile-head">
          <span class="avatar avatar--lg">${esc(initials)}</span>
          <div>
            <h2>${esc(user.display_name || user.username)}</h2>
            <p class="cell-muted">@${esc(user.username)} · ${esc(roleLabel(user.role_name))}</p>
            <div class="chip-row">
              ${permissionChips(state.permissions, state.catalogue)}
            </div>
          </div>
        </div>
        <div class="cell-muted" style="margin-top:14px">
          ${esc(t('auth.lastLogin'))}: ${esc(formatDate(user.last_login_at))}
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card__head">
        <div>
          <h3>${esc(t('nav.projects'))}</h3>
          <p>${esc(t('common.total', { n: state.projects.length }))}</p>
        </div>
      </div>
      ${state.projects.length
            ? `<div class="table-wrap">
              <table class="table">
                <thead><tr>
                  <th>${esc(t('common.name'))}</th>
                  <th>${esc(t('common.version'))}</th>
                  <th>${esc(t('common.updatedAt'))}</th>
                </tr></thead>
                <tbody>
                  ${state.projects
                .map(
                    (project) => `<tr>
                        <td><a class="link" href="#/projects/${project.id}">${esc(project.name)}</a></td>
                        <td>${badge(project.current_version_label || versionLabel(project.current_version_no), 'brand')}</td>
                        <td><span class="cell-muted">${esc(formatDate(project.updated_at))}</span></td>
                      </tr>`
                )
                .join('')}
                </tbody>
              </table>
            </div>`
            : emptyState(t('projects.empty'))
        }
    </div>
  `;
    bind(mount, ctx);
}

function bind(mount, ctx) {
    if (mount.__clickHandler) mount.removeEventListener('click', mount.__clickHandler);
    mount.__clickHandler = (event) => {
        if (event.target.closest('[data-action="change-password"]')) changePassword(ctx);
    };
    mount.addEventListener('click', mount.__clickHandler);
}

function changePassword(ctx) {
    modal({
        title: t('auth.changePassword'),
        body: `
      <form data-password-form class="form-stack">
        ${passwordField({ label: t('auth.currentPassword'), name: 'current', required: true, autocomplete: 'current-password', maxlength: 256 })}
        ${passwordField({ label: t('auth.newPassword'), name: 'next', required: true, autocomplete: 'new-password', minlength: 6, maxlength: 256 })}
        ${passwordField({ label: t('auth.confirmPassword'), name: 'confirm', required: true, autocomplete: 'new-password', minlength: 6, maxlength: 256 })}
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
                    const next = form.next.value;
                    if (next.length < 6 || next.length > 256) {
                        errorNode.textContent = t('auth.passwordLengthInvalid');
                        errorNode.hidden = false;
                        return false;
                    }
                    if (next !== form.confirm.value) {
                        errorNode.textContent = t('auth.passwordMismatch');
                        errorNode.hidden = false;
                        return false;
                    }
                    try {
                        const result = await api.changePassword(form.current.value, next);
                        setToken(result.access_token);
                        toast(t('auth.passwordChanged'), 'success');
                        void ctx;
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

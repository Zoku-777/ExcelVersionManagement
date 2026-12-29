/** Project log: every change entry, filtered by project, content and date. */
import { api } from '../api.js';
import { t } from '../i18n.js';
import {
    bindSearch,
    btn,
    emptyState,
    esc,
    filterField,
    icon,
    logDetailBody,
    logItem,
    modal,
    searchBox,
    setBusy,
    spinner,
    toastError,
} from '../ui.js';

/** How many change-log entries one page of the log shows. */
const ACTIVITY_LIMIT = 10;
/** How many changed values are previewed inline under one entry. */
const PREVIEW_LIMIT = 5;

const state = {
    activity: null,
    projects: [],
    projectId: '',
    userId: '',
    users: [],
    q: '',
    comment: '',
    from: '',
    to: '',
    searching: false,
};

export async function render(mount, ctx) {
    Object.assign(state, {
        activity: null,
        projects: [],
        projectId: '',
        userId: '',
        users: [],
        q: '',
        comment: '',
        from: '',
        to: '',
        searching: false,
    });

    mount.innerHTML = spinner();
    state.projects = await api.projectOptions().catch(() => []);
    await load(mount, ctx);
}

async function load(mount, ctx) {
    try {
        state.activity = await api.activity({
            limit: ACTIVITY_LIMIT,
            project_id: state.projectId,
            user_id: state.userId,
            q: state.q,
            comment: state.comment,
            date_from: state.from,
            date_to: state.to,
            // Minutes east of UTC, so the server can treat the selected dates
            // as local calendar days rather than UTC days.
            tz_offset_minutes: -new Date().getTimezoneOffset(),
        });
        state.users = state.activity.user_options || [];
        if (
            state.userId &&
            !state.users.some((user) => String(user.id) === String(state.userId))
        ) {
            // The selected user may have been deleted (or no longer belong to
            // this project after a refresh); fall back to the unfiltered list.
            state.userId = '';
            return load(mount, ctx);
        }
    } catch (error) {
        toastError(error);
        state.activity = { total: 0, items: [] };
        state.users = [];
    }
    paint(mount, ctx);
}

function paint(mount, ctx) {
    const activity = state.activity || { items: [], total: 0 };
    const hidden = Math.max(activity.total - activity.items.length, 0);

    const body = activity.items.length
        ? `<div class="log-list">${activity.items
            .map((log) => logItem(log, { showProject: true, showChanges: true }))
            .join('')}</div>
       ${hidden ? `<div class="log-more">${icon('history', 13)}${esc(t('common.andMore', { n: hidden }))}</div>` : ''}`
        : emptyState(t('logs.empty'));

    mount.innerHTML = `
    <div class="page-head">
      <div class="page-head__text">
        <h1>${esc(t('logs.title'))}</h1>
        <p>${esc(t('logs.subtitle', { n: ACTIVITY_LIMIT, m: PREVIEW_LIMIT }))}</p>
      </div>
      <div class="page-head__actions">
        ${btn(t('common.refresh'), { icon: 'refresh', attrs: 'data-action="refresh"' })}
      </div>
    </div>

    <div class="card">
      ${filterBar()}
      ${body}
    </div>
  `;

    bind(mount, ctx);
}

/** Single-select project dropdown + content keyword + date range, all labelled. */
function filterBar() {
    const projectOptions = [
        `<option value="">${esc(t('common.all'))}</option>`,
        ...state.projects.map(
            (project) =>
                `<option value="${project.id}" ${String(project.id) === String(state.projectId) ? 'selected' : ''
                }>${esc(project.name)}</option>`
        ),
    ].join('');

    const userOptions = [
        `<option value="">${esc(t('logs.allUsers'))}</option>`,
        ...state.users.map(
            (user) =>
                `<option value="${user.id}" ${String(user.id) === String(state.userId) ? 'selected' : ''
                }>${esc(user.display_name ? `${user.display_name} (@${user.username})` : user.username)}</option>`
        ),
    ].join('');

    const dirty = Boolean(
        state.projectId || state.userId || state.q || state.comment || state.from || state.to
    );
    return `
    <div class="toolbar">
      ${filterField(t('logs.project'), `<select class="input" data-log-project>${projectOptions}</select>`)}
      ${filterField(t('logs.modifier'), `<select class="input" data-log-user>${userOptions}</select>`)}
      ${filterField(
        t('logs.content'),
        searchBox({
            value: state.q,
            placeholder: t('logs.contentPlaceholder'),
            attrs: 'data-log-search',
        })
    )}
      ${filterField(
        t('logs.comment'),
        searchBox({
            value: state.comment,
            placeholder: t('logs.commentPlaceholder'),
            attrs: 'data-log-comment',
        })
    )}
      ${filterField(t('logs.dateFrom'), `<input class="input" type="date" data-log-from value="${esc(state.from)}" />`)}
      ${filterField(t('logs.dateTo'), `<input class="input" type="date" data-log-to value="${esc(state.to)}" />`)}
      ${dirty ? btn(t('common.reset'), { icon: 'close', sm: true, attrs: 'data-action="reset-filter"' }) : ''}
      <div class="toolbar__spacer" style="flex:1"></div>
      <span class="cell-muted">${esc(
        t('common.total', { n: state.activity ? state.activity.total : 0 })
    )}</span>
    </div>
  `;
}

function bind(mount, ctx) {
    if (mount.__clickHandler) mount.removeEventListener('click', mount.__clickHandler);

    const reload = async () => {
        mount.innerHTML = spinner();
        await load(mount, ctx);
    };

    const project = mount.querySelector('[data-log-project]');
    if (project) {
        project.addEventListener('change', async () => {
            state.projectId = project.value;
            // Candidate editors depend on the selected project, so restart the
            // user filter instead of silently keeping an inapplicable person.
            state.userId = '';
            await reload();
        });
    }

    const user = mount.querySelector('[data-log-user]');
    if (user) {
        user.addEventListener('change', async () => {
            state.userId = user.value;
            await reload();
        });
    }

    const from = mount.querySelector('[data-log-from]');
    if (from) {
        from.addEventListener('change', async () => {
            state.from = from.value;
            await reload();
        });
    }

    const to = mount.querySelector('[data-log-to]');
    if (to) {
        to.addEventListener('change', async () => {
            state.to = to.value;
            await reload();
        });
    }

    // Keyword search covers the modified *content* (before and after values);
    // the comment box only matches the author's comment for the version. Both
    // run only on magnifier click / Enter, and always read both inputs so a
    // pending value in the other box is not silently ignored.
    bindSearch(mount, async (input) => {
        if (!input.matches('[data-log-search], [data-log-comment]') || state.searching) return;
        state.searching = true;
        const content = mount.querySelector('[data-log-search]');
        const comment = mount.querySelector('[data-log-comment]');
        if (content) state.q = content.value.trim();
        if (comment) state.comment = comment.value.trim();
        setBusy(mount.querySelector('.card'), true, t('common.searching'));
        try {
            await load(mount, ctx);
        } finally {
            state.searching = false;
        }
    });

    mount.__clickHandler = async (event) => {
        const detail = event.target.closest('[data-log-detail]');
        if (detail) {
            const log = (state.activity?.items || []).find(
                (item) => String(item.id) === detail.dataset.logDetail
            );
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

        if (event.target.closest('[data-action="refresh"]')) {
            await reload();
            return;
        }

        if (event.target.closest('[data-action="reset-filter"]')) {
            state.projectId = '';
            state.userId = '';
            state.q = '';
            state.comment = '';
            state.from = '';
            state.to = '';
            await reload();
        }
    };
    mount.addEventListener('click', mount.__clickHandler);
}

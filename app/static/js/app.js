/**
 * Application entry point: shell, hash router, bootstrap and global toggles.
 */
import { api, getToken, setToken, setUnauthorizedHandler } from './api.js';
import { applyStaticTranslations, onLangChange, t, toggleLang } from './i18n.js';
import { esc, icon, roleLabel, toastError } from './ui.js';

import * as loginView from './views/login.js';
import * as logsView from './views/logs.js';
import * as profileView from './views/profile.js';
import * as projectDetailView from './views/projectDetail.js';
import * as projectsView from './views/projects.js';
import * as usersView from './views/users.js';

const THEME_KEY = 'evm.theme';

const appRoot = document.getElementById('app');

const ctx = {
    user: null,
    has(code) {
        if (!code) return true;
        return !!ctx.user && (ctx.user.permissions || []).includes(code);
    },
    onAuthenticated: null,
    onToggleLang: null,
};

/* ------------------------------------------------------------------ theme */

function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    try {
        localStorage.setItem(THEME_KEY, theme);
    } catch {
        /* storage may be unavailable */
    }
}

function currentTheme() {
    try {
        const saved = localStorage.getItem(THEME_KEY);
        if (saved === 'dark' || saved === 'light') return saved;
    } catch {
        /* ignore */
    }
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function toggleTheme() {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    paintThemeButton(next);
}

/** Keep the theme toggle in sync with the theme actually applied to <html>. */
function paintThemeButton(theme) {
    const button = appRoot.querySelector('[data-theme-toggle]');
    if (!button) return;
    const dark = theme === 'dark';
    button.innerHTML = `${icon(dark ? 'sun' : 'moon', 13)}${esc(dark ? t('theme.dark') : t('theme.light'))}`;
    button.setAttribute('aria-pressed', dark ? 'true' : 'false');
}

/* ----------------------------------------------------------------- routes */

const routes = [
    { path: /^#\/projects\/(\d+)\/?$/, view: projectDetailView, perm: 'project.view', nav: 'projects' },
    { path: /^#\/projects\/?$/, view: projectsView, perm: 'project.view', nav: 'projects' },
    { path: /^#\/logs\/?$/, view: logsView, perm: 'project.view', nav: 'logs' },
    { path: /^#\/users\/?$/, view: usersView, perm: 'user.view', nav: 'users' },
    { path: /^#\/profile\/?$/, view: profileView, perm: null, nav: 'profile' },
];

function matchRoute() {
    const hash = location.hash || '';
    for (const route of routes) {
        const match = hash.match(route.path);
        if (match) return { route, params: match.slice(1) };
    }
    return null;
}

function homeHash() {
    if (ctx.has('project.view')) return '#/projects';
    if (ctx.has('user.view')) return '#/users';
    return '#/profile';
}

let pageHost = null;

async function navigate() {
    if (!ctx.user) {
        renderLogin();
        return;
    }
    const matched = matchRoute();
    if (!matched) {
        location.replace(homeHash());
        return;
    }
    if (!ctx.has(matched.route.perm)) {
        if (location.hash !== homeHash()) {
            location.replace(homeHash());
        } else {
            renderForbidden();
        }
        return;
    }
    ensureShell();
    setActiveNav(matched.route.nav);
    document.title = `${t(`nav.${matched.route.nav}`)} · ${t('app.shortTitle')}`;

    const next = document.createElement('div');
    next.className = 'page';
    pageHost.replaceWith(next);
    pageHost = next;
    try {
        await matched.route.view.render(next, ctx, matched.params);
    } catch (error) {
        toastError(error);
    }
}

function renderForbidden() {
    ensureShell();
    const next = document.createElement('div');
    next.className = 'page';
    pageHost.replaceWith(next);
    pageHost = next;
    next.innerHTML = `<div class="card"><div class="card__body">
    <div class="empty-state">${icon('shield', 26)}<p>${esc(t('error.perm.denied'))}</p></div>
  </div></div>`;
}

/* --------------------------------------------------------------- the shell */

function ensureShell() {
    if (pageHost && document.body.contains(pageHost)) return;
    appRoot.innerHTML = `
    <div class="shell">
      <aside class="sidebar" data-sidebar>
        <div class="brand">
          <span class="brand__mark">EV</span>
          <span class="brand__text">
            <span class="brand__title">${esc(t('app.title'))}</span>
            <span class="brand__sub">${esc(t('app.tagline'))}</span>
          </span>
          <button class="btn btn--ghost btn--sm sidebar__close" data-nav-close title="${esc(t('common.close'))}">${icon('close', 13)}${esc(t('common.close'))}</button>
        </div>

        <div class="nav-section">${esc(t('nav.sectionManage'))}</div>
        ${navItem('projects', 'table', t('nav.projects'), 'project.view')}
        ${navItem('logs', 'history', t('nav.logs'), 'project.view')}
        ${navItem('users', 'users', t('nav.users'), 'user.view')}

        <div class="nav-section">${esc(t('nav.sectionAccount'))}</div>
        ${navItem('profile', 'folder', t('nav.profile'), null)}

        <div class="sidebar__spacer"></div>
        <div class="sidebar__foot">
          <div class="user-card">
            <span class="avatar">${esc(initials(ctx.user.display_name || ctx.user.username))}</span>
            <span class="user-card__meta">
              <span class="user-card__name">${esc(ctx.user.display_name || ctx.user.username)}</span>
              <span class="user-card__role">${esc(roleLabel(ctx.user.role_name))}</span>
            </span>
          </div>
        </div>
      </aside>

      <div class="scrim" data-scrim></div>

      <div class="main">
        <header class="topbar">
          <button class="btn btn--ghost btn--sm nav-toggle" data-nav-toggle>${icon('table', 13)}${esc(t('nav.menu'))}</button>
          <span class="topbar__title">${esc(t('app.shortTitle'))}</span>
          <span class="topbar__spacer"></span>
          <button class="btn btn--ghost btn--sm" data-lang>${icon('globe', 13)}${esc(t('lang.switch'))}</button>
          <button class="btn btn--ghost btn--sm" data-theme-toggle title="${esc(t('theme.toggle'))}">${icon('moon', 13)}${esc(t('theme.light'))}</button>
          <button class="btn btn--danger-ghost btn--sm" data-logout>${icon('logout', 13)}${esc(t('auth.signOut'))}</button>
        </header>
        <div class="page" data-page></div>
      </div>
    </div>
  `;
    pageHost = appRoot.querySelector('[data-page]');
    bindShell();
    paintThemeButton(document.documentElement.dataset.theme);
}

/** Tear the shell down so the next `ensureShell()` rebuilds it in the new language. */
function rebuildShell() {
    pageHost = null;
    appRoot.innerHTML = '';
}

function navItem(key, iconName, label, perm) {
    if (!ctx.has(perm)) return '';
    return `<button class="nav-item" data-nav="${key}">${icon(iconName, 15)}<span>${esc(label)}</span></button>`;
}

function initials(name) {
    return String(name || '?').slice(0, 2).toUpperCase();
}

function setActiveNav(key) {
    appRoot.querySelectorAll('[data-nav]').forEach((node) => {
        node.classList.toggle('is-active', node.dataset.nav === key);
    });
}

function bindShell() {
    appRoot.querySelectorAll('[data-nav]').forEach((node) => {
        node.addEventListener('click', () => {
            closeNav();
            location.hash = `#/${node.dataset.nav}`;
        });
    });

    appRoot.querySelector('[data-lang]').addEventListener('click', () => ctx.onToggleLang());
    appRoot.querySelector('[data-theme-toggle]').addEventListener('click', toggleTheme);
    appRoot.querySelector('[data-logout]').addEventListener('click', logout);
    appRoot.querySelector('[data-nav-toggle]').addEventListener('click', () => {
        appRoot.querySelector('.shell').classList.toggle('nav-open');
    });
    // The drawer covers the topbar toggle on small screens, so it carries its own
    // close button.
    appRoot.querySelector('[data-nav-close]').addEventListener('click', closeNav);
    appRoot.querySelector('[data-scrim]').addEventListener('click', closeNav);
}

function closeNav() {
    appRoot.querySelector('.shell').classList.remove('nav-open');
}

/* ------------------------------------------------------------------- login */

function renderLogin() {
    pageHost = null;
    loginView.render(appRoot, ctx);
}

async function logout() {
    try {
        await api.logout();
    } catch {
        /* the session may already have been replaced or expired */
    }
    setToken(null);
    ctx.user = null;
    location.hash = '';
    renderLogin();
}

/* ---------------------------------------------------------------- bootstrap */

async function bootstrap() {
    applyTheme(currentTheme());
    paintThemeButton(document.documentElement.dataset.theme);
    applyStaticTranslations();

    ctx.onToggleLang = () => {
        toggleLang();
    };

    ctx.onAuthenticated = async (user) => {
        ctx.user = user;
        if (!location.hash || location.hash === '#/login') {
            location.hash = homeHash();
        } else {
            await navigate();
        }
    };

    onLangChange(() => {
        applyStaticTranslations();
        if (ctx.user) {
            rebuildShell();
            navigate();
        } else {
            renderLogin();
        }
    });

    setUnauthorizedHandler((error) => {
        // A failed sign-in is handled by the form itself; do not tear the form
        // down just because the API answered 401.
        if (error && error.code === 'auth.invalid_credentials') return;
        setToken(null);
        ctx.user = null;
        renderLogin();
        if (error && error.code === 'auth.session_replaced') {
            toastError(error);
        }
    });

    window.addEventListener('hashchange', navigate);

    if (!getToken()) {
        renderLogin();
        return;
    }

    appRoot.innerHTML = `<div class="boot-screen"><span class="spinner"></span></div>`;
    try {
        const user = await api.me();
        ctx.user = user;
        if (!matchRoute()) location.replace(homeHash());
        else await navigate();
    } catch {
        setToken(null);
        renderLogin();
    }
}

bootstrap();

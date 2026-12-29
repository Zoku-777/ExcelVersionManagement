/** Small DOM/UI helpers shared by every view. */
import { formatDate, t, versionLabel } from './i18n.js';

/** Escape a value for safe interpolation inside a template string. */
export function esc(value) {
    if (value === null || value === undefined) return '';
    return String(value).replace(/[&<>"']/g, (c) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
    })[c]);
}

export function el(html) {
    const template = document.createElement('template');
    template.innerHTML = html.trim();
    return template.content.firstElementChild;
}

export function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
}

export function icon(name, size = 16) {
    const paths = {
        users: 'M8 8a3 3 0 100-6 3 3 0 000 6zm6 0a2.5 2.5 0 100-5 2.5 2.5 0 000 5zM2 14c0-2.2 2.7-4 6-4s6 1.8 6 4v1H2v-1zm12.5-3c1.9.4 3.5 1.6 3.5 3.3V15h-3v-1c0-1.2-.4-2.3-1.1-3.2z',
        shield: 'M8 1l6 2.5v4.9c0 3.4-2.4 6.1-6 7.6-3.6-1.5-6-4.2-6-7.6V3.5L8 1zm0 3.2L4.8 5.1v3.3c0 2.2 1.4 4.1 3.2 5.2 1.8-1.1 3.2-3 3.2-5.2V5.1L8 4.2z',
        table: 'M2 2h12v12H2V2zm1.5 1.5v2h3v-2h-3zm4.5 0v2h5v-2H8zm-4.5 3.5v2h3v-2h-3zm4.5 0v2h5v-2H8zm-4.5 3.5v2h3v-2h-3zm4.5 0v2h5v-2H8z',
        upload: 'M8 1.5l4.5 4.5h-3v4h-3v-4h-3L8 1.5zM2.5 12h11v2.5h-11V12z',
        download: 'M8 1.5v7h3L8 12.5 5 8.5h3v-7h0z M2.5 12h11v2.5h-11V12z',
        plus: 'M7 2h2v5h5v2H9v5H7V9H2V7h5V2z',
        save: 'M2 2h9l3 3v9H2V2zm2 1.5v3h6v-3H4zm1 7h6v3H5v-3z',
        trash: 'M5 2h6l.5 1.5H15V5H1V3.5h3.5L5 2zM2.5 6h11l-.8 8.5H3.3L2.5 6z',
        edit: 'M11.3 1.7l3 3-9 9-3.6.6.6-3.6 9-9z',
        back: 'M7.5 2l1.4 1.4L5.3 7H14v2H5.3l3.6 3.6L7.5 14 1.5 8l6-6z',
        refresh: 'M8 2a6 6 0 105.7 4.2h-2.1A4 4 0 118 4v2.5L4.5 3.2 8 .5V2z',
        history: 'M8 1.5A6.5 6.5 0 1014.5 8H12.8A4.8 4.8 0 118 3.2V5L4.5 2.4 8 .1v1.4zM7 4.5h1.6v3.2l2.5 1.5-.8 1.3L7 8.6V4.5z',
        logout: 'M6 2h4v1.5H7.5v9H10V14H6V2zm5.5 3.2L15.3 8l-3.8 2.8V8.9H8.9V7.1h2.6V5.2z',
        login: 'M2 7h7.1V5.1L12.9 8l-3.8 2.9V8.9H2V7zm11.5-5.5h2v13h-2v-13z',
        search: 'M6.5 1a5.5 5.5 0 014.3 8.9l3.6 3.6-1.1 1.1-3.6-3.6A5.5 5.5 0 116.5 1zm0 1.6a3.9 3.9 0 100 7.8 3.9 3.9 0 000-7.8z',
        chevron: 'M5.7 3.3L10.4 8l-4.7 4.7-1.1-1.1L8.1 8 4.6 4.4l1.1-1.1z',
        'chevron-down': 'M3.3 5.6L8 10.3l4.7-4.7 1.1 1.1L8 12.5l-5.8-5.8 1.1-1.1z',
        'last-page': 'M12 3h2v10h-2V3zM4 3l6 5-6 5V3z',
        filter: 'M2 2.5h12l-4.7 5.4v5.6l-2.6-1.3V7.9L2 2.5z',
        eye: 'M8 3.2c3.4 0 6.3 2.2 7.6 4.8-1.3 2.6-4.2 4.8-7.6 4.8s-6.3-2.2-7.6-4.8C1.7 5.4 4.6 3.2 8 3.2zm0 1.6a3.2 3.2 0 100 6.4 3.2 3.2 0 000-6.4zm0 1.7a1.5 1.5 0 110 3 1.5 1.5 0 010-3z',
        'eye-off': 'M13.359 11.238C15.06 9.72 16 8 16 8s-3-5.5-8-5.5a7.028 7.028 0 0 0-2.79.588l.77.771A5.944 5.944 0 0 1 8 3.5c2.12 0 3.879 1.168 5.168 2.457A13.134 13.134 0 0 1 14.828 8c-.058.087-.122.183-.195.288-.335.48-.83 1.12-1.465 1.755-.165.165-.337.328-.517.486l.708.709z M11.297 9.176a3.5 3.5 0 0 0-4.474-4.474l.823.823a2.5 2.5 0 0 1 2.829 2.829l.822.822zm-2.943 1.299.822.822a3.5 3.5 0 0 1-4.474-4.474l.823.823a2.5 2.5 0 0 0 2.829 2.829z M3.35 5.47c-.18.16-.353.322-.518.487A13.134 13.134 0 0 0 1.172 8l.195.288c.335.48.83 1.12 1.465 1.755C4.121 11.332 5.881 12.5 8 12.5c.716 0 1.39-.133 2.02-.36l.77.772A7.029 7.029 0 0 1 8 13.5C3 13.5 0 8 0 8s.939-1.721 2.641-3.238l.708.709zm10.296 8.884-12-12 .708-.708 12 12-.708.708z',
        pin: 'M11 1.4l3.6 3.6-1.4 1.4-.7-.7-3 3v2.5L7 8.7 2.7 13 1.4 11.7 5.7 7.4 3.1 4.8h2.5l3-3-.7-.7L11 1.4z',
        check: 'M6.3 12.4L1.7 7.8l1.4-1.4 3.2 3.2 6.6-6.6 1.4 1.4-8 8z',
        close: 'M3.5 2.1L8 6.6l4.5-4.5 1.4 1.4L9.4 8l4.5 4.5-1.4 1.4L8 9.4l-4.5 4.5-1.4-1.4L6.6 8 2.1 3.5l1.4-1.4z',
        globe: 'M8 1a7 7 0 100 14A7 7 0 008 1zm4.9 6.2h-2a11 11 0 00-.8-3.4 5.5 5.5 0 012.8 3.4zM8 2.6c.6.8 1.2 2.2 1.4 4.6H6.6C6.8 4.8 7.4 3.4 8 2.6zM3.1 7.2a5.5 5.5 0 012.8-3.4 11 11 0 00-.8 3.4h-2zM3.1 8.8h2a11 11 0 00.8 3.4 5.5 5.5 0 01-2.8-3.4zM8 13.4c-.6-.8-1.2-2.2-1.4-4.6h2.8c-.2 2.4-.8 3.8-1.4 4.6zm2.1-1.2a11 11 0 00.8-3.4h2a5.5 5.5 0 01-2.8 3.4z',
        sun: 'M8 11a3 3 0 100-6 3 3 0 000 6zm0-9.5l1 2.2H7L8 1.5zM8 14.5l-1-2.2h2l-1 2.2zM1.5 8l2.2-1v2L1.5 8zm13 0l-2.2 1V7L14.5 8zM3.4 3.4l2.3.9-1.4 1.4-.9-2.3zm9.2 9.2l-2.3-.9 1.4-1.4.9 2.3zM12.6 3.4l-.9 2.3-1.4-1.4 2.3-.9zM3.4 12.6l.9-2.3 1.4 1.4-2.3.9z',
        moon: 'M9.5 1.5a6.5 6.5 0 105.5 10.1A5.5 5.5 0 019.5 1.5z',
        folder: 'M1.5 3h5l1.5 2h6.5v9h-13V3z',
        file: 'M3.5 1h6l3.5 3.5V15h-9.5V1zm6 1.6V5h2.4L9.5 2.6z',
        comment: 'M2.5 2h11A1.5 1.5 0 0115 3.5v6A1.5 1.5 0 0113.5 11H8.6l-3.1 3.1V11H2.5A1.5 1.5 0 011 9.5v-6A1.5 1.5 0 012.5 2z',
        info: 'M8 1a7 7 0 1 1 0 14a7 7 0 1 1 0 -14zM8 3.4a4.6 4.6 0 1 0 0 9.2a4.6 4.6 0 1 0 0 -9.2zM7.2 6.8h1.6v5.2H7.2zM8 3.6a1.15 1.15 0 1 1 0 2.3a1.15 1.15 0 1 1 0 -2.3z',
    };
    return `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 16 16" aria-hidden="true"><path d="${paths[name] || ''}" fill="currentColor"/></svg>`;
}

/* ----------------------------------------------------------------- buttons */

/** Fallback glyph per button intent, so no button ever renders without an icon. */
const BUTTON_ICONS = { primary: 'check', danger: 'trash', 'danger-ghost': 'trash', ghost: 'close' };

/**
 * Every button in the interface has the same shape: an icon followed by a
 * label. Use this instead of hand-writing `<button>` markup.
 */
export function btn(label, { icon: glyph = '', kind = 'ghost', sm = false, block = false, title = '', attrs = '' } = {}) {
    const name = glyph || BUTTON_ICONS[kind] || '';
    const classes = `btn btn--${kind}${sm ? ' btn--sm' : ''}${block ? ' btn--block' : ''}`;
    return `<button class="${classes}"${title ? ` title="${esc(title)}"` : ''}${attrs ? ` ${attrs}` : ''}>${name ? icon(name, sm ? 13 : 15) : ''
        }${esc(label)}</button>`;
}

/** Icon + text link that looks like a button. */
export function linkBtn(label, href, { icon: glyph = 'folder', kind = 'ghost', sm = false } = {}) {
    return `<a class="btn btn--${kind}${sm ? ' btn--sm' : ''}" href="${esc(href)}">${glyph ? icon(glyph, sm ? 13 : 15) : ''
        }${esc(label)}</a>`;
}

/**
 * A labelled filter/search control for list toolbars. Every search condition —
 * text input, dropdown or date picker — is wrapped here so it always carries a
 * visible label. Pass `inline: true` to put the label next to the control
 * instead of above it, which is what the dense grid toolbar uses.
 */
export function filterField(label, control, { attrs = '', inline = false } = {}) {
    // A search box contains a submit button, so it cannot live inside a
    // <label> (a label may contain only one labelable control). Use a named
    // group in that case and keep real labels for plain selects/date inputs.
    const group = inline || control.includes('data-search-submit');
    const tag = group ? 'div' : 'label';
    return `<${tag} class="filter-field${inline ? ' filter-field--inline' : ''}"${group ? ` role="group" aria-label="${esc(label)}"` : ''}${attrs ? ` ${attrs}` : ''}>
      <span class="filter-field__label">${esc(label)}</span>
      ${control}
    </${tag}>`;
}

/** Search input with a leading magnifier, ready to be wrapped in `filterField`. */
export function searchBox({ value = '', placeholder = '', attrs = '' } = {}) {
    const searchLabel = t('common.search');
    return `<span class="search-box">
      <input class="input" value="${esc(value)}" placeholder="${esc(placeholder)}" aria-label="${esc(placeholder || searchLabel)}" ${attrs} />
      <button type="button" class="search-box__submit" data-search-submit aria-label="${esc(searchLabel)}" title="${esc(searchLabel)}">${icon('search', 14)}</button>
    </span>`;
}

/**
 * Run a search only when the magnifier button is clicked or Enter is pressed.
 * Typing alone never touches the list, which keeps large worksheets responsive
 * and gives every search box the same explicit submit behaviour.
 */
export function bindSearch(root, onSubmit) {
    root.querySelectorAll('[data-search-submit]').forEach((button) => {
        if (button.dataset.searchReady) return;
        button.dataset.searchReady = '1';
        const box = button.closest('.search-box');
        const input = box && box.querySelector('input');
        if (!input) return;
        const submit = () => onSubmit(input, box);
        button.addEventListener('click', (event) => {
            event.preventDefault();
            submit();
        });
        input.addEventListener('keydown', (event) => {
            if (event.key !== 'Enter' || event.isComposing) return;
            event.preventDefault();
            submit();
        });
    });
}

/* ------------------------------------------------------- multi-select menus */

/**
 * A multi-select dropdown: a toggle button that opens a panel of checkboxes.
 * A native `<select multiple>` always renders fully expanded — useless inside a
 * toolbar — so the grid toolbar uses this instead. Every click applies straight
 * away; there is no confirm button to press.
 *
 * Returns markup only: call `bindMultiSelect()` on the rendered tree to make it
 * interactive. `summary` is the initial text shown on the toggle.
 */
export function multiSelect({ name, options, selected = [], summary = '', glyph = 'filter' }) {
    const chosen = new Set(selected.map(String));
    const items = options.length
        ? options
            .map(
                (option) => `<label class="multiselect__item">
          <input type="checkbox" value="${esc(option.value)}" ${chosen.has(String(option.value)) ? 'checked' : ''} />
          <span>${esc(option.label)}</span>
        </label>`
            )
            .join('')
        : `<div class="multiselect__empty">${esc(t('common.none'))}</div>`;
    return `
    <div class="multiselect" data-multiselect="${esc(name)}">
      <button type="button" class="multiselect__toggle" data-multiselect-toggle aria-haspopup="true" aria-expanded="false">
        ${icon(glyph, 13)}<span class="multiselect__summary" data-multiselect-summary>${esc(summary)}</span>${icon('chevron-down', 12)}
      </button>
      <div class="multiselect__panel" data-multiselect-panel hidden>
        <div class="multiselect__actions">
          <button type="button" class="multiselect__link" data-multiselect-all>${icon('check', 12)}${esc(t('common.selectAll'))}</button>
          <button type="button" class="multiselect__link" data-multiselect-none>${icon('close', 12)}${esc(t('common.clear'))}</button>
        </div>
        <div class="multiselect__list">${items}</div>
      </div>
    </div>`;
}

/** Wire up every multi-select under `root`. Safe to call after each repaint. */
export function bindMultiSelect(root, { onChange } = {}) {
    root.querySelectorAll('[data-multiselect]').forEach((box) => {
        if (box.dataset.multiselectReady) return;
        box.dataset.multiselectReady = '1';
        const toggle = box.querySelector('[data-multiselect-toggle]');
        const panel = box.querySelector('[data-multiselect-panel]');
        if (!toggle || !panel) return;
        const boxes = () => [...box.querySelectorAll('input[type=checkbox]')];
        const read = () => boxes().filter((input) => input.checked).map((input) => input.value);
        const setOpen = (open) => {
            panel.hidden = !open;
            box.classList.toggle('is-open', open);
            toggle.setAttribute('aria-expanded', String(open));
        };

        // Clicks inside the panel must not bubble: the document-level listener
        // below closes every open menu, which would hide the panel mid-click.
        toggle.addEventListener('click', (event) => {
            event.stopPropagation();
            const open = !panel.hidden;
            closeMultiSelects(root);
            setOpen(!open);
        });
        panel.addEventListener('click', (event) => event.stopPropagation());
        boxes().forEach((input) => input.addEventListener('change', () => onChange && onChange(box, read())));
        const all = panel.querySelector('[data-multiselect-all]');
        if (all) {
            all.addEventListener('click', () => {
                boxes().forEach((input) => {
                    input.checked = true;
                });
                onChange && onChange(box, read());
            });
        }
        const none = panel.querySelector('[data-multiselect-none]');
        if (none) {
            none.addEventListener('click', () => {
                boxes().forEach((input) => {
                    input.checked = false;
                });
                onChange && onChange(box, read());
            });
        }
    });
}

/** Close every open multi-select panel inside `root`. */
export function closeMultiSelects(root = document) {
    root.querySelectorAll('[data-multiselect]').forEach((box) => {
        const panel = box.querySelector('[data-multiselect-panel]');
        const toggle = box.querySelector('[data-multiselect-toggle]');
        if (panel) panel.hidden = true;
        box.classList.remove('is-open');
        if (toggle) toggle.setAttribute('aria-expanded', 'false');
    });
}

/** Replace the summary text shown on a multi-select toggle. */
export function multiSelectSummary(box, text) {
    const node = box.querySelector('[data-multiselect-summary]');
    if (node) node.textContent = text;
}

document.addEventListener('click', (event) => {
    if (!event.target.closest('[data-multiselect]')) closeMultiSelects(document);
});

/* ------------------------------------------------------------------ toasts */
let toastHost = null;

export function toast(message, kind = 'info', timeout = 4200) {
    if (!toastHost) toastHost = document.getElementById('toast-host');
    if (!toastHost) return;
    const node = el(`<div class="toast toast--${kind}"><span>${esc(message)}</span></div>`);
    toastHost.appendChild(node);
    requestAnimationFrame(() => node.classList.add('is-visible'));
    setTimeout(() => {
        node.classList.remove('is-visible');
        setTimeout(() => node.remove(), 250);
    }, timeout);
}

export const toastError = (error) => {
    const message = error && error.text ? error.text : String(error && error.message ? error.message : error);
    toast(message, 'error', 6000);
};

/* ------------------------------------------------------------------ modals */

/**
 * Show a modal dialog.
 * `body` is an HTML string; `buttons` is a list of
 * `{ label, value, kind, onClick? }` descriptors. Resolves with the clicked
 * value, or `null` when dismissed.
 */
export function modal({ title, body, buttons = [], size = '', onMount }) {
    const host = document.getElementById('modal-host');
    const overlay = el(`
    <div class="modal-overlay">
      <div class="modal ${size ? `modal--${size}` : ''}" role="dialog" aria-modal="true">
        <header class="modal__head">
          <h3>${esc(title || '')}</h3>
          ${btn(t('common.close'), { icon: 'close', sm: true, attrs: 'data-modal-close' })}
        </header>
        <div class="modal__body">${body || ''}</div>
        <footer class="modal__foot"></footer>
      </div>
    </div>
  `);
    const foot = overlay.querySelector('.modal__foot');
    buttons.forEach((button) => {
        const node = el(
            btn(button.label, {
                icon: button.icon || '',
                kind: button.kind || 'ghost',
                sm: button.sm,
                attrs: `data-value="${esc(button.value ?? button.label)}"`,
            })
        );
        foot.appendChild(node);
    });
    if (!buttons.length) foot.remove();

    clear(host);
    host.hidden = false;
    host.appendChild(overlay);
    bindPasswordToggles(overlay);
    requestAnimationFrame(() => overlay.classList.add('is-visible'));

    return new Promise((resolve) => {
        const finish = (value) => {
            overlay.classList.remove('is-visible');
            document.removeEventListener('keydown', onKey);
            setTimeout(() => {
                host.hidden = true;
                clear(host);
            }, 180);
            resolve(value);
        };
        const onKey = (event) => {
            if (event.key === 'Escape') finish(null);
        };
        document.addEventListener('keydown', onKey);
        // A dialog is not a real form submission: pressing Enter inside a field
        // must never navigate the SPA away (implicit submission does exactly
        // that when a form has no submit button).
        overlay.addEventListener('submit', (event) => event.preventDefault());
        // Some handlers are async and signal "keep the dialog open" by resolving
        // to false, so the await here is what makes `return false` actually work.
        overlay.addEventListener('click', async (event) => {
            if (event.target === overlay || event.target.closest('[data-modal-close]')) {
                finish(null);
                return;
            }
            const button = event.target.closest('[data-value]');
            if (!button || button.disabled) return;
            const descriptor = buttons.find((b) => String(b.value ?? b.label) === button.dataset.value);
            if (descriptor && descriptor.onClick) {
                button.disabled = true;
                let outcome;
                try {
                    outcome = await descriptor.onClick(overlay);
                } catch (error) {
                    console.error(error);
                    toastError(error);
                    outcome = false;
                } finally {
                    button.disabled = false;
                }
                // The handler may have replaced or closed the dialog meanwhile.
                if (!overlay.isConnected) return;
                if (outcome === false) return;
            }
            finish(button.dataset.value);
        });
        const first = overlay.querySelector('input, select, textarea');
        if (first) setTimeout(() => first.focus(), 60);
        if (onMount) onMount(overlay, finish);
    });
}

export function confirmDialog(title, message, { danger = true, confirmLabel } = {}) {
    return modal({
        title,
        body: `<p class="modal__text">${esc(message)}</p>`,
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost' },
            { label: confirmLabel || t('common.confirm'), value: 'ok', kind: danger ? 'danger' : 'primary' },
        ],
    }).then((value) => value === 'ok');
}

/**
 * Ask for the comment attached to a new version -- the equivalent of the
 * message of a `git commit`/`git push`. Every action that creates a version
 * opens this dialog first; the value ends up in `change_logs.note`, which the
 * change log renders and searches.
 *
 * Resolves to the trimmed comment (possibly `''` when the box was left empty)
 * or to `null` when the user cancelled, so the caller can tell "no comment"
 * from "do not create the version at all".
 */
export function promptComment({
    title,
    message = '',
    hint = '',
    confirmLabel,
    icon = 'save',
    kind = 'primary',
} = {}) {
    let comment = '';
    return modal({
        title,
        body: `
      <div class="form-stack">
        ${message ? `<p class="modal__text">${esc(message)}</p>` : ''}
        ${textarea({
            label: t('project.comment'),
            name: 'note',
            rows: 2,
            placeholder: t('project.commentPlaceholder'),
            hint: hint || t('project.commentHint'),
            attrs: 'data-comment',
        })}
      </div>
    `,
        buttons: [
            { label: t('common.cancel'), value: null, kind: 'ghost', icon: 'close' },
            {
                label: confirmLabel || t('common.save'),
                value: 'ok',
                kind,
                icon,
                onClick: (overlay) => {
                    const input = overlay.querySelector('[data-comment]');
                    comment = input ? input.value.trim() : '';
                    return true;
                },
            },
        ],
    }).then((value) => (value === 'ok' ? comment : null));
}

/* ----------------------------------------------------------------- widgets */

export function spinner(label) {
    return `<div class="loading"><span class="spinner"></span><span>${esc(label || t('common.loading'))}</span></div>`;
}

/**
 * Show or hide a translucent busy overlay on a positioned container such as a
 * card or modal. Slow searches, uploads and saves use this instead of silently
 * freezing the page while the browser waits for a response.
 */
export function setBusy(container, busy, label = '') {
    if (!container) return;
    let overlay = [...container.children].find((node) => node.classList.contains('busy-overlay'));
    if (!busy) {
        if (overlay) overlay.remove();
        container.removeAttribute('aria-busy');
        return;
    }
    if (!overlay) {
        overlay = el(`
      <div class="busy-overlay" role="status" aria-live="polite">
        <span class="spinner"></span><span data-busy-label></span>
      </div>
    `);
        container.appendChild(overlay);
    }
    const text = overlay.querySelector('[data-busy-label]');
    if (text) text.textContent = label || t('common.processing');
    container.setAttribute('aria-busy', 'true');
}

export function emptyState(message, actionHtml = '') {
    return `<div class="empty-state">${icon('file', 26)}<p>${esc(message)}</p>${actionHtml}</div>`;
}

export function badge(text, kind = 'neutral') {
    return `<span class="badge badge--${kind}">${esc(text)}</span>`;
}

export function pagination({ page, pages, total, onPage }) {
    const wrapper = el(`
    <div class="pagination">
      <span class="pagination__info">${esc(t('common.total', { n: total }))}</span>
      <div class="pagination__controls">
        ${btn(t('common.prev'), {
        icon: 'back',
        sm: true,
        attrs: `data-page="${page - 1}"${page <= 1 ? ' disabled' : ''}`,
    })}
        <span class="pagination__page">${esc(t('common.pageInfo', { page, pages: Math.max(pages, 1) }))}</span>
        ${btn(t('common.next'), {
        icon: 'chevron',
        sm: true,
        attrs: `data-page="${page + 1}"${page >= pages ? ' disabled' : ''}`,
    })}
      </div>
    </div>
  `);
    wrapper.addEventListener('click', (event) => {
        const button = event.target.closest('[data-page]');
        if (!button || button.disabled) return;
        const next = Number(button.dataset.page);
        if (next >= 1 && next <= pages) onPage(next);
    });
    return wrapper;
}

export function field({ label, name, value = '', type = 'text', required = false, placeholder = '', hint = '', attrs = '' }) {
    return `
    <label class="field">
      <span class="field__label">${esc(label)}${required ? ' <em>*</em>' : ''}</span>
      <input class="input" type="${type}" name="${esc(name)}" value="${esc(value)}"
             ${placeholder ? `placeholder="${esc(placeholder)}"` : ''} ${required ? 'required' : ''} ${attrs} />
      ${hint ? `<span class="field__hint">${esc(hint)}</span>` : ''}
    </label>
  `;
}

let passwordFieldSeq = 0;

/**
 * Password input with a show/hide toggle button.
 *
 * The button only switches the input type between ``password`` and ``text``;
 * the value is left untouched. ``bindPasswordToggles()`` wires the click
 * handler, and ``modal()`` does that automatically for dialogs.
 */
export function passwordField({
    label,
    name,
    value = '',
    required = false,
    placeholder = '',
    hint = '',
    attrs = '',
    autocomplete = 'new-password',
    minlength = '',
    maxlength = '',
}) {
    const id = `password-field-${++passwordFieldSeq}`;
    const limits = [
        minlength ? `minlength="${esc(minlength)}"` : '',
        maxlength ? `maxlength="${esc(maxlength)}"` : '',
        autocomplete ? `autocomplete="${esc(autocomplete)}"` : '',
    ]
        .filter(Boolean)
        .join(' ');
    const toggleLabel = t('auth.showPassword');
    return `
    <div class="field">
      <label class="field__label" for="${id}">${esc(label)}${required ? ' <em>*</em>' : ''}</label>
      <div class="password-field">
        <input class="input" id="${id}" type="password" name="${esc(name)}" value="${esc(value)}"
               ${placeholder ? `placeholder="${esc(placeholder)}"` : ''} ${required ? 'required' : ''} ${limits} ${attrs} />
        ${btn('', {
            icon: 'eye',
            title: toggleLabel,
            attrs: `type="button" data-password-toggle aria-pressed="false" aria-label="${esc(toggleLabel)}"`,
        })}
      </div>
      ${hint ? `<span class="field__hint">${esc(hint)}</span>` : ''}
    </div>
  `;
}

/** Wire the show/hide buttons rendered by ``passwordField()`` under ``root``. */
export function bindPasswordToggles(root) {
    root.querySelectorAll('[data-password-toggle]').forEach((button) => {
        if (button.dataset.passwordToggleReady) return;
        button.dataset.passwordToggleReady = '1';
        button.addEventListener('click', () => {
            const wrapper = button.closest('.password-field');
            const input = wrapper && wrapper.querySelector('input');
            if (!input) return;
            const reveal = input.type === 'password';
            input.type = reveal ? 'text' : 'password';
            const label = reveal ? t('auth.hidePassword') : t('auth.showPassword');
            button.setAttribute('aria-pressed', String(reveal));
            button.setAttribute('aria-label', label);
            button.title = label;
            button.innerHTML = icon(reveal ? 'eye-off' : 'eye', 15);
            input.focus();
        });
    });
}

export function textarea({ label, name, value = '', placeholder = '', rows = 3, hint = '', attrs = '' }) {
    return `
    <label class="field">
      <span class="field__label">${esc(label)}</span>
      <textarea class="input input--area" name="${esc(name)}" rows="${rows}" ${attrs}
        ${placeholder ? `placeholder="${esc(placeholder)}"` : ''}>${esc(value)}</textarea>
      ${hint ? `<span class="field__hint">${esc(hint)}</span>` : ''}
    </label>
  `;
}

export function select({ label, name, value, options, required = false, hint = '', attrs = '' }) {
    const opts = options
        .map((option) => `<option value="${esc(option.value)}" ${String(option.value) === String(value) ? 'selected' : ''}>${esc(option.label)}</option>`)
        .join('');
    return `
    <label class="field">
      <span class="field__label">${esc(label)}${required ? ' <em>*</em>' : ''}</span>
      <select class="input" name="${esc(name)}" ${required ? 'required' : ''} ${attrs}>${opts}</select>
      ${hint ? `<span class="field__hint">${esc(hint)}</span>` : ''}
    </label>
  `;
}

/** Read a form into a plain object; blank strings become `undefined`. */
export function formValues(form) {
    const data = new FormData(form);
    const out = {};
    for (const [key, value] of data.entries()) {
        const trimmed = typeof value === 'string' ? value.trim() : value;
        if (trimmed === '') continue;
        out[key] = trimmed;
    }
    return out;
}

/* ------------------------------------------------------------ change stats */

/** Render `change_logs.stats` into a compact human readable string. */
export function statsText(stats) {
    if (!stats) return '';
    const parts = [];
    const push = (key, value) => {
        if (value) parts.push(t(`stats.${key}`, { n: value }));
    };
    push('cells', stats.cells);
    push('rows_added', stats.rows_added);
    push('rows_deleted', stats.rows_deleted);
    push('sheets_added', stats.sheets_added);
    push('sheets_deleted', stats.sheets_deleted);
    push('columns_changed', stats.columns_changed);
    if (!parts.length && stats.sheets_renamed) parts.push(t('stats.sheets_renamed'));
    return parts.join(' · ');
}

export function actionLabel(action) {
    const key = `log.${action}`;
    const translated = t(key);
    return translated === key ? action : translated;
}

export function sourceLabel(source) {
    const key = `source.${source}`;
    const translated = t(key);
    return translated === key ? source : translated;
}

/** Localized label for one of the three fixed roles. */
export function roleLabel(name) {
    if (!name) return t('users.noRole');
    const key = `role.${name}`;
    const translated = t(key);
    return translated === key ? name : translated;
}

export function sourceKind(source) {
    return { web: 'info', upload: 'warn', restore: 'violet', system: 'neutral' }[source] || 'neutral';
}

/**
 * Restore entries carry a language-neutral `vN` marker instead of a prose
 * note. It is localised here and re-padded, so `v1` written before the label
 * switch still reads `v0001` today.
 */
export function noteText(entry) {
    const raw = ((entry && entry.note) || '').trim();
    if (!raw) return '';
    const marker = /^v(\d+)$/.exec(raw);
    if (marker && (entry.source === 'restore' || entry.action === 'version_restore')) {
        return t('project.restoredFrom', { version: versionLabel(marker[1]) });
    }
    return raw;
}

/** One entry of a change log list. */
export function logItem(log, { showProject = false, compact = false, showChanges = false } = {}) {
    const kind = sourceKind(log.source);
    const meta = [];
    if (showProject && log.project_name) {
        meta.push(`<span>${icon('folder', 12)} ${esc(log.project_name)}</span>`);
    }
    meta.push(badge(sourceLabel(log.source), kind));
    // The author's comment replaced the file name inside ``note``, so the file
    // name travels in its own field and is shown next to the source badge.
    if (log.original_filename) {
        meta.push(`<span class="truncate">${icon('file', 12)} ${esc(log.original_filename)}</span>`);
    }
    const stats = statsText(log.stats);
    if (stats) meta.push(`<span>${esc(stats)}</span>`);
    meta.push(`<span>${esc(formatDate(log.created_at))}</span>`);

    return `
    <div class="log-item${compact ? ' log-item--compact' : ''}">
      <span class="log-item__dot log-item__dot--${kind}"></span>
      <div class="log-item__body">
        <div class="log-item__line">
          <span class="log-item__actor">${esc(log.user_name || log.username || '—')}</span>
          <span class="log-item__action">${esc(actionLabel(log.action))}</span>
          ${noteText(log)
            ? `<span class="log-item__comment" title="${esc(noteText(log))}">${icon('comment', 12)} ${esc(noteText(log))}</span>`
            : ''}
        </div>
        <div class="log-item__meta">${meta.join('')}</div>
        ${showChanges ? logChanges(log) : ''}
      </div>
      ${log.changes && log.changes.length
            ? btn(t('project.logDetail'), {
                icon: 'history',
                sm: true,
                attrs: `data-log-detail="${log.id}"`,
            })
            : ''
        }
    </div>
  `;
}

/** How many cell-level changes are previewed inline under one log entry. */
export const CHANGE_PREVIEW_LIMIT = 5;

/** Turn one entry of `change_logs.changes` into a readable before/after pair. */
function changeLabel(change) {
    if (!change) return null;
    const sheet = change.sheet || '';
    switch (change.type) {
        case 'cell':
            return {
                ref: `${sheet ? `${sheet}!` : ''}${columnLabel(change.col)}${Number(change.row) + 1}`,
                before: display(change.before),
                after: display(change.after),
            };
        case 'rows_added':
            return {
                ref: sheet,
                before: '',
                after: `${t('stats.rows_added', { n: change.count })} #${Number(change.start) + 1}`,
            };
        case 'rows_deleted':
            return {
                ref: sheet,
                before: `${t('stats.rows_deleted', { n: change.count })} #${Number(change.start) + 1}`,
                after: '',
            };
        case 'sheet_added':
            return { ref: '', before: '', after: `+ ${sheet}` };
        case 'sheet_deleted':
            return { ref: '', before: `− ${sheet}`, after: '' };
        case 'sheet_renamed':
            return { ref: '', before: change.before, after: change.after };
        case 'columns_changed':
            return {
                ref: '',
                before: '',
                after: `${t('stats.columns_changed', { n: 1 })}: ${change.before} → ${change.after}`,
            };
        case 'truncated':
            return { ref: '', before: '', after: t('log.truncated') };
        default:
            return null;
    }
}

/** Inline preview of what a log entry changed, capped at `max` entries. */
export function logChanges(log, { max = CHANGE_PREVIEW_LIMIT } = {}) {
    const changes = (log && log.changes) || [];
    if (!changes.length) return '';
    const visible = changes.slice(0, max);
    const hidden = changes.length - visible.length;
    const lines = visible
        .map((change) => {
            const label = changeLabel(change);
            if (!label) return '';
            const parts = [];
            if (label.ref) parts.push(`<span class="log-change__ref">${esc(label.ref)}</span>`);
            if (label.before) parts.push(`<span class="log-change__before truncate">${esc(label.before)}</span>`);
            if (label.before && label.after) parts.push('<span class="log-change__arrow">→</span>');
            if (label.after) parts.push(`<span class="log-change__after truncate">${esc(label.after)}</span>`);
            return parts.length ? `<div class="log-change">${parts.join('')}</div>` : '';
        })
        .join('');
    if (!lines) return '';
    return `
    <div class="log-changes">
      ${lines}
      ${hidden > 0 ? `<div class="log-changes__more">${esc(t('projects.changesMore', { n: hidden }))}</div>` : ''}
    </div>
  `;
}

/** Modal body listing the cell-level details of a change log entry. */
export function logDetailBody(log) {
    const changes = log.changes || [];
    const comment = noteText(log);
    const commentBlock = comment
        ? `<p class="log-item__comment" title="${esc(comment)}">${icon('comment', 12)} ${esc(comment)}</p>`
        : '';
    if (!changes.length) {
        return `${commentBlock}<p class="modal__text">${esc(t('common.empty'))}</p>`;
    }
    const rows = changes
        .map((change) => {
            if (change.type === 'cell') {
                return `<tr>
          <td>${esc(change.sheet)}</td>
          <td class="num">${Number(change.row) + 1}</td>
          <td>${esc(columnLabel(change.col))}</td>
          <td class="cell-muted">${esc(display(change.before))}</td>
          <td class="cell-strong">${esc(display(change.after))}</td>
        </tr>`;
            }
            if (change.type === 'rows_added' || change.type === 'rows_deleted') {
                return `<tr>
          <td>${esc(change.sheet)}</td>
          <td colspan="4">${esc(
                    t(change.type === 'rows_added' ? 'stats.rows_added' : 'stats.rows_deleted', { n: change.count })
                )} #${Number(change.start) + 1}</td>
        </tr>`;
            }
            if (change.type === 'sheet_added') return `<tr><td colspan="5">+ ${esc(change.sheet)}</td></tr>`;
            if (change.type === 'sheet_deleted') return `<tr><td colspan="5">− ${esc(change.sheet)}</td></tr>`;
            if (change.type === 'sheet_renamed') {
                return `<tr><td>${esc(change.sheet)}</td><td colspan="4">${esc(change.before)} → ${esc(change.after)}</td></tr>`;
            }
            if (change.type === 'columns_changed') {
                return `<tr><td>${esc(t('project.column'))}</td><td colspan="4">${esc(change.before)} → ${esc(change.after)}</td></tr>`;
            }
            if (change.type === 'truncated') {
                return `<tr><td colspan="5" class="cell-muted">${esc(t('log.truncated'))}</td></tr>`;
            }
            return '';
        })
        .join('');
    return `
    ${commentBlock}
    <div class="table-wrap">
      <table class="table">
        <thead><tr>
          <th>${esc(t('common.sheets'))}</th>
          <th>${esc(t('project.rowLabel'))}</th>
          <th>${esc(t('project.column'))}</th>
          <th>${esc(t('project.before'))}</th>
          <th>${esc(t('project.after'))}</th>
        </tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

/**
 * Text for a cell value.  The API tags dates, datetimes and times so they
 * survive JSON (``{$type: 'date', value: '2024-05-01'}``); print the payload,
 * never ``[object Object]``.
 */
function cellText(value) {
    if (value === null || value === undefined || value === '') return '';
    if (typeof value === 'boolean') return value ? t('common.yes') : t('common.no');
    if (typeof value === 'object' && value.$type) return String(value.value ?? '');
    return String(value);
}

function display(value) {
    return cellText(value) || t('project.emptyCell');
}

/** Spreadsheet-style column label: 0 -> A, 25 -> Z, 26 -> AA. */
export function columnLabel(index) {
    let n = Number(index) + 1;
    let label = '';
    while (n > 0) {
        const rem = (n - 1) % 26;
        label = String.fromCharCode(65 + rem) + label;
        n = Math.floor((n - 1) / 26);
    }
    return label;
}

export function bytes(size) {
    if (!size && size !== 0) return '—';
    const units = ['B', 'KB', 'MB', 'GB'];
    let value = Number(size);
    let i = 0;
    while (value >= 1024 && i < units.length - 1) {
        value /= 1024;
        i += 1;
    }
    return `${value.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export { formatDate };

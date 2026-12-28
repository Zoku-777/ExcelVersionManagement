/**
 * Shared rendering of permission codes.
 *
 * The role editor and the profile page both list permissions, and both must
 * group and label them identically. The catalogue that drives it comes from
 * `GET /api/permissions`, i.e. from the same table the back end enforces.
 */
import { t } from './i18n.js';
import { esc } from './ui.js';

/**
 * Display order of the groups. Capabilities first, then the scope that widens
 * them to everybody's projects, so a list reads as "what can be done" followed
 * by "on whose projects".
 */
const GROUP_ORDER = ['users', 'projects', 'scope', 'other'];

export function groupRank(group) {
    const index = GROUP_ORDER.indexOf(group);
    return index === -1 ? GROUP_ORDER.length : index;
}

/** Catalogue entries bucketed by group, in display order. */
export function groupedPermissions(catalogue) {
    const groups = new Map();
    (catalogue || []).forEach((permission) => {
        const group = permission.group || 'other';
        if (!groups.has(group)) groups.set(group, []);
        groups.get(group).push(permission);
    });
    return [...groups.entries()].sort((a, b) => groupRank(a[0]) - groupRank(b[0]));
}

/** Human label for a code; unknown codes fall back to the code itself. */
export function permLabel(code) {
    const key = `roles.perm.${code}`;
    const translated = t(key);
    return translated === key ? code : translated;
}

/** `code -> codes it automatically grants`, from the catalogue. */
export function implicationMap(catalogue) {
    return new Map((catalogue || []).map((entry) => [entry.code, entry.implies || []]));
}

/**
 * Chips for *codes*, bucketed by group. Returns the inner HTML of a
 * `.chip-row`: a stack of labelled groups, or a "none" note. Callers supply
 * the wrapper so the two call sites can size it themselves.
 */
export function permissionChips(codes, catalogue) {
    const chosen = new Set(codes || []);
    if (!chosen.size) return `<span class="cell-muted">${esc(t('common.none'))}</span>`;

    const groups = groupedPermissions(catalogue).filter(([, items]) =>
        items.some((item) => chosen.has(item.code))
    );
    if (!groups.length) {
        // No catalogue (an offline profile load): show the raw codes rather
        // than pretending the account holds nothing.
        return [...chosen]
            .sort()
            .map((code) => `<span class="chip" title="${esc(code)}">${esc(permLabel(code))}</span>`)
            .join('');
    }

    return groups
        .map(
            ([group, items]) => `
          <div class="chip-group">
            <span class="chip-group__label">${esc(t(`roles.group.${group}`))}</span>
            <span class="chip-row">
              ${items
                    .filter((item) => chosen.has(item.code))
                    .map(
                        (item) =>
                            `<span class="chip" title="${esc(item.code)}">${esc(permLabel(item.code))}</span>`
                    )
                    .join('')}
            </span>
          </div>`
        )
        .join('');
}

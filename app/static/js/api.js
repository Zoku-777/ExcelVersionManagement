/**
 * Thin fetch wrapper around the REST API.
 *
 * Every failure is normalised into an `ApiError` carrying the backend
 * `detail.code`, so views never have to inspect raw response bodies.
 */
import { t } from './i18n.js';

const TOKEN_KEY = 'evm.token';

export function getToken() {
    return localStorage.getItem(TOKEN_KEY) || '';
}

export function setToken(token) {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
    constructor(status, code, message, params) {
        super(message || code);
        this.name = 'ApiError';
        this.status = status;
        this.code = code;
        this.params = params || {};
    }

    /** Localised, user-facing message. */
    get text() {
        const key = `error.${this.code}`;
        const translated = t(key, this.params);
        if (translated !== key) return translated;
        return this.message || this.code || t('error.http.error');
    }

    get isAuth() {
        return this.status === 401;
    }
}

function buildQuery(params) {
    if (!params) return '';
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
        if (value === undefined || value === null || value === '') return;
        search.append(key, value);
    });
    const qs = search.toString();
    return qs ? `?${qs}` : '';
}

let onUnauthorized = null;
export function setUnauthorizedHandler(fn) {
    onUnauthorized = fn;
}

async function toApiError(response) {
    let code = `http.${response.status}`;
    let message = response.statusText;
    let params = {};
    try {
        const payload = await response.json();
        const detail = payload && payload.detail !== undefined ? payload.detail : payload;
        if (detail && typeof detail === 'object' && detail.code) {
            code = detail.code;
            message = detail.message || message;
            params = detail.params || {};
        } else if (typeof detail === 'string') {
            message = detail;
        }
    } catch {
        /* non-JSON error body — keep the status text */
    }
    return new ApiError(response.status, code, message, params);
}

async function handle(response) {
    if (response.ok) return response;
    const error = await toApiError(response);
    if (error.status === 401 && onUnauthorized) onUnauthorized(error);
    throw error;
}

/** Perform a JSON request. Returns the parsed body (or `null` for 204). */
export async function request(path, { method = 'GET', body, query, headers } = {}) {
    const init = { method, headers: { ...(headers || {}) } };
    const token = getToken();
    if (token) init.headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) {
        init.headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(body);
    }
    const response = await handle(await fetch(`/api${path}${buildQuery(query)}`, init));
    if (response.status === 204) return null;
    const text = await response.text();
    return text ? JSON.parse(text) : null;
}

/** Upload a file as `multipart/form-data`. */
export async function upload(path, file, { fields, query } = {}) {
    const form = new FormData();
    form.append('file', file, file.name);
    Object.entries(fields || {}).forEach(([key, value]) => {
        if (value !== undefined && value !== null && value !== '') form.append(key, value);
    });
    const headers = {};
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await handle(
        await fetch(`/api${path}${buildQuery(query)}`, { method: 'POST', headers, body: form })
    );
    return response.json();
}

/** Fetch a binary endpoint and trigger a browser download. */
export async function download(path, fallbackName, { query, method = 'GET' } = {}) {
    const headers = {};
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await handle(
        await fetch(`/api${path}${buildQuery(query)}`, { method, headers })
    );
    const disposition = response.headers.get('Content-Disposition') || '';
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filenameFromDisposition(disposition) || fallbackName || 'download';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    return link.download;
}

function filenameFromDisposition(disposition) {
    if (!disposition) return '';
    const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
    if (utf8) {
        try {
            return decodeURIComponent(utf8[1].trim());
        } catch {
            /* fall through to the plain filename */
        }
    }
    const plain = /filename="?([^";]+)"?/i.exec(disposition);
    return plain ? plain[1].trim() : '';
}

/** Pick the first file from a change event, matching the given extensions. */
export function pickFile(event, suffixes) {
    const input = event.target;
    const file = input.files && input.files[0];
    input.value = '';
    if (!file) return Promise.reject(new ApiError(0, 'file.missing'));
    const lower = file.name.toLowerCase();
    if (suffixes && !suffixes.some((s) => lower.endsWith(s))) {
        return Promise.reject(new ApiError(0, 'file.invalid_format', null, { suffixes: suffixes.join(', ') }));
    }
    return Promise.resolve(file);
}

export const api = {
    login: (username, password) => request('/auth/login', { method: 'POST', body: { username, password } }),
    me: () => request('/auth/me'),
    logout: () => request('/auth/logout', { method: 'POST' }),
    changePassword: (current_password, new_password) =>
        request('/auth/change-password', { method: 'POST', body: { current_password, new_password } }),

    meta: () => request('/meta'),

    listUsers: (query) => request('/users', { query }),
    userOptions: () => request('/users/options'),
    createUser: (body) => request('/users', { method: 'POST', body }),
    updateUser: (id, body) => request(`/users/${id}`, { method: 'PATCH', body }),
    resetUserPassword: (id, new_password) =>
        request(`/users/${id}/password`, { method: 'POST', body: { new_password } }),
    deleteUser: (id) => request(`/users/${id}`, { method: 'DELETE' }),
    userProjects: (id) => request(`/users/${id}/projects`),

    listPermissions: () => request('/permissions'),
    listRoles: () => request('/roles'),
    createRole: (body) => request('/roles', { method: 'POST', body }),
    updateRole: (id, body) => request(`/roles/${id}`, { method: 'PATCH', body }),
    deleteRole: (id) => request(`/roles/${id}`, { method: 'DELETE' }),

    listProjects: (query) => request('/projects', { query }),
    projectOptions: () => request('/projects/options'),
    createProject: (body) => request('/projects', { method: 'POST', body }),
    getProject: (id) => request(`/projects/${id}`),
    updateProject: (id, body) => request(`/projects/${id}`, { method: 'PATCH', body }),
    deleteProject: (id) => request(`/projects/${id}`, { method: 'DELETE' }),
    getSheet: (id, sheetId) => request(`/projects/${id}/sheets/${sheetId}`),
    saveSheet: (id, sheetId, body) => request(`/projects/${id}/sheets/${sheetId}`, { method: 'PUT', body }),
    addSheet: (id, body) => request(`/projects/${id}/sheets`, { method: 'POST', body }),
    renameSheet: (id, sheetId, name) =>
        request(`/projects/${id}/sheets/${sheetId}`, { method: 'PATCH', body: { name } }),
    deleteSheet: (id, sheetId) => request(`/projects/${id}/sheets/${sheetId}`, { method: 'DELETE' }),
    listVersions: (id, query) => request(`/projects/${id}/versions`, { query }),
    listLogs: (id, query) => request(`/projects/${id}/logs`, { query }),
    activity: (query) => request('/activity', { query }),
    restoreVersion: (id, versionId, body = {}) =>
        request(`/projects/${id}/versions/${versionId}/restore`, { method: 'POST', body }),
};

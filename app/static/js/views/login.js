/** Full-screen sign-in view. */
import { api, setToken } from '../api.js';
import { t } from '../i18n.js';
import {
    bindPasswordToggles,
    btn,
    esc,
    field,
    icon,
    passwordField,
    toastError,
} from '../ui.js';

export function render(root, ctx) {
    root.innerHTML = `
    <div class="login-page">
      <form class="login-card" data-login-form novalidate>
        <div class="login-card__logo">EV</div>
        <h1>${esc(t('app.title'))}</h1>
        <p class="login-card__sub">${esc(t('app.tagline'))}</p>

        <div class="form-stack">
          ${field({
              label: t('auth.username'),
              name: 'username',
              required: true,
              attrs: 'autocomplete="username" autofocus maxlength="64"',
          })}
          ${passwordField({
              label: t('auth.password'),
              name: 'password',
              required: true,
              autocomplete: 'current-password',
              maxlength: 256,
          })}
          <p class="field__hint" data-error hidden></p>
          ${btn(t('auth.signIn'), { icon: 'login', kind: 'primary', block: true, attrs: 'type="submit"' })}
        </div>

        <div class="login-card__foot">
          ${btn(t('lang.switch'), { icon: 'globe', sm: true, attrs: 'type="button" data-lang' })}
        </div>
      </form>
    </div>
    `;

    bindPasswordToggles(root);
    const form = root.querySelector('[data-login-form]');
    const errorNode = root.querySelector('[data-error]');
    const submit = form.querySelector('button[type=submit]');

    root.querySelector('[data-lang]').addEventListener('click', () => ctx.onToggleLang());

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        errorNode.hidden = true;
        submit.disabled = true;
        submit.innerHTML = `${icon('refresh', 15)}${esc(t('common.loading'))}`;
        try {
            const payload = await api.login(
                form.username.value.trim(),
                form.password.value
            );
            setToken(payload.access_token);
            await ctx.onAuthenticated(payload.user);
        } catch (error) {
            errorNode.textContent = error.text || String(error);
            errorNode.hidden = false;
            toastError(error);
        } finally {
            submit.disabled = false;
            submit.innerHTML = `${icon('login', 15)}${esc(t('auth.signIn'))}`;
        }
    });
}

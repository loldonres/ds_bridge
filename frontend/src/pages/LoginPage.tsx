import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, ADMIN_TOKEN_KEY, getErrorMessage } from '../api/client';
import { LanguageToggle, useI18n } from '../i18n';

export default function LoginPage() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const [email, setEmail] = useState('admin@example.com');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const response = await api.post('/api/admin/login', { email, password });
      localStorage.setItem(ADMIN_TOKEN_KEY, response.data.access_token);
      navigate('/overview');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-bg p-4">
      <div className="absolute right-4 top-4">
        <LanguageToggle />
      </div>
      <form onSubmit={submit} className="panel w-full max-w-[380px] space-y-4 p-6">
        <div className="flex items-center gap-3">
          <img src="/favicon.svg" alt="" className="h-10 w-10" />
          <div>
            <h1 className="text-[18px] font-semibold leading-tight">{t('app_title')}</h1>
            <p className="text-[13px] text-muted">{t('admin_login')}</p>
          </div>
        </div>
        <div>
          <label className="label" htmlFor="email">{t('email')}</label>
          <input
            id="email"
            className="input"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div>
          <label className="label" htmlFor="password">{t('password')}</label>
          <input
            id="password"
            className="input"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        {error ? <div className="alert-error">{error}</div> : null}
        <button type="submit" className="btn-primary w-full" disabled={loading}>
          {loading ? t('logging_in') : t('login_button')}
        </button>
      </form>
    </div>
  );
}

import { useEffect, useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  FileCode2,
  KeyRound,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  ScrollText,
  Server,
} from 'lucide-react';
import { ADMIN_TOKEN_KEY } from '../api/client';
import { LanguageToggle, useI18n, type TranslationKey } from '../i18n';

export const THEME_STORAGE_KEY = 'dsb_ui_theme';
export const THEMES: { id: string; labelKey: TranslationKey }[] = [
  { id: 'teal', labelKey: 'theme_teal' },
  { id: 'indigo', labelKey: 'theme_indigo' },
  { id: 'amber', labelKey: 'theme_amber' },
  { id: 'rose', labelKey: 'theme_rose' },
  { id: 'graphite', labelKey: 'theme_graphite' },
];

function initialTheme(): string {
  const saved = localStorage.getItem(THEME_STORAGE_KEY);
  return THEMES.some((theme) => theme.id === saved) ? (saved as string) : 'teal';
}

const NAV_ITEMS: { to: string; labelKey: TranslationKey; icon: typeof LayoutDashboard }[] = [
  { to: '/overview', labelKey: 'nav_overview', icon: LayoutDashboard },
  { to: '/sessions', labelKey: 'nav_sessions', icon: Server },
  { to: '/tokens', labelKey: 'nav_tokens', icon: KeyRound },
  { to: '/selectors', labelKey: 'nav_selectors', icon: FileCode2 },
  { to: '/logs', labelKey: 'nav_logs', icon: ScrollText },
  { to: '/playground', labelKey: 'nav_playground', icon: MessageSquare },
];

export default function Layout() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const [theme, setTheme] = useState<string>(initialTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  const logout = () => {
    localStorage.removeItem(ADMIN_TOKEN_KEY);
    navigate('/login');
  };

  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 flex w-16 flex-col border-r border-line bg-surface lg:w-60">
        <div className="flex h-16 items-center justify-center gap-3 border-b border-line px-2 lg:justify-start lg:px-4">
          <img src="/favicon.svg" alt="" className="h-8 w-8" />
          <div className="hidden leading-tight lg:block">
            <div className="text-[15px] font-semibold">{t('app_title')}</div>
            <div className="text-[12px] text-muted">{t('panel_subtitle')}</div>
          </div>
        </div>
        <nav className="flex-1 space-y-1 p-2 lg:p-3">
          {NAV_ITEMS.map(({ to, labelKey, icon: Icon }) => {
            const label = t(labelKey);
            return (
              <NavLink
                key={to}
                to={to}
                title={label}
                className={({ isActive }) =>
                  `nav-item justify-center px-0 lg:justify-start lg:px-3 ${isActive ? 'nav-item-active' : ''}`
                }
              >
                <Icon size={18} strokeWidth={1.8} />
                <span className="hidden lg:inline">{label}</span>
              </NavLink>
            );
          })}
        </nav>
        <div className="space-y-3 border-t border-line p-3">
          <div className="hidden justify-center lg:flex">
            <LanguageToggle className="w-full justify-center" />
          </div>
          <div className="hidden lg:block">
            <label className="label" htmlFor="ui-theme">{t('theme_label')}</label>
            <select
              id="ui-theme"
              value={theme}
              onChange={(e) => setTheme(e.target.value)}
              className="w-full rounded-lg border border-line bg-white px-2.5 py-2 text-[13px] text-ink focus:outline-none focus:border-primary"
              title={t('theme_label')}
            >
              {THEMES.map((option) => (
                <option key={option.id} value={option.id}>{t(option.labelKey)}</option>
              ))}
            </select>
          </div>
          <button onClick={logout} title={t('logout')} className="nav-item w-full justify-center px-0 lg:justify-start lg:px-3">
            <LogOut size={18} strokeWidth={1.8} />
            <span className="hidden lg:inline">{t('logout')}</span>
          </button>
        </div>
      </aside>
      <div className="pl-16 lg:pl-60">
        <main className="mx-auto max-w-[1240px] p-4 lg:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

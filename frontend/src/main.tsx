import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import { I18nProvider } from './i18n';
import './index.css';

const savedTheme = localStorage.getItem('dsb_ui_theme');
const allowedThemes = ['teal', 'indigo', 'amber', 'rose', 'graphite'];
document.documentElement.dataset.theme =
  savedTheme && allowedThemes.includes(savedTheme) ? savedTheme : 'teal';

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <I18nProvider>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </I18nProvider>
  </React.StrictMode>,
);

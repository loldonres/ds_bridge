import type { ReactElement } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import { ADMIN_TOKEN_KEY } from './api/client';
import LoginPage from './pages/LoginPage';
import OverviewPage from './pages/OverviewPage';
import SessionsPage from './pages/SessionsPage';
import TokensPage from './pages/TokensPage';
import SelectorsPage from './pages/SelectorsPage';
import LogsPage from './pages/LogsPage';
import PlaygroundPage from './pages/PlaygroundPage';

function RequireAuth({ children }: { children: ReactElement }) {
  const token = localStorage.getItem(ADMIN_TOKEN_KEY);
  if (!token) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route path="/overview" element={<OverviewPage />} />
        <Route path="/sessions" element={<SessionsPage />} />
        <Route path="/tokens" element={<TokensPage />} />
        <Route path="/selectors" element={<SelectorsPage />} />
        <Route path="/logs" element={<LogsPage />} />
        <Route path="/playground" element={<PlaygroundPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/overview" replace />} />
    </Routes>
  );
}

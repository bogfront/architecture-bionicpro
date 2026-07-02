import React, { useEffect, useState } from 'react';

const API_URL = process.env.REACT_APP_API_URL || '';

interface WhoAmI {
  authenticated: boolean;
  username?: string;
  roles?: string[];
}

const ReportPage: React.FC = () => {
  const [who, setWho] = useState<WhoAmI | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_URL}/auth/whoami`, { credentials: 'include' })
      .then((res) => (res.ok ? res.json() : { authenticated: false }))
      .then(setWho)
      .catch(() => setWho({ authenticated: false }));
  }, []);

  const login = () => {
    window.location.href = `${API_URL}/auth/login`;
  };

  const downloadReport = async () => {
    try {
      setLoading(true);
      setError(null);

      const response = await fetch(`${API_URL}/api/reports`, {
        credentials: 'include',
      });

      if (response.status === 401) {
        setError('Сессия истекла, войдите заново');
        setWho({ authenticated: false });
        return;
      }

      if (response.status === 403) {
        setError('Отчёты доступны только пользователям с ролью prothetic_user');
        return;
      }

      if (response.status === 404) {
        setError('Отчёт ещё не готов — данные пока не обработаны');
        return;
      }

      if (!response.ok) {
        setError('Не удалось получить отчёт');
        return;
      }

      const disposition = response.headers.get('content-disposition') || '';
      const match = disposition.match(/filename="?([^"]+)"?/);
      const filename = match ? match[1] : 'report.csv';

      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      link.click();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'An error occurred');
    } finally {
      setLoading(false);
    }
  };

  if (who === null) {
    return <div>Loading...</div>;
  }

  if (!who.authenticated) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100">
        <button
          onClick={login}
          className="px-4 py-2 bg-blue-500 text-white rounded hover:bg-blue-600"
        >
          Login
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100">
      <div className="p-8 bg-white rounded-lg shadow-md">
        <h1 className="text-2xl font-bold mb-6">Usage Reports</h1>

        <button
          onClick={downloadReport}
          disabled={loading}
          className={`px-4 py-2 bg-blue-500 text-white rounded hover:bg-blue-600 ${
            loading ? 'opacity-50 cursor-not-allowed' : ''
          }`}
        >
          {loading ? 'Generating Report...' : 'Download Report'}
        </button>

        {error && (
          <div className="mt-4 p-4 bg-red-100 text-red-700 rounded">
            {error}
          </div>
        )}
      </div>
    </div>
  );
};

export default ReportPage;

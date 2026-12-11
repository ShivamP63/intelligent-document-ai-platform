import { useCallback, useState } from 'react';
import { isHostedDemo } from './api/demo';
import { TOKEN_KEY } from './api/request';
import AuthScreen from './AuthScreen';
import Workspace from './Workspace';

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) ?? '');
  const [sessionMessage, setSessionMessage] = useState('');

  const endSession = useCallback((reason = '') => {
    localStorage.removeItem(TOKEN_KEY);
    setSessionMessage(reason);
    setToken('');
  }, []);

  function startSession(nextToken: string) {
    localStorage.setItem(TOKEN_KEY, nextToken);
    setSessionMessage('');
    setToken(nextToken);
  }

  if (!isHostedDemo && !token) {
    return <AuthScreen initialMessage={sessionMessage} onAuthenticated={startSession} />;
  }
  return <Workspace key={token} onSignOut={endSession} />;
}

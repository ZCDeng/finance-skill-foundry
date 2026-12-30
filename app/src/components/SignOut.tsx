import { useState } from 'react';
import { webSession } from '../lib/webBridge.js';
import { Button } from './ui/button.js';

export function SignOut() {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function signOut() {
    setPending(true);
    try {
      const { csrfToken } = await webSession();
      const response = await fetch('/api/session', {
        method: 'DELETE', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrfToken },
      });
      if (!response.ok && response.status !== 401) throw new Error();
      location.replace('/');
    } catch {
      setError('未能退出，请检查网络并重试。');
      setPending(false);
    }
  }
  return <>
    <Button type="button" variant="outline" disabled={pending} onClick={() => void signOut()}>退出登录</Button>
    {error && <span role="alert">{error}</span>}
  </>;
}

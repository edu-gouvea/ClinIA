'use client';
import { useState, type FormEvent } from 'react';
import { Activity } from 'lucide-react';
import { signIn } from '@/lib/http/api-client';
import { Button, Spinner } from './ui';

/** Sign-in for the real API. The provider swaps it for the CRM as soon as the tokens are stored. */
export function LoginScreen() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!email.trim() || !password) { setError('Informe e-mail e senha.'); return; }
    setBusy(true); setError('');
    try { await signIn(email.trim(), password); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Não foi possível entrar. Tente novamente.'); setBusy(false); }
  }
  return <main className="login-page">
    <form className="login-card" onSubmit={submit} noValidate aria-labelledby="login-title">
      <div className="login-brand"><span className="brand-mark" aria-hidden="true"><Activity size={16} strokeWidth={2.4} /></span><span className="brand-wordmark" aria-hidden="true">clinia<span className="brand-dot">.</span></span></div>
      <h1 id="login-title">Entrar no ClinIA</h1>
      <p className="muted">Use o e-mail e a senha da sua clínica.</p>
      <label className="field"><span>E-mail</span><input className="input" type="email" name="email" autoComplete="username" value={email} onChange={event => setEmail(event.target.value)} autoFocus required /></label>
      <label className="field"><span>Senha</span><input className="input" type="password" name="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label>
      {error && <p className="login-error" role="alert">{error}</p>}
      <Button type="submit" disabled={busy}>{busy ? <><Spinner /> Entrando…</> : 'Entrar'}</Button>
    </form>
  </main>;
}

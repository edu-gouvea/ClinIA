import test from 'node:test';
import assert from 'node:assert/strict';
import { CommandError, isCommandError } from '../src/lib/errors';
import { api, auth, AUTH_STORAGE_KEY, errorFromApi, signIn } from '../src/lib/http/api-client';
import { eventsUrl, httpSource, requestFor } from '../src/lib/http/http-source';
import type { DemoState } from '../src/lib/types';

test('each CRM command maps to its API route', () => {
  const input = { patientId: 'p', professionalId: 'd', specialty: 'Clínica geral', date: '2026-11-10', start: '09:00', duration: 30, status: 'agendada' as const };
  assert.deepEqual(requestFor({ type: 'appointment.save', input }), { method: 'POST', path: '/appointments', body: input });
  assert.deepEqual(requestFor({ type: 'appointment.save', input, id: 'a1' }), { method: 'PUT', path: '/appointments/a1', body: input });
  assert.deepEqual(requestFor({ type: 'appointment.status', id: 'a1', status: 'cancelada', reason: 'viagem' }), { method: 'POST', path: '/appointments/a1/status', body: { status: 'cancelada', reason: 'viagem' } });
  assert.deepEqual(requestFor({ type: 'patient.save', input: { name: 'Ana Lima', phone: '81999990000', insurance: '', notes: '' } }).body, { name: 'Ana Lima', phone: '81999990000', insurance: '', notes: '', allowSharedPhone: false });
  assert.deepEqual(requestFor({ type: 'block.delete', id: 'b1' }), { method: 'DELETE', path: '/blocks/b1' });
  assert.deepEqual(requestFor({ type: 'conversation.claim', id: 'c1' }), { method: 'POST', path: '/conversations/c1/claim' });
  assert.deepEqual(requestFor({ type: 'conversation.send', id: 'c1', text: 'Oi', messageId: 'm1' }), { method: 'POST', path: '/conversations/c1/messages', body: { text: 'Oi', messageId: 'm1' } });
  // Patient messages, AI replies and delivery reports belong to the server.
  assert.throws(() => requestFor({ type: 'conversation.receive', id: 'c1', text: 'Oi' }), (cause: unknown) => isCommandError(cause) && cause.code === 'forbidden');
});

test('API errors become the screens’ CommandError', () => {
  const conflict = errorFromApi(409, { error: { code: 'CONFLICT', message: 'Horário ocupado.', details: { field: 'start' } } });
  assert.deepEqual([conflict.code, conflict.message, conflict.field], ['conflict', 'Horário ocupado.', 'start']);
  assert.equal(errorFromApi(409, { error: { code: 'INVALID_STATE', message: 'x' } }).code, 'invalid_state');
  assert.equal(errorFromApi(422, { error: { code: 'VALIDATION_ERROR', message: 'x', details: { field: 'name' } } }).field, 'name');
  assert.equal(errorFromApi(404, null).code, 'not_found');
  const unknown = errorFromApi(500, 'texto');
  assert.ok(unknown.retryable && unknown.message.length > 0);
});

test('the change feed URL follows the API base URL', () => {
  assert.equal(eventsUrl('http://localhost:8000/api/v1'), 'ws://localhost:8000/api/v1/ws/events');
  assert.equal(eventsUrl('https://api.exemplo.com/api/v1'), 'wss://api.exemplo.com/api/v1/ws/events');
});

/** Minimal browser stand-ins: storage for the tokens and a scripted `fetch`. */
function browser(handler: (url: string, init: RequestInit) => { status: number; body?: unknown }) {
  const store = new Map<string, string>();
  const calls: { url: string; method: string; auth: string | null; body: unknown }[] = [];
  const globals = globalThis as unknown as Record<string, unknown>;
  globals.window = { localStorage: { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => { store.set(key, value); }, removeItem: (key: string) => { store.delete(key); } } };
  globals.fetch = async (url: string, init: RequestInit = {}) => {
    const headers = (init.headers ?? {}) as Record<string, string>;
    calls.push({ url: url.replace('http://localhost:8000/api/v1', ''), method: init.method ?? 'GET', auth: headers.Authorization ?? null, body: init.body ? JSON.parse(String(init.body)) : undefined });
    const { status, body } = handler(calls.at(-1)!.url, init);
    return new Response(status === 204 ? null : JSON.stringify(body ?? null), { status });
  };
  return { store, calls };
}
const unauthorized = { status: 401, body: { error: { code: 'UNAUTHORIZED', message: 'Sessão inválida.', details: null } } };

test('sign-in, command, silent refresh and ended session', async () => {
  auth.signOut();
  const snapshot = { version: 1, patients: [] } as unknown as DemoState;
  let access = 'a1';
  const { store, calls } = browser((url, init) => {
    const bearer = ((init.headers ?? {}) as Record<string, string>).Authorization;
    if (url === '/auth/login') return JSON.parse(String(init.body)).password === 'certa' ? { status: 200, body: { accessToken: access, refreshToken: 'r1', user: { id: 'u', name: 'Rafa' } } } : { status: 401, body: { error: { code: 'UNAUTHORIZED', message: 'E-mail ou senha incorretos.' } } };
    if (url === '/auth/refresh') { if (JSON.parse(String(init.body)).refreshToken !== 'r1') return unauthorized; access = 'a2'; return { status: 200, body: { accessToken: 'a2', refreshToken: 'r1' } }; }
    if (bearer !== `Bearer ${access}`) return unauthorized;
    if (url === '/snapshot') return { status: 200, body: snapshot };
    if (url === '/blocks/b1') return { status: 204 };
    if (url === '/assistant') return { status: 200, body: { entry: { id: 'e1', answer: 'ok' }, proposals: [{ type: 'draft', conversationId: 'c1', text: 'Olá' }] } };
    return { status: 409, body: { error: { code: 'CONFLICT', message: 'Horário ocupado.', details: { field: 'start' } } } };
  });
  let changes = 0;
  const unsubscribe = auth.subscribe(() => { changes += 1; });

  await assert.rejects(signIn('rafael@florescer.example', 'errada'), (cause: unknown) => isCommandError(cause) && cause.message === 'E-mail ou senha incorretos.');
  assert.equal(auth.signedIn(), false);
  assert.equal((await signIn('rafael@florescer.example', 'certa')).name, 'Rafa');
  assert.ok(auth.signedIn() && changes === 1 && store.has(AUTH_STORAGE_KEY));

  // A command is one call plus the fresh snapshot; the state is the server's.
  assert.deepEqual(await httpSource.execute(snapshot, { type: 'block.delete', id: 'b1' }), snapshot);
  assert.deepEqual(calls.slice(-2).map(call => `${call.method} ${call.url} ${call.auth}`), ['DELETE /blocks/b1 Bearer a1', 'GET /snapshot Bearer a1']);
  await assert.rejects(httpSource.execute(snapshot, { type: 'conversation.claim', id: 'c1' }), (cause: unknown) => cause instanceof CommandError && cause.code === 'conflict' && cause.field === 'start');
  const answer = await httpSource.askAssistant!(snapshot, { question: 'Rascunhe', conversationId: 'c1' });
  assert.equal(answer.proposals[0].type, 'draft');
  assert.deepEqual(answer.state, snapshot);

  // The access token expires: one refresh, the request is repeated, nobody notices.
  access = 'expirado-no-servidor';
  assert.deepEqual((await httpSource.load()).state, snapshot);
  assert.deepEqual(calls.slice(-3).map(call => call.url), ['/snapshot', '/auth/refresh', '/snapshot']);
  assert.equal(calls.at(-1)!.auth, 'Bearer a2');

  // The refresh token is refused too: the person is signed out and sees the sign-in screen.
  store.set(AUTH_STORAGE_KEY, JSON.stringify({ accessToken: 'x', refreshToken: 'revogado' }));
  auth.signOut();
  (globalThis as unknown as { window: { localStorage: Storage } }).window.localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify({ accessToken: 'x', refreshToken: 'revogado' }));
  assert.ok(auth.signedIn());
  await assert.rejects(api('GET', '/snapshot'), (cause: unknown) => isCommandError(cause) && cause.field === 'storage');
  assert.equal(auth.signedIn(), false);
  unsubscribe();
});

test('an unreachable server is a retryable, global failure', async () => {
  browser(() => ({ status: 200 }));
  (globalThis as unknown as { fetch: unknown }).fetch = async () => { throw new TypeError('fetch failed'); };
  await assert.rejects(api('GET', '/snapshot'), (cause: unknown) => isCommandError(cause) && cause.retryable && cause.field === 'storage');
});

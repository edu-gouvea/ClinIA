import type { AssistantAnswer, DataSource } from '../data/data-source';
import { apiBaseUrl } from '../data/mode';
import { CommandError } from '../errors';
import type { AssistantEntry, Command, DemoState } from '../types';
import { api, auth } from './api-client';

/** The API route of each CRM command (see backend/docs/api-contract.md). Exported for tests. */
export function requestFor(command: Command): { method: 'POST' | 'PUT' | 'DELETE'; path: string; body?: unknown } {
  const save = (resource: string, id: string | undefined, body: unknown) => id
    ? { method: 'PUT' as const, path: `/${resource}/${id}`, body }
    : { method: 'POST' as const, path: `/${resource}`, body };
  switch (command.type) {
    case 'appointment.save': return save('appointments', command.id, command.input);
    case 'appointment.status': return { method: 'POST', path: `/appointments/${command.id}/status`, body: { status: command.status, ...(command.reason ? { reason: command.reason } : {}) } };
    case 'patient.save': return save('patients', command.id, { ...command.input, allowSharedPhone: Boolean(command.allowSharedPhone) });
    case 'professional.save': return save('professionals', command.id, command.input);
    case 'clinic.save': return { method: 'PUT', path: '/clinic', body: command.input };
    case 'block.save': return save('blocks', command.id, command.input);
    case 'block.delete': return { method: 'DELETE', path: `/blocks/${command.id}` };
    case 'knowledge.save': return save('knowledge', command.id, command.input);
    case 'conversation.claim': return { method: 'POST', path: `/conversations/${command.id}/claim` };
    case 'conversation.return': return { method: 'POST', path: `/conversations/${command.id}/return` };
    case 'conversation.close': return { method: 'POST', path: `/conversations/${command.id}/close` };
    case 'conversation.send': return { method: 'POST', path: `/conversations/${command.id}/messages`, body: { text: command.text, messageId: command.messageId } };
    default:
      // Patient messages, AI replies and delivery reports happen on the server (channel + agent).
      throw new CommandError('forbidden', 'Esta ação é feita pelo servidor.');
  }
}

const snapshot = () => api<DemoState>('GET', '/snapshot');

/** WebSocket URL of the change feed, derived from the API base URL. Exported for tests. */
export const eventsUrl = (base = apiBaseUrl) => `${base.replace(/^http/, 'ws')}/ws/events`;

/** Change feed: the server says *that* something changed; the provider reloads the snapshot.
 * Reconnects with backoff and asks for one reload after every reconnection. */
function subscribe(onChange: () => void): () => void {
  let socket: WebSocket | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let attempt = 0;
  let closed = false;
  const connect = () => {
    const token = auth.accessToken();
    if (closed || !token) return;
    socket = new WebSocket(eventsUrl());
    socket.onopen = () => { socket?.send(JSON.stringify({ type: 'auth', token })); if (attempt > 0) onChange(); attempt = 0; };
    socket.onmessage = event => {
      try { if ((JSON.parse(String(event.data)) as { type?: string }).type === 'changed') onChange(); }
      catch { /* not a change notice */ }
    };
    socket.onclose = () => {
      if (closed) return;
      attempt += 1;
      timer = setTimeout(connect, Math.min(15000, 500 * 2 ** attempt));
    };
  };
  connect();
  return () => { closed = true; clearTimeout(timer); socket?.close(); };
}

/** The real data source: every command is one API call and the state is always the server's. */
export const httpSource: DataSource = {
  async load() { return { state: await snapshot() }; },
  async execute(_state, command) {
    const request = requestFor(command);
    await api(request.method, request.path, request.body);
    return snapshot();
  },
  refresh: snapshot,
  subscribe,
  async askAssistant(_state, input): Promise<AssistantAnswer> {
    const answer = await api<{ entry: AssistantEntry; proposals: AssistantAnswer['proposals'] }>('POST', '/assistant', input);
    return { ...answer, state: await snapshot() };
  },
};

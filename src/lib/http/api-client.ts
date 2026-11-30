import { apiBaseUrl } from '../data/mode';
import { CommandError, type ErrorCode } from '../errors';

/** HTTP client for the ClinIA API: bearer token, one silent refresh on 401 and translation of
 * the API error body `{ error: { code, message, details } }` into the screens' `CommandError`. */

export const AUTH_STORAGE_KEY = 'clinia.auth.v1';
export type Tokens = { accessToken: string; refreshToken: string };
export type SessionUser = { id: string; name: string; email: string; role: string; access: 'admin' | 'attendant' };

const codes: Record<string, ErrorCode> = {
  VALIDATION_ERROR: 'validation', NOT_FOUND: 'not_found', CONFLICT: 'conflict', FORBIDDEN: 'forbidden',
  INVALID_STATE: 'invalid_state', SERVICE_UNAVAILABLE: 'unavailable',
};
const OFFLINE = 'Não foi possível falar com o servidor. Verifique a conexão e tente novamente.';
const EXPIRED = 'Sua sessão expirou. Entre novamente.';

/** Builds the screens' error from an API response body (exported for tests). */
export function errorFromApi(status: number, body: unknown): CommandError {
  const error = typeof body === 'object' && body !== null ? (body as { error?: unknown }).error : undefined;
  const record = typeof error === 'object' && error !== null ? error as Record<string, unknown> : {};
  const details = typeof record.details === 'object' && record.details !== null ? record.details as Record<string, unknown> : {};
  const known = typeof record.code === 'string' ? codes[record.code] : undefined;
  const code: ErrorCode = known ?? (status === 404 ? 'not_found' : status === 403 ? 'forbidden' : status === 409 ? 'conflict' : status === 422 ? 'validation' : 'unavailable');
  const message = typeof record.message === 'string' && record.message.trim() ? record.message : 'Não foi possível concluir. Tente novamente.';
  return new CommandError(code, message, typeof details.field === 'string' ? details.field : undefined);
}

type Listener = () => void;
const listeners = new Set<Listener>();
let memory: Tokens | null = null;

function read(): Tokens | null {
  if (memory) return memory;
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(AUTH_STORAGE_KEY) ?? 'null');
    if (stored && typeof stored === 'object' && typeof (stored as Tokens).accessToken === 'string' && typeof (stored as Tokens).refreshToken === 'string') memory = stored as Tokens;
  } catch { /* no usable storage: stay signed out */ }
  return memory;
}
function write(tokens: Tokens | null): void {
  const changed = Boolean(memory) !== Boolean(tokens);
  memory = tokens;
  try {
    if (tokens) window.localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(tokens));
    else window.localStorage.removeItem(AUTH_STORAGE_KEY);
  } catch { /* the session then lasts until the tab closes */ }
  if (changed) listeners.forEach(listener => listener());
}

export const auth = {
  signedIn: (): boolean => typeof window !== 'undefined' && read() !== null,
  accessToken: (): string | null => read()?.accessToken ?? null,
  /** Called when the person signs in or the session ends (sign-out or expired refresh token). */
  subscribe(listener: Listener): () => void { listeners.add(listener); return () => { listeners.delete(listener); }; },
  signOut(): void { write(null); },
  async signIn(email: string, password: string, clinic?: string): Promise<SessionUser> {
    const body = await send('POST', '/auth/login', { email, password, ...(clinic ? { clinic } : {}) }, null);
    const data = body as Tokens & { user: SessionUser };
    write({ accessToken: data.accessToken, refreshToken: data.refreshToken });
    return data.user;
  },
};

async function send(method: string, path: string, body: unknown, token: string | null): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, {
      method,
      headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
    });
  } catch {
    throw new CommandError('unavailable', OFFLINE, 'storage');
  }
  if (response.status === 204) return null;
  const parsed: unknown = await response.json().catch(() => null);
  if (response.ok) return parsed;
  if (response.status === 401) throw new Unauthorized(errorFromApi(401, parsed).message);
  throw errorFromApi(response.status, parsed);
}

class Unauthorized extends Error {}

let refreshing: Promise<boolean> | null = null;
/** One refresh at a time: concurrent requests that hit 401 wait for the same new token. */
function refresh(): Promise<boolean> {
  refreshing ??= (async () => {
    const tokens = read();
    if (!tokens) return false;
    try {
      const data = await send('POST', '/auth/refresh', { refreshToken: tokens.refreshToken }, null) as Tokens;
      write({ accessToken: data.accessToken, refreshToken: data.refreshToken });
      return true;
    } catch (cause) {
      if (cause instanceof Unauthorized) { write(null); return false; }
      throw cause;
    }
  })().finally(() => { refreshing = null; });
  return refreshing;
}

/** Authenticated request. Rejects only with `CommandError`; an ended session signs the person out. */
export async function api<T = unknown>(method: 'GET' | 'POST' | 'PUT' | 'DELETE', path: string, body?: unknown): Promise<T> {
  try {
    try {
      return await send(method, path, body, auth.accessToken()) as T;
    } catch (cause) {
      if (!(cause instanceof Unauthorized)) throw cause;
      if (!(await refresh())) throw cause;
      return await send(method, path, body, auth.accessToken()) as T;
    }
  } catch (cause) {
    if (cause instanceof Unauthorized) {
      write(null);
      throw new CommandError('forbidden', EXPIRED, 'storage');
    }
    throw cause;
  }
}

/** Signs in and stores the tokens; a wrong e-mail or password is a `CommandError` like any other. */
export async function signIn(email: string, password: string): Promise<SessionUser> {
  try { return await auth.signIn(email, password); }
  catch (cause) {
    if (cause instanceof Unauthorized) throw new CommandError('forbidden', cause.message || 'E-mail ou senha incorretos.');
    throw cause;
  }
}

import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import type { DemoState } from '../../src/lib/types';

/** Browser tests against the real stack: Next.js in API mode, FastAPI, PostgreSQL (seeded) and
 * a scripted Gemini. They share one database, so they run in order and each uses its own patient. */

const API = 'http://localhost:8001/api/v1';
const PASSWORD = process.env.SEED_PASSWORD || 'clinia-demo';
const digits = (value: string) => value.replace(/\D/g, '');

async function snapshot(request: APIRequestContext, email = 'marina@florescer.example'): Promise<DemoState> {
  const login = await request.post(`${API}/auth/login`, { data: { email, password: PASSWORD } });
  expect(login.ok()).toBeTruthy();
  const { accessToken } = await login.json() as { accessToken: string };
  const response = await request.get(`${API}/snapshot`, { headers: { Authorization: `Bearer ${accessToken}` } });
  expect(response.ok()).toBeTruthy();
  return await response.json() as DemoState;
}
/** Seeded patients nobody is talking to (and who do not share a phone), one per test. */
async function freePatient(request: APIRequestContext, index: number) {
  const state = await snapshot(request);
  const busy = new Set(state.conversations.map(item => item.patientId));
  const phones = new Map<string, number>();
  state.patients.forEach(item => phones.set(item.phone, (phones.get(item.phone) ?? 0) + 1));
  const free = state.patients.filter(item => !busy.has(item.id) && phones.get(item.phone) === 1);
  expect(free.length, 'seed has patients without a conversation').toBeGreaterThan(index);
  return { patient: free[index], state };
}
async function signIn(page: Page, email: string, path = '/inicio') {
  await page.goto(path);
  await page.getByLabel('E-mail').fill(email);
  await page.getByLabel('Senha').fill(PASSWORD);
  await page.getByRole('button', { name: 'Entrar' }).click();
  await expect(page.locator('.sidebar-profile').first()).toBeVisible();
}
async function openSimulator(page: Page, phone: string) {
  const simulator = await page.context().newPage();
  await simulator.goto('/simulador');
  await simulator.getByLabel('Telefone do paciente (com DDI e DDD)').fill(phone);
  return simulator;
}
async function patientSays(simulator: Page, text: string) {
  const replies = simulator.locator('.simulator-bubble.clinic');
  const before = await replies.count();
  await simulator.getByLabel('Mensagem do paciente').fill(text);
  await simulator.getByRole('button', { name: 'Enviar mensagem' }).click();
  await expect(replies).toHaveCount(before + 1);
  return replies.last();
}

test('login: senha errada, perfil da recepção sem gestão e saída', async ({ page }) => {
  await page.goto('/inicio');
  await expect(page.getByRole('heading', { name: 'Entrar no ClinIA' })).toBeVisible();
  await page.getByLabel('E-mail').fill('rafael@florescer.example');
  await page.getByLabel('Senha').fill('senha-errada');
  await page.getByRole('button', { name: 'Entrar' }).click();
  await expect(page.locator('.login-error')).toContainText(/incorret/i);

  await signIn(page, 'rafael@florescer.example');
  await expect(page.getByRole('button', { name: 'Abrir perfil de Rafael Melo' })).toBeVisible();
  // Real mode: nothing from the demonstration, and the reception profile has no management area.
  await expect(page.getByText('Ambiente demonstrativo')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Configurações' })).toHaveCount(0);
  await page.goto('/gestao/configuracoes');
  await expect(page.getByText('Área restrita à administração')).toBeVisible();

  await page.getByRole('button', { name: 'Abrir perfil de Rafael Melo' }).click();
  await expect(page.getByText('Ver como')).toHaveCount(0);
  await page.getByRole('button', { name: 'Sair' }).click();
  await expect(page.getByRole('heading', { name: 'Entrar no ClinIA' })).toBeVisible();
  // The session is gone: reloading does not bring the CRM back.
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Entrar no ClinIA' })).toBeVisible();
});

test('paciente agenda pela IA no WhatsApp e a consulta aparece na agenda e na conversa', async ({ page, request }) => {
  const { patient, state } = await freePatient(request, 0);
  const specialty = state.professionals.find(item => item.active)!.specialties[0];
  await signIn(page, 'rafael@florescer.example', '/conversas');
  const simulator = await openSimulator(page, `55${digits(patient.phone)}`);

  const offer = await patientSays(simulator, `Olá! Quero marcar uma consulta de ${specialty}`);
  await expect(offer).toContainText('Posso marcar?');
  await expect(offer).toContainText('Assistente virtual');
  const booked = await patientSays(simulator, 'Sim, pode marcar');
  await expect(booked).toContainText('Consulta agendada');

  // The server booked it for the patient identified by the phone, through the same rules as the screens.
  const after = await snapshot(request);
  const known = new Set(state.appointments.map(item => item.id));
  const appointments = after.appointments.filter(item => !known.has(item.id));
  expect(appointments).toHaveLength(1);
  expect(appointments[0].patientId).toBe(patient.id);
  expect(appointments[0]).toMatchObject({ specialty, status: 'agendada' });
  expect(await booked.innerText()).toContain(appointments[0].start);

  // CRM, without reloading: the conversation is with the AI and shows the booking.
  await page.getByRole('tab', { name: /Em atendimento/ }).click();
  await page.getByRole('searchbox').first().fill(patient.name);
  await page.getByText(patient.name).first().click();
  await expect(page.getByText('Sim, pode marcar')).toBeVisible();
  await expect(page.getByText(/Consulta agendada/).first()).toBeVisible();

  await page.goto(`/gestao/agenda?date=${appointments[0].date}`);
  await expect(page.getByText(patient.name).first()).toBeVisible();
});

test('paciente pede uma pessoa: a fila atualiza ao vivo, a recepção assume e a resposta chega ao paciente', async ({ page, request }) => {
  const { patient } = await freePatient(request, 1);
  await signIn(page, 'beatriz@florescer.example', '/conversas');
  await page.getByRole('searchbox').first().fill(patient.name);
  await expect(page.getByText(patient.name)).toHaveCount(0);

  const simulator = await openSimulator(page, `55${digits(patient.phone)}`);
  await expect(await patientSays(simulator, 'Quero falar com um atendente')).toContainText('recepção');

  // No reload on the CRM tab: the WebSocket brings the conversation to the waiting queue.
  await page.getByText(patient.name).first().click();
  await page.getByRole('button', { name: /Assumir/ }).first().click();
  const composer = page.locator('textarea').first();
  await composer.fill('Olá! Aqui é a Beatriz, da recepção.');
  await composer.press('Enter');
  await expect(page.getByText('Olá! Aqui é a Beatriz, da recepção.').first()).toBeVisible();

  const reply = simulator.locator('.simulator-bubble.clinic').last();
  await expect(reply).toContainText('Olá! Aqui é a Beatriz, da recepção.');
  await expect(reply).toContainText('Recepção');

  // With a person in charge the AI stays silent.
  const replies = await simulator.locator('.simulator-bubble.clinic').count();
  await simulator.getByLabel('Mensagem do paciente').fill('Obrigado!');
  await simulator.getByRole('button', { name: 'Enviar mensagem' }).click();
  await expect(page.getByText('Obrigado!').first()).toBeVisible();
  expect(await simulator.locator('.simulator-bubble.clinic').count()).toBe(replies);

  // Conversation assistant: the draft goes to the composer and is not sent.
  await page.getByRole('tab', { name: 'Assistente' }).click();
  await page.getByPlaceholder('Pergunte sobre esta conversa…').fill('Rascunhe uma resposta');
  await page.getByRole('button', { name: 'Perguntar' }).click();
  await expect(page.getByText('Deixei um rascunho de resposta para você revisar.')).toBeVisible();
  await page.getByRole('button', { name: /Inserir/ }).last().click();
  await expect(composer).toHaveValue(/Já estou verificando para você\./);
  await expect(simulator.locator('.simulator-bubble.clinic')).toHaveCount(replies);
});

test('assistente interno: responde com os dados do servidor e a remarcação só vale após confirmar', async ({ page, request }) => {
  await signIn(page, 'marina@florescer.example');
  await page.getByRole('button', { name: 'Assistente IA' }).first().click();
  await expect(page.getByText('Respostas simuladas')).toHaveCount(0);
  const ask = async (question: string) => {
    await page.getByPlaceholder('O que você quer explorar?').fill(question);
    await page.getByRole('button', { name: 'Enviar pergunta' }).click();
  };
  await ask('Como está a operação hoje?');
  await expect(page.locator('.assistant-answer').last()).toContainText(/Hoje há \d+ consultas na agenda/);

  const before = await snapshot(request);
  await ask('Remarque a próxima consulta agendada');
  await expect(page.locator('.assistant-answer').last()).toContainText('Preparei a remarcação');
  const confirm = page.getByRole('button', { name: 'Confirmar remarcação' });
  await expect(confirm).toBeVisible();
  // A proposal changes nothing by itself.
  const proposed = await snapshot(request);
  const key = (state: DemoState) => state.appointments.map(item => `${item.id}:${item.date}:${item.start}`).sort().join('|');
  expect(key(proposed)).toBe(key(before));

  await confirm.click();
  await expect(page.getByText('Remarcação confirmada.')).toBeVisible();
  const after = await snapshot(request);
  const moved = after.appointments.filter(item => { const old = before.appointments.find(other => other.id === item.id); return old && (old.date !== item.date || old.start !== item.start); });
  expect(moved).toHaveLength(1);
});

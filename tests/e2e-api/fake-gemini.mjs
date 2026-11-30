// Stand-in for the Gemini REST API in the full-stack browser tests. The backend runs with
// AGENT_PROVIDER=gemini and GEMINI_API_BASE_URL pointing here, so the real provider, agent loop
// and tools are exercised; only the model's decisions are scripted. Stateless: every answer is
// derived from the request (conversation so far + tool results), like the real API.
import { createServer } from 'node:http';

const port = Number(process.env.FAKE_GEMINI_PORT || 8099);
const plain = value => String(value ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const text = value => ({ candidates: [{ content: { role: 'model', parts: [{ text: value }] }, finishReason: 'STOP' }], usageMetadata: { promptTokenCount: 10, candidatesTokenCount: 5 } });
const call = (name, args = {}) => ({ candidates: [{ content: { role: 'model', parts: [{ functionCall: { name, args } }] }, finishReason: 'STOP' }], usageMetadata: { promptTokenCount: 10, candidatesTokenCount: 5 } });
/** Date in the clinic's time zone, `days` from today, as yyyy-mm-dd. */
const day = (days = 0) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Recife' }).format(new Date(Date.now() + days * 86_400_000));
const slotStart = slot => typeof slot === 'string' ? slot : slot?.start;
const brDate = iso => iso.split('-').reverse().join('/');

function decide(body) {
  const tools = new Set((body.tools ?? []).flatMap(group => (group.functionDeclarations ?? []).map(tool => tool.name)));
  const contents = body.contents ?? [];
  const texts = contents.filter(item => item.role === 'user').flatMap(item => (item.parts ?? []).filter(part => typeof part.text === 'string').map(part => part.text));
  const question = texts.at(-1) ?? '';
  const asked = plain(question);
  // Tool results of the current run only: everything after the last text the person wrote.
  const lastText = contents.findLastIndex(item => item.role === 'user' && (item.parts ?? []).some(part => typeof part.text === 'string'));
  const results = contents.slice(lastText + 1).flatMap(item => (item.parts ?? []).filter(part => part.functionResponse).map(part => part.functionResponse));
  const last = results.at(-1);
  const failed = last?.response?.erro;
  if (failed) return tools.has('encaminhar_para_recepcao') && last.name !== 'encaminhar_para_recepcao' ? call('encaminhar_para_recepcao', { reason: 'Não foi possível concluir pelo assistente' }) : text(`Não consegui concluir: ${failed}`);

  if (tools.has('agendar_consulta')) return patient({ texts, asked, last, results });
  return staff({ tools, asked, last, results });
}

/** Patient agent: knowledge answers, booking in two messages (offer, then confirm) and handoff. */
function patient({ texts, asked, last }) {
  if (last?.name === 'encaminhar_para_recepcao') return text('Vou passar sua conversa para a recepção, que continua o atendimento.');
  if (last?.name === 'consultar_base_de_conhecimento') {
    const found = last.response.results?.[0];
    return text(found ? `${found.title}: ${found.content ?? found.text ?? ''}`.trim() : 'Não encontrei essa informação. Posso chamar a recepção?');
  }
  if (last?.name === 'agendar_consulta') {
    const booked = last.response.appointment;
    return text(`Consulta agendada: ${booked.specialty} com ${booked.professional} em ${brDate(booked.date)} às ${booked.start}.`);
  }
  const confirming = /^(sim|pode|confirmo|isso)\b/.test(asked);
  if (last?.name === 'buscar_horarios_livres') {
    const option = last.response.options?.[0];
    if (!option) return text('Não encontrei horários livres nos próximos dias. Quer que eu chame a recepção?');
    const start = slotStart(option.slots[0]);
    if (confirming) return call('agendar_consulta', { professionalId: option.professionalId, specialty: last.response.specialty, date: option.date, start });
    return text(`Tenho ${brDate(option.date)} às ${start} com ${option.professional}. Posso marcar?`);
  }
  if (/atendente|pessoa|humano/.test(asked)) return call('encaminhar_para_recepcao', { reason: 'Paciente pediu atendimento humano' });
  if (/convenio|endereco|estacionamento|aceita/.test(asked)) return call('consultar_base_de_conhecimento', { query: texts.at(-1) });
  // "Sim" refers to the specialty asked for earlier in the session.
  const request = confirming ? texts.map(plain).findLast(item => /consulta (de|com) /.test(item)) : asked;
  const specialty = request?.match(/consulta (?:de|com) ([a-z ]+?)(?:[.,!?]|$)/)?.[1]?.trim();
  if (specialty) return call('buscar_horarios_livres', { specialty, from: day(1), to: day(10) });
  return text('Posso ajudar com horários, agendamentos e informações da clínica. O que você precisa?');
}

/** Reception assistant: read-only summary, a draft for the open conversation and a reschedule proposal. */
function staff({ tools, asked, last, results }) {
  if (last?.name === 'resumir_operacao') return text(`Hoje há ${last.response.totalAppointments} consultas na agenda e ${last.response.conversationsWaitingForStaff} conversas aguardando a recepção.`);
  if (last?.name === 'rascunhar_resposta') return text('Deixei um rascunho de resposta para você revisar.');
  if (last?.name === 'propor_remarcacao') return text('Preparei a remarcação. Confirme na tela para aplicar.');
  if (last?.name === 'listar_consultas') {
    const appointment = last.response.appointments?.[0];
    if (!appointment) return text('Não encontrei consultas agendadas para remarcar.');
    return call('buscar_horarios_livres', { specialty: appointment.specialty, professionalId: appointment.professionalId, from: appointment.date, to: day(14) });
  }
  if (last?.name === 'buscar_horarios_livres') {
    const appointment = results.find(result => result.name === 'listar_consultas')?.response.appointments?.[0];
    const option = last.response.options?.[0];
    if (!appointment || !option) return text('Não encontrei um horário livre para sugerir.');
    return call('propor_remarcacao', { appointmentId: appointment.appointmentId, date: option.date, start: slotStart(option.slots[0]), professionalId: option.professionalId });
  }
  if (/rascunh/.test(asked) && tools.has('rascunhar_resposta')) return call('rascunhar_resposta', { text: 'Olá! Aqui é da recepção. Já estou verificando para você.' });
  if (/remar/.test(asked)) return call('listar_consultas', { from: day(1), to: day(14), status: 'agendada' });
  return call('resumir_operacao', {});
}

createServer((request, response) => {
  let raw = '';
  request.on('data', chunk => { raw += chunk; });
  request.on('end', () => {
    if (request.method !== 'POST') { response.writeHead(200, { 'Content-Type': 'application/json' }).end('{"status":"ok"}'); return; }
    try {
      response.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(decide(JSON.parse(raw))));
    } catch (error) {
      response.writeHead(500, { 'Content-Type': 'application/json' }).end(JSON.stringify({ error: { message: String(error) } }));
    }
  });
}).listen(port, () => console.log(`fake gemini on ${port}`));

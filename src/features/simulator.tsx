'use client';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowUp } from 'lucide-react';
import { Button, EmptyState, PageHeading } from '@/components/ui';
import { apiBaseUrl, isDemo } from '@/lib/data/mode';

type Bubble = { key: string; from: 'patient' | 'clinic'; text: string; sender?: string };
type Reply = { id: number; text: string; sender: string };
const POLL_MS = 1500;
const onlyDigits = (value: string) => value.replace(/\D/g, '');

/** Stand-in for the patient's phone: messages go through the same server flow as the WhatsApp
 * webhook (conversation, AI agent, handoff) and the clinic's replies come back here. */
export function Simulator() {
  const [phone, setPhone] = useState('5581999990001');
  const [name, setName] = useState('');
  const [text, setText] = useState('');
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const after = useRef(0);
  const end = useRef<HTMLDivElement>(null);
  const digits = onlyDigits(phone);
  const valid = digits.length >= 8 && digits.length <= 15;

  // A different number is a different patient: start a clean thread and read its replies.
  useEffect(() => {
    if (isDemo || !valid) return;
    let active = true;
    after.current = 0;
    setBubbles([]);
    const poll = async () => {
      try {
        const response = await fetch(`${apiBaseUrl}/simulator/messages?phone=${digits}&after=${after.current}`, { cache: 'no-store' });
        if (!response.ok || !active) return;
        const { messages } = await response.json() as { messages: Reply[] };
        if (!active || messages.length === 0) return;
        after.current = Math.max(after.current, ...messages.map(message => message.id));
        setBubbles(current => [...current, ...messages.map(message => ({ key: `r${message.id}`, from: 'clinic' as const, text: message.text, sender: message.sender }))]);
      } catch { /* the next poll tries again */ }
    };
    void poll();
    const timer = setInterval(poll, POLL_MS);
    return () => { active = false; clearInterval(timer); };
  }, [digits, valid]);
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [bubbles]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const body = text.trim();
    if (!body || !valid || busy) return;
    setBusy(true); setError('');
    try {
      const response = await fetch(`${apiBaseUrl}/simulator/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ phone: digits, text: body, ...(name.trim() ? { name: name.trim() } : {}) }) });
      if (!response.ok) throw new Error(response.status === 404 ? 'O simulador está desligado no servidor.' : 'O servidor não aceitou a mensagem.');
      setBubbles(current => [...current, { key: crypto.randomUUID(), from: 'patient', text: body }]);
      setText('');
    } catch (cause) {
      setError(cause instanceof TypeError ? 'Não foi possível falar com o servidor.' : cause instanceof Error ? cause.message : 'Não foi possível enviar.');
    } finally { setBusy(false); }
  }

  if (isDemo) return <div className="page-stack"><PageHeading title="Simulador de WhatsApp" /><EmptyState title="Disponível com o servidor" description="No modo demonstração, use “Simular mensagem recebida” dentro de uma conversa." /></div>;
  return <div className="page-stack simulator-page">
    <PageHeading title="Simulador de WhatsApp" description="Escreva como paciente. A mensagem segue o mesmo caminho do WhatsApp: conversa, IA e recepção." />
    <div className="simulator-fields">
      <label className="field"><span>Telefone do paciente (com DDI e DDD)</span><input inputMode="numeric" value={phone} onChange={event => setPhone(event.target.value)} aria-invalid={!valid} /></label>
      <label className="field"><span>Nome no WhatsApp (opcional)</span><input value={name} onChange={event => setName(event.target.value)} maxLength={100} /></label>
    </div>
    <section className="simulator-phone card" aria-label="Conversa simulada">
      <div className="simulator-thread" aria-live="polite">
        {bubbles.length === 0 && <p className="muted small">Nenhuma mensagem ainda. Um número novo começa como contato sem cadastro.</p>}
        {bubbles.map(bubble => <div key={bubble.key} className={`simulator-bubble ${bubble.from}`}>
          {bubble.from === 'clinic' && <small>{bubble.sender === 'ai' ? 'Assistente virtual' : 'Recepção'}</small>}
          <p>{bubble.text}</p>
        </div>)}
        <div ref={end} />
      </div>
      {error && <p className="login-error" role="alert">{error}</p>}
      <form className="simulator-compose" onSubmit={send}>
        <label className="sr-only" htmlFor="simulator-text">Mensagem do paciente</label>
        <input id="simulator-text" placeholder="Mensagem do paciente…" value={text} onChange={event => setText(event.target.value)} maxLength={4096} autoComplete="off" />
        <Button type="submit" size="icon" aria-label="Enviar mensagem" disabled={!text.trim() || !valid || busy}><ArrowUp size={18} /></Button>
      </form>
    </section>
  </div>;
}

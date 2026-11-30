-- Integração backend: papel da aplicação, campos de canal/identidade e tabelas de IA.
SET search_path TO clinia, public;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clinia_app') THEN
    CREATE ROLE clinia_app NOLOGIN;
  END IF;
END $$;

ALTER TABLE clinics ADD COLUMN slug text;
UPDATE clinics SET slug = 'clinica-' || left(id::text, 8) WHERE slug IS NULL;
ALTER TABLE clinics ALTER COLUMN slug SET NOT NULL;
ALTER TABLE clinics ADD CONSTRAINT clinics_slug_format CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$');
CREATE UNIQUE INDEX clinics_slug ON clinics(slug);
ALTER TABLE clinics ADD COLUMN whatsapp_phone_number_id text;
CREATE UNIQUE INDEX clinics_whatsapp_number ON clinics(whatsapp_phone_number_id) WHERE whatsapp_phone_number_id IS NOT NULL;

ALTER TABLE users ADD COLUMN job_title text NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN last_login_at timestamptz;

ALTER TABLE messages ADD COLUMN attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0);
ALTER TABLE conversations ADD COLUMN channel text NOT NULL DEFAULT 'whatsapp' CHECK (channel IN ('whatsapp','simulator'));
ALTER TABLE conversations ADD COLUMN contact_phone text;
CREATE INDEX conversations_contact ON conversations(clinic_id, channel, contact_phone);

-- Idempotência do webhook e status de entrega. Chega antes de a clínica ser conhecida,
-- por isso não tem clinic_id nem RLS; guarda apenas identificadores, nunca conteúdo.
CREATE TABLE channel_messages (
 channel text NOT NULL CHECK (channel IN ('whatsapp','simulator')),
 direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
 external_id text NOT NULL CHECK (btrim(external_id) <> ''),
 phone text, status text, occurred_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (channel, direction, external_id)
);
CREATE INDEX channel_last_inbound ON channel_messages(channel, phone, occurred_at DESC) WHERE direction = 'inbound';

CREATE TABLE assistant_entries (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), clinic_id uuid NOT NULL REFERENCES clinics(id),
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(clinic_id,id),
 user_id uuid NOT NULL, question text NOT NULL CHECK (btrim(question) <> ''), answer text NOT NULL,
 context text NOT NULL DEFAULT '', period text NOT NULL DEFAULT '', links jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(links)='array'),
 FOREIGN KEY(clinic_id,user_id) REFERENCES users(clinic_id,id)
);
CREATE INDEX assistant_history ON assistant_entries(clinic_id, user_id, created_at);

-- Execuções dos agentes de IA: quais ferramentas rodaram e o desfecho. Sem texto de mensagem.
CREATE TABLE ai_runs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), clinic_id uuid NOT NULL REFERENCES clinics(id),
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(clinic_id,id),
 agent text NOT NULL CHECK (agent IN ('patient','internal')), session_id uuid, user_id uuid,
 provider text NOT NULL, model text NOT NULL DEFAULT '',
 tool_calls jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(tool_calls)='array'),
 outcome text NOT NULL CHECK (outcome IN ('replied','handoff','error')), error text,
 latency_ms integer, input_tokens integer, output_tokens integer,
 FOREIGN KEY(clinic_id,session_id) REFERENCES conversation_sessions(clinic_id,id),
 FOREIGN KEY(clinic_id,user_id) REFERENCES users(clinic_id,id)
);
CREATE INDEX ai_runs_history ON ai_runs(clinic_id, agent, created_at);

ALTER TABLE assistant_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE assistant_entries FORCE ROW LEVEL SECURITY;
CREATE POLICY clinic_isolation ON assistant_entries USING (clinic_id = nullif(current_setting('clinia.clinic_id',true),'')::uuid) WITH CHECK (clinic_id = nullif(current_setting('clinia.clinic_id',true),'')::uuid);
ALTER TABLE ai_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_runs FORCE ROW LEVEL SECURITY;
CREATE POLICY clinic_isolation ON ai_runs USING (clinic_id = nullif(current_setting('clinia.clinic_id',true),'')::uuid) WITH CHECK (clinic_id = nullif(current_setting('clinia.clinic_id',true),'')::uuid);

-- Papel da aplicação (database/README.md): sem DELETE, TRUNCATE, DDL ou BYPASSRLS.
GRANT USAGE ON SCHEMA clinia TO clinia_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA clinia TO clinia_app;
REVOKE UPDATE ON audit_events FROM clinia_app;
-- Substituir conjuntos (disponibilidade, horários, especialidades) e remover bloqueios exige DELETE.
GRANT DELETE ON clinic_hours, professional_availability, professional_specialties TO clinia_app;

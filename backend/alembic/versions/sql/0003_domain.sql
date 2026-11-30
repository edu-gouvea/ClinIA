-- Domínio: vínculo de especialidade inativável e histórico de capacidade da agenda.
SET search_path TO clinia, public;

-- Consultas referenciam (profissional, especialidade): o vínculo é inativado, nunca apagado.
ALTER TABLE professional_specialties ADD COLUMN active boolean NOT NULL DEFAULT true;

-- Disponibilidade efetiva de cada dia já encerrado (horário da clínica ∩ profissional − bloqueios).
-- Mantém os indicadores estáveis depois de mudanças de escala ou inativações.
CREATE TABLE availability_snapshots (
 clinic_id uuid NOT NULL REFERENCES clinics(id), professional_id uuid NOT NULL, day date NOT NULL,
 intervals jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(intervals)='array'),
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (clinic_id, professional_id, day),
 FOREIGN KEY(clinic_id,professional_id) REFERENCES professionals(clinic_id,id)
);
ALTER TABLE availability_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE availability_snapshots FORCE ROW LEVEL SECURITY;
CREATE POLICY clinic_isolation ON availability_snapshots USING (clinic_id = nullif(current_setting('clinia.clinic_id',true),'')::uuid) WITH CHECK (clinic_id = nullif(current_setting('clinia.clinic_id',true),'')::uuid);
GRANT SELECT, INSERT ON availability_snapshots TO clinia_app;
REVOKE DELETE ON professional_specialties FROM clinia_app;

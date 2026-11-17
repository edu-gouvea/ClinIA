"""Seed idempotente para desenvolvimento e demonstração.

Uso: make seed
Senha dos usuários: variável de ambiente SEED_PASSWORD (padrão: clinia123)
"""

import asyncio
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models import (  # noqa: F401 — registra metadados
    Appointment,
    AvailabilityBlock,
    AvailabilityRule,
    Clinic,
    Conversation,
    Insurance,
    KnowledgeDocument,
    Message,
    Patient,
    Professional,
    Specialty,
    User,
    professional_specialties,
)
from app.models.appointment import AppointmentSource, AppointmentStatus, PaymentType
from app.models.knowledge import KnowledgeCategory
from app.models.user import UserRole

try:
    from pwdlib import PasswordHash
    from pwdlib.hashers.argon2 import Argon2Hasher

    _hasher = PasswordHash([Argon2Hasher()])

    def hash_password(pwd: str) -> str:
        return _hasher.hash(pwd)

except ImportError:
    import hashlib

    def hash_password(pwd: str) -> str:  # type: ignore[misc]
        return "plain:" + hashlib.sha256(pwd.encode()).hexdigest()


settings = get_settings()
_engine = create_async_engine(settings.database_url, echo=False)
AsyncSessionLocal = sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)  # type: ignore[call-overload]


async def _get_or_create_clinic(session: AsyncSession, slug: str, defaults: dict) -> Clinic:
    result = await session.execute(select(Clinic).where(Clinic.slug == slug))
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = Clinic(slug=slug, **defaults)
        session.add(obj)
        await session.flush()
    return obj


async def _get_or_create_user(session: AsyncSession, email: str, defaults: dict) -> User:
    result = await session.execute(select(User).where(User.email == email))
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = User(email=email, **defaults)
        session.add(obj)
        await session.flush()
    return obj


async def _get_or_create_specialty(
    session: AsyncSession, clinic_id, name: str, defaults: dict
) -> Specialty:
    result = await session.execute(
        select(Specialty).where(
            Specialty.clinic_id == clinic_id, Specialty.name == name
        )
    )
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = Specialty(clinic_id=clinic_id, name=name, **defaults)
        session.add(obj)
        await session.flush()
    return obj


async def _get_or_create_insurance(
    session: AsyncSession, clinic_id, name: str
) -> Insurance:
    result = await session.execute(
        select(Insurance).where(
            Insurance.clinic_id == clinic_id, Insurance.name == name
        )
    )
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = Insurance(clinic_id=clinic_id, name=name)
        session.add(obj)
        await session.flush()
    return obj


async def _get_or_create_professional(
    session: AsyncSession, clinic_id, name: str, defaults: dict
) -> Professional:
    result = await session.execute(
        select(Professional).where(
            Professional.clinic_id == clinic_id, Professional.name == name
        )
    )
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = Professional(clinic_id=clinic_id, name=name, **defaults)
        session.add(obj)
        await session.flush()
    return obj


async def _get_or_create_patient(
    session: AsyncSession, clinic_id, phone: str, defaults: dict
) -> Patient:
    result = await session.execute(
        select(Patient).where(
            Patient.clinic_id == clinic_id, Patient.phone == phone
        )
    )
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = Patient(clinic_id=clinic_id, phone=phone, **defaults)
        session.add(obj)
        await session.flush()
    return obj


async def _ensure_availability_rule(
    session: AsyncSession, clinic_id, professional_id, weekday: int, start: time, end: time
) -> None:
    result = await session.execute(
        select(AvailabilityRule).where(
            AvailabilityRule.clinic_id == clinic_id,
            AvailabilityRule.professional_id == professional_id,
            AvailabilityRule.weekday == weekday,
        )
    )
    if result.scalar_one_or_none() is None:
        session.add(
            AvailabilityRule(
                clinic_id=clinic_id,
                professional_id=professional_id,
                weekday=weekday,
                start_time=start,
                end_time=end,
            )
        )


async def _ensure_knowledge_doc(
    session: AsyncSession, clinic_id, title: str, category: str, content: str
) -> None:
    result = await session.execute(
        select(KnowledgeDocument).where(
            KnowledgeDocument.clinic_id == clinic_id,
            KnowledgeDocument.title == title,
        )
    )
    if result.scalar_one_or_none() is None:
        session.add(
            KnowledgeDocument(
                clinic_id=clinic_id,
                title=title,
                category=category,
                content=content,
            )
        )


async def _ensure_appointment(
    session: AsyncSession, clinic_id, patient_id, professional_id, specialty_id,
    specialty_name: str, starts_at: datetime, ends_at: datetime, status: str,
    payment_type: str, source: str, insurance_id=None,
    rescheduled_from_id=None, cancellation_reason: str | None = None,
) -> Appointment:
    result = await session.execute(
        select(Appointment).where(
            Appointment.clinic_id == clinic_id,
            Appointment.patient_id == patient_id,
            Appointment.starts_at == starts_at,
        )
    )
    obj = result.scalar_one_or_none()
    if obj is None:
        obj = Appointment(
            clinic_id=clinic_id,
            patient_id=patient_id,
            professional_id=professional_id,
            specialty_id=specialty_id,
            specialty_name=specialty_name,
            starts_at=starts_at,
            ends_at=ends_at,
            status=status,
            payment_type=payment_type,
            source=source,
            insurance_id=insurance_id,
            rescheduled_from_id=rescheduled_from_id,
            cancellation_reason=cancellation_reason,
        )
        session.add(obj)
        await session.flush()
    return obj


def _next_weekday(weekday: int) -> datetime:
    """Retorna o próximo dia da semana (0=segunda) como datetime UTC às 09:00."""
    today = datetime.now(UTC).date()
    days_ahead = weekday - today.weekday()
    if days_ahead <= 0:
        days_ahead += 7
    target = today + timedelta(days=days_ahead)
    return datetime(target.year, target.month, target.day, 9, 0, tzinfo=UTC)


def _past_datetime(days_ago: int, hour: int = 9) -> datetime:
    d = datetime.now(UTC).date() - timedelta(days=days_ago)
    return datetime(d.year, d.month, d.day, hour, 0, tzinfo=UTC)


async def seed_clinica_exemplo(session: AsyncSession, pwd_hash: str) -> dict:
    """Clínica principal para demonstração."""
    logins: dict[str, str] = {}

    # --- Clínica ---
    clinic = await _get_or_create_clinic(
        session,
        slug="clinica-exemplo",
        defaults={
            "name": "Clínica Exemplo",
            "timezone": "America/Fortaleza",
            "address": "Av. Epitácio Pessoa, 1000, João Pessoa - PB",
            "phone": "+5583900000000",
            "settings": {
                "min_booking_notice_hours": 2,
                "min_cancel_notice_hours": 24,
                "booking_window_days": 30,
                "clinic_hours": [
                    {"weekday": d, "start": "08:00", "end": "18:00"}
                    for d in range(5)  # seg-sex
                ],
            },
        },
    )

    # --- Usuários ---
    admin = await _get_or_create_user(
        session,
        "admin@clinicaexemplo.com",
        {
            "clinic_id": clinic.id,
            "name": "Marina Costa",
            "password_hash": pwd_hash,
            "role": UserRole.ADMIN,
        },
    )
    logins["Admin (Clínica Exemplo)"] = "admin@clinicaexemplo.com"

    att1 = await _get_or_create_user(
        session,
        "atendente1@clinicaexemplo.com",
        {
            "clinic_id": clinic.id,
            "name": "Carla Oliveira",
            "password_hash": pwd_hash,
            "role": UserRole.ATTENDANT,
        },
    )
    logins["Atendente 1 (Clínica Exemplo)"] = "atendente1@clinicaexemplo.com"

    att2 = await _get_or_create_user(
        session,
        "atendente2@clinicaexemplo.com",
        {
            "clinic_id": clinic.id,
            "name": "Rafael Souza",
            "password_hash": pwd_hash,
            "role": UserRole.ATTENDANT,
        },
    )
    logins["Atendente 2 (Clínica Exemplo)"] = "atendente2@clinicaexemplo.com"

    # Usuários dos profissionais com login
    user_drclara = await _get_or_create_user(
        session,
        "dra.clara@clinicaexemplo.com",
        {
            "clinic_id": clinic.id,
            "name": "Dra. Clara Mendes",
            "password_hash": pwd_hash,
            "role": UserRole.PROFESSIONAL,
        },
    )
    logins["Profissional Clara (Clínica Exemplo)"] = "dra.clara@clinicaexemplo.com"

    user_drbruno = await _get_or_create_user(
        session,
        "dr.bruno@clinicaexemplo.com",
        {
            "clinic_id": clinic.id,
            "name": "Dr. Bruno Alves",
            "password_hash": pwd_hash,
            "role": UserRole.PROFESSIONAL,
        },
    )
    logins["Profissional Bruno (Clínica Exemplo)"] = "dr.bruno@clinicaexemplo.com"

    # --- Especialidades ---
    sp_cg = await _get_or_create_specialty(session, clinic.id, "Clínica Geral", {})
    sp_cardio = await _get_or_create_specialty(session, clinic.id, "Cardiologia", {})
    sp_derm = await _get_or_create_specialty(session, clinic.id, "Dermatologia", {})
    sp_odonto = await _get_or_create_specialty(session, clinic.id, "Odontologia", {})

    # --- Convênios ---
    ins_viva = await _get_or_create_insurance(session, clinic.id, "Viva Saúde")
    ins_unimed = await _get_or_create_insurance(session, clinic.id, "Unimed")
    ins_amil = await _get_or_create_insurance(session, clinic.id, "Amil")

    # --- Profissionais ---
    prof_clara = await _get_or_create_professional(
        session,
        clinic.id,
        "Dra. Clara Mendes",
        {
            "user_id": user_drclara.id,
            "registration_number": "CRM/PB 123456",
            "color": "#266b53",
            "appointment_duration_minutes": 30,
        },
    )
    prof_bruno = await _get_or_create_professional(
        session,
        clinic.id,
        "Dr. Bruno Alves",
        {
            "user_id": user_drbruno.id,
            "registration_number": "CRM/PB 654321",
            "color": "#5b4fcf",
            "appointment_duration_minutes": 40,
        },
    )
    prof_ana = await _get_or_create_professional(
        session,
        clinic.id,
        "Dra. Ana Lima",
        {
            "registration_number": "CRO/PB 11111",
            "color": "#b44f8a",
            "appointment_duration_minutes": 50,
        },
    )
    prof_pedro = await _get_or_create_professional(
        session,
        clinic.id,
        "Dr. Pedro Nunes",
        {
            "registration_number": "CRM/PB 789012",
            "color": "#b87333",
            "appointment_duration_minutes": 30,
        },
    )

    # Vincula especialidades (idempotente: substitui via delete+insert seria safer mas
    # para seed podemos verificar se a associação já existe)
    await session.flush()

    # --- Agenda semanal ---
    # Clara: seg-sex 08:00-12:00 e 14:00-18:00
    for wd in range(5):
        await _ensure_availability_rule(session, clinic.id, prof_clara.id, wd, time(8, 0), time(12, 0))
        await _ensure_availability_rule(session, clinic.id, prof_clara.id, wd, time(14, 0), time(18, 0))
    # Bruno: ter-qui 09:00-13:00
    for wd in [1, 2, 3]:
        await _ensure_availability_rule(session, clinic.id, prof_bruno.id, wd, time(9, 0), time(13, 0))
    # Ana: seg-qua 10:00-16:00
    for wd in [0, 1, 2]:
        await _ensure_availability_rule(session, clinic.id, prof_ana.id, wd, time(10, 0), time(16, 0))
    # Pedro: ter-sex 08:00-12:00 e 13:00-17:00
    for wd in [1, 2, 3, 4]:
        await _ensure_availability_rule(session, clinic.id, prof_pedro.id, wd, time(8, 0), time(12, 0))
        await _ensure_availability_rule(session, clinic.id, prof_pedro.id, wd, time(13, 0), time(17, 0))

    await session.flush()

    # --- Bloqueio da clínica (feriado municipal) e bloqueio de profissional ---
    # Feriado próxima terça (recesso da clínica, sem professional_id)
    next_tue = _next_weekday(1)  # terça-feira
    holiday_start = next_tue.replace(hour=0, minute=0, second=0)
    holiday_end = next_tue.replace(hour=23, minute=59, second=0)
    result = await session.execute(
        select(AvailabilityBlock).where(
            AvailabilityBlock.clinic_id == clinic.id,
            AvailabilityBlock.professional_id.is_(None),
            AvailabilityBlock.starts_at == holiday_start,
        )
    )
    if result.scalar_one_or_none() is None:
        session.add(
            AvailabilityBlock(
                clinic_id=clinic.id,
                professional_id=None,
                starts_at=holiday_start,
                ends_at=holiday_end,
                reason="Feriado municipal",
                created_by_user_id=admin.id,
            )
        )

    # Bloqueio de dia inteiro do Dr. Bruno (p/ congresso)
    block_start = _next_weekday(3).replace(hour=0, minute=0, second=0)  # quinta
    block_end = block_start.replace(hour=23, minute=59, second=0)
    result = await session.execute(
        select(AvailabilityBlock).where(
            AvailabilityBlock.clinic_id == clinic.id,
            AvailabilityBlock.professional_id == prof_bruno.id,
            AvailabilityBlock.starts_at == block_start,
        )
    )
    if result.scalar_one_or_none() is None:
        session.add(
            AvailabilityBlock(
                clinic_id=clinic.id,
                professional_id=prof_bruno.id,
                starts_at=block_start,
                ends_at=block_end,
                reason="Congresso de Cardiologia",
                created_by_user_id=admin.id,
            )
        )

    await session.flush()

    # --- Base de conhecimento (8 documentos) ---
    docs = [
        (
            "Endereço e como chegar",
            KnowledgeCategory.GENERAL,
            "A Clínica Exemplo fica na Av. Epitácio Pessoa, 1000, João Pessoa - PB, "
            "próximo ao calçadão de Tambaú. Estacionamento próprio no subsolo. "
            "Acesso por ônibus: linhas 510 e 520, parada Clínica Exemplo.",
        ),
        (
            "Horário de funcionamento",
            KnowledgeCategory.GENERAL,
            "Segunda a sexta-feira das 08h às 18h. Sábados e domingos fechado. "
            "Em feriados municipais e estaduais não há atendimento.",
        ),
        (
            "Política de cancelamento",
            KnowledgeCategory.POLICY,
            "Cancelamentos devem ser feitos com pelo menos 24 horas de antecedência. "
            "Faltas sem aviso prévio podem resultar em bloqueio temporário do agendamento online.",
        ),
        (
            "Preparação para exame de sangue",
            KnowledgeCategory.PREPARATION,
            "Para exames de sangue em jejum é necessário ficar pelo menos 8 horas sem comer. "
            "Pode tomar água normalmente. Informe ao médico sobre medicamentos em uso. "
            "Traga documento com foto e carteirinha do convênio.",
        ),
        (
            "O que levar na primeira consulta",
            KnowledgeCategory.PREPARATION,
            "Na primeira consulta traga: documento de identidade com foto, cartão do convênio, "
            "exames anteriores relevantes, lista de medicamentos em uso e histórico médico resumido. "
            "Chegue 15 minutos antes do horário marcado.",
        ),
        (
            "Convênios aceitos",
            KnowledgeCategory.GENERAL,
            "Aceitamos os convênios: Viva Saúde, Unimed e Amil. "
            "Consultas particulares também são atendidas. "
            "Para outros convênios, entre em contato para verificar disponibilidade.",
        ),
        (
            "Valores da consulta particular",
            KnowledgeCategory.PRICING,
            "Consulta de Clínica Geral: R$ 180,00. "
            "Consulta de Cardiologia: R$ 250,00. "
            "Consulta de Dermatologia: R$ 220,00. "
            "Consulta Odontológica: R$ 150,00. "
            "Pagamento em dinheiro, cartão de débito ou crédito.",
        ),
        (
            "Perguntas frequentes",
            KnowledgeCategory.FAQ,
            "P: Posso remarcar minha consulta? R: Sim, entre em contato com até 24h de antecedência. "
            "P: A clínica atende emergências? R: Não, somos uma clínica de consultas agendadas. "
            "P: Como recebo a confirmação? R: Por WhatsApp no número cadastrado. "
            "P: Posso levar acompanhante? R: Sim, um acompanhante por consulta.",
        ),
    ]
    for title, cat, content in docs:
        await _ensure_knowledge_doc(session, clinic.id, title, str(cat), content)

    await session.flush()

    # --- Pacientes ---
    p1 = await _get_or_create_patient(
        session, clinic.id, "+5583900000101",
        {"name": "Ana Beatriz Santos", "birth_date": date(1990, 3, 15), "email": "ana@example.com"},
    )
    p2 = await _get_or_create_patient(
        session, clinic.id, "+5583900000102",
        {"name": "Carlos Eduardo Lima", "birth_date": date(1975, 7, 22)},
    )
    p3 = await _get_or_create_patient(
        session, clinic.id, "+5583900000103",
        {"name": "Fernanda Rodrigues", "birth_date": date(1988, 11, 8)},
    )
    p4 = await _get_or_create_patient(
        session, clinic.id, "+5583900000104",
        {"name": "João Henrique Neto", "birth_date": date(2001, 5, 30)},
    )
    p5 = await _get_or_create_patient(
        session, clinic.id, "+5583900000105",
        {"name": "Marcia Vieira", "birth_date": date(1965, 9, 2)},
    )

    await session.flush()

    # --- Agendamentos em status variados ---
    next_mon = _next_weekday(0)
    next_wed = _next_weekday(2)

    # 1. Pendente (futuro)
    await _ensure_appointment(
        session, clinic.id, p1.id, prof_clara.id, sp_cg.id,
        "Clínica Geral",
        starts_at=next_mon.replace(hour=9, minute=0),
        ends_at=next_mon.replace(hour=9, minute=30),
        status=AppointmentStatus.PENDING,
        payment_type=PaymentType.INSURANCE,
        source=AppointmentSource.DASHBOARD,
        insurance_id=ins_viva.id,
    )
    # 2. Confirmado (futuro)
    await _ensure_appointment(
        session, clinic.id, p2.id, prof_clara.id, sp_cg.id,
        "Clínica Geral",
        starts_at=next_mon.replace(hour=10, minute=0),
        ends_at=next_mon.replace(hour=10, minute=30),
        status=AppointmentStatus.CONFIRMED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
    )
    # 3. Realizado (passado)
    await _ensure_appointment(
        session, clinic.id, p3.id, prof_clara.id, sp_cg.id,
        "Clínica Geral",
        starts_at=_past_datetime(5, 9),
        ends_at=_past_datetime(5, 9) + timedelta(minutes=30),
        status=AppointmentStatus.COMPLETED,
        payment_type=PaymentType.INSURANCE,
        source=AppointmentSource.AGENT,
        insurance_id=ins_unimed.id,
    )
    # 4. Falta (passado)
    await _ensure_appointment(
        session, clinic.id, p4.id, prof_bruno.id, sp_cardio.id,
        "Cardiologia",
        starts_at=_past_datetime(10, 9),
        ends_at=_past_datetime(10, 9) + timedelta(minutes=40),
        status=AppointmentStatus.NO_SHOW,
        payment_type=PaymentType.INSURANCE,
        source=AppointmentSource.DASHBOARD,
        insurance_id=ins_amil.id,
    )
    # 5. Cancelado (passado)
    await _ensure_appointment(
        session, clinic.id, p5.id, prof_ana.id, sp_derm.id,
        "Dermatologia",
        starts_at=_past_datetime(3, 10),
        ends_at=_past_datetime(3, 10) + timedelta(minutes=50),
        status=AppointmentStatus.CANCELLED,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.DASHBOARD,
        cancellation_reason="Paciente solicitou cancelamento",
    )
    # 6. Pendente com remarcação
    original_appt = await _ensure_appointment(
        session, clinic.id, p1.id, prof_pedro.id, sp_odonto.id,
        "Odontologia",
        starts_at=_past_datetime(2, 14),
        ends_at=_past_datetime(2, 14) + timedelta(minutes=30),
        status=AppointmentStatus.PENDING,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.AGENT,
    )
    await _ensure_appointment(
        session, clinic.id, p1.id, prof_pedro.id, sp_odonto.id,
        "Odontologia",
        starts_at=next_wed.replace(hour=14, minute=0),
        ends_at=next_wed.replace(hour=14, minute=30),
        status=AppointmentStatus.PENDING,
        payment_type=PaymentType.PRIVATE,
        source=AppointmentSource.AGENT,
        rescheduled_from_id=original_appt.id,
    )

    await session.flush()
    return logins


async def seed_clinica_teste_b(session: AsyncSession, pwd_hash: str) -> dict:
    """Clínica menor para testar isolamento multi-tenant."""
    logins: dict[str, str] = {}

    clinic = await _get_or_create_clinic(
        session,
        slug="clinica-teste-b",
        defaults={
            "name": "Clínica Teste B",
            "timezone": "America/Sao_Paulo",
            "address": "Rua das Flores, 42, São Paulo - SP",
        },
    )

    admin_b = await _get_or_create_user(
        session,
        "admin@clinicatesteb.com",
        {
            "clinic_id": clinic.id,
            "name": "Admin B",
            "password_hash": pwd_hash,
            "role": UserRole.ADMIN,
        },
    )
    logins["Admin (Clínica Teste B)"] = "admin@clinicatesteb.com"

    # Paciente com mesmo telefone de um paciente da Clínica A
    # (para testar que a unicidade é por clínica)
    await _get_or_create_patient(
        session, clinic.id, "+5583900000101",
        {"name": "Ana (mesma clínica B)"},
    )

    sp = await _get_or_create_specialty(session, clinic.id, "Clínica Geral", {})
    await session.flush()

    return logins


async def main() -> None:
    pwd = settings.seed_password
    pwd_hash = hash_password(pwd)

    async with AsyncSessionLocal() as session, session.begin():
        # Superadmin global
        superadmin = await _get_or_create_user(
            session,
            "superadmin@clinia.dev",
            {
                "clinic_id": None,
                "name": "Super Admin",
                "password_hash": pwd_hash,
                "role": UserRole.SUPERADMIN,
            },
        )

        logins_a = await seed_clinica_exemplo(session, pwd_hash)
        logins_b = await seed_clinica_teste_b(session, pwd_hash)

    print("\n" + "=" * 60)
    print("SEED CONCLUÍDO — Logins criados")
    print("=" * 60)
    print(f"{'Superadmin':<40} superadmin@clinia.dev")
    for label, email in {**logins_a, **logins_b}.items():
        print(f"  {label:<38} {email}")
    print(f"\nSenha de todos: {pwd}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())

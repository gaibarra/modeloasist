from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tests.test_labor_contracts import db  # noqa: F401 — isolated database fixture
from app.main import app
from app.db.session import get_db
from app.dependencies.auth import AuthenticatedActor, get_current_actor
from app.models import Department, Employee, EmployeeDepartment, StaffUser
from app.services.analytics import AnalyticsService
from app.services.campus_hours import alphabetic_key, campus_report, report_csv

START, END = date(2026, 10, 5), date(2026, 10, 11)
QUERY = {"campus": "Mérida", "start_date": str(START), "end_date": str(END)}


def add_report_contract(db, employee_id):
    from app.models import LaborContract, LaborContractImport
    from sqlalchemy import select
    key=('fixture'+str(employee_id)).ljust(64,'x')
    receipt=db.scalar(select(LaborContractImport).where(LaborContractImport.request_sha256==key))
    if receipt is None:
        receipt=LaborContractImport(source_sha256=str(employee_id).zfill(64),request_sha256=key,source_name='fixture',staff_user_id=10,audit={})
        db.add(receipt);db.flush()
    db.query(LaborContract).filter(LaborContract.employee_id==employee_id).delete()
    db.add(LaborContract(employee_id=employee_id,valid_from=date(2026,1,1),valid_until=date(2026,12,31),weekly_minutes=2400,source_sheet='fixture',source_row=1,import_id=receipt.id,active=True))


@pytest.fixture(autouse=True)
def reportable_employee(db):
    # Campus behavior is exercised with a complete contractual reference.
    add_report_contract(db, 1)
    from app.models import StaffSemesterSchedule
    db.add(StaffSemesterSchedule(employee_id=1,academic_year=2025,semester=1))
    db.get(Employee, 1).email = 'ana@example.com'
    db.commit()


@pytest.fixture
def client(db):
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def authorize(db, email, active=True, role="staff"):
    staff = db.get(StaffUser, 10)
    staff.email, staff.is_active = email, active
    actor = AuthenticatedActor(actor_type=role, is_admin=False, must_change_password=False,
                               staff=staff if role == "staff" else None, department_ids=set())
    app.dependency_overrides[get_current_actor] = lambda: actor


@pytest.mark.parametrize("email", ["gaibarra@hotmail.com", "duchliz@modelo.edu.mx", "GAIBARRA@HOTMAIL.COM", "eail@modelo.edu.mx", " EAIL@MODELO.EDU.MX "])
def test_authorized_report_and_export_without_department_scope(db, client, email):
    authorize(db, email)
    result = client.get("/staff/campus-hours", params=QUERY)
    assert result.status_code == 200
    row = result.json()["rows"][0]
    assert row["employee_id"] == 1
    assert row["worked_seconds"] == 0
    assert row["labor_contract_seconds"] == 40 * 3600
    assert "Sin checadas" in row["observations"]
    assert "days" not in row and "employee_email" not in row
    csv = client.get("/staff/campus-hours", params=QUERY | {"export": True})
    assert csv.status_code == 200
    assert "text/csv" in csv.headers["content-type"]
    assert "no-store" in csv.headers["cache-control"]


@pytest.mark.parametrize("email,active,role", [
    ("other@example.com", True, "staff"),
    ("gaibarra@hotmail.com", False, "staff"),
    ("gaibarra@hotmail.com", True, "employee"),
    ("eail@modelo.edu.mx", False, "staff"),
    ("eail@modelo.edu.mx", True, "employee"),
])
def test_denied_including_other_superadmins_and_csv(db, client, email, active, role):
    authorize(db, email, active, role)
    for export in (False, True):
        assert client.get("/staff/campus-hours", params=QUERY | {"export": export}).status_code == 403


def test_anonymous_denied(client):
    assert client.get("/staff/campus-hours", params=QUERY).status_code == 401


@pytest.mark.parametrize("changes", [{"campus": "BAJAS"}, {"start_date": "2026-10-06"},
                                     {"end_date": "2026-10-18"}, {"end_date": "2026-10-04"}])
def test_invalid_campus_or_week(db, client, changes):
    authorize(db, "gaibarra@hotmail.com")
    assert client.get("/staff/campus-hours", params=QUERY | changes).status_code == 400


def test_campus_deduplicates_and_includes_no_events_in_alphabetical_order(db):
    db.add_all([
        Department(id=5, name="Extra", code="Extra", campus="Mérida"),
        Department(id=6, name="Inactive", code="Inactive", campus="Mérida", active=False),
        EmployeeDepartment(employee_id=1, department_id=5, is_primary=False),
        Employee(id=3, nombre="ÁLVAREZ ANA", email="ana@example.test", departamento="CME-DTI"),
        EmployeeDepartment(employee_id=3, department_id=3, is_primary=True),
        EmployeeDepartment(employee_id=2, department_id=6, is_primary=False),
    ])
    from app.models import StaffSemesterSchedule
    db.add(StaffSemesterSchedule(employee_id=3,academic_year=2025,semester=1))
    add_report_contract(db, 3)
    db.commit()
    report = campus_report(db, AnalyticsService(db), "Mérida", START, END)
    assert [r["employee_id"] for r in report["rows"]] == [3, 1]
    assert report["totals"]["employees"] == 2
    assert report["totals"]["labor_contract_seconds"] == 80 * 3600
    assert "pendiente.local" not in report_csv(report)
    report["rows"][0]["employee_name"] = "=BAD()"
    assert "'=BAD()" in report_csv(report)


def test_spanish_sort():
    assert sorted(["ÑU", "ÓSCAR", "NUBE", "ÁLVAREZ"], key=alphabetic_key) == ["ÁLVAREZ", "NUBE", "ÑU", "ÓSCAR"]


@pytest.mark.parametrize('label', ['BAJAS', 'BAJAS NOMINA', ' bajas nómina ', 'bajas-nomina', 'Escuela Modelo-BAJAS',
    'Pasantes', 'CME-Pasantes', 'Soluciones Castro', 'MTJ-Soluciones Castro',
    'Consma Clean', 'CME-Consma Clean', ' consma   clean ', 'CVA-Soluciónes Castro'])
def test_departed_labels(label):
    from app.services.campus_hours import is_departed_label
    assert is_departed_label(label)
    assert not is_departed_label('CME-Administración')
    assert not is_departed_label('BAJAS MÉDICAS')
    assert not is_departed_label('Pasantes externos')
    assert not is_departed_label('Consma Clean adicional')


@pytest.mark.parametrize('location', ['legacy', 'campus', 'assignment'])
@pytest.mark.parametrize('label', ['BAJAS', 'BAJAS NOMINA', 'CME-Pasantes', 'CME-Soluciones Castro', 'MTJ-Consma Clean'])
def test_report_excludes_departed_from_rows_csv_and_totals(db, location, label):
    if location == 'legacy':
        db.get(Employee, 1).departamento = label
    elif location == 'campus':
        db.get(Employee, 1).campus = label
    else:
        db.add(Department(id=99, code=label.lower().replace(' ', '-'), name=label, campus=None))
        db.add(EmployeeDepartment(employee_id=1, department_id=99, is_primary=False))
    db.commit()
    report = campus_report(db, AnalyticsService(db), 'Mérida', START, END)
    assert report['rows'] == []
    assert report['totals']['employees'] == 0
    assert report['totals']['scheduled_seconds'] == report['totals']['worked_seconds'] == 0
    assert 'PÉREZ' not in report_csv(report)
    # Only bajas are excluded globally; suppliers remain rector-report specific.
    assert len(AnalyticsService(db).staff_period_attendance(period_start=START, period_end=END, department_id=3)) == (0 if label.startswith('BAJAS') else 1)


def test_departments_only_from_selected_campus_no_duplicates_and_csv(db):
    db.add(Department(id=99, code='CME-A', name='CME-Arquitectura', campus='Mérida'))
    db.add(EmployeeDepartment(employee_id=1, department_id=99, is_primary=False))
    db.add(EmployeeDepartment(employee_id=1, department_id=4, is_primary=False))
    db.commit()
    report = campus_report(db, AnalyticsService(db), 'Mérida', START, END)
    assert len(report['rows']) == 1
    assert report['rows'][0]['department_name'] == 'CME-Arquitectura / CME-DTI'
    csv = report_csv(report)
    assert 'Departamento' in csv and 'CME-Arquitectura / CME-DTI' in csv
    assert 'CCH-DTI' not in csv


def test_three_figures_are_independent(db, monkeypatch):
    from tests.test_weekly_hours import summarize
    from app.services import campus_hours
    row = summarize()
    def enrich(_db, rows, start, end, campus=None):
        assert (start, end) == (START, END)
        return [row | {"labor_contract_seconds": 40 * 3600, "scheduled_seconds": 8 * 3600,
                       "scheduled_contract_difference_seconds": -32 * 3600,
                       "worked_scheduled_difference_seconds": 0}]
    monkeypatch.setattr(campus_hours, "summarize_weekly_hours", lambda _: [row])
    monkeypatch.setattr(campus_hours, "enrich_weekly", enrich)
    analytics = SimpleNamespace(staff_period_attendance=lambda **_: [SimpleNamespace(
        total_events=2, days=[SimpleNamespace(schedule_intervals=[1])])])
    report = campus_report(db, analytics, "Mérida", START, END)
    result = report["rows"][0]
    assert result["labor_contract_seconds"] == 144000
    assert result["scheduled_seconds"] is None
    assert result["worked_seconds"] == 28800
    assert result["worked_scheduled_difference_seconds"] is None


def test_justified_hours_follow_date_override_in_weekly_campus_and_csv(db, client):
    from datetime import datetime, time
    from app.models.staff_schedule import StaffSemesterSchedule, StaffSemesterScheduleInterval
    from app.models.staff_schedule_override import StaffScheduleDateOverride, StaffScheduleDateOverrideInterval
    from app.models.staff_attendance_exemption import StaffAttendanceExemption

    base = StaffSemesterSchedule(employee_id=1, academic_year=2026, semester=2)
    base.intervals = [StaffSemesterScheduleInterval(weekday=3, start=time(7), end=time(15))]
    target = date(2026, 10, 8)
    override = StaffScheduleDateOverride(employee_id=1, target_date=target)
    override.intervals = [StaffScheduleDateOverrideInterval(position=0, start=time(9), end=time(12)),
                          StaffScheduleDateOverrideInterval(position=1, start=time(13), end=time(16))]
    exemption = StaffAttendanceExemption(employee_id=1, department_id=3, target_date=target,
                                          exempt_entry=True, exempt_exit=True, reason="fuerza_mayor")
    db.add_all([base, override, exemption])
    db.commit()
    authorize(db, "gaibarra@hotmail.com")
    campus = client.get('/staff/campus-hours', params=QUERY).json()
    assert campus['rows'][0]['worked_seconds'] == campus['totals']['worked_seconds'] == 6 * 3600
    assert '6:00 h acreditadas' in campus['rows'][0]['observations']
    csv = client.get('/staff/campus-hours', params=QUERY | {'export': True})
    assert '6:00 h acreditadas' in csv.text
    weekly = client.get('/staff/weekly-hours', params={'department_id': 3, 'start_date': str(START), 'end_date': str(END)})
    assert weekly.status_code == 200
    row = weekly.json()['rows'][0]
    assert row['worked_seconds'] == row['credited_seconds'] == 6 * 3600
    assert row['unmeasured_days'] == 0
    day = next(d for d in row['days'] if d['date'] == str(target))
    assert day['credited_seconds'] == 6 * 3600
    assert day['total_events'] == 0 and day['first_event'] is None
    exemption.revoked_at = datetime(2026, 10, 9, 12)
    db.commit()
    campus = client.get('/staff/campus-hours', params=QUERY).json()
    assert campus['rows'][0]['worked_seconds'] == 0
    assert 'acreditadas' not in campus['rows'][0]['observations']


@pytest.mark.parametrize('cause',['missing','pending','partial','ambiguous'])
def test_incomplete_reference_excluded_from_rows_totals_csv_and_weekly(db,client,cause):
    from app.models import LaborContract
    from sqlalchemy import select
    authorize(db,'gaibarra@hotmail.com')
    contract=db.scalar(select(LaborContract).where(LaborContract.employee_id==1))
    if cause=='missing':contract.active=False
    elif cause=='partial':contract.valid_from=date(2026,10,6)
    elif cause=='pending':
        from app.models import CampusLaborContract
        db.add(CampusLaborContract(employee_id=1,campus_code='CME',valid_from=START,valid_until=END,weekly_minutes=None,source_sheet='test',source_row=1,import_id=contract.import_id,active=True))
    else:
        db.add(LaborContract(employee_id=1,valid_from=START,valid_until=END,weekly_minutes=1200,source_sheet='test',source_row=1,import_id=contract.import_id,active=True))
    db.commit()
    report=campus_report(db,AnalyticsService(db),'Mérida',START,END)
    assert report['rows']==[]
    assert report['totals']==dict(employees=0,labor_contract_seconds=0,scheduled_seconds=0,worked_seconds=0,pending_programmed=0)
    assert 'PÉREZ' not in report_csv(report)
    response=client.get('/staff/weekly-hours',params={'department_id':3,'start_date':str(START),'end_date':str(END)})
    assert response.status_code==200 and response.json()['rows']==[]


@pytest.mark.parametrize("email", ["gaibarra@hotmail.com", "duchliz@modelo.edu.mx", "eail@modelo.edu.mx"])
def test_department_report_filters_before_totals_and_exports(db, client, email):
    from app.models import StaffSemesterSchedule
    db.add(Department(id=5,code='OTHER',name='Otro departamento',campus='Mérida'))
    db.add(EmployeeDepartment(employee_id=2,department_id=5,is_primary=False))
    db.add(StaffSemesterSchedule(employee_id=2,academic_year=2025,semester=1))
    add_report_contract(db,2)
    db.commit()
    authorize(db,email)
    campus=client.get('/staff/campus-hours',params=QUERY).json()
    result=client.get('/staff/campus-hours',params=QUERY|{'department_id':3})
    assert result.status_code==200
    report=result.json()
    assert report['department_id']==3 and report['department_name']=='CME-DTI'
    assert len(campus['rows'])==2 and [r['employee_id'] for r in report['rows']]==[1]
    assert report['totals']['employees']==1
    assert report['totals']['labor_contract_seconds']==2400*60
    assert report['rows']==[r for r in campus['rows'] if r['employee_id']==1]
    csv=client.get('/staff/campus-hours',params=QUERY|{'department_id':3,'export':True})
    assert csv.status_code==200 and 'departamento.csv' in csv.headers['content-disposition']
    assert 'CME-DTI' in csv.text and 'OTRA PERSONA' not in csv.text


@pytest.mark.parametrize('department_id,status',[(999,404),(4,400)])
def test_department_invalid_or_wrong_campus(db,client,department_id,status):
    authorize(db,'gaibarra@hotmail.com')
    assert client.get('/staff/campus-hours',params=QUERY|{'department_id':department_id}).status_code==status


def test_department_inactive_and_empty(db,client):
    db.add(Department(id=5,code='EMPTY',name='Vacío',campus='Mérida'));db.commit()
    authorize(db,'duchliz@modelo.edu.mx')
    response=client.get('/staff/campus-hours',params=QUERY|{'department_id':5})
    assert response.status_code==200 and response.json()['totals']['employees']==0
    db.get(Department,5).active=False;db.commit()
    assert client.get('/staff/campus-hours',params=QUERY|{'department_id':5}).status_code==404


def test_department_report_does_not_expand_privileges(db,client):
    authorize(db,'other@example.com')
    for export in [False,True]:
        assert client.get('/staff/campus-hours',params=QUERY|{'department_id':3,'export':export}).status_code==403


def test_department_missing_campus_is_explicit_error(db,client):
    authorize(db,'eail@modelo.edu.mx')
    db.get(Department,3).campus=None;db.commit()
    result=client.get('/staff/campus-hours',params=QUERY|{'department_id':3})
    assert result.status_code==400
    assert result.json()['detail']=='El departamento no tiene sede registrada'

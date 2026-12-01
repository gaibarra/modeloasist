from datetime import date
from types import SimpleNamespace
import pytest
from openpyxl import Workbook
from sqlalchemy import select
from tests.test_labor_contracts import db
from app.models.programmed_hours import ProgrammedHours, ProgrammedHoursImport
from app.services.programmed_hours_import import duration, preview, apply_review, rollback
from app.services.programmed_hours import reference_seconds


def source(tmp_path, rows):
    path=tmp_path/'hours.xlsx'; book=Workbook(); ws=book.active
    ws.append(['Num Emp','Nombre','Escuela','Contrato','Hrs Cont','Hrs Doc','Hrs Adm','Hrs Total'])
    for key,name,hours in rows: ws.append([key,name,'SUP','NÓMINA',99,None,None,hours])
    book.save(path); return path

@pytest.mark.parametrize('value,expected',[('0:00',0),('58:15',3495),('7:05',425)])
def test_duration(value,expected): assert duration(value)==expected
@pytest.mark.parametrize('value',['','8:60','-1:00','8.5',None,'169:00'])
def test_bad_duration(value):
    with pytest.raises(ValueError): duration(value)

def test_unique_whole_week_reference():
    a=SimpleNamespace(valid_from=date(2026,8,1),valid_until=date(2026,12,31),weekly_minutes=0)
    assert reference_seconds([a],date(2026,8,3),date(2026,8,9))==0
    assert reference_seconds([a],date(2026,7,27),date(2026,8,2)) is None
    assert reference_seconds([a,a],date(2026,8,3),date(2026,8,9)) is None

def test_import_sum_audit_idempotency_and_rollback(db,tmp_path):
    path=source(tmp_path,[(999,'PEREZ GOMEZ ANA','12:00'),(999,'PÉREZ GÓMEZ ANA','20:15'),(888,'PEREZ GOMEZ ANA','1:00')])
    review=preview(db,path); assert review['updates'][0]['weekly_minutes']==1995
    assert review['updates'][0]['employee_id']==1
    rid=apply_review(db,path,review,[1],'Autorización de prueba','backup'); db.commit()
    assert apply_review(db,path,review,[1],'Autorización de prueba','backup')==rid
    refs=list(db.scalars(select(ProgrammedHours))); assert len(refs)==1 and len(refs[0].source_rows)==3
    rollback(db,rid); db.commit(); assert not refs[0].active

def test_stale_review_rejected(db,tmp_path):
    from app.models import Employee
    path=source(tmp_path,[(999,'PEREZ GOMEZ ANA','20:00')]); review=preview(db,path)
    db.get(Employee,1).nombre='OTRO NOMBRE'; db.commit()
    with pytest.raises(ValueError,match='modificados'): apply_review(db,path,review,[1],'Test','backup')

def test_one_bad_row_blocks_whole_total(db,tmp_path):
    path=source(tmp_path,[(999,'PEREZ GOMEZ ANA','20:00'),(999,'PEREZ GOMEZ ANA','')])
    review=preview(db,path); assert not review['updates'] and len(review['issues'])==2

def test_pending_and_zero_totals_in_campus(db,monkeypatch):
    from app.services import campus_hours
    from app.models import Employee
    monkeypatch.setattr(campus_hours,'summarize_weekly_hours',lambda _: [])
    row=dict(employee_id=1,employee_name='Ana',labor_contract_seconds=100,scheduled_seconds=500,
             worked_seconds=200,unmeasured_days=0,incomplete_days=0,credited_seconds=0,justified_days=0)
    monkeypatch.setattr(campus_hours,'enrich_weekly',lambda *a,**k:[row.copy()])
    analytics=SimpleNamespace(staff_period_attendance=lambda **k:[SimpleNamespace(total_events=2,days=[])])
    start,end=date(2026,8,3),date(2026,8,9)
    report=campus_hours.campus_report(db,analytics,'Mérida',start,end)
    assert report['totals']['scheduled_seconds'] is None and report['totals']['pending_programmed']==1
    assert 'Horas programadas pendientes' in campus_hours.report_csv(report)
    receipt=ProgrammedHoursImport(source_name='test',source_sha256='a'*64,request_sha256='b'*64,author='test',audit={})
    db.add(receipt);db.flush()
    db.add(ProgrammedHours(employee_id=1,valid_from=date(2026,8,1),valid_until=date(2026,12,31),weekly_minutes=0,import_id=receipt.id,active=True,source_rows=[]));db.commit()
    report=campus_hours.campus_report(db,analytics,'Mérida',start,end)
    assert report['totals']['scheduled_seconds']==0
    assert report['rows'][0]['scheduled_contract_difference_seconds']==-100
    assert report['rows'][0]['worked_scheduled_difference_seconds']==200

def test_additive_migration(tmp_path):
    import importlib.util
    from sqlalchemy import create_engine, inspect
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('migration',Path(__file__).parents[1]/'alembic/versions/20261127_0017_programmed_hours.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    engine=create_engine('sqlite://')
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            assert set(inspect(conn).get_table_names())=={'programmed_hours','programmed_hours_imports'}
            module.downgrade()
            assert not inspect(conn).get_table_names()

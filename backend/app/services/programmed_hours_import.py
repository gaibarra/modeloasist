"""Reviewed import of column H. Never modifies identities, contracts or schedules."""
import argparse
from collections import defaultdict, Counter
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import openpyxl
from sqlalchemy import select, inspect, text
from app.models import Employee, Department, EmployeeDepartment, StaffScheduleFileImport
from app.models.programmed_hours import ProgrammedHours, ProgrammedHoursImport
from app.services.revised_schedule_import import resolve
from app.services.semester_file_import import compact_name
from app.services.labor_contract_import import digest, backup_database
from app.services.report_eligibility import departure_snapshot

START, END = date(2026, 8, 1), date(2026, 12, 31)

def duration(value):
    match = re.fullmatch(r'(\d+):([0-5]\d)', str(value).strip())
    if not match:
        raise ValueError(f'Duración inválida: {value!r}')
    minutes = int(match[1]) * 60 + int(match[2])
    if minutes > 10080:
        raise ValueError('Duración superior a una semana')
    return minutes

def read_source(source):
    book = openpyxl.load_workbook(source, read_only=True, data_only=True)
    rows = []
    try:
        for sheet in book:
            header = next(sheet.iter_rows(values_only=True))
            if tuple(str(v or '').strip() for v in header[:8]) != ('Num Emp', 'Nombre', 'Escuela', 'Contrato', 'Hrs Cont', 'Hrs Doc', 'Hrs Adm', 'Hrs Total'):
                raise ValueError('Encabezados inesperados: ' + sheet.title)
            for number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
                if not any(v is not None for v in row):
                    continue
                item = dict(sheet=sheet.title, row=number, source_id=str(row[0]), name=str(row[1] or '').strip(), school=row[2], total=row[7])
                try:
                    if row[0] is None or not item['name']:
                        raise ValueError('Falta identidad de origen')
                    item['minutes'] = duration(row[7])
                except ValueError as exc:
                    item['error'] = str(exc)
                rows.append(item)
    finally:
        book.close()
    return rows

def snapshot(row):
    return dict(id=row.id, employee_id=row.employee_id, valid_from=str(row.valid_from), valid_until=str(row.valid_until),
                weekly_minutes=row.weekly_minutes, import_id=row.import_id, active=row.active, source_rows=row.source_rows)

def preview(db, source):
    employees = list(db.scalars(select(Employee).order_by(Employee.id)))
    aliases = defaultdict(set)
    for receipt in db.scalars(select(StaffScheduleFileImport)):
        if (receipt.audit or {}).get('kind') == 'schedule_review_rollback':
            continue
        for update in (receipt.audit or {}).get('updates', []):
            for src in update.get('sources', []):
                for name in [src.get('name'), src.get('original_name'), *src.get('names', [])]:
                    if name:
                        aliases[compact_name(name)].add(update['employee_id'])
    links = defaultdict(list)
    for eid, dept in db.execute(select(EmployeeDepartment.employee_id, Department).join(Department)):
        links[eid].append(dict(id=dept.id, campus=dept.campus, department=dept.name))
    departed, _ = departure_snapshot(db)
    existing = list(db.scalars(select(ProgrammedHours).order_by(ProgrammedHours.id))) if inspect(db.connection()).has_table('programmed_hours') else []
    active = defaultdict(list)
    for ref in existing:
        if ref.active and ref.valid_from <= END and ref.valid_until >= START:
            active[ref.employee_id].append(snapshot(ref))
    grouped, issues = defaultdict(list), []
    source_rows = read_source(source)
    # A repeated source key is a cross-check, never an internal identifier.
    source_candidates = defaultdict(set)
    for row in source_rows:
        eid, method = resolve(row['name'], employees, aliases)
        row.update(employee_id=eid, method=method)
        if eid is not None:
            source_candidates[row['source_id']].add(eid)
    blocked = set()
    for row in source_rows:
        eid = row['employee_id']
        if eid is None or row.get('error') or len(source_candidates[row['source_id']]) > 1:
            row['status'] = row.get('error', 'Identidad pendiente o contradictoria')
            issues.append(row)
            blocked.update(source_candidates[row['source_id']])
        elif eid in departed:
            row['status'] = 'Baja excluida'; issues.append(row)
        else:
            grouped[eid].append(row)
    by_id = {e.id: e for e in employees}
    updates = []
    for eid, rows in sorted(grouped.items()):
        total = sum(row['minutes'] for row in rows)
        if eid in blocked or total > 10080:
            issues.extend(dict(row, status='Total incompleto o inválido: revisar todas las filas de la persona') for row in rows)
            continue
        before = active[eid]
        if any(r['valid_from'] != str(START) or r['valid_until'] != str(END) for r in before):
            issues.extend(dict(row, status='Vigencia anterior incompatible: revisión manual') for row in rows)
            continue
        updates.append(dict(employee_id=eid, employee_name=by_id[eid].nombre, departments=links[eid], weekly_minutes=total,
                            before=before, sources=rows, action='Sin cambios' if len(before)==1 and before[0]['weekly_minutes']==total else 'Actualizar' if before else 'Registrar'))
    state = dict(people=[(e.id,e.nombre,e.departamento,e.campus) for e in employees], links=dict(links),
                 aliases={k:sorted(v) for k,v in sorted(aliases.items())}, departed=sorted(departed), references=[snapshot(r) for r in existing])
    return dict(source_name=Path(source).name, source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
                valid_from=str(START), valid_until=str(END), state_sha256=digest(state), updates=updates, issues=issues,
                summary=dict(source_rows=len(source_rows), approved_candidates=len(updates), pending_rows=len(issues), actions=dict(Counter(u['action'] for u in updates))))

def apply_review(db, source, review, approved_ids, author, backup):
    if not author.strip() or not backup:
        raise ValueError('Se requiere autor y respaldo verificado')
    approved = sorted(set(approved_ids))
    if not approved or not set(approved).issubset({u['employee_id'] for u in review['updates']}):
        raise ValueError('Selección no aprobable')
    request = digest(dict(review=review, approved_ids=approved))
    if db.bind.dialect.name == 'postgresql':
        db.execute(text('SELECT pg_advisory_xact_lock(20261127)'))
        db.execute(text('LOCK TABLE employees, employee_departments, departments, staff_schedule_file_imports, programmed_hours, programmed_hours_imports IN SHARE ROW EXCLUSIVE MODE'))
    previous = db.scalar(select(ProgrammedHoursImport).where(ProgrammedHoursImport.request_sha256==request))
    if previous:
        if previous.reverted_at:
            raise ValueError('Operación revertida: preparar nueva vista previa')
        return previous.id
    if digest(preview(db, source)) != digest(review):
        raise ValueError('Archivo o datos modificados desde la revisión; regenere la vista previa')
    receipt = ProgrammedHoursImport(request_sha256=request, source_sha256=review['source_sha256'], source_name=review['source_name'], author=author, audit={})
    db.add(receipt); db.flush()
    changes=[]
    for update in review['updates']:
        if update['employee_id'] not in approved:
            continue
        for before in update['before']:
            db.get(ProgrammedHours,before['id']).active=False
        db.flush()
        row=ProgrammedHours(employee_id=update['employee_id'], valid_from=START, valid_until=END, weekly_minutes=update['weekly_minutes'], import_id=receipt.id, active=True, source_rows=update['sources'])
        db.add(row); db.flush()
        changes.append(dict(before=update['before'], after=snapshot(row)))
    receipt.audit=dict(backup=str(backup), changes=changes, approved_ids=approved, review_sha256=digest(review))
    db.flush()
    return receipt.id

def rollback(db, operation_id):
    if db.bind.dialect.name == 'postgresql':
        db.execute(text('LOCK TABLE programmed_hours, programmed_hours_imports IN SHARE ROW EXCLUSIVE MODE'))
    receipt=db.get(ProgrammedHoursImport, operation_id)
    if not receipt or receipt.reverted_at:
        raise ValueError('Operación inexistente o revertida')
    for change in receipt.audit['changes']:
        row=db.get(ProgrammedHours,change['after']['id'])
        if not row or snapshot(row)!=change['after']:
            raise ValueError('La referencia ha cambiado posteriormente; no se puede revertir')
    for change in receipt.audit['changes']:
        after=change['after']
        active=list(db.scalars(select(ProgrammedHours).where(ProgrammedHours.employee_id==after['employee_id'], ProgrammedHours.active.is_(True), ProgrammedHours.valid_from<=date.fromisoformat(after['valid_until']), ProgrammedHours.valid_until>=date.fromisoformat(after['valid_from']))))
        if [r.id for r in active] != [after['id']]:
            raise ValueError('Existen referencias posteriores incompatibles')
        for old in change['before']:
            previous=db.get(ProgrammedHours,old['id'])
            if previous is None or snapshot(previous) != dict(old,active=False):
                raise ValueError('La versión anterior fue modificada')
    for change in receipt.audit['changes']:
        db.get(ProgrammedHours,change['after']['id']).active=False
    db.flush()
    for change in receipt.audit['changes']:
        for old in change['before']:
            db.get(ProgrammedHours,old['id']).active=True
    receipt.reverted_at=datetime.now(timezone.utc)
    db.flush()

def export(review, target):
    book=openpyxl.Workbook(); book.remove(book.active)
    for title, items in [('Totales revisados',review['updates']),('Pendientes',review['issues'])]:
        sheet=book.create_sheet(title)
        if title=='Totales revisados':
            sheet.append(['ID aplicación','Nombre aplicación','Campus / departamentos','Minutos Excel H','Horas Excel H','Acción','Referencia anterior (min)','Filas de origen'])
            for u in items:
                sheet.append([u['employee_id'],u['employee_name'],'; '.join(f"{d['campus']} / {d['department']}" for d in u['departments']),u['weekly_minutes'],f"{u['weekly_minutes']//60}:{u['weekly_minutes']%60:02}",u['action'],json.dumps(u['before'],ensure_ascii=False),json.dumps(u['sources'],ensure_ascii=False)])
        else:
            sheet.append(['Fila','ID origen','Nombre Excel','Candidato','Causa'])
            for r in items: sheet.append([r['row'],r['source_id'],r['name'],r['employee_id'],r['status']])
        sheet.freeze_panes='A2'; sheet.auto_filter.ref=sheet.dimensions
        for row in sheet:
            for cell in row:
                if isinstance(cell.value,str) and cell.value.lstrip().startswith(('=','+','-','@')): cell.value="'"+cell.value
        for col in sheet.columns: sheet.column_dimensions[col[0].column_letter].width=28
    book.save(target); os.chmod(target,0o600)

def main():
    p=argparse.ArgumentParser(); p.add_argument('source'); p.add_argument('--output',required=True); p.add_argument('--apply-review'); p.add_argument('--approved-ids'); p.add_argument('--author')
    args=p.parse_args(); os.umask(0o077)
    from app.db.session import SessionLocal, engine
    import app.models.employee_credential
    out=Path(args.output); out.mkdir(parents=True,exist_ok=True); os.chmod(out,0o700)
    with SessionLocal() as db:
        if args.apply_review:
            if not args.approved_ids or not args.author: p.error('Faltan --approved-ids y --author')
            review=json.loads(Path(args.apply_review).read_text()); ids=json.loads(Path(args.approved_ids).read_text())
            backup=out/('backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.dump')
            backup_database(engine,backup)
            operation=apply_review(db,args.source,review,ids,args.author,backup); db.commit(); print('Operación:',operation)
        else:
            if db.bind.dialect.name == 'postgresql':
                db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            review=preview(db,args.source); (out/'review.json').write_text(json.dumps(review,ensure_ascii=False,indent=2)); export(review,out/'revision.xlsx'); print(json.dumps(review['summary'],ensure_ascii=False))
if __name__=='__main__': main()

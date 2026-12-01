"""Scoped, audited repair of the seven approved missing department campuses."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from sqlalchemy import select, text
from app.models import Department
from app.services.labor_contract_import import backup_database

TARGETS = {58: ('MTJ-Imagen','Montejo'),62: ('CME-Imagen','Mérida'),69: ('CVA-Imagen','Valladolid'),72: ('CME-UAPS','Mérida'),92: ('CCH-Imagen','Chetumal'),93: ('CCH-PromocionYComunicacion','Chetumal'),95: ('CVA-Promoción','Valladolid')}

def snapshot(row):
    stamp=row.updated_at
    if stamp is not None and stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
    return dict(id=row.id,code=row.code,name=row.name,campus=row.campus,active=row.active,updated_at=stamp.isoformat() if stamp else None)

def preview(db):
    rows={d.id:d for d in db.scalars(select(Department).where(Department.id.in_(TARGETS)).order_by(Department.id))}
    if set(rows)!=set(TARGETS):raise ValueError('Faltan departamentos esperados: detener reparación')
    changes=[]
    for did,(name,campus) in TARGETS.items():
        row=rows[did]
        if row.name!=name or not row.active:raise ValueError(f'Departamento {did} cambió: revisar')
        if row.campus is not None and row.campus.strip():
            if row.campus!=campus:raise ValueError(f'Departamento {did} tiene una sede distinta: revisar')
            continue
        changes.append(dict(before=snapshot(row),campus=campus))
    return changes

def lock(db):
    if db.bind.dialect.name=='postgresql':
        db.execute(text("SET LOCAL lock_timeout='15s'"))
        db.execute(text('LOCK TABLE departments IN SHARE ROW EXCLUSIVE MODE'))

def apply(db,approved):
    lock(db)
    if preview(db)!=approved:raise ValueError('Cambió el catálogo desde la revisión')
    for change in approved:
        row=db.get(Department,change['before']['id']);row.campus=change['campus']
        row.updated_at=datetime.now(timezone.utc)
    db.flush()
    return [dict(before=c['before'],after=snapshot(db.get(Department,c['before']['id']))) for c in approved]

def rollback(db,changes):
    lock(db)
    for c in changes:
        row=db.get(Department,c['after']['id'])
        if row is None or snapshot(row)!=c['after']:raise ValueError('El departamento cambió después: reversión bloqueada')
    for c in changes:
        row=db.get(Department,c['before']['id']);row.campus=c['before']['campus']
        row.updated_at=datetime.now(timezone.utc)
    db.flush()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['check','apply','rollback']);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--receipt',type=Path)
    args=parser.parse_args();os.umask(0o077)
    from app.db.session import SessionLocal,engine
    import app.models.employee_credential
    if args.mode=='check':
        with SessionLocal() as db:
            if db.bind.dialect.name=='postgresql':db.execute(text('SET TRANSACTION READ ONLY'))
            print(json.dumps(preview(db),ensure_ascii=False,indent=2))
        return
    args.output.mkdir(parents=True,exist_ok=True);args.output.chmod(0o700)
    receipt=args.receipt or args.output/'repair.json'
    if args.mode=='apply' and receipt.exists():raise ValueError('Ya existe recibo; no se sobrescribirá')
    with SessionLocal() as db:approved=preview(db) if args.mode=='apply' else None
    if args.mode=='apply' and not approved:
        print('Sedes ya corregidas; sin cambios');return
    if args.mode=='rollback':
        if not args.receipt:parser.error('--receipt requerido para reversión')
        original=json.loads(receipt.read_text())
        if original.get('status')!='committed':raise ValueError('Recibo no confirmado: revisar manualmente')
    backup=args.output/('before-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.dump')
    backup_database(engine,backup)
    # File audit is stored privately; no new database tables or startup repair.
    audit=dict(kind='department_campus_repair',mode=args.mode,backup=str(backup),status='prepared',authorization='Plan de siete sedes aprobado por el usuario el 1 diciembre 2026')
    with SessionLocal.begin() as db:
        if args.mode=='apply':audit['changes']=apply(db,approved)
        else:
            rollback(db,original['changes']);audit['original_receipt']=str(receipt)
            receipt=args.output/('rollback-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
        receipt.write_text(json.dumps(audit,ensure_ascii=False,indent=2))
    audit['status']='committed';receipt.write_text(json.dumps(audit,ensure_ascii=False,indent=2))
    print(json.dumps(dict(status='committed',changes=len(audit.get('changes',[])),receipt=str(receipt),backup=str(backup)),ensure_ascii=False))
if __name__=='__main__':main()

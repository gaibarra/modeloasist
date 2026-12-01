from types import SimpleNamespace
import pytest
from sqlalchemy import select
from tests.test_labor_contracts import db
from app.models import Department,DepartmentAlias,Employee,EmployeeDepartment
from app.services.department_normalization import canonicalize_department,derive_department_campus,fill_missing_campus
from app.services.repair_department_campuses import TARGETS,preview,apply,rollback

@pytest.mark.parametrize('name,campus',[
 ('CME-Imagen','Mérida'),(' cme_imagen ','Mérida'),('CVA / Imagen','Valladolid'),
 ('cch Imagen','Chetumal'),('MTJ–Imagen','Montejo'),('Escuela Modelo-CME-UAPS','Mérida'),
 ('Escuela Modelo / Mérida / CME-Imagen','Mérida'),('Escuela Modelo-Montejo-MTJ-Imagen','Montejo'),
 ('BAJAS NOMINA',None),('CMEJ-Imagen',None),('CME',None),('CME-',None),('OTRO-CME-Imagen',None),('',None),
])
def test_prefixes(name,campus):
 assert derive_department_campus(name)==campus

def test_existing_campus_not_overwritten(caplog):
 row=SimpleNamespace(id=1,campus='Valladolid')
 assert not fill_missing_campus(row,'Mérida') and row.campus=='Valladolid'
 assert 'requiere revisión' in caplog.text
 row.campus='  ';assert fill_missing_campus(row,'Mérida')

def test_bootstrap_completes_existing_catalog_without_reassigning(db):
 from app.db.bootstrap import sync_department_catalog
 d=db.get(Department,3);d.name='CME-Imagen';d.campus=None
 db.add(DepartmentAlias(id=100,department_id=3,alias='CME-Imagen',source='employee'))
 db.add(DepartmentAlias(id=101,department_id=4,alias='CCH-DTI',source='employee'))
 e=db.get(Employee,1);e.departamento='CME-Imagen';e.campus='Mérida';db.commit()
 links=list(db.execute(select(EmployeeDepartment.employee_id,EmployeeDepartment.department_id,EmployeeDepartment.is_primary)))
 sync_department_catalog(db)
 assert db.get(Department,3).campus=='Mérida'
 assert list(db.execute(select(EmployeeDepartment.employee_id,EmployeeDepartment.department_id,EmployeeDepartment.is_primary)))==links

def test_import_completes_missing_and_preserves_conflict(db,caplog):
 from app.services.attendance_import import AttendanceImportService
 from app.core.config import get_settings
 d=db.get(Department,3);d.name='CME-Imagen';d.campus=None
 db.add(DepartmentAlias(id=100,department_id=3,alias='CME-Imagen',source='employee'));db.commit()
 svc=AttendanceImportService(db=db,settings=get_settings())
 svc._ensure_department_link(employee=db.get(Employee,1),department_name='CME-Imagen');db.flush()
 assert d.campus=='Mérida'
 d.campus='Valladolid';db.flush()
 svc._ensure_department_link(employee=db.get(Employee,1),department_name='CME-Imagen')
 assert d.campus=='Valladolid' and 'requiere revisión' in caplog.text

def seed_repair(db):
 for did,(name,_) in TARGETS.items():db.add(Department(id=did,code=name,name=name,campus=None))
 db.add(Department(id=94,code='bajas-nomina',name='BAJAS NOMINA',campus=None));db.commit()

def test_scoped_repair_idempotence_and_rollback(db):
 seed_repair(db)
 original=[(e.id,e.nombre,e.campus) for e in db.scalars(select(Employee))]
 approved=preview(db);assert len(approved)==7
 receipt=apply(db,approved)
 assert not preview(db)
 assert db.get(Department,94).campus is None
 assert original==[(e.id,e.nombre,e.campus) for e in db.scalars(select(Employee))]
 rollback(db,receipt)
 assert len(preview(db))==7

def test_repair_concurrent_change_and_rollback_guard(db):
 seed_repair(db);approved=preview(db)
 db.get(Department,62).campus='Mérida';db.flush()
 with pytest.raises(ValueError,match='Cambió'):apply(db,approved)
 changes=apply(db,preview(db));db.get(Department,58).campus='Valladolid';db.flush()
 with pytest.raises(ValueError,match='después'):rollback(db,changes)
 assert db.get(Department,69).campus=='Valladolid'

"""Only a unique reference covering the entire week is usable."""
from collections import defaultdict
from sqlalchemy import inspect, select
from app.models.programmed_hours import ProgrammedHours

def reference_map(db, employee_ids, start, end):
    result = defaultdict(list)
    if not inspect(db.connection()).has_table('programmed_hours'):
        return result
    for row in db.scalars(select(ProgrammedHours).where(
        ProgrammedHours.active.is_(True), ProgrammedHours.employee_id.in_(employee_ids),
        ProgrammedHours.valid_from <= end, ProgrammedHours.valid_until >= start)):
        result[row.employee_id].append(row)
    return result

def reference_seconds(references, start, end):
    if len(references) != 1:
        return None
    row = references[0]
    return row.weekly_minutes * 60 if row.valid_from <= start and row.valid_until >= end else None

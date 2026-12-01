"""Versioned weekly totals supplied independently of daily schedules."""
from sqlalchemy import Column, Integer, BigInteger, String, Text, Date, DateTime, Boolean, JSON, ForeignKey, CheckConstraint, Index, text, func
from app.db.base import Base

class ProgrammedHoursImport(Base):
    __tablename__ = 'programmed_hours_imports'
    id = Column(Integer, primary_key=True)
    request_sha256 = Column(String(64), nullable=False, unique=True)
    source_sha256 = Column(String(64), nullable=False)
    source_name = Column(Text, nullable=False)
    author = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    audit = Column(JSON, nullable=False)
    reverted_at = Column(DateTime(timezone=True))

class ProgrammedHours(Base):
    __tablename__ = 'programmed_hours'
    id = Column(Integer, primary_key=True)
    employee_id = Column(BigInteger, ForeignKey('employees.id'), nullable=False, index=True)
    valid_from = Column(Date, nullable=False)
    valid_until = Column(Date, nullable=False)
    weekly_minutes = Column(Integer, nullable=False)
    import_id = Column(Integer, ForeignKey('programmed_hours_imports.id'), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    source_rows = Column(JSON, nullable=False)
    __table_args__ = (
        CheckConstraint('weekly_minutes >= 0 AND weekly_minutes <= 10080', name='ck_programmed_minutes'),
        CheckConstraint('valid_from <= valid_until', name='ck_programmed_dates'),
        Index('uq_programmed_active_period', 'employee_id', 'valid_from', 'valid_until', unique=True,
              postgresql_where=text('active'), sqlite_where=text('active = 1')),
    )

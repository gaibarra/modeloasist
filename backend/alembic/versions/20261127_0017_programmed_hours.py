"""Independent executive programmed hours, without modifying contracts."""
from alembic import op
import sqlalchemy as sa
revision = '20261127_0017'
down_revision = '20261015_0016'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('programmed_hours_imports',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('request_sha256', sa.String(64), nullable=False, unique=True),
        sa.Column('source_sha256', sa.String(64), nullable=False),
        sa.Column('source_name', sa.Text(), nullable=False),
        sa.Column('author', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('audit', sa.JSON(), nullable=False),
        sa.Column('reverted_at', sa.DateTime(timezone=True)))
    op.create_table('programmed_hours',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.BigInteger(), sa.ForeignKey('employees.id'), nullable=False),
        sa.Column('valid_from', sa.Date(), nullable=False),
        sa.Column('valid_until', sa.Date(), nullable=False),
        sa.Column('weekly_minutes', sa.Integer(), nullable=False),
        sa.Column('import_id', sa.Integer(), sa.ForeignKey('programmed_hours_imports.id'), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('source_rows', sa.JSON(), nullable=False),
        sa.CheckConstraint('weekly_minutes >= 0 AND weekly_minutes <= 10080', name='ck_programmed_minutes'),
        sa.CheckConstraint('valid_from <= valid_until', name='ck_programmed_dates'))
    op.create_index('ix_programmed_hours_employee_id', 'programmed_hours', ['employee_id'])
    op.create_index('uq_programmed_active_period', 'programmed_hours', ['employee_id', 'valid_from', 'valid_until'], unique=True,
                    postgresql_where=sa.text('active'), sqlite_where=sa.text('active = 1'))

def downgrade():
    op.drop_table('programmed_hours')
    op.drop_table('programmed_hours_imports')

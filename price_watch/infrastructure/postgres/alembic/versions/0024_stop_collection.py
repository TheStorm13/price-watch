"""Add owned stopping and terminal cancelled states without changing existing rows."""
from alembic import op

revision = '0024_stop_collection'
down_revision = '0023_purchase_criteria'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('collection_runs_status_check', 'collection_runs', type_='check')
    op.create_check_constraint('collection_runs_status_check', 'collection_runs',
        "status in ('queued','running','waiting_for_user','stopping','cancelled','completed','completed_with_errors','failed')")


def downgrade():
    raise RuntimeError('Forward-only: preserve stopped collection runs')

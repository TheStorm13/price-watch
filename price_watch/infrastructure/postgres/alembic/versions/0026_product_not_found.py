"""Allow a price observation for a missing article without a price."""

from alembic import op

revision = '0026_product_not_found'
down_revision = '0025_sku_quantity'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('price_history_availability_check', 'price_history', type_='check')
    op.drop_constraint('price_history_unavailable_price_check', 'price_history', type_='check')
    op.create_check_constraint('price_history_availability_check', 'price_history',
                               "availability in ('in_stock', 'out_of_stock', 'not_found', 'unknown')")
    op.create_check_constraint('price_history_unavailable_price_check', 'price_history',
                               "availability not in ('out_of_stock', 'not_found') or price is null")


def downgrade():
    raise RuntimeError('Forward-only: preserve observations of missing articles')

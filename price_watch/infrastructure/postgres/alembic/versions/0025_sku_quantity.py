"""Store package sizes per SKU and the selected price display mode per card."""
import sqlalchemy as sa
from alembic import op

revision = '0025_sku_quantity'
down_revision = '0024_stop_collection'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('card_variants', sa.Column('quantity', sa.Integer(), nullable=False, server_default=sa.text('1')))
    op.create_check_constraint('variant_quantity_positive', 'card_variants', 'quantity > 0')
    op.add_column('marketplace_cards', sa.Column(
        'show_lowest_unit_price', sa.Boolean(), nullable=False, server_default=sa.text('false'),
    ))


def downgrade():
    raise RuntimeError('Forward-only: preserve user-entered quantities and card price display settings')

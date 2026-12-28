"""update_3.0

Revision ID: 7c1e5a9d3f04
Revises: 2b8ac5206fbd
Create Date: 2026-12-28 20:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7c1e5a9d3f04'
down_revision: Union[str, Sequence[str], None] = '2b8ac5206fbd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_COLUMNS = {
    'users': [
        ('is_hidden', sa.Boolean(), {'nullable': False, 'server_default': sa.text('0')}),
        ('is_bot_blocked', sa.Boolean(), {'nullable': False, 'server_default': sa.text('0')}),
    ],
    'posts': [
        ('channel_message_id', sa.BigInteger(), {}),
        ('caption_html', sa.Text(), {}),
        ('reject_reason', sa.Text(), {}),
        ('moderation_message_id', sa.BigInteger(), {}),
        ('scheduled_at', sa.DateTime(), {}),
        ('published_at', sa.DateTime(), {}),
        ('reactions', sa.Integer(), {'nullable': False, 'server_default': sa.text('0')}),
        ('reactions_notified', sa.Integer(), {'nullable': False, 'server_default': sa.text('0')}),
    ],
}


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())

    for table, columns in NEW_COLUMNS.items():
        existing = {column['name'] for column in inspector.get_columns(table)}
        for name, type_, options in columns:
            if name not in existing:
                op.add_column(table, sa.Column(name, type_, **options))

    op.execute("UPDATE users SET is_admin = 0 WHERE is_admin IS NULL")

    op.create_index('ix_posts_user_id', 'posts', ['user_id'])
    op.create_index('ix_posts_status', 'posts', ['status'])

    op.create_table('mod_logs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('action', sa.String(length=20), nullable=False),
    sa.Column('admin_id', sa.BigInteger(), nullable=True),
    sa.Column('admin_name', sa.String(length=255), nullable=True),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('post_id', sa.Integer(), nullable=True),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_mod_logs_user_id', 'mod_logs', ['user_id'])

    op.create_table('media_fingerprints',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('post_id', sa.Integer(), nullable=False),
    sa.Column('file_unique_id', sa.String(length=64), nullable=False),
    sa.Column('phash', sa.String(length=16), nullable=True),
    sa.ForeignKeyConstraint(['post_id'], ['posts.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_media_fingerprints_post_id', 'media_fingerprints', ['post_id'])
    op.create_index('ix_media_fingerprints_file_unique_id', 'media_fingerprints', ['file_unique_id'])

    op.create_table('fsm_states',
    sa.Column('key', sa.String(length=255), nullable=False),
    sa.Column('state', sa.String(length=255), nullable=True),
    sa.Column('data', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('fsm_states')
    op.drop_table('media_fingerprints')
    op.drop_table('mod_logs')
    op.drop_index('ix_posts_status', table_name='posts')
    op.drop_index('ix_posts_user_id', table_name='posts')

    for table, columns in NEW_COLUMNS.items():
        with op.batch_alter_table(table, schema=None) as batch_op:
            for name, _, _ in columns:
                if name != 'channel_message_id':
                    batch_op.drop_column(name)

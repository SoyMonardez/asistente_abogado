"""índice de texto sobre el catálogo de InfoLEG, para encontrar normas por nombre o tema"""
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Sin disparadores: el catálogo se importa entero y al final se reconstruye el índice.
    op.execute("CREATE VIRTUAL TABLE infoleg_fichas_fts USING fts5(titulo, sumario, content='infoleg_fichas', "
               "content_rowid='id', tokenize='unicode61 remove_diacritics 2')")
    op.execute("INSERT INTO infoleg_fichas_fts(infoleg_fichas_fts) VALUES ('rebuild')")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS infoleg_fichas_fts")

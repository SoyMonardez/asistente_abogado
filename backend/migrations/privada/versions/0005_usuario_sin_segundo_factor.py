"""ingreso con usuario y contraseña, sin segundo factor"""
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ALTER directo (SQLite 3.35+), sin recrear la tabla: las claves foráneas que apuntan a usuarios quedan igual.
    op.execute("ALTER TABLE usuarios RENAME COLUMN correo TO usuario")
    op.execute("ALTER TABLE usuarios DROP COLUMN totp_secreto")
    op.execute("ALTER TABLE usuarios DROP COLUMN totp_ultimo_paso")


def downgrade() -> None:
    op.execute("ALTER TABLE usuarios ADD COLUMN totp_ultimo_paso INTEGER NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE usuarios ADD COLUMN totp_secreto VARCHAR(64) NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE usuarios RENAME COLUMN usuario TO correo")

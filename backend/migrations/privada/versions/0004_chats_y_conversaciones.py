"""chats y conversaciones"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD COLUMN directo, sin recrear la tabla: así se conservan los disparadores de inmutabilidad.
    op.add_column('bloques_expediente', sa.Column('fecha', sa.DateTime(), nullable=True))
    op.add_column('bloques_expediente', sa.Column('autor', sa.String(length=120), nullable=True))
    op.add_column('documentos_expediente', sa.Column('deriva_de', sa.String(length=32), nullable=True))

    op.create_table('conversaciones',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('estudio_id', sa.String(length=32), nullable=False),
    sa.Column('expediente_id', sa.String(length=32), nullable=True),
    sa.Column('usuario_id', sa.String(length=32), nullable=False),
    sa.Column('titulo', sa.String(length=200), nullable=False),
    sa.Column('creada_en', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['estudio_id'], ['estudios.id'], name=op.f('fk_conversaciones_estudio_id_estudios')),
    sa.ForeignKeyConstraint(['expediente_id'], ['expedientes.id'], name=op.f('fk_conversaciones_expediente_id_expedientes')),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], name=op.f('fk_conversaciones_usuario_id_usuarios')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_conversaciones'))
    )
    with op.batch_alter_table('conversaciones', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_conversaciones_estudio_id'), ['estudio_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_conversaciones_expediente_id'), ['expediente_id'], unique=False)

    op.create_table('turnos',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('conversacion_id', sa.String(length=32), nullable=False),
    sa.Column('trabajo_id', sa.String(length=32), nullable=False),
    sa.Column('creado_en', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['conversacion_id'], ['conversaciones.id'], name=op.f('fk_turnos_conversacion_id_conversaciones')),
    sa.ForeignKeyConstraint(['trabajo_id'], ['trabajos.id'], name=op.f('fk_turnos_trabajo_id_trabajos')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_turnos')),
    sa.UniqueConstraint('trabajo_id', name=op.f('uq_turnos_trabajo_id'))
    )
    with op.batch_alter_table('turnos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_turnos_conversacion_id'), ['conversacion_id'], unique=False)

    op.create_table('dictados',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('estudio_id', sa.String(length=32), nullable=False),
    sa.Column('contenido', sa.LargeBinary(), nullable=False),
    sa.Column('creado_en', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['estudio_id'], ['estudios.id'], name=op.f('fk_dictados_estudio_id_estudios')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dictados'))
    )


def downgrade() -> None:
    op.drop_table('dictados')
    op.drop_table('turnos')
    op.drop_table('conversaciones')
    op.drop_column('documentos_expediente', 'deriva_de')
    op.drop_column('bloques_expediente', 'autor')
    op.drop_column('bloques_expediente', 'fecha')

from alembic import context

cfg = context.config
with cfg.attributes["motor"].connect() as con:
    context.configure(
        connection=con,
        target_metadata=cfg.attributes["metadata"],
        render_as_batch=True,  # SQLite necesita recrear tablas para alterarlas
        include_name=lambda nombre, tipo, _: not (tipo == "table" and nombre.startswith("bloques_fts")),
    )
    with context.begin_transaction():
        context.run_migrations()

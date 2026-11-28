from alembic import context

config = context.config


def run_migrations_offline() -> None:
    raise RuntimeError("JOBN migrations require an unlocked SQLCipher connection")


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is None:
        raise RuntimeError("Missing unlocked SQLCipher connection")
    context.configure(connection=connection, target_metadata=None, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

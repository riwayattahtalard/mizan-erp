"""
Archive et journal e-facture en ajout seul, garanti par la base.

Le refus dans les modèles Django protège du code applicatif ; ces déclencheurs
protègent aussi d'un script, d'un shell ou d'une requête SQL directe. Seul un
administrateur de la base peut les lever (``ALTER TABLE … DISABLE TRIGGER``),
geste qui laisse une trace dans les journaux PostgreSQL. SQLite (tests) n'en a
pas besoin : les garde-fous des modèles y sont testés.
"""
from django.db import migrations

TABLES = ('einvoice_documents', 'einvoice_events')

FUNCTION = """
CREATE OR REPLACE FUNCTION einvoice_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Archive e-facture en ajout seul : % interdit sur %', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;
"""


def install(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(FUNCTION, params=None)  # « % » littéraux : pas d’interpolation
    for table in TABLES:
        schema_editor.execute(
            f'CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} '
            f'FOR EACH ROW EXECUTE FUNCTION einvoice_append_only();')
        schema_editor.execute(
            f'CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} '
            f'FOR EACH STATEMENT EXECUTE FUNCTION einvoice_append_only();')


def uninstall(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    for table in TABLES:
        schema_editor.execute(f'DROP TRIGGER IF EXISTS {table}_append_only ON {table};')
        schema_editor.execute(f'DROP TRIGGER IF EXISTS {table}_no_truncate ON {table};')
    schema_editor.execute('DROP FUNCTION IF EXISTS einvoice_append_only();')


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0022_einvoice'),
    ]

    operations = [
        migrations.RunPython(install, uninstall),
    ]

"""Indexes for finding customers by name or source key without reading every profile (Lumina Assistant's
find_customer, assistant/tools.py).

The name index is a trigram index (pg_trgm), so "contains" searches on part of a name use it. pg_trgm is created
once per database in the public schema, which every organization's schema can see. The index expressions match
the queries in assistant/tools.py exactly: change both together.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('matching', '0007_person_corrections'),
    ]

    operations = [
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;", migrations.RunSQL.noop),
        migrations.RunSQL(
            'CREATE INDEX IF NOT EXISTS matching_profile_name_trgm ON matching_profile '
            'USING gin ((UPPER(("values" ->> \'name\'))) public.gin_trgm_ops);',
            'DROP INDEX IF EXISTS matching_profile_name_trgm;'),
        migrations.RunSQL(
            'CREATE INDEX IF NOT EXISTS matching_profile_key_upper ON matching_profile (UPPER("key"));',
            'DROP INDEX IF EXISTS matching_profile_key_upper;'),
    ]

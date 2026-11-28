"""The older customer model (mdm) is gone: conversations belong to people matching built ("C-10001").

The customer column of conversations and the mdm tables are dropped with SQL, because the mdm app (and so its
own migrations) no longer exists. IF EXISTS: a database made after mdm was removed never had them.
"""

from django.db import migrations, models

MDM_TABLES = ["mdm_fieldcorrection", "mdm_goldenfield", "mdm_matchsuggestion", "mdm_customerlink",
              "mdm_fieldweight", "mdm_customer"]


class Migration(migrations.Migration):

    dependencies = [
        ("interactions", "0002_interaction_person"),
    ]

    operations = [
        migrations.RunSQL("ALTER TABLE interactions_interaction DROP COLUMN IF EXISTS customer_id",
                          reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL([f"DROP TABLE IF EXISTS {t} CASCADE" for t in MDM_TABLES]
                          + ["DELETE FROM django_migrations WHERE app = 'mdm'"],
                          reverse_sql=migrations.RunSQL.noop),
        migrations.AlterField(
            model_name="interaction",
            name="person",
            field=models.CharField(db_index=True, max_length=20),
        ),
    ]

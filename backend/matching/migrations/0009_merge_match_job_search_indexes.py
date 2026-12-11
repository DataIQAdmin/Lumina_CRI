# Joins two migrations made at the same time on different branches: the match job (main) and the customer
# search indexes (Lumina AI). Neither changes what the other does.
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0008_match_job"),
        ("matching", "0008_profile_search_indexes"),
    ]

    operations = []

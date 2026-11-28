"""Load made-up customers into two demo sources (raw tables, column rules and mapping), then run matching so the
Customers, Review queue and Data quality screens have golden records to show. Replaces earlier demo data only;
other sources are left alone. Runs in one organization's schema:

    python manage.py seed_golden_demo --schema axis --customers 200
"""

from django.core.management.base import BaseCommand
from django_tenants.utils import schema_context

from matching import golden_demo, service


class Command(BaseCommand):
    help = "Load demo customers with messy cases into the raw layer and build their golden records."

    def add_arguments(self, parser):
        parser.add_argument("--schema", required=True, help="The organization, e.g. axis or hdfc.")
        parser.add_argument("--customers", type=int, default=200)
        parser.add_argument("--no-run", action="store_true", help="Load the data but do not run matching.")

    def handle(self, *args, schema, customers, no_run=False, **options):
        with schema_context(schema):
            core, app, answer = golden_demo.load(customers)
            self.stdout.write(f"{core.name}: {customers} customers · {app.name}: "
                              f"{sum(len(v) for v in answer.values())} users")
            if no_run:
                return
            summary = service.run("seed_golden_demo")
        self.stdout.write(self.style.SUCCESS(
            f"Matching done: {summary['people']} people from {summary['profiles']} records · "
            f"{summary['matched']} matched · {summary['review']} to review · {summary['conflicts']} with conflicts"))

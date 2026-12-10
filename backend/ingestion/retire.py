"""Removing connectors for good: one a bank's admin deletes, or the built-in demo sources (fake FLEXCUBE,
Salesforce export, branch files) when a bank should see only its real systems (DEMO_SOURCES=off).

Runs inside the current organization's schema. Removes the sources, everything read from them, and the
people (customer IDs) that no other system describes (with their conversations and corrections, which described data
that is gone). People another system still describes stay, rebuilt on the next matching run. Safe to run again.
"""

from dataclasses import dataclass

from django.db import transaction

from .connectors.catalog import DEMO_TYPES


@dataclass
class RetireResult:
    sources: int = 0
    records: int = 0
    products: int = 0
    customers_removed: int = 0
    corrections_removed: int = 0
    conversations_removed: int = 0


def demo_sources():
    from sources.models import Source

    return Source.objects.filter(connector_type__in=DEMO_TYPES)


def plan(sources=None):
    """What remove_sources() would remove, without changing anything. Default: the demo sources."""
    from ingestion.models import SourceRecord
    from matching.removal import counts, doomed
    from products.models import Holding

    sources = list(demo_sources() if sources is None else sources)
    profiles, people = doomed(sources)
    found = counts(people)
    return RetireResult(
        sources=len(sources),
        # Customers as each source knows them. Profiles are built from the raw tables, which every connector
        # fills; SourceRecord is only written by the older sync path, so it reads 0 for most connectors.
        records=max(profiles.count(), SourceRecord.objects.filter(source__in=sources).count()),
        products=Holding.objects.filter(source__in=sources).count(),
        customers_removed=len(people),
        corrections_removed=found["corrections"],
        conversations_removed=found["conversations"],
    )


@transaction.atomic
def remove_sources(sources):
    """Delete these sources, everything read from them and the people only they described. The people other
    sources still describe are rebuilt on the next matching run."""
    from ingestion.models import RawRecord, SourceRecord
    from matching.removal import doomed, forget

    sources = list(sources)
    result = plan(sources)
    if not sources:
        return result
    forget(*doomed(sources))
    SourceRecord.objects.filter(source__in=sources).delete()
    RawRecord.objects.filter(source__in=sources).delete()
    for source in sources:
        source.delete()  # products, sync history, uploads, raw tables and stored secrets go with it
    return result


def remove_demo_sources():
    """The hosted demo's start-up: remove the built-in demo sources if any are left."""
    return remove_sources(demo_sources())

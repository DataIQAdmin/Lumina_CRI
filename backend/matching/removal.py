"""What goes when customer data is removed for good (a file, a table or a whole connector).

A person (customer ID "C-10001") that only the removed rows describe goes with them: their saved golden
records, corrections and conversations described data that is gone. A person another source still describes
stays; the next matching run rebuilds them from what is left. Customer IDs are never reused.
"""

from .models import GoldenApproval, GoldenRecord, PersonCorrection, Profile


def doomed(sources, keys=None):
    """(profiles of these rows, people only they describe). keys: the sources' customer IDs, or None for all."""
    profiles = Profile.objects.filter(source__in=sources)
    if keys is not None:
        profiles = profiles.filter(key__in=keys)
    people = set(profiles.exclude(person="").values_list("person", flat=True))
    elsewhere = set(Profile.objects.filter(person__in=people).exclude(id__in=profiles.values("id"))
                    .values_list("person", flat=True))
    return profiles, people - elsewhere


def raw_keys(source, names):
    """Customer IDs in these raw tables of a source, read as matching reads them: the column mapped to
    customer_id, cleaned the same way, so they equal the keys of the profiles those tables build."""
    from ingestion.models import FieldMap, RawTable
    from ingestion.rules import rows_of

    from . import normalize

    names = set(names)
    id_columns = dict(FieldMap.objects.filter(source=source, table__in=names, field="customer_id")
                      .values_list("table", "column"))
    keys = set()
    for table in RawTable.objects.filter(source=source, name__in=id_columns):
        column = id_columns[table.name]
        if column not in (table.columns or []):
            continue
        i = table.columns.index(column)
        keys.update(k for k in (normalize.text(plain[i]) for _, plain, _ in rows_of(table)) if k)
    return keys


def leaving_keys(source, names):
    """Customer IDs only these raw tables hold: in them, and in no other raw table of the source."""
    from ingestion.models import RawTable

    names = set(names)
    others = set(RawTable.objects.filter(source=source).exclude(name__in=names).values_list("name", flat=True))
    return raw_keys(source, names) - raw_keys(source, others)


def drop_raw_tables(source, names):
    """Delete these raw tables and their field mapping, so later syncs and matching runs do not read them again."""
    from ingestion.models import FieldMap, RawTable

    RawTable.objects.filter(source=source, name__in=names).delete()
    FieldMap.objects.filter(source=source, table__in=names).delete()


def counts(people):
    from interactions.models import Interaction

    return {"conversations": Interaction.objects.filter(person__in=people).count(),
            "corrections": PersonCorrection.objects.filter(person__in=people).count()}


def forget(profiles, people):
    """Delete these profiles and everything kept about people only they described."""
    from interactions.models import Interaction

    Interaction.objects.filter(person__in=people).delete()
    GoldenRecord.objects.filter(person__in=people).delete()  # their values go with them
    GoldenApproval.objects.filter(person__in=people).delete()
    PersonCorrection.objects.filter(person__in=people).delete()
    profiles.delete()

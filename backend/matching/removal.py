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

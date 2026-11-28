"""Synthetic customers for the golden record: demo data, the end-to-end test and the large-volume benchmark.

Two systems hold the same made-up customers, written the way real systems write them, with the messy cases the
golden record must handle (every number below is deterministic for a given seed):

- core banking (customer_master): every customer once; uppercase names, DD-MM-YYYY dates, a PAN for most.
- mobile app (app_users): about 70% of the customers, own IDs, "Name Surname" or an initial, its own dates,
  and a reference back to the core ID for some.

Messy cases, by customer number i (the i-th made-up person):
- i % 10 == 3: the app holds a different date of birth: an identity conflict a person must settle.
- i % 10 == 5: the app holds the customer twice (a duplicate inside one system, one with a typo in the name).
- i % 10 == 7: no PAN anywhere and no email in core banking: missing fields.
- i % 20 == 9: a bad mobile number in core banking ("98-123"): that row fails its rule and is held back.

Nothing here is a real person: names are combined from short lists, PANs and mobiles from the customer number.
"""

import csv
import io
import random
from datetime import date, timedelta

from django.db import transaction

FIRST = ["Rohan", "Priya", "Arjun", "Meera", "Vikram", "Asha", "Karan", "Sunita", "Ravi", "Lata", "Imran", "Sana",
         "Dev", "Nisha", "Rahul", "Anjali", "Suresh", "Kavya", "Manoj", "Pooja"]
LAST = ["Kumar", "Sharma", "Rao", "Iyer", "Singh", "Menon", "Gill", "Patel", "Das", "Shaikh", "Nair", "Joshi",
        "Reddy", "Bose", "Khan", "Pillai"]
CITIES = [("Mumbai", "Maharashtra", "400001"), ("Chennai", "Tamil Nadu", "600020"), ("Pune", "Maharashtra", "411001"),
          ("Delhi", "Delhi", "110001"), ("Bengaluru", "Karnataka", "560001")]
COUNTRIES = ["India"] * 8 + ["UAE", "Singapore"]

CORE_COLUMNS = ["CustomerID", "CustomerName", "DateOfBirth", "PAN", "PhoneNumber", "EmailAddress", "Address", "City",
                "State", "Pincode", "Country", "LastUpdatedTimestamp"]
APP_COLUMNS = ["userId", "fullName", "dob", "pan", "mobile", "email", "cifRef", "country", "updatedAt"]

# Column rules a data steward would set: rows breaking any of them are held back from the golden record.
CORE_RULES = {"CustomerID": r"^AXC\d+$", "PAN": r"^([A-Z]{5}[0-9]{4}[A-Z])?$", "PhoneNumber": r"^[6-9][0-9]{9}$"}
APP_RULES = {"userId": r"^usr_\d+(_2)?$", "mobile": r"^[6-9][0-9]{9}$"}
CORE_MAP = {"customer_id": "CustomerID", "updated_at": "LastUpdatedTimestamp", "name": "CustomerName",
            "dob": "DateOfBirth", "pan": "PAN", "mobile": "PhoneNumber", "email": "EmailAddress", "address": "Address",
            "city": "City", "state": "State", "pincode": "Pincode", "country": "Country"}
APP_MAP = {"customer_id": "userId", "updated_at": "updatedAt", "name": "fullName", "dob": "dob", "pan": "pan",
           "mobile": "mobile", "email": "email", "cross_ref": "cifRef", "country": "country"}


def _pan(i):
    letters = "".join(chr(65 + (i // 26 ** k) % 26) for k in range(4))
    return f"{letters}P{1000 + i % 9000}{chr(65 + i % 26)}"


def customers(n, seed=7):
    """(core rows, app rows, answer) for n made-up customers. answer: {core ID: [app IDs of the same person]}."""
    rnd = random.Random(seed)
    core, app, answer = [], [], {}
    for i in range(n):
        first, last = FIRST[(i * 7 + seed) % len(FIRST)], LAST[(i * 11 + seed) % len(LAST)]
        born = date(1950, 1, 1) + timedelta(days=(i * 97 + seed) % 20000)
        city = CITIES[i % len(CITIES)]
        core_id, mobile = f"AXC{100000 + i}", str(9000000000 + i * 37 % 999999999)
        pan = "" if i % 10 == 7 else _pan(i)
        email = "" if i % 10 == 7 else f"{first}.{last}{i}@mail.example".lower()
        stamp = f"2026-{1 + i % 12:02d}-{1 + i % 28:02d} 10:00:00"
        core.append([core_id, f"{first} {last}".upper(), born.strftime("%d-%m-%Y"), pan,
                     "98-123" if i % 20 == 9 else mobile, email, f"{10 + i % 90}, Main Road", *city,
                     COUNTRIES[i % len(COUNTRIES)], stamp])
        if rnd.random() >= 0.7:
            continue  # not every customer uses the app
        app_dob = (born + timedelta(days=400)) if i % 10 == 3 else born
        user = f"usr_{100000 + i}"
        app.append([user, f"{first} {last[0]}" if i % 3 == 0 else f"{first} {last}", app_dob.isoformat(), pan,
                    mobile, email, core_id if i % 4 == 0 else "", COUNTRIES[i % len(COUNTRIES)],
                    f"2026-11-{1 + i % 28:02d}T09:00:00Z"])
        answer[core_id] = [user]
        if i % 10 == 5:  # the same customer signed up twice, with a typo
            app.append([f"{user}_2", f"{first}a {last}", born.isoformat(), pan, mobile, email, "",
                        COUNTRIES[i % len(COUNTRIES)], "2026-10-01T09:00:00Z"])
            answer[core_id].append(f"{user}_2")
    return core, app, answer


@transaction.atomic
def load(n=200, seed=7, by="Lumina demo data"):
    """Put the demo customers in two raw sources with their column rules and mapping, replacing earlier demo data.
    Returns (core source, app source, answer). Matching is not run: it runs when someone starts it."""
    from ingestion.models import ColumnRule, FieldMap
    from ingestion.raw import save_table
    from sources.models import Source, UploadedFile

    core_rows, app_rows, answer = customers(n, seed)
    core, _ = Source.objects.update_or_create(code="demo-core", defaults={
        "name": "Demo core banking", "category": "Core banking", "trust": "0.90", "connector_type": "file_upload"})
    app, _ = Source.objects.update_or_create(code="demo-app", defaults={
        "name": "Demo mobile app", "category": "App", "trust": "0.60", "connector_type": "file_upload"})
    for source, table, columns, rows, rules, mapping in [
            (core, "customer_master", CORE_COLUMNS, core_rows, CORE_RULES, CORE_MAP),
            (app, "app_users", APP_COLUMNS, app_rows, APP_RULES, APP_MAP)]:
        # Kept as an uploaded CSV too, as if someone had uploaded it: the connector lists and re-reads its tables
        # from its files ("Check tables"), like any file upload.
        text = io.StringIO()
        csv.writer(text, lineterminator="\n").writerows([columns, *rows])
        UploadedFile.objects.filter(source=source).delete()
        UploadedFile.objects.create(source=source, name=f"{table}.csv", content=text.getvalue(), rows=len(rows),
                                    uploaded_by=by)
        save_table(source, table, columns, rows)
        ColumnRule.objects.filter(source=source).delete()
        FieldMap.objects.filter(source=source).delete()
        ColumnRule.objects.bulk_create(ColumnRule(source=source, table=table, column=c, pattern=p, applied_by=by)
                                       for c, p in rules.items())
        FieldMap.objects.bulk_create(FieldMap(source=source, table=table, field=f, column=c, mapped_by=by)
                                     for f, c in mapping.items())
    return core, app, answer

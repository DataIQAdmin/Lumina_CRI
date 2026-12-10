"""Copy one organization's source setup from this database to another Lumina database (e.g. local to production).

What is copied, per source (matched by connector type, e.g. postgresql to postgresql): the column rules, the field
mapping and the source's trust; and the organization's matching settings. Nothing else: connection strings stay
where they are (each server encrypts them with its own key), and raw rows, matching results and golden records are
built on the target by syncing and running matching there.

  python manage.py copy_org_setup export --org axis --file setup.json
  python manage.py copy_org_setup import --org axis --file setup.json            # shows what would change
  python manage.py copy_org_setup import --org axis --file setup.json --apply    # changes it

import asks for the target database's connection string at a hidden prompt, so it never appears on screen or in
the shell history. Without --apply nothing is written.
"""

import getpass
import json
import os
import subprocess
import sys

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Copy an organization's column rules, field mapping, trust and matching settings to another database."

    def add_arguments(self, parser):
        parser.add_argument("mode", choices=["export", "import"])
        parser.add_argument("--org", required=True, help="Schema name, e.g. axis.")
        parser.add_argument("--file", required=True)
        parser.add_argument("--apply", action="store_true", help="import only: write the changes.")

    def run_from_argv(self, argv):
        # import: ask for the target database, then run this command again in a child process whose environment
        # (only) carries it, so Django connects to the target from the start. .env does not override it.
        if len(argv) > 2 and argv[2] == "import" and not os.environ.get("COPY_ORG_SETUP_TARGET"):
            url = getpass.getpass("Paste the TARGET Lumina DATABASE_URL (hidden), then press Enter: ").strip()
            if not url.startswith("postgres"):
                sys.exit("That is not a postgres connection string. Nothing was changed.")
            env = {**os.environ, "DATABASE_URL": url, "COPY_ORG_SETUP_TARGET": "1"}
            sys.exit(subprocess.run([sys.executable, *argv], env=env).returncode)
        super().run_from_argv(argv)

    def handle(self, *args, mode, org, file, apply, **options):
        from django.db import connection
        from django_tenants.utils import schema_context

        host = connection.settings_dict.get("HOST", "")
        self.stdout.write(f"Database host: {host}")
        with schema_context(org):
            if mode == "export":
                self._export(org, file)
            else:
                self._import(org, file, apply)

    def _export(self, org, file):
        from ingestion.models import ColumnRule, FieldMap
        from matching.models import MatchSettings
        from sources.models import Source

        out = {"org": org, "sources": [], "match_settings": None}
        for s in Source.objects.filter(enabled=True).order_by("code"):
            out["sources"].append({
                "code": s.code, "name": s.name, "connector_type": s.connector_type,
                "trust": str(s.trust), "field_trust": s.field_trust,
                "rules": list(ColumnRule.objects.filter(source=s).values("table", "column", "pattern")),
                "maps": list(FieldMap.objects.filter(source=s).values("table", "field", "column")),
            })
        m = MatchSettings.objects.filter(pk=1).first()
        out["match_settings"] = m.values if m else None
        with open(file, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
        for s in out["sources"]:
            self.stdout.write(f"  {s['name']} ({s['connector_type']}): {len(s['rules'])} rules, {len(s['maps'])} mapped fields")
        self.stdout.write(f"Matching settings: {'yes' if out['match_settings'] else 'defaults'}. Written to {file}.")

    def _import(self, org, file, apply):
        from decimal import Decimal

        from django.db import transaction

        from ingestion.models import ColumnRule, FieldMap, RawTable
        from matching.models import MatchSettings
        from sources.models import Source

        with open(file, encoding="utf-8") as f:
            data = json.load(f)
        if data["org"] != org:
            raise CommandError(f"The file is for {data['org']}, not {org}.")

        targets = list(Source.objects.order_by("code"))
        self.stdout.write("Sources on the target:")
        for t in targets:
            tables = RawTable.objects.filter(source=t).count()
            self.stdout.write(f"  {t.code}  {t.name}  ({t.connector_type or 'built-in'}, "
                              f"{'on' if t.enabled else 'off'}, {tables} tables synced)")

        plan = []
        for s in data["sources"]:
            same = [t for t in targets if t.connector_type == s["connector_type"] and t.enabled]
            if len(same) != 1:
                raise CommandError(
                    f"{s['name']}: the target needs exactly one switched-on {s['connector_type']} source, "
                    f"found {len(same)}. Add or switch off connectors in the app first.")
            t = same[0]
            synced = set(RawTable.objects.filter(source=t).values_list("name", flat=True))
            wanted = {r["table"] for r in s["rules"]} | {m["table"] for m in s["maps"]}
            missing = sorted(wanted - synced)
            plan.append((s, t, missing))
            self.stdout.write(f"\n{s['name']} -> {t.name} ({t.code})")
            self.stdout.write(f"  rules {ColumnRule.objects.filter(source=t).count()} -> {len(s['rules'])}, "
                              f"mapped fields {FieldMap.objects.filter(source=t).count()} -> {len(s['maps'])}, "
                              f"trust {t.trust} -> {s['trust']}")
            if missing:
                self.stdout.write(self.style.WARNING(f"  not synced yet on the target: {', '.join(missing)}"))

        self.stdout.write(f"\nMatching settings: {'replaced' if data['match_settings'] else 'unchanged'}"
                          + (f" (auto_approve {data['match_settings'].get('auto_approve', False)})"
                             if data["match_settings"] else ""))
        if not apply:
            self.stdout.write(self.style.WARNING("\nDry run: nothing written. Add --apply to write it."))
            return

        with transaction.atomic():
            for s, t, _ in plan:
                ColumnRule.objects.filter(source=t).delete()
                FieldMap.objects.filter(source=t).delete()
                ColumnRule.objects.bulk_create(
                    [ColumnRule(source=t, applied_by="copy_org_setup", **r) for r in s["rules"]])
                FieldMap.objects.bulk_create(
                    [FieldMap(source=t, mapped_by="copy_org_setup", **m) for m in s["maps"]])
                t.trust, t.field_trust = Decimal(s["trust"]), s["field_trust"]
                t.save(update_fields=["trust", "field_trust"])
            if data["match_settings"]:
                MatchSettings.objects.update_or_create(
                    pk=1, defaults={"values": data["match_settings"], "updated_by": "copy_org_setup"})
        self.stdout.write(self.style.SUCCESS("\nWritten. Now run matching in the app (Customers, Run matching)."))

"""Run Lumina AI's question test set (assistant/evalset.py) against one bank's data and print a report.

    python manage.py tenant_command assistant_eval --schema=axis
    python manage.py tenant_command assistant_eval --schema=axis --model          # also the model questions (slow)
    python manage.py tenant_command assistant_eval --schema=axis --only dual avg   # cases whose id starts so

Exits with status 1 when a case fails, so it can run before a release. Read-only: it only asks questions.
"""

import json

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from accounts.roles import can
from assistant import evalset


class Command(BaseCommand):
    help = "Ask Lumina AI the question test set and check every answer against the database."

    def add_arguments(self, parser):
        parser.add_argument("--model", action="store_true", help="Also run the questions the AI model answers.")
        parser.add_argument("--only", nargs="*", help="Only cases whose id starts with one of these.")
        parser.add_argument("--admin", help="Username to ask as admin (default: the first superuser).")
        parser.add_argument("--agent", help="Username with a front-line role (default: one without view_pii).")
        parser.add_argument("--json", help="Also write the full results to this file.")

    def handle(self, *args, **options):
        admin = self._user(options["admin"]) or User.objects.filter(is_superuser=True, is_active=True).first()
        if admin is None:
            raise CommandError("No admin user: pass --admin <username>.")
        agent = self._user(options["agent"]) or next(
            (u for u in User.objects.filter(is_active=True, is_superuser=False).order_by("username")
             if not can(u, "view_pii")), None)
        person, name = evalset.pick_customer(admin)
        tenant = getattr(connection, "tenant", None)
        ctx = evalset.Context(admin=admin, agent=agent, person=person, name=name, org=getattr(tenant, "name", ""))
        self.stdout.write(f"Asking as {admin.username} (admin) and {getattr(agent, 'username', 'nobody')} (agent); "
                          f"sample customer {person} {name!r}.\n")
        results = evalset.run(ctx, include_model=options["model"], only=options["only"])
        for r in results:
            if r["skipped"]:
                mark, detail = "SKIP", "model question (use --model)" if not r["problems"] else r["problems"][0]
            else:
                mark, detail = ("PASS" if r["ok"] else "FAIL"), f"{r.get('seconds', 0):.1f}s"
            self.stdout.write(f"{mark}  {r['id']:<22} {detail:<10} {r['question']}")
            for problem in r["problems"] if not r["skipped"] else []:
                self.stdout.write(f"        - {problem}")
            if not r["ok"] and r.get("answer"):
                self.stdout.write("        answer: " + r["answer"][:300].replace("\n", " | "))
        ran = [r for r in results if not r["skipped"]]
        failed = [r for r in ran if not r["ok"]]
        self.stdout.write(f"\n{len(ran) - len(failed)} of {len(ran)} passed, {len(results) - len(ran)} skipped.")
        if options["json"]:
            with open(options["json"], "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=1, default=str)
        if failed:
            raise SystemExit(1)

    def _user(self, username):
        if not username:
            return None
        try:
            return User.objects.get(username=username)
        except User.DoesNotExist as exc:
            raise CommandError(f"No user {username}.") from exc

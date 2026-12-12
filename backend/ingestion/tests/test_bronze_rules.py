"""Bronze counts, regex rules with preview, the silver layer they build, the regex tester and the clean start."""

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from ingestion.bronze import profile_column
from ingestion.clean_start import clean_start
from ingestion.fake_people import fake_table
from ingestion.models import ColumnRule, FieldMap, RawRow, RawTable
from ingestion.regex_library import READY_REGEXES
from ingestion.rules import RuleError, compile_rule
from sources.models import Source

CSV = (b"CustomerID,CustomerName,Phone,EmailAddress,PAN\n"
       b"C1,Asha Rao,9876543210,asha@bank.in,ABCDE1234F\n"
       b"C2,Vikram,987654321,vikram@bank.in,abcde1234f\n"
       b"C3,Meera,9876543,,\n")
TABLE = "customer_master"


def client(username, superuser=False, group=None):
    user = User.objects.create_user(username, password="Strong-pass-123", is_superuser=superuser)
    if group:
        user.groups.add(Group.objects.get(name=group))
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def admin(db):
    return client("rule.admin", superuser=True)


@pytest.fixture
def code(admin):
    """A CSV connector with its one table profiled."""
    made = admin.post("/api/connectors/", {"name": "Branch files", "connector_type": "file_upload", "trust": 40},
                      format="json").json()["code"]
    admin.post(f"/api/connectors/{made}/upload/", {"files": [SimpleUploadedFile(f"{TABLE}.csv", CSV)]},
               format="multipart")
    assert admin.post(f"/api/raw/{made}/read/", {"table": TABLE}, format="json").status_code == 200
    return made


def rule(admin, code, column, pattern):
    return admin.post(f"/api/rules/{code}/", {"table": TABLE, "column": column, "pattern": pattern}, format="json")


def test_only_the_chosen_table_is_profiled(admin, code):
    assert admin.post(f"/api/raw/{code}/discover/").json()["tables"] == [TABLE]
    assert RawTable.objects.filter(source__code=code).count() == 1
    assert admin.get(f"/api/raw/{code}/profile/", {"table": "other"}).status_code == 404


def test_counts_per_column(admin, code):
    columns = {c["name"]: c for c in admin.get(f"/api/raw/{code}/profile/", {"table": TABLE}).json()
               ["profile"]["columns"]}
    assert columns["Phone"]["counts"] == [{"label": "10 digits", "count": 1}, {"label": "9 digits", "count": 1},
                                          {"label": "7 digits", "count": 1}]
    assert columns["CustomerName"]["counts"] == []  # a name can be any length
    assert columns["EmailAddress"]["filled"] == 2 and columns["EmailAddress"]["empty"] == 1
    assert columns["EmailAddress"]["counts"] == [{"label": "Up to 50 characters", "count": 2},
                                                 {"label": "Over 50 characters", "count": 0}]
    assert columns["PAN"]["counts"] == [{"label": "10 characters", "count": 2}]  # counted on the real value
    assert columns["PAN"]["unique"] == 2


def test_column_named_for_a_number_but_holding_something_else_has_no_length_count():
    assert profile_column("PhoneType", ["Office", "Home"])["counts"] == []
    assert profile_column("Pincode", ["560001", "5600"])["counts"] == [{"label": "6 digits", "count": 1},
                                                                       {"label": "4 digits", "count": 1}]


def test_regex_check_says_if_it_is_proper(admin, db):
    assert admin.post("/api/regex/check/", {"pattern": r"^\d{10}$"}, format="json").json()["valid"] is True
    bad = admin.post("/api/regex/check/", {"pattern": "([0-9"}, format="json").json()
    assert bad["valid"] is False and "Not a valid regular expression" in bad["error"]
    assert admin.post("/api/regex/check/", {"pattern": "  "}, format="json").json()["valid"] is False
    with pytest.raises(RuleError):
        compile_rule("a" * 301)


def test_preview_changes_nothing_and_shows_pass_and_fail(admin, code):
    body = admin.post(f"/api/rules/{code}/preview/", {"table": TABLE, "column": "Phone", "pattern": r"\d{10}"},
                      format="json").json()
    assert (body["total"], body["passed"], body["failed"]) == (3, 1, 2)  # the whole value must match
    assert body["empty"] == 0
    pan = admin.post(f"/api/rules/{code}/preview/", {"table": TABLE, "column": "PAN", "pattern": r"\w+"},
                     format="json").json()
    assert (pan["passed"], pan["empty"], pan["matched"]) == (2, 1, 2)  # C3 has no PAN
    assert [(s["value"], s["passed"]) for s in body["sample"]] == [
        ("9876543210", True), ("987654321", False), ("9876543", False)]
    assert not ColumnRule.objects.exists()


def test_preview_checks_the_real_identity_number_but_shows_it_masked(admin, code):
    body = admin.post(f"/api/rules/{code}/preview/", {"table": TABLE, "column": "PAN",
                                                      "pattern": r"[A-Z]{5}\d{4}[A-Z]"}, format="json").json()
    assert [(s["value"], s["passed"]) for s in body["sample"]] == [
        ("XXXXXX234F", True), ("XXXXXX234f", False), ("", False)]
    stored = str(list(RawRow.objects.values_list("values", "protected")))
    assert "ABCDE1234F" not in stored and "abcde1234f" not in stored


def test_silver_is_empty_until_a_rule_is_applied(admin, code):
    assert admin.get(f"/api/silver/{code}/").json()["tables"][0]["passed"] == 0
    assert admin.get(f"/api/silver/{code}/rows/", {"table": TABLE}).json()["results"] == []


def test_only_rows_passing_every_rule_reach_silver(admin, code):
    assert rule(admin, code, "Phone", r"\d{9,10}").json() == {"passed": 2, "failed": 1, "total": 3}
    assert rule(admin, code, "PAN", r"[A-Z]{5}\d{4}[A-Z]").status_code == 200
    listed = admin.get(f"/api/silver/{code}/").json()["tables"][0]
    assert (listed["rules"], listed["passed"], listed["rejected"]) == (2, 1, 2)
    good = admin.get(f"/api/silver/{code}/rows/", {"table": TABLE}).json()
    assert [r["values"][0] for r in good["results"]] == ["C1"]
    bad = admin.get(f"/api/silver/{code}/rows/", {"table": TABLE, "show": "rejected"}).json()["results"]
    assert [(r["values"][0], sorted(r["failed"])) for r in bad] == [("C2", ["PAN"]), ("C3", ["PAN", "Phone"])]


def test_a_rule_survives_reading_again_and_can_be_removed(admin, code):
    rule(admin, code, "Phone", r"\d{10}")
    admin.post(f"/api/raw/{code}/read/", {"table": TABLE}, format="json")
    columns = admin.get(f"/api/rules/{code}/", {"table": TABLE}).json()["columns"]
    assert next(c for c in columns if c["name"] == "Phone")["pattern"] == r"\d{10}"
    assert admin.post(f"/api/rules/{code}/remove/", {"table": TABLE, "column": "Phone"},
                      format="json").json()["removed"] == 1
    assert admin.get(f"/api/silver/{code}/").json()["tables"][0]["rules"] == 0


def test_a_bad_regex_is_not_applied(admin, code):
    assert rule(admin, code, "Phone", "([0-9").status_code == 400
    assert rule(admin, code, "Nope", r"\d+").status_code == 400
    assert not ColumnRule.objects.exists()


def test_each_column_gets_its_own_regex_in_one_go(admin, code):
    got = admin.post(f"/api/rules/{code}/", {"table": TABLE, "rules": [
        {"column": "Phone", "pattern": r"\d{10}"}, {"column": "CustomerID", "pattern": r"C\d"}]}, format="json")
    assert got.status_code == 200
    assert [(r["column"], r["passed"], r["total"]) for r in got.json()["results"]] == [
        ("Phone", 1, 3), ("CustomerID", 3, 3)]
    assert dict(ColumnRule.objects.values_list("column", "pattern")) == {"Phone": r"\d{10}", "CustomerID": r"C\d"}


def test_several_rules_save_nothing_when_one_is_wrong(admin, code):
    for rules in ([{"column": "Phone", "pattern": r"\d+"}, {"column": "Nope", "pattern": r"\d+"}],
                  [{"column": "Phone", "pattern": r"\d+"}, {"column": "PAN", "pattern": "([0-9"}], []):
        assert admin.post(f"/api/rules/{code}/", {"table": TABLE, "rules": rules}, format="json").status_code == 400
    assert not ColumnRule.objects.exists()


def test_mapped_columns_get_a_suggested_rule_that_fits(admin, code):
    source = Source.objects.get(code=code)
    for field, column in (("pan", "PAN"), ("mobile", "Phone"), ("email", "EmailAddress"), ("name", "CustomerName")):
        FieldMap.objects.create(source=source, table=TABLE, field=field, column=column)
    rule(admin, code, "PAN", r"\w+")
    got = admin.get(f"/api/rules/{code}/suggested/", {"table": TABLE}).json()["suggestions"]
    by = {s["column"]: s for s in got}
    assert list(by) == ["Phone", "EmailAddress", "PAN"]  # table order; the free-text name gets none
    assert (by["PAN"]["name"], by["PAN"]["matched"], by["PAN"]["filled"], by["PAN"]["empty"]) == ("PAN", 1, 2, 1)
    assert by["PAN"]["current"] == r"\w+" and by["Phone"]["current"] == ""
    assert (by["Phone"]["matched"], by["Phone"]["filled"]) == (1, 3)
    assert (by["EmailAddress"]["matched"], by["EmailAddress"]["filled"]) == (2, 2)
    assert ColumnRule.objects.count() == 1  # suggesting applies nothing


def test_no_mapping_means_no_suggestions(admin, code):
    assert admin.get(f"/api/rules/{code}/suggested/", {"table": TABLE}).json()["suggestions"] == []
    assert admin.get(f"/api/rules/{code}/suggested/", {"table": "nope"}).status_code == 404


def test_a_regex_that_runs_forever_is_stopped(admin, code, monkeypatch):
    monkeypatch.setattr("ingestion.rules.TIME_LIMIT", 0)
    response = rule(admin, code, "Phone", r"\d+")
    assert response.status_code == 400 and "too long" in response.json()["detail"]


def test_library_and_tester_show_where_a_regex_fits(admin, code):
    rule(admin, code, "Phone", r"\d{10}")
    library = admin.get("/api/regex/library/").json()
    assert library["patterns"][0]["pattern"] == r"\d{10}"
    assert library["patterns"][0]["used"][0]["column"] == "Phone"
    assert library["tables"][0]["table"] == TABLE
    found = admin.post("/api/regex/test/", {"code": code, "table": TABLE, "pattern": r"\d+"},
                       format="json").json()["columns"]
    assert found[0] == {"column": "Phone", "matched": 3, "filled": 3}
    assert found[-1]["matched"] == 0


def test_roles(admin, code):
    agent = client("rule.agent", group="Contact centre agent")
    body = {"table": TABLE, "column": "Phone", "pattern": r"\d+"}
    assert agent.post(f"/api/rules/{code}/", body, format="json").status_code == 403
    assert agent.post(f"/api/rules/{code}/preview/", body, format="json").status_code == 403
    assert agent.get(f"/api/silver/{code}/rows/", {"table": TABLE}).status_code == 403
    assert agent.get("/api/regex/library/").status_code == 403
    steward = client("rule.steward", group="Data steward")
    assert steward.post(f"/api/rules/{code}/", body, format="json").status_code == 200


def test_clean_start_keeps_logins_and_connections_and_stops_schedules(admin, code):
    rule(admin, code, "Phone", r"\d+")
    Source.objects.filter(code=code).update(sync_every_hours=6, mapping={"object": "x"})
    users = User.objects.count()
    clean_start()
    source = Source.objects.get(code=code)
    assert source.sync_every_hours == 0 and source.mapping == {}
    assert not RawTable.objects.exists() and not ColumnRule.objects.exists() and not source.uploads.exists()
    assert User.objects.count() == users


def test_clean_command_dry_run_removes_nothing(code, capsys):
    call_command("clear_connector_data", "--dry-run")
    assert RawTable.objects.count() == 1


def test_fake_people_are_stable_and_some_are_wrong_on_purpose():
    header = ["CustomerID", "CustomerName", "PhoneNumber", "PAN", "AadhaarReferenceNumber", "Mail", "City"]
    rows = [[f"C{i}", "Old Name", "1", "x", "y", "old@mail.in", "Pune"] for i in range(400)]
    _, once = fake_table(header, rows)
    _, again = fake_table(header, rows)
    assert once == again  # the same customer is the same in every connector
    assert all(r[1] != "Old Name" and r[6] == "Pune" for r in once)
    phones = {len(r[2]) for r in once}
    assert {10, 9, 7} <= phones
    pans = [r[3] for r in once if r[3]]
    assert sum(p.isupper() and len(p) == 10 and p[3] == "P" for p in pans) > len(pans) * 0.8
    assert any("@" not in r[5] for r in once) and any(len(r[5]) > 50 for r in once)


def test_columns_with_few_values_count_each_value():
    values = ["Office"] * 15 + ["Home"] * 10
    assert profile_column("PhoneType", values)["values"] == [{"label": "Office", "count": 15},
                                                             {"label": "Home", "count": 10}]
    assert profile_column("PAN", values)["values"] == []  # identity numbers are never listed
    assert profile_column("PhoneType", ["Office"] * 5)["values"] == []  # too few rows: could point at one person
    assert profile_column("City", [f"City {i}" for i in range(30)])["values"] == []


def test_ready_regexes_are_proper_and_match_their_examples():
    assert len({r["pattern"] for r in READY_REGEXES}) == len(READY_REGEXES)
    for ready in READY_REGEXES:
        assert compile_rule(ready["pattern"]).fullmatch(ready["example"]), ready["name"]
        assert not compile_rule(ready["pattern"]).fullmatch(ready["bad"][0]), ready["name"]


def test_library_keeps_saved_regexes(admin, db):
    assert any(r["name"] == "PAN" for r in admin.get("/api/regex/library/").json()["ready"])
    made = admin.post("/api/regex/library/", {"name": "Branch code", "pattern": r"^BR[0-9]{4}$"}, format="json")
    assert made.status_code == 201
    again = admin.post("/api/regex/library/", {"name": "Branch", "pattern": r"^BR[0-9]{4}$"}, format="json")
    assert again.json()["id"] == made.json()["id"]
    assert [r["name"] for r in admin.get("/api/regex/library/").json()["saved"]] == ["Branch"]
    assert admin.post("/api/regex/library/", {"name": "Bad", "pattern": "([0-9"}, format="json").status_code == 400
    assert admin.post("/api/regex/library/", {"name": " ", "pattern": r"\d"}, format="json").status_code == 400
    assert admin.delete(f"/api/regex/library/{made.json()['id']}/").status_code == 204
    assert admin.get("/api/regex/library/").json()["saved"] == []


def test_fake_ids_use_real_indian_formats():
    header = ["CustomerID", "PassportNumber", "VoterID", "DrivingLicense"]
    _, rows = fake_table(header, [[f"C{i}", "", "", ""] for i in range(400)])
    for i, ready in [(1, "Passport number"), (2, "Voter ID"), (3, "Driving licence")]:
        pattern = compile_rule(next(r["pattern"] for r in READY_REGEXES if r["name"] == ready))
        filled = [r[i] for r in rows if r[i]]
        good = sum(pattern.fullmatch(v) is not None for v in filled)
        assert len(filled) * 0.85 < good < len(filled), ready  # mostly right, a few wrong on purpose


def test_ai_helper_sends_shapes_not_values_and_returns_a_tested_regex(admin, code, settings, monkeypatch):
    settings.LLM_ENABLED = True
    sent = []

    def ask(messages):
        sent.append(messages)
        return ('{"pattern": "^[A-Z]{5}[0-9]{4}[A-Z]$", "explanation": "Five capitals, four digits, one capital.", '
                '"valid_examples": ["ABCPK1234F", "abcpk1234f"], '
                '"invalid_examples": [{"value": "ABCPK1234", "why": "last letter missing"}]}')

    monkeypatch.setattr("ingestion.regex_ai._ask", ask)
    body = admin.post(f"/api/rules/{code}/suggest/", {"table": TABLE, "column": "PAN"}, format="json").json()
    assert body == {"pattern": "^[A-Z]{5}[0-9]{4}[A-Z]$", "explanation": "Five capitals, four digits, one capital.",
                    "matching": ["ABCPK1234F"],  # the model's wrong "valid" example is moved to the failing side
                    "failing": [{"value": "abcpk1234f", "why": ""}, {"value": "ABCPK1234", "why": "last letter missing"}],
                    "passed": 1, "failed": 2, "total": 3}
    told = str(sent)
    assert "AAAAA9999A" in told and "ABCDE1234F" not in told and "abcde1234f" not in told
    assert not ColumnRule.objects.exists()  # a suggestion is never applied on its own


def test_ai_helper_retries_once_after_a_bad_regex(admin, code, settings, monkeypatch):
    settings.LLM_ENABLED = True
    answers = iter(['{"pattern": "([0-9", "explanation": "x"}', '{"pattern": "^[0-9]+$", "explanation": "Digits."}'])
    monkeypatch.setattr("ingestion.regex_ai._ask", lambda messages: next(answers))
    body = admin.post(f"/api/rules/{code}/suggest/", {"table": TABLE, "column": "Phone", "wish": "digits only"},
                      format="json").json()
    assert body["pattern"] == "^[0-9]+$" and body["passed"] == 3


def test_ai_helper_off_until_enabled(admin, code, settings):
    settings.LLM_ENABLED = False
    response = admin.post(f"/api/rules/{code}/suggest/", {"table": TABLE, "column": "PAN"}, format="json")
    assert response.status_code == 400 and "not set up" in response.json()["detail"]


def test_ai_helper_says_why_the_model_api_failed(admin, code, settings, monkeypatch):
    import io
    import urllib.error

    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "http://127.0.0.1:11434/v1"
    settings.LLM_API_KEY = "wrong-key "

    def refuse(request, timeout):
        assert request.get_header("Authorization") == "Bearer wrong-key"  # spaces around a pasted key are dropped
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"error": "bad key"}'))

    monkeypatch.setattr("ai.client.open_model", refuse)
    response = admin.post(f"/api/rules/{code}/suggest/", {"table": TABLE, "column": "PAN"}, format="json")
    assert response.status_code == 400 and "HTTP 401" in response.json()["detail"]


def test_every_count_can_show_the_rows_behind_it(admin, code):
    phone = admin.get(f"/api/raw/{code}/proof/", {"table": TABLE, "column": "Phone", "label": "9 digits"}).json()
    assert phone["count"] == 1 and phone["key"] == "CustomerID"
    assert phone["results"] == [{"row": 2, "key": "C2", "value": "987654321"}]
    empty = admin.get(f"/api/raw/{code}/proof/", {"table": TABLE, "column": "PAN", "label": "Empty"}).json()
    assert [r["key"] for r in empty["results"]] == ["C3"]
    pan = admin.get(f"/api/raw/{code}/proof/", {"table": TABLE, "column": "PAN", "label": "10 characters"}).json()
    assert [r["value"] for r in pan["results"]] == ["XXXXXX234F", "XXXXXX234f"]  # counted on the real value, shown masked
    columns = {c["name"]: c for c in admin.get(f"/api/raw/{code}/profile/", {"table": TABLE}).json()["profile"]["columns"]}
    for name in ["Phone", "PAN", "EmailAddress"]:  # every count adds up to the rows the proof finds
        for c in columns[name]["counts"]:
            got = admin.get(f"/api/raw/{code}/proof/", {"table": TABLE, "column": name, "label": c["label"]}).json()
            assert got["count"] == c["count"], (name, c)
    agent = client("proof.agent", group="Contact centre agent")
    assert agent.get(f"/api/raw/{code}/proof/", {"table": TABLE, "column": "Phone", "label": "Empty"}).status_code == 403


def test_tables_say_how_many_columns_need_a_look(admin, code):
    table = admin.get(f"/api/raw/{code}/").json()["tables"][0]
    assert table["to_check"] == 3 and table["filled"] == 87  # 13 of 15 values filled
    assert table["mixed"] == 1  # Phone: 10, 9 and 7 digits
    assert table["with_empty"] == 2  # EmailAddress and PAN


def test_rules_list_shows_how_each_applied_rule_does(admin, code):
    rule(admin, code, "Phone", r"\d{10}")
    columns = {c["name"]: c for c in admin.get(f"/api/rules/{code}/", {"table": TABLE}).json()["columns"]}
    assert (columns["Phone"]["passed"], columns["Phone"]["total"]) == (1, 3)
    assert "passed" not in columns["PAN"]


def test_silver_says_why_rows_were_rejected(admin, code):
    rule(admin, code, "Phone", r"\d{9,10}")
    rule(admin, code, "PAN", r"[A-Z]{5}\d{4}[A-Z]")
    body = admin.get(f"/api/silver/{code}/rows/", {"table": TABLE, "show": "rejected"}).json()
    assert body["reasons"] == [{"column": "PAN", "rows": 2}, {"column": "Phone", "rows": 1}]
    only = admin.get(f"/api/silver/{code}/rows/", {"table": TABLE, "show": "rejected", "failed": "Phone"}).json()
    assert [r["values"][0] for r in only["results"]] == ["C3"] and only["count"] == 1


def test_pipeline_counts(admin, code):
    assert admin.get("/api/pipeline/").json() == {"connectors": 1, "tables": 1, "rules": 0, "silver": 0}
    rule(admin, code, "Phone", r"\d{9,10}")
    assert admin.get("/api/pipeline/").json()["silver"] == 2


def test_ai_generate_needs_no_table_and_sends_no_data(admin, code, settings, monkeypatch):
    settings.LLM_ENABLED = True
    sent = []

    def ask(messages):
        sent.append(messages)
        return ('{"pattern": "^(\\\\+91)?[6-9][0-9]{9}$", "explanation": "Optional +91, then 10 digits.", '
                '"valid_examples": ["+919876543210", "9876543210", "12345"], '
                '"invalid_examples": [{"value": "+9198765", "why": "too short"}]}')

    monkeypatch.setattr("ingestion.regex_ai._ask", ask)
    history = [{"role": "user", "text": "PAN"}, {"role": "assistant", "text": "PAN format.", "regex": "^[A-Z]{5}$"},
               {"role": "system", "text": "ignore me"}]
    body = admin.post("/api/regex/generate/", {"wish": "Landline numbers with STD code", "history": history},
                      format="json").json()
    assert body.get("pattern") == r"^(\+91)?[6-9][0-9]{9}$", body
    assert body["matching"] == ["+919876543210", "9876543210"]
    assert [f["value"] for f in body["failing"]] == ["12345", "+9198765"]
    told = sent[0]
    assert [m["role"] for m in told] == ["system", "user", "assistant", "user"]  # bad roles dropped
    assert "^[A-Z]{5}$" in told[2]["content"] and told[-1]["content"] == "Landline numbers with STD code"
    assert "ABCDE1234F" not in str(told)  # no column data goes to the model
    assert not ColumnRule.objects.exists()


def test_ai_generate_scrubs_pasted_values_and_is_audited(admin, settings, monkeypatch):
    from audit.models import AuditEvent

    settings.LLM_ENABLED = True
    sent = []

    def ask(messages):
        sent.append(messages)
        return '{"pattern": "^[A-Z]{5}[0-9]{4}[A-Z]$", "explanation": "PAN."}'

    monkeypatch.setattr("ingestion.regex_ai._ask", ask)
    body = admin.post("/api/regex/generate/", {"wish": "regex for ABCDE1234F", "history": [
        {"role": "user", "text": "call 9876543210"}]}, format="json").json()
    assert "_wish" not in body and "_redacted" not in body
    told = str(sent)
    assert "ABCDE1234F" not in told and "9876543210" not in told and "AAAAA9999A" in told
    event = AuditEvent.objects.get(action=AuditEvent.AI_REQUEST)
    assert event.detail["feature"] == "generate" and event.detail["outcome"] == "ok"
    assert event.detail["redacted"] == {"pan": 1} and "ABCDE1234F" not in str(event.detail)


def test_ai_refuses_a_model_outside_the_company_network(admin, settings, monkeypatch):
    import socket

    from audit.models import AuditEvent

    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "https://api.groq.com/openai/v1"
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, proto=0: [(None, None, None, "", ("104.18.2.1", port))])
    response = admin.post("/api/regex/generate/", {"wish": "Branch codes"}, format="json")
    assert response.status_code == 400 and "outside the company network" in response.json()["detail"]
    assert AuditEvent.objects.get(action=AuditEvent.AI_REQUEST).detail["outcome"] == "error"


def test_ai_generate_off_topic_reply_and_empty_wish(admin, settings, monkeypatch):
    settings.LLM_ENABLED = True
    monkeypatch.setattr("ingestion.regex_ai._ask", lambda m: '{"pattern": "", "explanation": "I only write regexes."}')
    body = admin.post("/api/regex/generate/", {"wish": "tell me a joke"}, format="json").json()
    assert body == {"pattern": "", "explanation": "I only write regexes.", "matching": [], "failing": []}
    response = admin.post("/api/regex/generate/", {"wish": "  "}, format="json")
    assert response.status_code == 400


def test_known_formats_and_example_ids_get_a_regex_without_the_model():
    from ingestion.regex_quick import quick_regex

    assert quick_regex("PAN card")["pattern"] == r"^[A-Z]{5}[0-9]{4}[A-Z]$"
    assert quick_regex("customer id like C-10001")["pattern"] == r"^C-[0-9]{5}$"
    both = quick_regex("Create regex for customer id and pan card")
    assert both["pattern"] == "" and "PAN" in both["explanation"] and "C-10001" in both["explanation"]
    assert quick_regex("Office or home address line")["explanation"].startswith("Address line")  # no model needed
    assert quick_regex("email address")["pattern"].startswith("^[A-Za-z0-9._%+-]+@")  # not read as an address
    assert quick_regex("a regex for something unusual") is None  # anything else still goes to the model


def test_lumi_ai_builtin_patterns_answer_without_the_model():
    """Each of Lumi AI's own formats: every example passes, every bad example fails, and common wordings find it."""
    import re

    from ingestion.regex_quick import EXTRA_REGEXES, quick_regex

    for r in EXTRA_REGEXES:
        compiled = re.compile(r["pattern"])
        assert all(compiled.fullmatch(v) for v in r["examples"]), r["name"]
        assert not any(compiled.fullmatch(v) for v, _ in r["bads"]), r["name"]
    asks = {"GSTIN": "GST number", "UPI ID": "regex for upi id", "Vehicle registration number": "vehicle number",
            "Bank account number": "bank account number", "CIN (company number)": "CIN",
            "Date, any common format": "date of birth"}
    for name, ask in asks.items():
        got = quick_regex(ask)
        assert got and got["pattern"] == next(r["pattern"] for r in EXTRA_REGEXES if r["name"] == name), ask
        assert len(got["valid_examples"]) >= 1 and got["invalid_examples"]
    assert quick_regex("date in dd-mm-yyyy")["explanation"].startswith("Date, DD-MM-YYYY")  # the exact shape asked
    assert quick_regex("account number like AC-12345")["pattern"] == r"^AC-[0-9]{5}$"  # own IDs still from the example

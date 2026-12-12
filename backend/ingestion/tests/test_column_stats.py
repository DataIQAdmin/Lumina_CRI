"""Column statistics from profiling: shares, types, patterns, lengths, ranges and outliers, never a person's value."""

from ingestion.bronze import profile_column, profile_table


def stats(column, values, documented=None):
    return profile_column(column, values, documented)["stats"]


def test_counts_and_shares_of_empty_distinct_and_repeated():
    s = stats("City", ["Pune", "Pune", "Delhi", "", None] + ["Goa"] * 20)
    assert s["null"] == 2 and s["null_pct"] == 8.0
    assert s["distinct"] == 3 and s["non_distinct"] == 22  # 2 Pune + 20 Goa share their value
    assert s["type"] == "Text" and s["min"] is None  # free text never shows a smallest or largest value


def test_numbers_get_range_sum_average_spread_and_outliers():
    s = stats("Balance", [str(x) for x in [10, 12, 11, 13, 12, 11, 10, 12, 13, 11] * 2] + ["9000"], "numeric")
    assert s["type"] == "Integer" and s["documented_type"] == "numeric"
    assert s["min"] == 10 and s["max"] == 9000 and s["sum"] == 9230
    assert s["mean"] == round(9230 / 21, 4) and s["stdev"] > 0
    assert s["outliers"]["count"] == 1


def test_dates_get_their_range_and_patterns_their_share():
    s = stats("OpenedOn", ["2020-01-0%d" % (i % 9 + 1) for i in range(20)] + ["15/03/2021"])
    assert s["type"] == "Date" and s["min"] == "2020-01-01" and s["max"] == "2021-03-15"
    assert s["pattern_count"] == 2 and s["patterns"][0] == {"pattern": "9999-99-99", "count": 20, "pct": 95.2}
    assert s["top_pattern_pct"] == 95.2 and s["min_length"] == 10 and s["max_length"] == 10


def test_identity_phone_and_small_tables_hide_values_but_keep_lengths_and_patterns():
    pans = stats("PAN", ["ABCDE%04dF" % i for i in range(30)])
    assert pans["min"] is None and pans["patterns"][0]["pattern"] == "AAAAA9999A"
    phones = stats("MobileNo", [str(9000000000 + i) for i in range(30)])
    assert phones["type"] == "Integer" and phones["min"] is None and phones["mean"] is None
    assert phones["min_length"] == 10
    small = stats("Age", ["30", "41", "52"])
    assert small["min"] is None and small["sum"] is None


def test_source_types_reach_each_column():
    profile = profile_table(["A", "B"], [["1", "x"]], {"A": "integer"})
    assert [c["stats"]["documented_type"] for c in profile["columns"]] == ["integer", None]


def test_birth_dates_and_ages_never_show_their_range():
    for column in ["DateOfBirth", "profile.dob", "Age"]:
        values = ["1990-01-%02d" % (i + 1) for i in range(25)] if column != "Age" else [str(20 + i) for i in range(25)]
        s = stats(column, values)
        assert s["min"] is None and s["max"] is None and s["mean"] is None, column

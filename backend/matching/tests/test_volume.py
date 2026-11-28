"""Large-volume benchmark, opt in: LUMINA_VOLUME=100000 pytest matching/tests/test_volume.py -s

Loads that many made-up customers (golden_demo), runs matching, then runs it again after changing one customer,
and prints how long each step took. The second run must build one golden record, not all of them."""

import os
import time

import pytest

from ingestion.raw import save_table
from matching import golden_demo, service

COUNT = int(os.environ.get("LUMINA_VOLUME") or 0)


@pytest.mark.skipif(not COUNT, reason="set LUMINA_VOLUME to the number of customers to benchmark")
def test_volume(db):
    took = {}
    start = time.perf_counter()
    core, _, _ = golden_demo.load(COUNT)
    took["load"] = time.perf_counter() - start

    start = time.perf_counter()
    first = service.run("bench")
    took["first run"] = time.perf_counter() - start

    rows, columns = golden_demo.customers(COUNT)[0], golden_demo.CORE_COLUMNS
    rows[0][columns.index("City")] = "Pune"
    save_table(core, "customer_master", columns, rows)
    start = time.perf_counter()
    second = service.run("bench")
    took["run after one change"] = time.perf_counter() - start

    print(f"\n{COUNT} customers, {first['profiles']} records, {first['people']} people")
    for step, seconds in took.items():
        print(f"  {step}: {seconds:.1f}s")
    print(f"  golden records built: first {first['rebuilt']}, after one change {second['rebuilt']}")
    assert second["rebuilt"] == 1

# scenario tests for genesis. clock is frozen so runs are deterministic.
# python eval.py, exit code 0 means everything passed

from datetime import datetime

import core
from core import TemporalMemory

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}")


def main():
    m = TemporalMemory()

    # supersession
    core.NOW = datetime(2024, 1, 5)
    m.assert_fact("user", "lives_in", "Windsor, ON", valid_from="2020-01-01")
    core.NOW = datetime(2026, 5, 25)
    m.assert_fact("user", "lives_in", "Cochrane, AB", valid_from="2026-05-25")
    core.NOW = datetime(2026, 8, 17)

    cur = m.current("user", "lives_in")
    check("supersession: exactly one current value",
          len(cur) == 1 and cur[0]["object"] == "Cochrane, AB")
    check("supersession: history preserved (2 rows)",
          len(m.history("user", "lives_in")) == 2)

    # point in time
    then = m.as_of("2025-06-01")
    lv = [f for f in then if f["predicate"] == "lives_in"]
    check("as_of 2025-06-01: Windsor was true",
          len(lv) == 1 and lv[0]["object"] == "Windsor, ON")

    # belief vs truth. by 2025-01-01 the system had only ever heard Windsor
    # and hadn't learned it would end, so it should project Windsor forward
    # even though that turned out wrong
    believed = m.as_of("2026-06-01", known_by="2025-01-01")
    bl = [f for f in believed if f["predicate"] == "lives_in"]
    check("known_by 2025-01-01: belief was still Windsor",
          len(bl) == 1 and bl[0]["object"] == "Windsor, ON")
    truth = [f for f in m.as_of("2026-06-01") if f["predicate"] == "lives_in"]
    check("no known_by: truth on 2026-06-01 is Cochrane",
          len(truth) == 1 and truth[0]["object"] == "Cochrane, AB")

    # multi-valued predicates
    m.assert_fact("user", "climbed", "EEOR", exclusive=False)
    m.assert_fact("user", "climbed", "Yamnuska", exclusive=False)
    check("non-exclusive predicate keeps both values",
          len(m.current("user", "climbed")) == 2)

    # commitments
    m.add_commitment("manager", "send scoped role on paper",
                     due="2026-08-16", created_at="2026-08-12")
    m.add_commitment("user", "confirm postal address with tribunal",
                     due="2026-08-20", created_at="2026-08-12")
    done = m.add_commitment("user", "book flight", due="2026-08-01",
                            created_at="2026-07-01")
    m.resolve_commitment(done)

    od = m.overdue(today="2026-08-17")
    check("overdue: catches the missed Aug 16 item, ignores resolved",
          len(od) == 1 and "scoped role" in od[0]["what"])
    up = m.upcoming(days=14, today="2026-08-17")
    check("upcoming: sees the Aug 20 deadline",
          len(up) == 1 and "postal" in up[0]["what"])

    # recurrence
    for d in ["2026-04-10", "2026-05-12", "2026-06-11", "2026-07-12"]:
        m.log_event("car trouble", occurred_at=d)
    r = m.recurrence("car trouble", today="2026-08-17")
    check("recurrence: ~31 day cycle detected and flagged due",
          r is not None and 29 <= r["median_gap_days"] <= 33 and r["due"])

    for d in ["2026-01-01", "2026-01-03", "2026-05-20"]:
        m.log_event("random errand", occurred_at=d)
    check("recurrence: irregular pattern correctly rejected",
          m.recurrence("random errand", today="2026-08-17") is None)

    # retrieval
    m.assert_fact("user", "has_open_case", "VCAT claim C1893/2026",
                  valid_from="2026-03-18")
    rel = m.relevant("what is happening with the VCAT case", today="2026-08-17")
    check("retrieval: VCAT fact ranks in results",
          any("VCAT" in f["object"] for f in rel))

    # context pack
    pack = m.context_pack(query="update on the VCAT case", today="2026-08-17")
    check("pack: flags overdue item", "OVERDUE" in pack and "scoped role" in pack)
    check("pack: includes relevant section", "VCAT" in pack)

    passed = sum(1 for _, ok in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} scenarios passed")
    raise SystemExit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()

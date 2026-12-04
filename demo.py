# quick worked example. run with: python demo.py

from datetime import datetime

import core
from core import TemporalMemory

m = TemporalMemory()

# facts, recorded when they were actually learned
core.NOW = datetime(2026, 1, 10)
m.assert_fact("Grant", "lives_in", "Windsor, ON", valid_from="2020-01-01")

core.NOW = datetime(2026, 5, 26)
m.assert_fact("Grant", "lives_in", "Cochrane, AB", valid_from="2026-05-25")
m.assert_fact("Grant", "role_at_OBC", "Logistics Coordinator ($22/hr)",
              valid_from="2026-05-25")

core.NOW = datetime(2026, 8, 9)
m.assert_fact("Grant", "nz_visa", "Working Holiday Visa approved",
              valid_from="2026-08-09")

core.NOW = datetime(2026, 8, 13)
m.assert_fact("Grant", "role_at_OBC",
              "Acting Program Coordinator, Rockies ($26/hr)",
              valid_from="2026-08-16")

# stuff on the calendar
core.NOW = datetime(2026, 8, 16)
m.add_commitment("Grant", "sell the Elantra before Peru", due="2026-09-27")
m.add_commitment("Grant", "move out, Cochrane rent ends", due="2026-10-01")
m.add_commitment("Grant", "fly YYZ to Auckland", due="2026-10-29")

TODAY = "2026-08-17"
core.NOW = datetime(2026, 8, 17)

print("=" * 60)
print("History of Grant.role_at_OBC:")
for f in m.history("Grant", "role_at_OBC"):
    end = f["valid_to"] or "now"
    print(f"  {f['valid_from']} -> {end}: {f['object']}")

print()
print("Q: Where did Grant live on 2025-06-01?")
print("  ", [f["object"] for f in m.as_of("2025-06-01")
             if f["predicate"] == "lives_in"])

print("Q: On 2026-06-01, what did a system last synced 2026-03-01 believe?")
print("  ", [f["object"] for f in m.as_of("2026-06-01", known_by="2026-03-01")
             if f["predicate"] == "lives_in"], "(stale belief, correctly)")

print()
print("=" * 60)
print("Context pack an LLM would receive today:")
print("=" * 60)
print(m.context_pack(query="how is the NZ prep going", today=TODAY,
                     days_ahead=90))

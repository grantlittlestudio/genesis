# genesis

Bi-temporal memory engine for AI assistants. No dependencies, just sqlite and the stdlib.

Most memory layers for LLMs are decent at storing *what* and bad at *when*. genesis makes time a first class thing:

- Every fact tracks valid time (when it was true in the world) and transaction time (when the system learned it). That gives you three different questions: what's true now, what was true then, and what did we *believe* then.
- Contradictions close the old fact's window instead of overwriting it. "lives in Windsor" followed by "lives in Cochrane" leaves both queryable.
- Commitments are first class. "you said you'd send that by Friday" is a db query (`overdue()`), not a retrieval accident.
- Recurrence detection over logged events. Finds the median gap, rejects patterns that are too noisy, tells you when the next one is due.
- `context_pack()` builds the prompt injection: overdue and upcoming items, recurrences that are due, recent changes, and query-relevant facts, under a character budget.

## quickstart

```python
from core import TemporalMemory

m = TemporalMemory("me.db")
m.assert_fact("user", "lives_in", "Windsor")
m.assert_fact("user", "lives_in", "Cochrane", valid_from="2026-05-25")
m.add_commitment("user", "renew visa", due="2026-08-20")

m.current("user", "lives_in")        # Cochrane
m.as_of("2025-06-01")                # Windsor
m.overdue()                          # anything missed
print(m.context_pack("planning my week"))
```

`python eval.py` runs the 13 scenario tests. `python demo.py` shows a worked example.

## benchmark

`python bench.py` generates 30 synthetic life timelines (observations arrive in the order they were learned, which isn't always chronological) and scores memory systems on six temporal categories. Current results against a naive flat-memory baseline (append-only, latest learned wins, no time reasoning):

| category   | flat | genesis |
|------------|------|------|
| current    | 0.95 | 1.00 |
| as_of      | 0.05 | 1.00 |
| believed   | 0.16 | 1.00 |
| overdue    | 0.17 | 1.00 |
| upcoming   | 1.00 | 1.00 |
| recurrence | 0.00 | 1.00 |
| overall    | 0.41 | 1.00 |

The first run of the benchmark caught a real bug in genesis itself: facts learned out of order (late-arriving historical facts) were clobbering newer state, which dropped current/as_of/believed to 0.95. Fixed in `assert_fact`.

Caveats worth being upfront about: synthetic data, self-scored, and the baseline is deliberately naive. What this supports is "temporal reasoning needs temporal structure", not "genesis beats production systems". That second claim needs the adapters below.

## todo

- [ ] adapters for mem0 / zep / letta (need API keys) plus natural-language tasks, LoCoMo style
- [ ] embedding retrieval (the slot exists in `relevant()`)
- [ ] extraction layer: raw conversation -> facts/commitments/events via an LLM call
- [ ] fact importance weighting, interval snapping for recurrence (weekly/monthly)
- [ ] local-first sync story

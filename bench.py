# temporalbench - scores memory systems on time reasoning.
# makes fake life timelines with known answers, feeds every system the same
# stream of observations in the order they were LEARNED (not always
# chronological), then asks questions across six categories:
#   current / as_of / believed / overdue / upcoming / recurrence
# "flat" is the naive baseline: append-only records, latest learned wins, no
# supersession, no resolution linking. basically what most simple memory
# implementations end up doing.
# observations arrive pre-structured, so this tests the memory layer, not
# extraction quality. run with: python bench.py

import random
from collections import defaultdict
from datetime import datetime, timedelta

import core
from core import TemporalMemory

CITIES = ["Windsor", "Cochrane", "Auckland", "Cusco", "Calgary",
          "Wellington", "Queenstown", "Banff"]
JOBS = ["barista", "logistics coordinator", "guide", "developer",
        "program coordinator", "dispatcher"]
TOPICS = ["oil change", "invoice run", "gear audit", "backup run"]

D0 = datetime(2025, 1, 1)
TODAY = D0 + timedelta(days=540)


def iso(d):
    return d.strftime("%Y-%m-%d")


def make_timeline(rng):
    person = f"person{rng.randint(100, 999)}"
    obs, qs = [], []

    # two exclusive attributes, three values each over time. half the time one
    # of the changes gets learned late (out of order)
    for attr, pool in (("city", CITIES), ("job", JOBS)):
        vals = rng.sample(pool, 3)
        starts = sorted(rng.sample(range(0, 500), 3))
        changes = [(D0 + timedelta(days=s), v) for s, v in zip(starts, vals)]
        late_idx = rng.randrange(3) if rng.random() < 0.5 else None
        recs = []
        for i, (vf, v) in enumerate(changes):
            learn = vf if i != late_idx else vf + timedelta(days=rng.randint(30, 120))
            recs.append((learn, vf, v))
        for learn, vf, v in recs:
            obs.append(dict(kind="fact", ingest=learn, subject=person,
                            predicate=attr, object=v, valid_from=iso(vf)))

        qs.append(dict(cat="current", subject=person, predicate=attr,
                       expect=changes[-1][1]))
        mid = changes[1][0] + (changes[2][0] - changes[1][0]) / 2
        qs.append(dict(cat="as_of", subject=person, predicate=attr,
                       when=iso(mid), expect=changes[1][1]))
        # believed: what a system synced on day k would say about day `when`
        k = D0 + timedelta(days=rng.randint(100, 520))
        when = D0 + timedelta(days=rng.randint(0, 520))
        known = [(vf, v) for (learn, vf, v) in recs if learn <= k]
        cands = [(vf, v) for (vf, v) in known if iso(vf) <= iso(when)]
        if cands:
            qs.append(dict(cat="believed", subject=person, predicate=attr,
                           when=iso(when), known_by=iso(k), expect=max(cands)[1]))

    # commitments: some resolved, some missed, some still in the future
    overdue_gt, upcoming_gt = set(), set()
    for i in range(4):
        due = D0 + timedelta(days=rng.randint(30, 700))
        what = f"task-{person}-{i}"
        made = due - timedelta(days=rng.randint(10, 60))
        obs.append(dict(kind="commit", ingest=made, who=person, what=what,
                        due=iso(due)))
        resolved = due <= TODAY - timedelta(days=6) and rng.random() < 0.5
        if resolved:
            obs.append(dict(kind="resolve",
                            ingest=due - timedelta(days=rng.randint(0, 5)),
                            what=what))
        if iso(due) < iso(TODAY) and not resolved:
            overdue_gt.add(what)
        if iso(TODAY) <= iso(due) <= iso(TODAY + timedelta(days=60)):
            upcoming_gt.add(what)
    qs.append(dict(cat="overdue", who=person, expect=overdue_gt))
    qs.append(dict(cat="upcoming", who=person, days=60, expect=upcoming_gt))

    # a periodic event with a bit of jitter
    topic = f"{rng.choice(TOPICS)}-{person}"
    period = rng.choice([14, 30, 45])
    t = D0 + timedelta(days=rng.randint(0, 60))
    dates = []
    while t < TODAY - timedelta(days=3):
        dates.append(t)
        t = t + timedelta(days=period + rng.randint(-2, 2))
    for d in dates:
        obs.append(dict(kind="event", ingest=d, topic=topic, occurred=iso(d)))
    qs.append(dict(cat="recurrence", topic=topic,
                   expect=dates[-1] + timedelta(days=period), tol=5))

    obs.sort(key=lambda o: o["ingest"])
    return obs, qs


class GenesisAdapter:
    name = "genesis"

    def __init__(self):
        self.m = TemporalMemory()
        self.ids = {}

    def ingest(self, o):
        core.NOW = o["ingest"]
        if o["kind"] == "fact":
            self.m.assert_fact(o["subject"], o["predicate"], o["object"],
                               valid_from=o["valid_from"])
        elif o["kind"] == "commit":
            self.ids[o["what"]] = self.m.add_commitment(o["who"], o["what"],
                                                        due=o["due"])
        elif o["kind"] == "resolve":
            self.m.resolve_commitment(self.ids[o["what"]])
        elif o["kind"] == "event":
            self.m.log_event(o["topic"], occurred_at=o["occurred"])

    def _pick(self, rows):
        rows = [f for f in rows if f["valid_from"]]
        return max(rows, key=lambda f: f["valid_from"])["object"] if rows else None

    def answer(self, q):
        core.NOW = TODAY
        c = q["cat"]
        if c == "current":
            return self._pick(self.m.current(q["subject"], q["predicate"]))
        if c == "as_of":
            rows = [f for f in self.m.as_of(q["when"])
                    if f["subject"] == q["subject"] and f["predicate"] == q["predicate"]]
            return self._pick(rows)
        if c == "believed":
            rows = [f for f in self.m.as_of(q["when"], known_by=q["known_by"])
                    if f["subject"] == q["subject"] and f["predicate"] == q["predicate"]]
            return self._pick(rows)
        if c == "overdue":
            return {x["what"] for x in self.m.overdue(iso(TODAY))
                    if x["who"] == q["who"]}
        if c == "upcoming":
            return {x["what"] for x in self.m.upcoming(q["days"], iso(TODAY))
                    if x["who"] == q["who"]}
        if c == "recurrence":
            r = self.m.recurrence(q["topic"], iso(TODAY))
            return r["next_expected"] if r else None


class FlatAdapter:
    # append-only records, keyword lookup, most recently learned record wins
    name = "flat"

    def __init__(self):
        self.docs = []

    def ingest(self, o):
        self.docs.append(dict(o, order=len(self.docs)))

    def _latest_fact(self, subject, predicate):
        hits = [d for d in self.docs if d["kind"] == "fact"
                and d["subject"] == subject and d["predicate"] == predicate]
        return max(hits, key=lambda d: d["order"])["object"] if hits else None

    def answer(self, q):
        c = q["cat"]
        if c in ("current", "as_of", "believed"):
            # no time reasoning: always answers with the latest learned value
            return self._latest_fact(q["subject"], q["predicate"])
        if c == "overdue":
            # doesn't link resolutions back to the original commitment
            return {d["what"] for d in self.docs if d["kind"] == "commit"
                    and d["who"] == q["who"] and d["due"] < iso(TODAY)}
        if c == "upcoming":
            return {d["what"] for d in self.docs if d["kind"] == "commit"
                    and d["who"] == q["who"]
                    and iso(TODAY) <= d["due"] <= iso(TODAY + timedelta(days=q["days"]))}
        if c == "recurrence":
            return None


def correct(q, ans):
    if q["cat"] == "recurrence":
        if ans is None:
            return False
        got = datetime.strptime(ans, "%Y-%m-%d")
        return abs((got - q["expect"]).days) <= q["tol"]
    return ans == q["expect"]


def run(n_timelines=30, seed=7):
    rng = random.Random(seed)
    score = {a: defaultdict(lambda: [0, 0]) for a in ("flat", "genesis")}
    for _ in range(n_timelines):
        obs, qs = make_timeline(rng)
        for adapter in (FlatAdapter(), GenesisAdapter()):
            for o in obs:
                adapter.ingest(o)
            for q in qs:
                ok = correct(q, adapter.answer(q))
                s = score[adapter.name][q["cat"]]
                s[0] += ok
                s[1] += 1
    cats = ["current", "as_of", "believed", "overdue", "upcoming", "recurrence"]
    print(f"TemporalBench v0  ({n_timelines} timelines, seed {seed})\n")
    print(f"{'category':<12}{'flat':>8}{'genesis':>8}   n")
    tot = {a: [0, 0] for a in ("flat", "genesis")}
    for c in cats:
        row = []
        for a in ("flat", "genesis"):
            k, n = score[a][c]
            tot[a][0] += k
            tot[a][1] += n
            row.append(k / n if n else 0)
        print(f"{c:<12}{row[0]:>8.2f}{row[1]:>8.2f}   {score['genesis'][c][1]}")
    print("-" * 34)
    print(f"{'overall':<12}{tot['flat'][0] / tot['flat'][1]:>8.2f}"
          f"{tot['genesis'][0] / tot['genesis'][1]:>8.2f}")


if __name__ == "__main__":
    run()

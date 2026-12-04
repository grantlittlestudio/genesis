# genesis - temporal memory engine for llm assistants
# every fact is bitemporal: valid_from/valid_to say when it was true in the
# world, recorded_at/superseded_at say when the system learned about it.
# contradictions close the old window instead of deleting anything, so
# history sticks around. no deps, just sqlite + stdlib.

import math
import re
import sqlite3
from datetime import datetime, timedelta

NOW = None  # tests set this to freeze the clock


def _now():
    return NOW or datetime.now()


def _iso(dt):
    return dt.strftime("%Y-%m-%d")


def _parse(s):
    return datetime.strptime(s[:10], "%Y-%m-%d")


SCHEMA = """
CREATE TABLE IF NOT EXISTS facts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  subject TEXT NOT NULL,
  predicate TEXT NOT NULL,
  object TEXT NOT NULL,
  valid_from TEXT,
  valid_to TEXT,
  recorded_at TEXT NOT NULL,
  superseded_at TEXT,
  confidence REAL DEFAULT 0.9,
  source TEXT
);
CREATE TABLE IF NOT EXISTS commitments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  who TEXT NOT NULL,
  what TEXT NOT NULL,
  due TEXT,
  status TEXT DEFAULT 'open',
  created_at TEXT NOT NULL,
  resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  topic TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  note TEXT
);
"""


class TemporalMemory:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def assert_fact(self, subject, predicate, obj, valid_from=None,
                    confidence=0.9, source=None, exclusive=True):
        # exclusive means subject+predicate holds one value at a time, so a
        # new value closes the old one. pass exclusive=False for stuff like
        # "climbed" where values pile up.
        now = _now()
        vf = valid_from or _iso(now)
        new_valid_to = None
        new_superseded = None
        open_rows = self.db.execute(
            "SELECT * FROM facts WHERE subject=? AND predicate=? "
            "AND valid_to IS NULL AND superseded_at IS NULL",
            (subject, predicate)).fetchall()
        for row in open_rows:
            if row["object"] == obj:
                # already know this one, just keep the higher confidence
                self.db.execute(
                    "UPDATE facts SET confidence=max(confidence, ?) WHERE id=?",
                    (confidence, row["id"]))
                self.db.commit()
                return row["id"]
            if exclusive:
                if row["valid_from"] <= vf:
                    self.db.execute(
                        "UPDATE facts SET valid_to=?, superseded_at=? WHERE id=?",
                        (vf, _iso(now), row["id"]))
                else:
                    # heard about this one late, it's already old news. cap it
                    # at the newer fact's start so it can't clobber current state
                    new_valid_to = row["valid_from"]
                    new_superseded = _iso(now)
        cur = self.db.execute(
            "INSERT INTO facts(subject, predicate, object, valid_from, valid_to, "
            "recorded_at, superseded_at, confidence, source) VALUES(?,?,?,?,?,?,?,?,?)",
            (subject, predicate, obj, vf, new_valid_to, _iso(now), new_superseded,
             confidence, source))
        self.db.commit()
        return cur.lastrowid

    def current(self, subject=None, predicate=None):
        q = "SELECT * FROM facts WHERE valid_to IS NULL AND superseded_at IS NULL"
        args = []
        if subject:
            q += " AND subject=?"
            args.append(subject)
        if predicate:
            q += " AND predicate=?"
            args.append(predicate)
        return [dict(r) for r in self.db.execute(q, args)]

    def as_of(self, when, known_by=None):
        # what was true on `when`. known_by narrows it to what we'd actually
        # learned by that date, ie "what did we believe back then"
        w = when if isinstance(when, str) else _iso(when)
        out = []
        for f in (dict(r) for r in self.db.execute("SELECT * FROM facts")):
            if known_by:
                k = known_by if isinstance(known_by, str) else _iso(known_by)
                if f["recorded_at"] > k:
                    continue  # hadn't learned this yet
                # if we hadn't learned the fact ended, treat it as still open
                vt = f["valid_to"] if (f["superseded_at"] and f["superseded_at"] <= k) else None
            else:
                vt = f["valid_to"]
            if f["valid_from"] <= w and (vt is None or vt > w):
                out.append(f)
        return out

    def history(self, subject, predicate):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM facts WHERE subject=? AND predicate=? ORDER BY valid_from",
            (subject, predicate))]

    def add_commitment(self, who, what, due=None, created_at=None):
        cur = self.db.execute(
            "INSERT INTO commitments(who, what, due, created_at) VALUES(?,?,?,?)",
            (who, what, due, created_at or _iso(_now())))
        self.db.commit()
        return cur.lastrowid

    def resolve_commitment(self, cid, status="done"):
        self.db.execute(
            "UPDATE commitments SET status=?, resolved_at=? WHERE id=?",
            (status, _iso(_now()), cid))
        self.db.commit()

    def overdue(self, today=None):
        t = today or _iso(_now())
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM commitments WHERE status='open' AND due<?", (t,))]

    def upcoming(self, days=14, today=None):
        t = _parse(today) if today else _now()
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM commitments WHERE status='open' AND due>=? AND due<=?",
            (_iso(t), _iso(t + timedelta(days=days))))]

    def log_event(self, topic, occurred_at=None, note=None):
        cur = self.db.execute(
            "INSERT INTO events(topic, occurred_at, note) VALUES(?,?,?)",
            (topic, occurred_at or _iso(_now()), note))
        self.db.commit()
        return cur.lastrowid

    def recurrence(self, topic, today=None, min_events=3, max_cv=0.6):
        # look for a steady-ish gap between events. bail if there aren't
        # enough events or the gaps are all over the place (cv check)
        rows = [r["occurred_at"] for r in self.db.execute(
            "SELECT occurred_at FROM events WHERE topic=? ORDER BY occurred_at",
            (topic,))]
        if len(rows) < min_events:
            return None
        ds = [_parse(x) for x in rows]
        gaps = [(b - a).days for a, b in zip(ds, ds[1:])]
        mean = sum(gaps) / len(gaps)
        if mean <= 0:
            return None
        cv = math.sqrt(sum((g - mean) ** 2 for g in gaps) / len(gaps)) / mean
        if cv > max_cv:
            return None
        median = sorted(gaps)[len(gaps) // 2]
        nxt = ds[-1] + timedelta(days=median)
        t = _parse(today) if today else _now()
        return {"topic": topic, "n": len(ds), "median_gap_days": median,
                "cv": round(cv, 2), "last": _iso(ds[-1]),
                "next_expected": _iso(nxt), "due": nxt <= t}

    def salience(self, fact, today=None, half_life_days=90):
        t = _parse(today) if today else _now()
        vf = _parse(fact["valid_from"]) if fact["valid_from"] else t
        age = max((t - vf).days, 0)
        return fact["confidence"] * math.exp(-math.log(2) * age / half_life_days)

    def relevant(self, query, k=8, today=None):
        # dumb keyword match + recency decay for now. embeddings can slot in
        # here later, same signature
        words = set(re.findall(r"[a-z0-9]+", query.lower()))
        scored = []
        for f in self.current():
            text = f"{f['subject']} {f['predicate']} {f['object']}".lower()
            hits = sum(1 for w in words if w in text)
            if hits:
                scored.append((hits + self.salience(f, today), f))
        scored.sort(key=lambda x: -x[0])
        return [f for _, f in scored[:k]]

    def context_pack(self, query="", today=None, char_budget=4000,
                     recent_change_days=14, days_ahead=14):
        # builds the markdown blob that gets stuffed into the llm prompt
        t = today or _iso(_now())
        td = _parse(t)
        lines = [f"# Memory pack ({t})", ""]

        od = self.overdue(t)
        up = self.upcoming(days_ahead, t)
        topics = [r["topic"] for r in self.db.execute(
            "SELECT DISTINCT topic FROM events")]
        due_recs = [x for x in (self.recurrence(tp, t) for tp in topics)
                    if x and x["due"]]
        if od or up or due_recs:
            lines.append("## Time-sensitive")
            for c in od:
                lines.append(f"- OVERDUE ({c['due']}): {c['who']} to {c['what']}")
            for c in up:
                lines.append(f"- upcoming ({c['due']}): {c['who']} to {c['what']}")
            for r in due_recs:
                lines.append(f"- recurring '{r['topic']}' expected around {r['next_expected']}"
                             f" (every ~{r['median_gap_days']}d, seen {r['n']}x)")
            lines.append("")

        changed = [dict(r) for r in self.db.execute(
            "SELECT * FROM facts WHERE recorded_at>=? AND superseded_at IS NULL "
            "AND valid_to IS NULL", (_iso(td - timedelta(days=recent_change_days)),))]
        if changed:
            lines.append(f"## Changed in last {recent_change_days} days")
            for f in changed[:8]:
                lines.append(f"- {f['subject']} {f['predicate']}: {f['object']} (since {f['valid_from']})")
            lines.append("")

        if query:
            rel = self.relevant(query, today=t)
            if rel:
                lines.append("## Relevant to this message")
                for f in rel:
                    lines.append(f"- {f['subject']} {f['predicate']}: {f['object']}")
                lines.append("")

        return "\n".join(lines)[:char_budget]

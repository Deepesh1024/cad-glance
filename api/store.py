"""The workspace's memory: projects, parts, readings, your corrections, quote versions and feedback, in one SQLite
file plus a folder per part for its files. Everything stays on the machine that runs the workspace."""
import json
import os
import shutil
import sqlite3
import threading
import time
import uuid

SCHEMA = """
create table if not exists projects (
  id text primary key, name text not null, customer text, rfq_text text, due text, status text default 'open',
  notes text, created real, updated real);
create table if not exists parts (
  id text primary key, project_id text not null references projects(id) on delete cascade, name text, sample text,
  files text default '{}', model text, reading text, edits text default '{}', settings text default '{}',
  created real, updated real);
create table if not exists quotes (
  id text primary key, part_id text not null references parts(id) on delete cascade, created real, label text,
  summary text, payload text);
create table if not exists corrections (
  id integer primary key autoincrement, part_id text, question text, field text, model_value text, your_value text,
  created real);
create table if not exists feedback (
  id integer primary key autoincrement, project_id text, part_id text, topic text, field text, model_value text,
  expected text, comment text, issue_url text, created real);
create table if not exists settings (key text primary key, value text);
"""

JSON_COLS = {"files", "model", "reading", "edits", "settings", "summary", "payload"}


class Store:
    def __init__(self, root):
        self.root = root
        os.makedirs(os.path.join(root, "parts"), exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(os.path.join(root, "workspace.db"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma foreign_keys = on")
        self.db.executescript(SCHEMA)

    # ------------------------------------------------------------------------------------------------ helpers
    def _row(self, r):
        if r is None:
            return None
        d = dict(r)
        for k in JSON_COLS & set(d):
            d[k] = json.loads(d[k]) if d[k] else None
        return d

    def q(self, sql, args=()):
        with self.lock:
            return [self._row(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def part_dir(self, pid):
        d = os.path.join(self.root, "parts", pid)
        os.makedirs(d, exist_ok=True)
        return d

    # ----------------------------------------------------------------------------------------------- projects
    def projects(self):
        rows = self.q("select p.*, (select count(*) from parts where project_id = p.id) as n_parts from projects p "
                      "order by updated desc")
        return rows

    def project(self, prid):
        p = self.q("select * from projects where id = ?", (prid,))
        if not p:
            return None
        p = p[0]
        p["parts"] = [self.part_summary(r) for r in
                      self.q("select * from parts where project_id = ? order by created", (prid,))]
        return p

    def create_project(self, name, customer=None, rfq_text=None, due=None):
        prid = uuid.uuid4().hex[:10]
        now = time.time()
        self.x("insert into projects (id, name, customer, rfq_text, due, created, updated) values (?,?,?,?,?,?,?)",
               (prid, name, customer, rfq_text, due, now, now))
        return prid

    def update_project(self, prid, fields):
        allowed = {k: v for k, v in fields.items() if k in ("name", "customer", "rfq_text", "due", "status", "notes")}
        if allowed:
            sets = ", ".join(f"{k} = ?" for k in allowed)
            self.x(f"update projects set {sets}, updated = ? where id = ?", (*allowed.values(), time.time(), prid))

    def delete_project(self, prid):
        for r in self.q("select id from parts where project_id = ?", (prid,)):
            shutil.rmtree(os.path.join(self.root, "parts", r["id"]), ignore_errors=True)
        self.x("delete from projects where id = ?", (prid,))

    def touch(self, prid):
        self.x("update projects set updated = ? where id = ?", (time.time(), prid))

    # -------------------------------------------------------------------------------------------------- parts
    def part_summary(self, r):
        return {k: r.get(k) for k in ("id", "project_id", "name", "sample", "files", "created", "updated")} | {
            "has_model": bool(r.get("model")), "model_source": (r.get("model") or {}).get("source"),
            "has_reading": bool(r.get("reading")), "quotes": self.q(
                "select id, created, label, summary from quotes where part_id = ? order by created desc", (r["id"],))}

    def part(self, pid):
        r = self.q("select * from parts where id = ?", (pid,))
        return r[0] if r else None

    def create_part(self, prid, name, sample=None):
        pid = uuid.uuid4().hex[:10]
        now = time.time()
        self.x("insert into parts (id, project_id, name, sample, created, updated) values (?,?,?,?,?,?)",
               (pid, prid, name, sample, now, now))
        self.touch(prid)
        return pid

    def set_part(self, pid, **fields):
        sets, args = [], []
        for k, v in fields.items():
            sets.append(f"{k} = ?")
            args.append(json.dumps(v, ensure_ascii=False) if k in JSON_COLS else v)
        self.x(f"update parts set {', '.join(sets)}, updated = ? where id = ?", (*args, time.time(), pid))

    def delete_part(self, pid):
        shutil.rmtree(os.path.join(self.root, "parts", pid), ignore_errors=True)
        self.x("delete from parts where id = ?", (pid,))

    # ------------------------------------------------------------------------------------------- quote versions
    def save_quote(self, pid, label, summary, payload):
        qid = uuid.uuid4().hex[:10]
        self.x("insert into quotes (id, part_id, created, label, summary, payload) values (?,?,?,?,?,?)",
               (qid, pid, time.time(), label, json.dumps(summary), json.dumps(payload, ensure_ascii=False)))
        return qid

    def quote(self, qid):
        r = self.q("select * from quotes where id = ?", (qid,))
        return r[0] if r else None

    # --------------------------------------------------------------------------------------- memory of edits
    def add_correction(self, pid, question, field, model_value, your_value):
        self.x("insert into corrections (part_id, question, field, model_value, your_value, created) "
               "values (?,?,?,?,?,?)", (pid, question, field, json.dumps(model_value, ensure_ascii=False),
                                        json.dumps(your_value, ensure_ascii=False), time.time()))

    def corrections(self, limit=200):
        rows = self.q("select c.*, p.name as part_name, p.project_id from corrections c left join parts p on "
                      "p.id = c.part_id order by c.created desc limit ?", (limit,))
        for r in rows:
            for k in ("model_value", "your_value"):
                try:
                    r[k] = json.loads(r[k])
                except (TypeError, ValueError):
                    pass
        return rows

    # ----------------------------------------------------------------------------------------------- feedback
    def add_feedback(self, **f):
        cols = ("project_id", "part_id", "topic", "field", "model_value", "expected", "comment", "issue_url")
        self.x(f"insert into feedback ({', '.join(cols)}, created) values ({', '.join('?' * (len(cols) + 1))})",
               (*[f.get(c) for c in cols], time.time()))

    def feedback(self, limit=200):
        return self.q("select * from feedback order by created desc limit ?", (limit,))

    # ------------------------------------------------------------------------------------------------ settings
    def setting(self, key, default=None):
        r = self.q("select value from settings where key = ?", (key,))
        return json.loads(r[0]["value"]) if r else default

    def set_setting(self, key, value):
        self.x("insert into settings (key, value) values (?, ?) on conflict(key) do update set value = excluded.value",
               (key, json.dumps(value)))

"""A local page for reading a retrieval test set and ruling on each question.

    python -m agent_system.evals retrieval-set --review

A person has to read every question before the set is trusted: would someone really ask it this
way, and is the listed answer the only right one? This serves one page on this machine with the
question, its answer items and its look-alikes, and Keep, Drop and a 1 to 5 realism rating. Each
click is written straight into the set's YAML file, so the rulings travel with the set and are
reviewed like any other change.

It runs on this machine only: it listens on 127.0.0.1, and a write needs the token printed in
the page's address, so another page open in the browser cannot post rulings.

The file is edited one line at a time rather than rewritten, which keeps its comments and
layout. That relies on the layout the sets use: one question per line, as `- {id: ..., ...}`.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import yaml

from agent_system.evals.retrieval_set import SETS_DIR, RetrievalSet

STATUSES = ("draft", "kept", "dropped")


def apply_ruling(text: str, query_id: str, *, status: str, realism: int | None) -> str:
    """The set's YAML with one question's ruling replaced. Nothing else in the file changes."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if realism is not None and realism not in (1, 2, 3, 4, 5):
        raise ValueError("realism is 1 to 5, or empty")
    start = re.compile(rf"^\s*- \{{id: {re.escape(query_id)},")
    lines = text.split("\n")
    found = [i for i, line in enumerate(lines) if start.match(line)]
    if len(found) != 1:
        raise ValueError(f"expected one line for question {query_id}, found {len(found)}")
    line = lines[found[0]].rstrip()
    if not line.endswith("}") or "]" not in line:
        raise ValueError(f"question {query_id} is not written on one line")
    cut = line.rindex("]") + 1                    # the id lists end here; the ruling comes after
    head, tail = line[:cut], line[cut:-1]
    tail = re.sub(r",\s*status:\s*\w+", "", tail)
    tail = re.sub(r",\s*realism:\s*\w+", "", tail)
    ruling = (f", status: {status}" if status != "draft" else "") + (f", realism: {realism}" if realism else "")
    lines[found[0]] = f"{head}{ruling}{tail}}}"
    return "\n".join(lines)


def save_ruling(path: Path, query_id: str, *, status: str, realism: int | None) -> RetrievalSet:
    """Write one ruling into the file and return the set as it now reads. If the edited file
    would not load, nothing is written."""
    edited = apply_ruling(path.read_text(), query_id, status=status, realism=realism)
    rset = RetrievalSet.model_validate(yaml.safe_load(edited))
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(edited)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return rset


def view(rset: RetrievalSet) -> dict[str, Any]:
    """What the page shows: every question with the text of its answers and look-alikes."""
    own = rset.items_of(rset.asker)
    others = {item.crowds: item.text for name, user in rset.users.items() if name != rset.asker
              for item in user.items if item.crowds}
    return {
        "name": rset.name,
        "report": rset.report(),
        "queries": [{
            "id": q.id, "kind": q.kind, "text": q.text, "status": q.status, "realism": q.realism,
            "gold": [{"id": g, "text": own[g].text} for g in q.gold],
            "lookalikes": [{"id": ref, "text": own[ref].text} for ref in q.lookalikes],
            "other_user": [others[g] for g in q.gold if g in others],
        } for q in rset.queries],
    }


def make_server(path: Path, port: int = 8765, token: str | None = None) -> tuple[ThreadingHTTPServer, str]:
    """The server and the address to open. Bound to this machine only."""
    token = token or secrets.token_urlsafe(16)
    writing = threading.Lock()  # one read-edit-write of the file at a time

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: Any) -> None:
            self._send(code, json.dumps(data).encode(), "application/json")

        def _allowed(self) -> bool:
            given = self.headers.get("X-Token") or parse_qs(urlparse(self.path).query).get("t", [""])[0]
            return secrets.compare_digest(given, token)

        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            route = urlparse(self.path).path
            if not self._allowed():
                self._send(403, b"Open the address the command printed.", "text/plain")
            elif route == "/":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif route == "/api/set":
                self._json(200, view(RetrievalSet.model_validate(yaml.safe_load(path.read_text()))))
            else:
                self._send(404, b"Not found.", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            if not self._allowed():
                self._send(403, b"Open the address the command printed.", "text/plain")
                return
            if urlparse(self.path).path != "/api/rule":
                self._send(404, b"Not found.", "text/plain")
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                with writing:
                    rset = save_ruling(path, str(body["id"]), status=str(body.get("status", "draft")),
                                       realism=body.get("realism"))
            except (KeyError, ValueError, TypeError) as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, view(rset))

        def log_message(self, *args: Any) -> None:  # quiet: one line per click is noise
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return server, f"http://127.0.0.1:{server.server_address[1]}/?t={token}"


def serve(name: str = "memory", port: int = 8765, path: Path | None = None, open_browser: bool = True) -> None:
    path = path or SETS_DIR / f"{name}.yaml"
    RetrievalSet.model_validate(yaml.safe_load(path.read_text()))  # refuse a broken file before serving it
    server, url = make_server(path, port)
    print(f"Reading {path}\nOpen {url}\nEvery click is saved to that file. Ctrl+C to stop.", flush=True)
    if open_browser:
        import webbrowser

        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Retrieval set: read and rule</title>
<style>
  :root { color-scheme: light dark; --fg:#1c2430; --muted:#5d6b7c; --line:#d5dbe3; --bg:#f6f7f9; --card:#fff;
          --keep:#1f7a4d; --drop:#b3372f; --accent:#2f5fd0; --soft:#eef1f6; }
  @media (prefers-color-scheme: dark) { :root { --fg:#e6eaf0; --muted:#98a4b3; --line:#2e3744; --bg:#12161c;
          --card:#1a2029; --keep:#4cc38a; --drop:#f0776c; --accent:#7ea2ff; --soft:#222a35; } }
  * { box-sizing: border-box; }
  body { margin:0; font:15px/1.5 system-ui, sans-serif; color:var(--fg); background:var(--bg); }
  header { position:sticky; top:0; z-index:2; background:var(--bg); border-bottom:1px solid var(--line); padding:12px 20px; }
  header h1 { font-size:16px; margin:0 0 6px; }
  .bar { height:6px; background:var(--soft); border-radius:3px; overflow:hidden; }
  .bar i { display:block; height:100%; background:var(--accent); }
  .row { display:flex; flex-wrap:wrap; gap:8px 16px; align-items:center; margin-top:8px; font-size:13px; color:var(--muted); }
  .row button { font:inherit; }
  main { max-width:820px; margin:0 auto; padding:16px 20px 80px; }
  article { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin:12px 0; scroll-margin-top:120px; }
  article.current { border-color:var(--accent); box-shadow:0 0 0 2px color-mix(in srgb, var(--accent) 25%, transparent); }
  article.dropped { opacity:.55; }
  .meta { font-size:12px; color:var(--muted); display:flex; gap:10px; align-items:center; }
  .kind { text-transform:uppercase; letter-spacing:.04em; font-weight:600; }
  .state { margin-left:auto; font-weight:600; }
  .state.kept { color:var(--keep); } .state.dropped { color:var(--drop); }
  h2 { font-size:18px; margin:6px 0 10px; font-weight:600; }
  dl { margin:0; display:grid; grid-template-columns:92px 1fr; gap:6px 10px; font-size:14px; }
  dt { color:var(--muted); font-size:12px; padding-top:2px; }
  dd { margin:0; }
  dd.gold { border-left:3px solid var(--keep); padding-left:8px; }
  dd.like { border-left:3px solid var(--line); padding-left:8px; color:var(--muted); }
  dd.other { border-left:3px dashed var(--line); padding-left:8px; color:var(--muted); font-style:italic; }
  .acts { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:12px; }
  button { cursor:pointer; border:1px solid var(--line); background:var(--card); color:var(--fg); border-radius:7px; padding:6px 12px; font:inherit; }
  button:focus-visible { outline:2px solid var(--accent); outline-offset:1px; }
  button.on.keep { background:var(--keep); border-color:var(--keep); color:#fff; }
  button.on.drop { background:var(--drop); border-color:var(--drop); color:#fff; }
  button.on.rate { background:var(--accent); border-color:var(--accent); color:#fff; }
  .rate { min-width:34px; padding:6px 0; }
  .gap { flex:1; }
  .hint { font-size:12px; color:var(--muted); }
  kbd { font:12px ui-monospace, monospace; border:1px solid var(--line); border-radius:4px; padding:0 4px; background:var(--soft); }
  #err { color:var(--drop); font-weight:600; }
</style></head><body>
<header>
  <h1 id="title">Retrieval set</h1>
  <div class="bar"><i id="fill" style="width:0"></i></div>
  <div class="row">
    <span id="count"></span>
    <label><input type="checkbox" id="unread"> Show unread only</label>
    <span class="hint"><kbd>k</kbd> keep · <kbd>d</kbd> drop · <kbd>u</kbd> undo · <kbd>1</kbd>–<kbd>5</kbd> realism · <kbd>j</kbd>/<kbd>↓</kbd> next · <kbd>↑</kbd> back</span>
    <span id="err"></span>
  </div>
</header>
<main id="list"></main>
<script>
const token = new URLSearchParams(location.search).get('t') || '';
const KIND = {plain: 'Plain', hard: 'Hard', multi: 'Several items'};
let data = null, current = null;
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };

async function load() {
  const r = await fetch('/api/set', {headers: {'X-Token': token}});
  data = await r.json(); draw();
}
// Saves go one at a time, each built from the latest saved state, so quick key presses
// (a rating, then keep) cannot overwrite each other.
let queue = Promise.resolve(true);
function rule(q, change) {
  const id = q.id;
  queue = queue.then(async () => {
    const now = data.queries.find(x => x.id === id);
    const body = {id, status: now.status, realism: now.realism, ...change};
    try {
      const r = await fetch('/api/rule', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Token': token}, body: JSON.stringify(body)});
      const out = await r.json();
      document.getElementById('err').textContent = r.ok ? '' : 'Not saved: ' + (out.error || r.status);
      if (r.ok) { data = out; draw(); }
      return r.ok;
    } catch (e) {
      document.getElementById('err').textContent = 'Not saved: the local server is not answering.';
      return false;
    }
  });
  return queue;
}
function shown() { const only = document.getElementById('unread').checked; return data.queries.filter(q => !only || q.status === 'draft' || q.id === current); }
function draw() {
  const rep = data.report, all = data.queries, read = all.filter(q => q.status !== 'draft').length;
  document.getElementById('title').textContent = 'Retrieval set "' + data.name + '": read and rule';
  document.getElementById('fill').style.width = (100 * read / all.length) + '%';
  document.getElementById('count').textContent = read + ' of ' + all.length + ' read · ' + all.filter(q => q.status === 'kept').length + ' kept · ' + rep.dropped + ' dropped';
  const list = document.getElementById('list'); list.replaceChildren();
  const rows = shown();
  if (!rows.length) list.append(el('p', 'hint', 'Every question has been read.'));
  if (!rows.some(q => q.id === current)) current = rows.length ? rows[0].id : null;
  for (const q of rows) {
    const card = el('article', (q.id === current ? 'current ' : '') + q.status); card.id = q.id;
    card.addEventListener('click', () => { if (current !== q.id) { current = q.id; draw(); } });
    const meta = el('div', 'meta'); meta.append(el('span', '', q.id), el('span', 'kind', KIND[q.kind]));
    meta.append(el('span', 'state ' + q.status, q.status === 'draft' ? 'Not read' : q.status === 'kept' ? 'Kept' : 'Dropped'));
    const dl = el('dl');
    for (const g of q.gold) dl.append(el('dt', '', 'Answer ' + g.id), el('dd', 'gold', g.text));
    for (const l of q.lookalikes) dl.append(el('dt', '', 'Look-alike'), el('dd', 'like', l.text));
    for (const t of q.other_user) dl.append(el('dt', '', 'Other user'), el('dd', 'other', t));
    const acts = el('div', 'acts');
    const keep = el('button', 'keep' + (q.status === 'kept' ? ' on' : ''), 'Keep'); keep.onclick = e => { e.stopPropagation(); decide(q, 'kept'); };
    const drop = el('button', 'drop' + (q.status === 'dropped' ? ' on' : ''), 'Drop'); drop.onclick = e => { e.stopPropagation(); decide(q, 'dropped'); };
    acts.append(keep, drop, el('span', 'gap'), el('span', 'hint', 'Would a person ask it this way?'));
    for (let n = 1; n <= 5; n++) { const b = el('button', 'rate' + (q.realism === n ? ' on' : ''), String(n)); b.title = n === 1 ? 'Nobody would ask this' : n === 5 ? 'Exactly how a person would ask'  : ''; b.onclick = e => { e.stopPropagation(); rule(q, {realism: q.realism === n ? null : n}); }; acts.append(b); }
    card.append(meta, el('h2', '', q.text), dl, acts); list.append(card);
  }
  const cur = current && document.getElementById(current); if (cur) cur.scrollIntoView({block: 'nearest'});
}
function decide(q, status) {
  // Move on at once, so the next key lands on the next question while this one saves.
  const rows = shown(), next = rows[rows.findIndex(x => x.id === q.id) + 1];
  rule(q, {status});
  if (next) { current = next.id; draw(); }
}
function step(by) { const rows = shown(), i = rows.findIndex(q => q.id === current); const to = rows[Math.max(0, Math.min(rows.length - 1, i + by))]; if (to) { current = to.id; draw(); } }
document.getElementById('unread').addEventListener('change', draw);
document.addEventListener('keydown', e => {
  if (!data || e.metaKey || e.ctrlKey || e.altKey || e.target.tagName === 'INPUT') return;
  const q = data.queries.find(x => x.id === current);
  if (e.key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); step(1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); step(-1); }
  else if (!q) return;
  else if (e.key === 'k') decide(q, 'kept');
  else if (e.key === 'd') decide(q, 'dropped');
  else if (e.key === 'u') rule(q, {status: 'draft'});
  else if ('12345'.includes(e.key)) rule(q, {realism: +e.key});
});
load();
</script></body></html>
"""

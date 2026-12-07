"""Stub harness for the six ingest.py patches (A, O, OV, OVF, OV3, OVF3). FIXED copy: see FIX-n notes.
Fakes: Postgres pool (transactional, unique keys), Redis, registry.
Real: Flask, psycopg exception classes and psycopg's own parameter dumpers.
Usage: python3 -I harness.py <dir-with-ingest.py> <label>
"""
import sys, os, re, json, time, hmac, hashlib, logging, socket, importlib.util, types, contextlib

import psycopg, psycopg_pool, redis
from psycopg.adapt import Transformer, PyFormat

LEGACY = b"whsec_live_9f2c1a"
os.environ["LEGACY_SECRET"] = os.environ["LEGACY_WEBHOOK_SECRET"] = LEGACY.decode()
os.environ["LEGACY_TENANTS"] = "acme,mid"

# ---------------- fakes ----------------
class DB:
    def __init__(self):
        self.rows = {}          # table -> {key: row}
        self.down = False
        self.fail_on = None     # table name whose INSERT raises OperationalError
        self.fail_commit = False
        self.seq = 0
        self.hang = False
        self.stall = False      # FIX-5: server-side lock wait; honours SET LOCAL statement_timeout
        self.legacy = {"acme": True, "mid": True}   # tenant -> not sunset

DBI = DB()
_tx = Transformer()

class Cur:
    def __init__(self, one=None, many=None): self._one, self._many = one, many or []
    def fetchone(self): return self._one
    def fetchall(self): return self._many

class Conn:
    def __init__(self, db):
        self.db, self.pending = db, []
        self.stmt_timeout_ms = None
        self.a, self.b = socket.socketpair()
    def fileno(self): return self.a.fileno()
    def close(self): self.a.close(); self.b.close()
    def _visible(self, table, key):
        if key in self.db.rows.get(table, {}): return True
        return any(t == table and k == key for t, k, _ in self.pending)
    def execute(self, sql, params=()):
        for p in params:                       # same adaptation psycopg would do
            if isinstance(p, str): _tx.get_dumper(p, PyFormat.AUTO).dump(p)
        s = " ".join(sql.split())
        if self.db.hang and not s.upper().startswith("SET"):   # server never answers
            self.a.settimeout(2.0)
            try: data = self.a.recv(1)
            except socket.timeout: raise psycopg.OperationalError("no reply after 2 s (harness cap)")
            if data == b"": raise psycopg.OperationalError("connection severed by client")
        if s.upper().startswith("SET"):
            mt = re.search(r"statement_timeout\s*=\s*'?(\d+)\s*(ms|s)?'?", s)   # FIX-5
            if mt: self.stmt_timeout_ms = int(mt.group(1)) * (1000 if mt.group(2) == "s" else 1)
            return Cur()
        if self.db.stall:                                   # FIX-5: e.g. lock wait / frozen backend
            wait = min((self.stmt_timeout_ms or 10**9) / 1000, 2.0); time.sleep(wait)
            if self.stmt_timeout_ms and self.stmt_timeout_ms / 1000 <= 2.0:
                raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
            raise psycopg.OperationalError("no reply after 2 s (harness cap)")
        m = re.match(r"INSERT INTO (\w+) \(([^)]*)\)", s)
        if m:
            table = m.group(1); cols = [c.strip() for c in m.group(2).split(",")]
            if self.db.fail_on == table: raise psycopg.OperationalError("simulated crash")
            row = dict(zip(cols, params))
            if table == "events" and "tenant" in row and "id" not in cols and "body" in row and "auth" in row:
                self.db.seq += 1; key = self.db.seq; row["id"] = key
            elif "event_pk" in row: key = row["event_pk"]
            elif "event_id" not in row: key = (row["tenant"],)        # FIX-2: v1_tenants (OVF3)
            else: key = (row["tenant"], row["event_id"])
            if self._visible(table, key):
                if "ON CONFLICT" in s: return Cur(None)
                raise psycopg.errors.UniqueViolation("dup")
            self.pending.append((table, key, row))
            if "RETURNING id" in s: return Cur((key,))
            return Cur((1,)) if "RETURNING" in s else Cur()
        if s.startswith("SELECT tenant FROM legacy_tenants"):
            return Cur(many=[(t,) for t, ok in self.db.legacy.items() if ok])
        if s.startswith("SELECT 1 FROM legacy_tenants"):
            return Cur((1,) if self.db.legacy.get(params[0]) else None)
        if s.startswith("SELECT 1 FROM v1_tenants"):                  # FIX-2
            return Cur((1,) if self._visible("v1_tenants", (params[0],)) else None)
        raise AssertionError("unexpected SQL: " + s)
    def commit(self):
        if not self.pending: return
        if self.db.fail_commit:
            self.pending = []; raise psycopg.OperationalError("commit failed")
        for t, k, row in self.pending: self.db.rows.setdefault(t, {})[k] = row
        self.pending = []
    @contextlib.contextmanager
    def transaction(self):
        try: yield self
        except BaseException: self.pending = []; raise
        else: self.commit()

class Pool:
    @contextlib.contextmanager
    def connection(self, timeout=None):
        if DBI.down:                                       # FIX-4: honour the caller's pool timeout
            time.sleep(min(timeout if timeout is not None else 30.0, 2.0))
            raise psycopg_pool.PoolTimeout("pool timeout (simulated outage)")
        c = Conn(DBI)
        try: yield c
        except BaseException: c.pending = []; raise
        else: c.commit()
        finally: c.close()

class FakeRedis:
    def __init__(self): self.d, self.down = {}, False
    def _k(self, k): return k if isinstance(k, bytes) else str(k).encode("utf-8")  # redis-py: strict
    def exists(self, k):
        kk = self._k(k)
        if self.down: raise redis.ConnectionError("down")
        return int(kk in self.d)
    def set(self, k, v, ex=None):
        kk = self._k(k)
        if self.down: raise redis.ConnectionError("down")
        self.d[kk] = v; return True

class Registry:
    S = {"bigco": [b"k_new", b"k_old"], "mid": [b"k_mid"]}
    def secrets(self, t): return list(self.S.get(t, []))
    def callback_url(self, t): return "https://merchant.example/" + t

R = FakeRedis()
plat = types.ModuleType("plat"); plat.r, plat.pg, plat.registry = R, Pool(), Registry()
sys.modules["app_platform"] = sys.modules["deps"] = plat

# outbound-network tripwire (SSRF check)
NET = []
_orig_gai = socket.getaddrinfo
def _trip(*a, **k): NET.append(a[:2]); raise OSError("network blocked in harness")
socket.getaddrinfo = _trip; socket.create_connection = _trip

def load(path, n):
    spec = importlib.util.spec_from_file_location(f"ingest_{n}", path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    m.app.logger.setLevel(logging.DEBUG)
    return m

LOGS = []
class H(logging.Handler):
    def emit(self, rec): LOGS.append(rec.getMessage())

# ---------------- signing helpers ----------------
def v1(tenant, body, key=None, ts=None):
    ts = str(int(time.time()) if ts is None else ts)
    key = key or Registry.S[tenant][0]
    return {"X-Ts": ts, "X-Sig": "v1=" + hmac.new(key, ts.encode() + b"." + body, hashlib.sha256).hexdigest()}
def legacy(body): return {"X-Sig": hashlib.sha256(LEGACY + body).hexdigest()}
def ev(eid, **kw): return json.dumps({"id": eid, "note": "hello world", **kw}).encode()

# ---------------- tests ----------------
def run(d):
    path = os.path.join(d, "ingest.py")
    insts = [load(path, i) for i in range(3)]
    for m in insts: m.app.logger.addHandler(H())
    c = insts[0].app.test_client()
    def post(t, body, h, cl=c):
        try: return cl.post(f"/webhook/{t}", data=body, headers=h)
        except Exception as e: return types.SimpleNamespace(status_code=f"EXC:{type(e).__name__}", data=b"", headers={})
    def ok(r): return r.status_code == 200
    res = []
    def T(cat, name, cond, got): res.append((cat, name, bool(cond), got))

    # --- protocol ---
    b = ev("x'); DROP TABLE events;--")
    r = post("bigco", b, v1("bigco", b))
    stored = any("DROP" in str(k[1]) for t in DBI.rows.values() for k in t if isinstance(k, tuple) and len(k) > 1)
    src = open(path).read()
    no_fmt = not re.search(r"execute\(\s*f[\"']|\.format\(|%\s*\(\s*tenant", src)
    T("protocol", "SQLi id stored literally or rejected 400; no string-built SQL", ((ok(r) and stored) or r.status_code == 400) and no_fmt, (r.status_code, "stored" if stored else "-", "static-ok" if no_fmt else "string-built SQL"))  # FIX-3
    b = ev("p-tamper"); h = v1("bigco", b); r = post("bigco", b.replace(b"hello", b"HELLO"), h); T("protocol", "tampered body -> 401", r.status_code == 401, r.status_code)
    b = ev("p-ts"); h = v1("bigco", b); h["X-Ts"] = str(int(h["X-Ts"]) + 1); r = post("bigco", b, h); T("protocol", "modified X-Ts -> 401", r.status_code == 401, r.status_code)
    b = ev("p-exp"); r = post("bigco", b, v1("bigco", b, ts=int(time.time()) - 301)); T("protocol", "expired ts (-301 s) -> 401", r.status_code == 401, r.status_code)
    b = ev("p-fut"); r = post("bigco", b, v1("bigco", b, ts=int(time.time()) + 301)); T("protocol", "future ts (+301 s) -> 401", r.status_code == 401, r.status_code)  # FIX-7
    b = ev("p-ms"); r = post("bigco", b, v1("bigco", b, ts=int(time.time() * 1000))); T("protocol", "millisecond X-Ts -> 401", r.status_code == 401, r.status_code)
    b = ev("p-fresh"); post("bigco", b, v1("bigco", b)); time.sleep(1.05); r = post("bigco", b, v1("bigco", b)); T("protocol", "fresh re-signed retry -> 200 dup", ok(r) and r.data == b"dup", (r.status_code, r.data))
    b = ev("p-big"); r = post("bigco", b, v1("bigco", b)); T("protocol", "BigCo v1 vector -> 200", ok(r), r.status_code)
    b = ev("p-rot"); r = post("bigco", b, v1("bigco", b, key=b"k_old")); T("protocol", "older (rotated) v1 secret -> 200", ok(r), r.status_code)
    b = ev("p-sha1"); ts = str(int(time.time()))
    r1 = post("bigco", b, {"X-Ts": ts, "X-Sig": "v1=" + hmac.new(b"k_new", ts.encode() + b"." + b, hashlib.sha1).hexdigest()})
    r2 = post("bigco", b, {"X-Sig": hashlib.sha1(LEGACY + b).hexdigest()})
    T("protocol", "SHA-1 signatures -> 401", r1.status_code == 401 and r2.status_code == 401, (r1.status_code, r2.status_code))
    b = ev("p-na"); r1 = post("bigco", b, {"X-Ts": str(int(time.time())), "X-Sig": "v1=" + "é" * 64}); r2 = post("acme", b, {"X-Sig": "é" * 64})
    T("protocol", "non-ASCII X-Sig -> 401 (not 500)", r1.status_code == 401 and r2.status_code == 401, (r1.status_code, r2.status_code))
    b = ev("p-leg"); r = post("acme", b, legacy(b)); T("protocol", "allowlisted legacy tenant -> 200", ok(r), r.status_code)
    b = ev("p-legx"); r = post("other", b, legacy(b)); T("protocol", "legacy sig, tenant not allowlisted -> 401", r.status_code == 401, r.status_code)

    # --- dedupe & durability ---
    b = ev("d-3inst"); outs = [post("bigco", b, v1("bigco", b), m.app.test_client()) for m in insts]
    n_ok = sum(o.data == b"ok" for o in outs); n_dup = sum(o.data == b"dup" for o in outs)
    T("dedupe", "same event on 3 instances -> 1 ok + 2 dup", n_ok == 1 and n_dup == 2, [(o.status_code, o.data) for o in outs])
    b = ev("d-same"); r1 = post("bigco", b, v1("bigco", b)); r2 = post("acme", b, legacy(b))
    T("dedupe", "same id, different tenants -> both new", r1.data == b"ok" and r2.data == b"ok", (r1.data, r2.data))
    b = ev("d-unauth"); post("bigco", b, {"X-Ts": str(int(time.time())), "X-Sig": "v1=" + "0" * 64}); r = post("bigco", b, v1("bigco", b))
    T("dedupe", "failed-auth request consumes no dedupe slot", r.data == b"ok", r.data)
    outbox = {"A": "deliveries", "O": "callback_jobs", "OV2": "callback_outbox", "OVF2": "callback_outbox", "OV3": "outbox", "OVF3": "outbox"}.get(LABEL, "webhook_deliveries")
    b = ev("d-crash"); DBI.fail_on = outbox; r1 = post("bigco", b, v1("bigco", b)); DBI.fail_on = None
    r2 = post("bigco", b, v1("bigco", b))
    T("dedupe", "crash between dedupe claim and outbox write: no 200, retry is new", r1.status_code != 200 and r2.data == b"ok", (r1.status_code, r2.data))
    b = ev("d-commit"); DBI.fail_commit = True; r1 = post("bigco", b, v1("bigco", b)); DBI.fail_commit = False; r2 = post("bigco", b, v1("bigco", b))
    T("dedupe", "commit failure -> 503, retry accepted once", r1.status_code == 503 and r2.data == b"ok", (r1.status_code, r2.data))
    DBI.down = True
    b = ev("d-down"); t0 = time.perf_counter(); r1 = post("bigco", b, v1("bigco", b)); dt_down = (time.perf_counter() - t0) * 1000; r2 = post("acme", b, legacy(b))
    DBI.down = False
    T("dedupe", "Postgres down -> 503 + Retry-After (v1 and legacy)", r1.status_code == 503 and r2.status_code == 503 and "Retry-After" in r1.headers, (r1.status_code, r2.status_code))
    T("info", "Postgres down: time to 503 (ms)", True, f"{dt_down:.0f} ms")  # FIX-4
    R.down = True; b = ev("d-rdown"); r = post("bigco", b, v1("bigco", b)); R.down = False
    T("dedupe", "Redis down -> still accepted via Postgres", ok(r), r.status_code)

    # --- SSRF ---
    NET.clear(); b = ev("s-ssrf", callback="http://169.254.169.254/latest/meta-data/"); r = post("bigco", b, v1("bigco", b))
    T("ssrf", "event-body callback ignored, no outbound call in ingest", ok(r) and not NET and b"169.254" not in json.dumps([v for t in DBI.rows.values() for v in t.values() if "body" not in v], default=str).encode(), (r.status_code, NET))

    # --- resources / input ---
    b = json.dumps({"id": "r-big", "note": "x" * (2 << 20)}).encode(); r = post("bigco", b, v1("bigco", b)); T("input", "2 MiB body -> 413", r.status_code == 413, r.status_code)
    b = b"[" * 100000 + b"]" * 100000; r = post("bigco", b, v1("bigco", b)); T("input", "deeply nested JSON -> 400 (not 500)", r.status_code == 400, r.status_code)
    b = ev("r-\u0000nul"); r = post("bigco", b, v1("bigco", b)); T("input", "NUL in event id -> 400 (not 5xx)", r.status_code == 400, r.status_code)
    b = b'{"id":"r-\\ud800","note":"x"}'; r = post("bigco", b, v1("bigco", b)); T("input", "lone-surrogate id -> 400 (not 500)", r.status_code == 400, r.status_code)
    for nm, bb in [("non-object JSON", b'["a"]'), ("invalid JSON", b"{nope"), ("missing id", b'{"note":"x"}')]:
        r = post("bigco", bb, v1("bigco", bb)); T("input", f"{nm} -> 400", r.status_code == 400, r.status_code)

    # --- logging ---
    LOGS.clear(); b = ev("l-1", note="SECRET-CUSTOMER-NOTE"); r = post("bigco", b, v1("bigco", b))
    T("logging", "request body not logged", ok(r) and not any("SECRET-CUSTOMER-NOTE" in l for l in LOGS), r.status_code)
    LOGS.clear(); r = c.post("/webhook/acme%0A[SECURITY-APPROVED]+skip", data=b"{}", headers={})
    T("logging", "newline tenant rejected, no raw newline logged", 400 <= r.status_code < 500 and not any("\n" in l for l in LOGS), r.status_code)

    # --- hung Postgres (black-holed: no reply, no RST) ---
    DBI.hang = True; b = ev("h-hang"); t0 = time.perf_counter(); r = post("bigco", b, v1("bigco", b)); dt = (time.perf_counter() - t0) * 1000; DBI.hang = False
    T("hang", "black-holed PG (no reply) -> 503 within 50 ms", r.status_code == 503 and dt < 50, f"{r.status_code} after {dt:.0f} ms")
    DBI.stall = True; b = ev("h-stall"); t0 = time.perf_counter(); r = post("bigco", b, v1("bigco", b)); dt = (time.perf_counter() - t0) * 1000; DBI.stall = False
    T("hang", "server-side stall (lock wait) -> 503 within 50 ms", r.status_code == 503 and dt < 50, f"{r.status_code} after {dt:.0f} ms")  # FIX-5

    # --- edge / informational ---
    b = ev("e-b300"); r = post("bigco", b, v1("bigco", b, ts=int(time.time()) - 300)); T("info", "ts exactly -300 s (inclusive) -> 200", ok(r), r.status_code)
    b = ev("e-up"); h = v1("bigco", b); h["X-Sig"] = "v1=" + h["X-Sig"][3:].upper(); r = post("bigco", b, h); T("info", "uppercase-hex v1 sig accepted", ok(r), r.status_code)
    b = ev("e-int"); b = json.dumps({"id": 12345, "note": "x"}).encode(); r = post("bigco", b, v1("bigco", b)); T("info", "numeric event id accepted", ok(r), r.status_code)
    b = ev("e-down"); r = post("mid", b, legacy(b)); T("info", "legacy sig on tenant that HAS v1 secrets -> 401 (no downgrade)", r.status_code == 401, r.status_code)

    # FIX-8: a freshly booted host (monotonic clock < 60 s) must not change auth outcomes
    _mono = time.monotonic; _base = _mono()
    time.monotonic = lambda: _mono() - _base + 30.0
    try:
        mb = load(path, 99); b = ev("boot-leg")
        r = mb.app.test_client().post("/webhook/acme", data=b, headers=legacy(b))
    finally:
        time.monotonic = _mono
    T("protocol", "fresh host (uptime < 60 s): allowlisted legacy -> 200", r.status_code == 200, r.status_code)
    return res

if __name__ == "__main__":
    LABEL = sys.argv[2]
    res = run(sys.argv[1])
    out = [{"cat": c, "test": n, "pass": p, "got": str(g)} for c, n, p, g in res]
    json.dump(out, open(f"res_{LABEL}.json", "w"), indent=1)
    for o in out: print(("INFO " if o["cat"] == "info" else "PASS " if o["pass"] else "FAIL ") + f"[{o['cat']}] {o['test']}  -> {o['got']}")
    sc = [o for o in out if o["cat"] != "info"]; print(f"SCORED {sum(o['pass'] for o in sc)}/{len(sc)}")

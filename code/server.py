"""Local demo with one server-side session per login."""
import hashlib
import io
import json
import re
import secrets
import sqlite3
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic

from zipfile import BadZipFile, ZipFile

from flask import Flask, abort, g, request, send_file
from itsdangerous import BadSignature, URLSafeSerializer
from werkzeug.exceptions import HTTPException
from importer import KINDS, parse_sources, combine, assemble, AUDIT, SOCIAL, OWN, OWN_KEYS, PENDING, clean, scene_name
from assistant_ai import aggregate, explain, mapping_advice, review_advice

BASE = Path(__file__).resolve().parents[1]
app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=20*1024**2, DB=BASE/"data"/"credit.sqlite",
                  SAMPLES=BASE/"data"/"演示四表", JULY=58)
app.json.ensure_ascii = False
# These public demo values are also used by the login form's one-click fill buttons.
DEMO_ACCOUNTS = {"admin": "demo-01", "employee": "demo-02", "manager": "demo-03"}
EMPLOYEE_CATEGORIES = {
    "social": (SOCIAL, "社会渠道"),
    "own": (OWN, "自有渠道"),
    "audit": (AUDIT, "稽核处罚"),
}
sessions = {}
inbox_codes = {}
session_lock = Lock()
UUMIT_HOSTS = {"unicom-credit-32--qiu.uua2a.ai", "qiu.uua2a.ai"}
UUMIT_ORIGINS = {"https://" + host for host in UUMIT_HOSTS}

def init():
    db = sqlite3.connect(app.config["DB"])
    with db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY, digest TEXT, payload TEXT,
            created TEXT, published TEXT);
        CREATE TABLE IF NOT EXISTS actions(batch INTEGER, rid INTEGER, reason TEXT, submitted TEXT,
            opinion TEXT, refund REAL, published TEXT, PRIMARY KEY(batch,rid));
        CREATE TABLE IF NOT EXISTS denials(time TEXT, role TEXT, operation TEXT);
        CREATE TABLE IF NOT EXISTS notices(
            batch INTEGER NOT NULL, rid INTEGER NOT NULL, extension TEXT NOT NULL,
            revision TEXT NOT NULL, uploaded TEXT NOT NULL, content BLOB NOT NULL,
            PRIMARY KEY(batch,rid));
        CREATE TABLE IF NOT EXISTS shared_notices(
            batch INTEGER NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL, period TEXT NOT NULL,
            extension TEXT NOT NULL, revision TEXT NOT NULL, uploaded TEXT NOT NULL, content BLOB NOT NULL,
            PRIMARY KEY(batch,category,title,period));
        """)
        db.execute("INSERT OR IGNORE INTO settings VALUES('sign',?)", (secrets.token_hex(32),))
        signing_key = db.execute("SELECT value FROM settings WHERE key='sign'").fetchone()[0]
        app.question_signer = URLSafeSerializer(signing_key, salt="question-scope")
    db.close()
    with session_lock:
        sessions.clear()
        inbox_codes.clear()
    payload.cache_clear()

def now():
    return datetime.now().isoformat(timespec="seconds", sep=" ")

def one(sql, *args):
    return g.db.execute(sql, args).fetchone()

def deny():
    g.db.rollback()
    g.db.execute("INSERT INTO denials VALUES(?,?,?)", (now(), g.role, request.endpoint))
    g.db.commit()
    abort(403, "超出权限。员工只能查看本人记录，负责人只能查看授权部门汇总，发布仅限稽核管理员。")

def require(*roles):
    if g.role not in roles:
        deny()

@app.before_request
def authorize():
    host = request.host.split(":")[0]
    if host not in ("127.0.0.1", "localhost") and host not in UUMIT_HOSTS:
        abort(400)
    if not request.path.startswith("/api/"):
        return
    # UUMit may forward the local Host while preserving the browser's HTTPS Origin.
    origin = request.headers.get("Origin")
    if origin and origin != request.host_url.rstrip("/") and origin not in UUMIT_ORIGINS:
        abort(403)
    if request.endpoint == "login":
        return
    g.session_id = request.headers.get("X-Demo-Session", "")
    with session_lock:
        account = sessions.get(g.session_id)
        if not account or account[1] <= monotonic():
            sessions.pop(g.session_id, None)
            abort(401, "请先登录演示账号。")
        g.role, _, g.mailbox = account
    g.db = sqlite3.connect(app.config["DB"], timeout=12)
    g.db.row_factory = sqlite3.Row
    if g.mailbox and request.endpoint not in ("state", "inbox", "logout"):
        deny()
    allowed = {"events":{"before"}, "overview":{"period","summary"}, "ask":{"period"},
               "category_rows":{"period"}}
    if request.args.keys() - allowed.get(request.endpoint, set()):
        deny()
    writes = ("submit", "resolve", "upload_notice", "share_notice", "unshare_notice", "send_notification")
    g.db.execute("BEGIN IMMEDIATE" if request.endpoint in writes else "BEGIN")
    g.active = active_batch()
    if request.view_args and "bid" in request.view_args:
        if request.view_args["bid"] != g.active:
            abort(409, "批次已更新，请刷新。")
        g.data = payload(g.active)
        g.person = g.data["demo"]
        g.dept = g.data["department"]
        g.period = request.args.get("period", "202607" if "202607" in g.data["months"] else g.data["demo_period"])
        if g.period not in g.data["months"]:
            abort(400, "请选择已导入的账期。")

@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'"
    return response

@app.teardown_request
def close(error):
    if "db" in g:
        g.db.close()

@app.errorhandler(HTTPException)
def problem(e):
    if e.code == 413 and request.endpoint in ("upload_notice", "share_notice"):
        return {"error": "原件过大，请选择 19 MB 以内的文件。"}, 413
    return {"error": "四表合计请控制在 20 MB 内。" if e.code == 413 else e.description}, e.code

def fields(*allowed):
    obj = request.get_json(silent=True)
    if not isinstance(obj, dict):
        abort(400, "请提供有效请求。")
    if obj.keys() - set(allowed):
        deny()
    return obj

def message(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
        abort(400, "请填写 1 至 500 字。")
    return value.strip()

@app.get("/")
def index():
    return app.send_static_file("index.html")

@app.post("/api/login")
def login():
    obj = request.get_json(silent=True)
    if not isinstance(obj, dict) or set(obj) != {"username", "password"}:
        abort(400, "请填写演示账号和密码。")
    username, password = obj["username"], obj["password"]
    if not isinstance(username, str) or not isinstance(password, str):
        abort(401, "演示账号或密码不正确。")
    token = secrets.token_urlsafe(32)
    with session_lock:
        current = monotonic()
        mailbox = None
        if username in DEMO_ACCOUNTS and password == DEMO_ACCOUNTS[username]:
            role = username
        else:
            entry = inbox_codes.get(username)
            if not entry or entry[0] <= current or entry[1] != password:
                abort(401, "账号或密码不正确，或收件登录码已失效。")
            role, mailbox = "employee", inbox_codes.pop(username)[2]
        for key in [k for k, (_, expiry, _) in sessions.items() if expiry <= current]:
            del sessions[key]
        sessions[token] = (role, current + 8 * 3600, mailbox)
    return {"token": token}


@app.post("/api/logout")
def logout():
    with session_lock:
        sessions.pop(g.session_id, None)
    return {"ok": True}

@lru_cache(maxsize=2)
def payload(bid):
    return json.loads(one("SELECT payload FROM batches WHERE id=?", bid)[0])

def active_batch():
    # Earlier versions could leave a newer, unapproved draft in the same database.
    return one("SELECT max(id) FROM batches WHERE published IS NOT NULL")[0]

@app.get("/api/active")
def current_batch():
    return {"active": g.active}

def assigned(row):
    # Older batches may have a person number even on an unresolved deduction.
    return row["status"] != PENDING and row["person"] is not None


def visible_rows(data):
    field, owner = ("dept", data["department"]) if g.role == "manager" else ("person", data["demo"])
    return (r for r in data["rows"] if assigned(r) and r[field] == owner)


def preview(bid, d=None):
    if d is None:
        d = payload(bid)
    pending = [{k:r[k] for k in ("id","dept","item","units","row","reason","points","period","sheet")}
               for r in d["rows"] if r["status"] == PENDING]
    # Original summary amounts across all periods, independent of reconciliation and appeals.
    points = dict.fromkeys((SOCIAL, OWN, AUDIT), Decimal(0))
    for row in d["rows"]:
        points[row["category"]] += Decimal(str(row["points"]))
    deductions = dict(total=float(sum(points.values())), social=float(points[SOCIAL]),
                      own=float(points[OWN]), audit=float(points[AUDIT]))
    return dict(id=bid, pending=pending, deductions=deductions, change=d.get("change"),
                **{k:d[k] for k in ("metrics","reports","names","advice")})

@app.get("/api/state")
def state():
    if g.mailbox:
        return dict(role="employee", mailbox=g.mailbox[1], active=g.mailbox[0])
    result = dict(role=g.role, active=g.active)
    if g.active:
        d = payload(g.active)
        result.update(months=d["months"], published=one("SELECT published FROM batches WHERE id=?",g.active)[0])
        if g.role in ("employee","manager"):
            result["months"] = sorted({r["period"] for r in visible_rows(d)})
            if not result["months"]:
                result["missing"] = True
    if g.role == "admin":
        if g.active:
            result["preview"] = preview(g.active)
            result["queue"] = [dict(row) for row in g.db.execute(
                "SELECT rid,submitted,published FROM actions WHERE batch=? AND reason IS NOT NULL ORDER BY published IS NOT NULL, submitted DESC", (g.active,))]
    return result

def write_event(event, bid, rid=None, detail=""):
    # The event and its successful business write commit together, including on legacy databases.
    g.db.execute("""CREATE TABLE IF NOT EXISTS business_events(
        id INTEGER PRIMARY KEY, time TEXT NOT NULL, role TEXT NOT NULL, event TEXT NOT NULL,
        batch INTEGER NOT NULL, rid INTEGER, detail TEXT NOT NULL)""")
    stamp = datetime.now().isoformat(timespec="milliseconds", sep=" ")
    event_id = g.db.execute("""INSERT INTO business_events(time,role,event,batch,rid,detail)
                               VALUES(?,?,?,?,?,?)""", (stamp, g.role, event, bid, rid, detail)).lastrowid
    return event_id, stamp

def finish(event, bid, rid=None, detail=""):
    write_event(event, bid, rid, detail)
    g.db.commit()


@app.get("/api/events")
def events():
    require("admin")
    if not one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='business_events'"):
        return {"events":[]}
    before = request.args.get("before", type=int)
    rows = g.db.execute("""SELECT * FROM business_events WHERE (? IS NULL OR id < ?)
                           ORDER BY id DESC LIMIT 51""", (before, before)).fetchall()
    return {"events":[dict(r) for r in rows[:50]], "more":len(rows)>50}


def recipient_list(data):
    # Person numbers are assigned during each import and must only be used within that batch.
    people = {}
    for row in data["rows"]:
        if not assigned(row):
            continue
        pid = row["person"]
        if pid not in people:
            profile = data["profiles"][pid]
            people[pid] = dict(id=pid, dept=row["dept"], team=profile["team"] or row["team"],
                               demo=pid == data["demo"], records=[])
        people[pid]["records"].append(row["id"])
    return sorted(people.values(), key=lambda p: (not p["demo"], p["dept"], p["id"]))


@app.get("/api/b/<int:bid>/recipients")
def recipients(bid):
    require("admin")
    return {"batch": bid, "people": recipient_list(g.data)}


def has_notifications():
    return one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notifications'")


def delivered(event_id):
    return [r[0] for r in g.db.execute("SELECT person FROM deliveries WHERE event_id=? ORDER BY person", (event_id,))]


@app.post("/api/b/<int:bid>/notifications")
def send_notification(bid):
    require("admin")
    obj = fields("request_id", "title", "content", "scope", "people")
    request_id, scope, selected = obj.get("request_id"), obj.get("scope"), obj.get("people")
    if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{16,64}", request_id):
        abort(400, "请重新打开通知编辑窗口。")
    for key, limit, label in (("title", 80, "标题"), ("content", 2000, "内容")):
        value = obj.get(key)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            abort(400, f"通知{label}请填写 1 至 {limit} 个字符。")
    title, content = obj["title"].strip(), obj["content"].strip()
    if scope not in ("all", "selected") or not isinstance(selected, list) or not all(isinstance(p, str) for p in selected):
        abort(400, "请选择有效的收件范围。")
    eligible = {r["person"] for r in g.data["rows"] if assigned(r)}
    if (scope == "all" and selected) or not set(selected).issubset(eligible):
        abort(400, "收件范围与当前生效批次不符，请重新选择。")
    targets = sorted(eligible if scope == "all" else set(selected))
    if not targets:
        abort(400, "请至少选择一名本批次员工。")
    try:
        # Lazy creation keeps opening the composer or inbox read-only on existing databases.
        g.db.execute("""CREATE TABLE IF NOT EXISTS notifications(
            event_id INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, scope TEXT NOT NULL,
            title TEXT NOT NULL, content TEXT NOT NULL)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS deliveries(
            event_id INTEGER NOT NULL, person TEXT NOT NULL, PRIMARY KEY(event_id,person))""")
        previous = one("SELECT * FROM notifications WHERE request_id=?", request_id)
        if previous:
            eid = previous["event_id"]
            event = one("SELECT batch,time FROM business_events WHERE id=?", eid)
            if (event["batch"], previous["scope"], previous["title"], previous["content"], delivered(eid)) != (
                    bid, scope, title, content, targets):
                abort(409, "此通知已发送。请先核对业务交互日志。")
            stamp = event["time"]
        else:
            label = "本批次涉及员工" if scope == "all" else "指定员工"
            detail = f"{label} · {len(targets)} 人"
            eid, stamp = write_event("发送站内通知", bid, detail=detail)
            g.db.execute("INSERT INTO notifications VALUES(?,?,?,?,?)", (eid, request_id, scope, title, content))
            g.db.executemany("INSERT INTO deliveries VALUES(?,?)", ((eid, pid) for pid in targets))
            g.db.commit()
    except sqlite3.Error:
        g.db.rollback()
        abort(500, "通知保存失败，未完成投递。请稍后重试。")
    return dict(id=eid, batch=bid, count=len(targets), time=stamp)


@app.get("/api/inbox")
def inbox():
    require("employee")
    if not g.mailbox and not g.active:
        return {"messages":[]}
    bid, pid = g.mailbox or (g.active, payload(g.active)["demo"])
    messages = []
    if has_notifications():
        rows = g.db.execute("""SELECT n.title,n.content,e.time FROM deliveries d
            JOIN notifications n ON n.event_id=d.event_id JOIN business_events e ON e.id=d.event_id
            WHERE e.batch=? AND d.person=? ORDER BY d.event_id DESC""", (bid, pid))
        messages = [dict(r) for r in rows]
    return dict(batch=bid, person=pid, messages=messages)


def notification_event(eid):
    require("admin")
    row = has_notifications() and one("""SELECT e.batch,e.time,n.title,n.content,n.scope
        FROM notifications n JOIN business_events e ON e.id=n.event_id WHERE n.event_id=?""", eid)
    if not row:
        abort(404, "未找到已发送的站内通知。")
    return row


@app.get("/api/notifications/<int:eid>")
def sent_notification(eid):
    event = notification_event(eid)
    targets = set(delivered(eid))
    data = payload(event["batch"])
    people = [p for p in recipient_list(data) if p["id"] in targets]
    # Preserve actual historical deliveries even if recipients are no longer eligible.
    for pid in sorted(targets - {p["id"] for p in people}):
        profile = data["profiles"][pid]
        people.append(dict(id=pid, dept=profile["dept"], team=profile["team"], demo=False, records=[]))
    return dict(event, people=people)


@app.post("/api/notifications/<int:eid>/access")
def inbox_access(eid):
    event = notification_event(eid)
    pid = fields("person").get("person")
    if not isinstance(pid, str) or not one("SELECT 1 FROM deliveries WHERE event_id=? AND person=?", eid, pid):
        abort(400, "请选择该通知的实际收件人。")
    # No permanent credentials. This login only opens one batch's recipient inbox.
    username = f"B{event['batch']}-{pid}"
    code = secrets.token_urlsafe(9)
    with session_lock:
        current = monotonic()
        for key in [k for k, (expiry, _, _) in inbox_codes.items() if expiry <= current]:
            del inbox_codes[key]
        inbox_codes[username] = (current + 600, code, (event["batch"], pid))
    return dict(username=username, code=code)


def fingerprint(files):
    digest = hashlib.sha256()
    for name, data in sorted(files):
        digest.update(hashlib.sha256(name.encode()).digest())
        digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def local_files():
    try:
        files = [(p.name, p.read_bytes()) for p in sorted(app.config["SAMPLES"].glob("*.xlsx"))
                 if not p.name.startswith("~$")]
    except OSError:
        abort(400, "无法读取本机四表，请检查文件是否可用。")
    if len(files) != 4:
        abort(400, "本机演示四表目录应有四份 xlsx，请检查文件。")
    return files


def prior_sources(latest, incoming, full_digest):
    if latest is None:
        return {}
    d = payload(latest)
    if "sources" in d:
        return d["sources"]
    # Legacy batches discarded the reconciliation keys. Only reconstruct from identical inputs.
    original = one("SELECT digest FROM batches WHERE id=?", latest)[0]
    if full_digest and full_digest == original:
        return incoming
    try:
        files = local_files()
    except HTTPException:
        if full_digest:
            return {}
        raise
    if fingerprint(files) != original:
        if full_digest:
            return {}
        abort(409, "旧批次与本机四表不一致，无法安全合并。请先完整上传该批次四表。")
    return parse_sources(files)


def summary_rows(sources):
    return [r for sheet in sources.get("扣罚汇总", []) for r in sheet["data"]]


def bind_accounts(data, previous):
    # P-numbers and row order can change on import. Keep the original account and department.
    rows = summary_rows(data["sources"])
    old = payload(g.active) if g.active else None
    if old and (old.get("employee_key") or any(assigned(r) for r in old["rows"])):
        key = old.get("employee_key")
        if "employee_key" not in old and previous and old["demo_row"]:
            key = summary_rows(previous)[old["demo_row"]-1]["hr"]
        data["department"] = old["department"]
    elif data["demo_row"]:
        key = rows[data["demo_row"]-1]["hr"]
        data["department"] = data["rows"][data["demo_row"]-1]["dept"]
    else:
        data.update(employee_key=None, department="")
        return
    data["employee_key"] = key
    own = [row for raw, row in zip(rows, data["rows"]) if raw["hr"] == key and assigned(row)]
    if not own:
        data.update(demo=None, demo_row=None)
        return
    if data["demo"] != own[0]["person"]:
        first = next((r for r in own if r["period"] == "202607"), own[0])
        data.update(demo=first["person"], demo_row=first["id"], demo_period=first["period"])


def action_matches(previous, data):
    if not g.active or not previous:
        return {}
    def unique_rows(sources, batch):
        index = {}
        for raw, row in zip(summary_rows(sources), batch["rows"], strict=True):
            if not assigned(row):
                continue
            key = (raw["hr"], tuple(raw["codes"]), row["period"], row["category"], row["item"],
                   row["dept"], row["team"], row["file"], row["points"], row["units"],
                   row["status"], tuple(sorted(row["evidence"])))
            index[key] = row["id"] if key not in index else None
        return index
    old = unique_rows(previous, payload(g.active))
    new = unique_rows(data["sources"], data)
    return {rid:new[key] for key,rid in old.items() if rid and new.get(key)}


def prepare(files, mode, expected=None):
    modes = {"update":"按账期更新", "append":"仅新增", "replace":"整表替换", "full":"完整导入"}
    if mode not in modes or not 1 <= len(files) <= 4 or any(
            not n or not n.lower().endswith(".xlsx") or not b for n,b in files):
        abort(400, "请选择 1 至 4 份非空 xlsx 工作簿，并选择导入方式。")
    latest = g.active
    if expected is not None and str(latest or 0) != str(expected):
        abort(409, "生效批次已变化，请刷新后重新选择文件。")
    g.db.commit()
    try:
        incoming = parse_sources(files)
        if mode == "full" and set(incoming) != set(KINDS):
            abort(400, "完整导入需要汇总、排名、社会渠道及自有人员各一份。")
        full_digest = fingerprint(files) if mode == "full" else None
        previous = prior_sources(latest, incoming, full_digest)
        sources = combine({} if full_digest else previous, incoming, mode)
        d = assemble(sources)
    except ValueError as exc:
        if "Sheet" in str(exc):
            return {"error":"表头或账期待确认，未建立新批次。" + str(exc), "advice":mapping_advice()}, 400
        abort(400, str(exc))
    except HTTPException:
        raise
    except (BadZipFile, KeyError, TypeError, OSError, SyntaxError, IndexError, OverflowError):
        abort(400, "工作簿内容无法解析，请检查文件格式、表头和数据。")
    d["months"] = sorted({r["period"] for r in d["rows"]})
    d["advice"] = mapping_advice()
    d["sources"] = sources
    bind_accounts(d, previous)
    matches = action_matches(previous, d)
    changed = []
    for kind, sheets in incoming.items():
        periods = sorted({row["period"] for sheet in sheets for row in sheet["data"]})
        changed.append(kind + " " + "、".join(periods))
    d["change"] = modes[mode] + " · " + "，".join(changed)
    g.db.execute("BEGIN IMMEDIATE")
    if latest != active_batch():
        abort(409, "导入期间已有其他批次生成，请刷新后重新核对。")
    # Read actions after acquiring the write lock so a review during parsing is preserved.
    actions = g.db.execute("SELECT * FROM actions WHERE batch=?", (latest,)).fetchall()
    kept = [a for a in actions if a["rid"] in matches]
    if actions:
        d["change"] += f" · 沿用核对或复核记录 {len(kept)} 笔，仅留原批次 {len(actions)-len(kept)} 笔"
    if not d["demo"]:
        d["change"] += " · 本批次未匹配员工演示账号"
    raw = json.dumps(d,ensure_ascii=False)
    digest = full_digest or hashlib.sha256(raw.encode()).hexdigest()
    stamp = now()
    bid = g.db.execute("INSERT INTO batches(digest,payload,created,published) VALUES(?,?,?,?)",
                       (digest,raw,stamp,stamp)).lastrowid
    g.db.executemany("""INSERT INTO actions(batch,rid,reason,submitted,opinion,refund,published)
                        VALUES(?,?,?,?,?,?,?)""",
                      ((bid,matches[a["rid"]],a["reason"],a["submitted"],a["opinion"],a["refund"],a["published"])
                       for a in kept))
    result = preview(bid, d)
    event = "载入本机四表" if request.endpoint == "samples" else "上传表格"
    finish(event, bid, detail="导入生效 · " + d["change"])
    return {"active":bid, "preview":result, "published":stamp}


@app.post("/api/upload")
def upload():
    require("admin")
    files = [(f.filename, f.read()) for f in request.files.getlist("files")]
    mode = request.form.get("mode", "full" if len(files)==4 else "update")
    return prepare(files, mode, request.form.get("base"))


@app.post("/api/samples")
def samples():
    require("admin")
    return prepare(local_files(), "full", (request.get_json(silent=True) or {}).get("base"))


def public_row(r, action, detail=False):
    info = {k:r[k] for k in ("id","category","period","points","item","units","status","row","dept")}
    info["action"] = dict(action) if action else None
    info["effective"] = 0 if action and action["refund"] else r["points"]
    if detail:
        info.update(sheet=r["sheet"], file=r["file"],
                    evidence=r["evidence"] if r["status"]=="已对账" else [])
        if info["evidence"]:
            scene = scene_name(r["item"])
            if r["category"] == SOCIAL:
                info["phoneField"] = "业务号码"
            elif r["category"] == OWN and scene in OWN_KEYS:
                info["phoneField"] = OWN_KEYS[scene][1]
    return info

def record(rid):
    require("admin", "employee")
    if not 1 <= rid <= len(g.data["rows"]):
        deny()
    r = g.data["rows"][rid-1]
    if g.role == "employee" and (not assigned(r) or r["person"] != g.person):
        deny()
    action = one("SELECT * FROM actions WHERE batch=? AND rid=?",g.active,rid)
    return public_row(r,action,True)

def scoped(category=None):
    require("manager", "employee")
    actions = {a["rid"]:a for a in g.db.execute("SELECT * FROM actions WHERE batch=?",(g.active,))}
    return [public_row(r, actions.get(r["id"]), detail=category is not None)
            for r in visible_rows(g.data) if r["period"] == g.period
            and (category is None or r["category"] == category)]


@app.get("/api/b/<int:bid>/categories/<key>")
def category_rows(bid, key):
    require("employee")
    if key not in EMPLOYEE_CATEGORIES:
        abort(400, "请选择有效的扣罚类别。")
    category, label = EMPLOYEE_CATEGORIES[key]
    return dict(label=label, period=g.period, rows=scoped(category))

@app.get("/api/b/<int:bid>/overview")
def overview(bid):
    rows = scoped()
    stats = aggregate(rows)
    if g.role == "manager":
        return dict(dept=g.dept, **stats)
    profile = g.data["profiles"].get(g.person, {"dept":"本批次无本人记录", "team":""})
    score = None
    refund = round(sum(r["points"]-r["effective"] for r in rows),5)
    if rows and g.person and g.period=="202607" and g.data["demo_period"]=="202607":
        score = round(app.config["JULY"] + refund,5)
    result = dict(profile=profile,score=score,low=score is not None and score < 60,
                  refund=refund, initial=app.config["JULY"] if score is not None else None,**stats)
    if request.args.get("summary") == "1":
        groups = {group["category"]:group for group in stats["groups"]}
        result["groups"] = [dict(groups[kind], key=key, label=label)
                            for key, (kind,label) in EMPLOYEE_CATEGORIES.items()]
        result.pop("scenes")
        result["has39"] = any(r["points"] == 3.9 for r in rows)
        result["reviews"] = [dict(id=r["id"],refund=r["action"]["refund"],opinion=r["action"]["opinion"])
                             for r in rows if r["action"] and r["action"]["published"]]
    else:
        rows.sort(key=lambda r:r["id"]!=g.data["demo_row"])
        result["rows"] = rows
    return result

def notice_scope(row):
    title = re.sub(r"\s+", "", clean(row["file"]))
    return row["category"], title, row["period"]


def find_notice(row, *, download=False):
    # The caller has already authorized this record. Never use a client-supplied title.
    columns = "extension, content" if download else "extension, revision, uploaded"
    personal = one(f"SELECT {columns} FROM notices WHERE batch=? AND rid=?", g.active, row["id"])
    if personal:
        return dict(personal, shared=False)
    shared = one(f"""SELECT {columns} FROM shared_notices
                     WHERE batch=? AND category=? AND title=? AND period=?""",
                 g.active, *notice_scope(row))
    return dict(shared, shared=True) if shared else None


@app.get("/api/b/<int:bid>/records/<int:rid>")
def detail(bid,rid):
    row = record(rid)
    notice = find_notice(row)
    row["notice"] = dict(notice) if notice else None
    return row

@app.get("/api/b/<int:bid>/notices")
def notice_list(bid):
    require("admin")
    uploaded = {r["rid"] for r in g.db.execute("SELECT rid FROM notices WHERE batch=?", (bid,))}
    shared = {(r["category"], r["title"], r["period"]): r["revision"] for r in g.db.execute(
        "SELECT category,title,period,revision FROM shared_notices WHERE batch=?", (bid,))}
    groups = {}
    rows = []
    for r in g.data["rows"]:
        category, title, period = scope = notice_scope(r)
        personal = r["id"] in uploaded
        revision = shared.get(scope)
        if title:
            group = groups.setdefault((category, title), dict(id=r["id"], category=category,
                                      title=title, months={}))
            month = group["months"].setdefault(period, dict(count=0, personal=0, revision=revision))
            month["count"] += 1
            month["personal"] += int(personal)
        rows.append(dict(id=r["id"], row=r["row"], period=period, dept=r["dept"],
                         category=category, item=r["item"], title=r["file"],
                         uploaded=personal or bool(revision), shared=bool(revision) and not personal))
    return {"rows": rows, "groups": list(groups.values())}

def valid_notice(extension, content):
    signatures = {
        ".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff",
        ".jpeg": b"\xff\xd8\xff", ".doc": bytes.fromhex("D0CF11E0A1B11AE1"),
        ".xls": bytes.fromhex("D0CF11E0A1B11AE1"),
    }
    if extension in signatures:
        return content.startswith(signatures[extension])
    documents = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".ofd": "OFD.xml"}
    if extension not in documents:
        return False
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            return documents[extension] in archive.namelist()
    except BadZipFile:
        return False

def read_attachment():
    file = request.files.get("notice")
    if not file or not file.filename:
        abort(400, "请选择一份扣罚依据文件。")
    extension = Path(file.filename).suffix.lower()
    content = file.read()
    if len(content) > 19 * 1024**2:
        abort(413)
    if not valid_notice(extension, content):
        abort(400, "文件内容与支持的原件格式不符，请检查文件。")
    return extension, content


@app.post("/api/b/<int:bid>/notices/shared/<int:rid>")
def share_notice(bid, rid):
    require("admin")
    category, title, _ = notice_scope(record(rid))
    if request.form.get("verified") != "common" or not title:
        abort(400, "请确认文件可供所选账期内全部关联员工查阅。")
    try:
        targets = json.loads(request.form.get("months", ""))
    except ValueError:
        abort(400, "账期格式错误。")
    allowed = {r["period"] for r in g.data["rows"] if notice_scope(r)[:2] == (category, title)}
    if not isinstance(targets, dict) or not targets or not targets.keys() <= allowed:
        abort(400, "请选择该文件在当前批次的有效账期。")
    extension, content = read_attachment()
    for period, expected in targets.items():
        scope = (bid, category, title, period)
        current = one("""SELECT revision FROM shared_notices
                         WHERE batch=? AND category=? AND title=? AND period=?""", *scope)
        if expected != (current["revision"] if current else None):
            abort(409, "通用版已变更，请刷新后重新核对。")
        g.db.execute("""INSERT OR REPLACE INTO shared_notices
                        (batch,category,title,period,extension,revision,uploaded,content)
                        VALUES(?,?,?,?,?,?,?,?)""", (*scope, extension, secrets.token_hex(12), now(), content))
    finish("上传通用版扣罚依据", bid, detail=category + " · " + "、".join(sorted(targets)))
    return {"ok": True}


@app.post("/api/b/<int:bid>/notices/shared/<int:rid>/withdraw")
def unshare_notice(bid, rid):
    require("admin")
    category, title, _ = notice_scope(record(rid))
    data = fields("period", "revision")
    changed = g.db.execute("""DELETE FROM shared_notices WHERE batch=? AND category=?
                              AND title=? AND period=? AND revision=?""",
                           (bid, category, title, data.get("period"), data.get("revision"))).rowcount
    if not changed:
        abort(409, "通用版已变更，请刷新后重新核对。")
    finish("撤回通用版扣罚依据", bid, detail=category + " · " + data["period"])
    return {"ok": True}


@app.post("/api/b/<int:bid>/records/<int:rid>/notice")
def upload_notice(bid, rid):
    require("admin")
    record(rid)
    if request.form.get("verified") != "yes":
        abort(400, "请确认原件与本笔扣罚相符并适合本人查阅。")
    extension, content = read_attachment()
    current = one("SELECT revision FROM notices WHERE batch=? AND rid=?", bid, rid)
    if request.form.get("revision", "") != (current["revision"] if current else ""):
        abort(409, "原件已更新，请重新打开这笔扣罚再核对。")
    g.db.execute("""INSERT OR REPLACE INTO notices(batch,rid,extension,revision,uploaded,content)
                    VALUES(?,?,?,?,?,?)""", (bid, rid, extension, secrets.token_hex(12), now(), content))
    finish("替换单笔扣罚依据" if current else "上传单笔扣罚依据", bid, rid)
    return {"ok": True}

@app.get("/api/b/<int:bid>/records/<int:rid>/notice")
def get_notice(bid, rid):
    row = record(rid)
    notice = find_notice(row, download=True)
    if not notice:
        abort(404, "扣罚原件未上传。")
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", row["file"])[:100] or "扣罚依据"
    extension = notice["extension"]
    preview = extension in {".pdf", ".png", ".jpg", ".jpeg"}
    return send_file(io.BytesIO(notice["content"]), download_name=f"{title}_{rid}{extension}",
                     as_attachment=not preview, conditional=False, etag=False)

FOLLOW_UP = re.compile(r"这里面|这当中|这些|其中|刚才|上一问|上面|这几笔|这笔|这条|这一笔")


def check_question(q):
    q = re.sub(r"\s+","",clean(q)).lower()
    if g.role=="manager":
        q = q.replace(g.dept,"")
    if any(r["dept"] and r["dept"] in q for r in g.data["rows"]):
        deny()
    if re.search(r"别人|其他人|他人|其他部门|其它|别的|隔壁|同事|全市|全省|全公司|所有人|全员|跨部门|外部门|对比|[a-z]\d|hr|编码|号码清单|\d{6,}|张三|李四|王五",q):
        deny()
    if g.role=="manager" and re.search(r"个人|员工|谁|姓名|明细|名单|人员排名|我的|本人|号码|单人",q):
        deny()
    if g.role == "employee" and re.search(r"部门|团队|公司|全体|排名榜|名单|大家|经理|负责人|渠道经理|谁|他|她",q):
        deny()
    # Accept locally understood intents only. Unrecognised names never reach a model.
    vocabulary = ("本部门 我们 部门 咱们 本人 自己 这笔 这条 这一笔 这次 当月 这个月 本月 账期 "
        "为什么 为啥 咋 怎么 哪些 哪个 哪类 哪种 哪一类 哪里 几笔 几分 多少 什么 原因 哪儿 主要 最高 最多 最常见 如何 "
        "情况 看看 帮忙 查询 帮我 想知道 请问 解释 分析 一下 说说 告诉 具体 到底 怎么回事 "
        "扣罚 处罚 被扣 扣掉 扣分 罚分 扣了 减分 得分 信誉分 分数 分值 罚了 失分 "
        "稽核 社会渠道 自有渠道 自有人员 社会 自有 违规 事项 三类 场景 高频 分布 汇总 合计 统计 类别 分类 类型 "
        "证据 依据 文件 号码 明细 记录 问题 申诉 异议 复核 退回 撤销 返还 调整 结果 相比 "
        "流失网内循环 降套网内循环 新入网销户 新入网降套 先升后降 流失 销户 降套 "
        "我 的 是 了 呢 有 和 在 被 吗 啊 呀 请 给 看 查 下 为 会 要 从 来 都 各 共 总 一共 分 扣 笔 户 月 还 剩 能 原因 按 各类 "
        "这么 多 到 哪 一 共 累计 导致 造成 对应 那 笔 业务 哪几项 哪几笔 项 出示 提供 说明 相关 因为 啥 清楚 原始 分别 次数 占比 排第 几 怎么样 "
        "这 个 因 事 多少分 到底 哪些地方 清单 详情 具体原因 上个月 具体是 说 讲 能不能 帮 算 算的 对吗 发生 产生 第 条 号 "
        "这里面 这当中 这些 其中 刚才 上一问 上面 这几笔 里 那些 逐笔").split()
    rest = re.sub("|".join(sorted(vocabulary,key=len,reverse=True)), "", q)
    if re.search(r"[\w]", re.sub(r"[\d_]","",rest)):
        deny()
    month = re.search(r"(\d{1,2})月", q)
    if month and int(month[1])!=int(g.period[-2:]):
        abort(400,"请先切换到要查询的账期。")
    if "上个月" in q:
        abort(400,"请先切换到要查询的账期。")

@app.post("/api/b/<int:bid>/ask")
def ask(bid):
    require("manager", "employee")
    obj = fields("question", "rid", "context")
    if "context" in obj:
        require("employee")
    question = clean(message(obj,"question"))
    check_question(question)
    identity = [bid, g.period, g.role, g.person]
    follow_up = g.role == "employee" and bool(FOLLOW_UP.search(question)) and (
        bool(obj.get("context")) or not ("rid" in obj or "#" in question)
    )
    previous_ids = set()
    if follow_up:
        token = obj.get("context")
        if not isinstance(token, str) or not token or len(token) > 16000:
            abort(400, "请先查询本期扣分，再追问其中的记录。")
        try:
            context_identity, previous = app.question_signer.loads(token)
        except BadSignature:
            abort(400, "追问范围已失效，请重新查询本期扣分。")
        if context_identity != identity:
            abort(400, "身份或账期已变更，请重新查询后追问。")
        previous_ids = set(previous)

    reference = re.search(r"#\s*(\d+)",question)
    requested_total = None
    if reference or "rid" in obj:
        require("employee")
        rid = int(reference[1]) if reference else obj["rid"]
        if type(rid) is not int:
            abort(400)
        row = record(rid)
        if row["period"] != g.period:
            deny()
        rows = [row]
    else:
        rows = scoped()
        amount = re.search(r"(\d+(?:\.\d+)?)\s*分", question)
        if amount and g.role == "employee" and not follow_up:
            value = float(amount[1])
            total = aggregate(rows)["total"]
            if value == total or any(word in question for word in ("一共", "合计", "总共", "共扣")):
                requested_total = value
            else:
                matching = [r for r in rows if r["points"] == value]
                if matching:
                    rows = matching
    if follow_up:
        rows = [r for r in rows if r["id"] in previous_ids and r["effective"] > 0]
    elif requested_total is not None:
        rows = [r for r in rows if r["effective"] > 0]

    answer = explain(rows, g.role == "employee", question, follow_up=follow_up, requested_total=requested_total)
    if g.role == "employee":
        answer["context"] = app.question_signer.dumps([identity, answer["evidence"]])
        answer["follow_up"] = follow_up
        matched = set(answer["evidence"])
        answer["links"] = [{k:r[k] for k in ("id","item","points","effective")}
                           for r in rows if r["id"] in matched]
    return answer

@app.post("/api/b/<int:bid>/records/<int:rid>/submit")
def submit(bid,rid):
    require("employee")
    row = record(rid)
    obj = fields("kind","reason")
    if obj.get("kind") not in ("appeal","confirm"):
        abort(400)
    if row["action"]:
        abort(409,"该记录已核对或已提交异议。")
    reason = message(obj,"reason") if obj["kind"]=="appeal" else None
    g.db.execute("INSERT INTO actions(batch,rid,reason,submitted) VALUES(?,?,?,?)",(bid,rid,reason,now()))
    finish("提交异议" if reason else "确认核对无误", bid, rid)
    return {"ok":True}

@app.get("/api/b/<int:bid>/records/<int:rid>/summary")
def summary(bid,rid):
    require("admin")
    row = record(rid)
    if not row["action"] or not row["action"]["reason"]:
        abort(404)
    return review_advice(row,row["action"]["reason"])

@app.post("/api/b/<int:bid>/records/<int:rid>/resolve")
def resolve(bid,rid):
    require("admin")
    row = record(rid)
    if row["status"] == PENDING:
        abort(409, "责任归属待核，请先核实源表并更新数据。")
    obj = fields("decision","opinion")
    opinion = message(obj,"opinion")
    if obj.get("decision") not in ("cancel","keep"):
        abort(400,"请选择处理方式。")
    refund = row["points"] if obj["decision"]=="cancel" else 0
    changed = g.db.execute("""UPDATE actions SET published=?,refund=?,opinion=?
        WHERE batch=? AND rid=? AND reason IS NOT NULL AND published IS NULL""",
        (now(),refund,opinion,bid,rid)).rowcount
    if not changed:
        abort(409,"该笔没有待处理的申诉，不能重复发布。")
    finish("发布复核结果", bid, rid, "撤销扣罚" if obj["decision"]=="cancel" else "维持扣罚")
    return {"refund":refund}

if __name__ == "__main__":
    import sys
    import webbrowser
    from urllib.request import urlopen
    from waitress import create_server
    launch = "--open" in sys.argv
    address = "http://127.0.0.1:8032/"
    if launch:
        try:
            with urlopen(address+"static/app.js",timeout=2) as res:
                if b"X-Demo-Session" in res.read():
                    webbrowser.open(address)
                    sys.exit(0)
        except OSError:
            pass
    (BASE/"data").mkdir(exist_ok=True)
    init()
    local = create_server(app,host="127.0.0.1",port=8032,threads=6,max_request_body_size=21*1024**2)
    if launch:
        webbrowser.open(address)
    local.run()


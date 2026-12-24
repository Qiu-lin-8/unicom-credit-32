"""Per-detail review. Call submit/resolve/carry under the enclosing batch write lock."""
import json
import secrets
from collections import defaultdict
from decimal import Decimal

from flask import abort, g


def total(items):
    if not items or any(item["points"] is None for item in items):
        return None
    return float(sum(Decimal(str(item["points"])) for item in items))


def grouped(batch, rid=None):
    result = defaultdict(list)
    if not batch or not g.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='line_appeals'").fetchone():
        return result
    query = "SELECT * FROM line_appeals WHERE batch=?"
    params = [batch]
    if rid is not None:
        query += " AND rid=?"
        params.append(rid)
    for record in g.db.execute(query+" ORDER BY submitted DESC,rowid DESC", params):
        case = dict(record)
        case["items"] = json.loads(case["items"])
        case["amount"] = total(case["items"])
        result[case["rid"]].append(case)
    return result


def carry(previous, bid, matches, rows):
    count = 0
    for old_rid, cases in grouped(previous).items():
        rid = matches.get(old_rid)
        if not rid:
            continue
        available = {r["id"]:r for r in rows[rid-1].get("lines",[])}
        for case in cases:
            if not all(available.get(item["id"]) == item for item in case["items"]):
                continue
            g.db.execute("""INSERT INTO line_appeals(batch,rid,caseId,items,reason,submitted,opinion,refund,published)
                            SELECT ?,?,caseId,items,reason,submitted,opinion,refund,published
                            FROM line_appeals WHERE batch=? AND rid=? AND caseId=?""",
                         (bid,rid,previous,old_rid,case["caseId"]))
            count += 1
    return count


def describe(case):
    items = "、".join(f"表{v['sheetNo']}第{v['row']}行 {v['phone']}" for v in case["items"])
    amount = case["amount"]
    return f"申请 {case['caseId']} · {items} · " + ("分值待核" if amount is None else f"涉及 {amount:g} 分")


def submit(row, ids, reason, stamp, deny):
    if not isinstance(ids,list) or not ids or not all(isinstance(v,str) for v in ids) or len(set(ids)) != len(ids):
        abort(400,"请勾选一条或多条明细，同一条不能重复选择。")
    selected = set(ids)
    items = [v for v in row["lines"] if v["id"] in selected]
    if row["status"] != "已对账" or len(items) != len(ids):
        deny()
    if any(v["id"] in selected for case in row["cases"] for v in case["items"]):
        abort(409,"所选明细中已有申请或正式结果，请刷新后重新选择。")
    # Create only on the first valid submission. Opening the legacy demo is read-only.
    g.db.execute("""CREATE TABLE IF NOT EXISTS line_appeals(
        batch INTEGER NOT NULL, rid INTEGER NOT NULL, caseId TEXT NOT NULL,
        items TEXT NOT NULL, reason TEXT NOT NULL, submitted TEXT NOT NULL,
        opinion TEXT, refund REAL, published TEXT, PRIMARY KEY(batch,caseId))""")
    case_id = secrets.token_hex(6)
    g.db.execute("""INSERT INTO line_appeals(batch,rid,caseId,items,reason,submitted) VALUES(?,?,?,?,?,?)""",
                 (g.active,row["id"],case_id,json.dumps(items,ensure_ascii=False),reason,stamp))
    return dict(caseId=case_id,items=items,amount=total(items))


def get_case(row, case_id):
    case = next((c for c in row["cases"] if c["caseId"] == case_id), None)
    if not case:
        abort(409,"申请与当前扣罚记录不匹配，请刷新后核对。")
    return case


def resolve(row, case_id, decision, opinion, stamp):
    case = get_case(row,case_id)
    if case["published"]:
        abort(409,"这份申请已发布，不能重复处理。")
    if case["amount"] is None:
        abort(409,"缺少可核实的单户分值，保留待核，未改分。")
    refund = case["amount"] if decision=="cancel" else 0
    if Decimal(str(refund)) > Decimal(str(row["effective"])):
        abort(409,"申请金额超过剩余扣分，请核对原表。")
    changed = g.db.execute("""UPDATE line_appeals SET opinion=?,refund=?,published=?
                              WHERE batch=? AND rid=? AND caseId=? AND published IS NULL""",
                           (opinion,refund,stamp,g.active,row["id"],case_id)).rowcount
    if changed != 1:
        abort(409,"申请状态已变化，请刷新。")
    return case, refund

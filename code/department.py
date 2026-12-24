"""Read-only department directory and a restricted projection of reviewed deductions."""
from collections import defaultdict

from flask import abort

from assistant_ai import aggregate
from importer import EMPLOYEE_CATEGORIES, label, person_ids


def roster(dept, sources, allowed):
    # Use the same batch identities as the importer. A past deduction in the
    # department does not grant access to a person's other department or rank.
    ids = person_ids(sources)
    rank = {ids[r["hr"]]:r for s in sources.get("历史排名",[]) for r in s["data"] if r["dept"]==dept}
    summary = [r for s in sources.get("扣罚汇总",[]) for r in s["data"]]
    by_person = defaultdict(list)
    for rid,r in allowed.items():
        src = summary[rid-1] if 0 < rid <= len(summary) else None
        if (not src or not src["hr"] or ids[src["hr"]]!=r["person"] or r["dept"]!=dept or
            any(src[k]!=r[k] for k in ("dept","period","category","item","sheet","row","points","units"))):
            abort(409,"人员或扣罚来源无法核对，请联系稽核。")
        by_person[r["person"]].append(r)
    members = {}
    for pid in rank.keys() | by_person.keys():
        rows = by_person[pid]
        profile = rank.get(pid,{})
        names = [profile.get("roster_name")] + [r.get("export",{}).get("name") for r in rows]
        known = {label(name):name for name in names if name}
        conflict = len(known)>1 or any(r.get("export",{}).get("conflict") for r in rows)
        name = None if conflict else next(iter(known.values()),None)
        teams = {r["team"] for r in rows if r.get("team")}
        if not teams and profile.get("team"):
            teams.add(profile["team"])
        source = ("排名表及扣罚汇总" if rows else "仅排名表") if profile else "仅本部扣罚汇总"
        members[pid] = dict(person=pid,name=name,hint="姓名待核" if conflict else "姓名未提供",
                            teams=sorted(teams),source=source)
    return members


def summary(rows):
    stats = aggregate(rows)
    by_kind = {group["category"]:group for group in stats["groups"]}
    entries = [dict(by_kind[kind],key=k,label=title) for k,(kind,title) in EMPLOYEE_CATEGORIES.items()]
    original = round(sum(r["points"] for r in rows), 5)
    return dict(total=stats["total"],count=stats["count"],groups=entries,
                original=original, refund=round(original-stats["total"], 5))


def directory(members, allowed, rows, query):
    grouped = defaultdict(list)
    for row in rows:
        grouped[allowed[row["id"]]["person"]].append(row)
    people = []
    for pid,member in members.items():
        if query and (not member["name"] or label(query) not in label(member["name"])):
            continue
        part = grouped.get(pid,[])
        items = list(dict.fromkeys(r["item"] for r in part))
        people.append(dict(member,items=items,records=len(part),**summary(part)))
    people.sort(key=lambda p:(-p["total"],-p["records"],p["person"]))
    return dict(people=people,headcount=len(members),withRecords=len(grouped),
                scenes=aggregate(rows)["scenes"],**summary(rows))


def evidence(r, raw, notice):
    meta = raw.get("export",{})
    result = {k:r[k] for k in ("id","period","item","category","dept","units","status","sheet","row",
                                "points","effective","file","evidence")}
    result.update(returned=round(r["points"]-r["effective"],5),team=raw.get("team"),
                  company=meta.get("company"),originalCategory=meta.get("category"),
                  phoneField=r.get("phoneField"),unit=raw.get("unit"))
    result["notice"] = ("通用版已上传" if notice["shared"] else "单笔原件已上传") if notice else "未上传"
    result["uploaded"] = notice["uploaded"] if notice else None
    action = r["action"]
    result["reviews"] = []
    if action:
        result["reviews"].append(dict(status=("已确认" if not action["reason"] else
            "复核中" if not action["published"] else "已撤销" if action["refund"] else "维持扣罚"),
            refund=action["refund"] if action["published"] else None))
    statuses = {}
    for case in r["cases"]:
        status = ("分值待核" if case["amount"] is None else "复核中") if not case["published"] else (
                  "已撤销" if case["refund"] else "维持扣罚")
        result["reviews"].append(dict(status=status,count=len(case["items"]),
                                     refund=case["refund"] if case["published"] else None))
        statuses.update({item["id"]:status for item in case["items"]})
    result["lines"] = []
    for line in r["lines"]:
        detail = raw.get("line_export",{}).get(line["id"],{})
        entry = {k:line[k] for k in ("row","sheetNo","phone","points","units")}
        entry.update({k:detail.get(k) for k in ("sheet","business","channel","channelType","factor")})
        entry["status"] = statuses.get(line["id"],result["reviews"][0]["status"] if action else "待核对")
        entry["effective"] = 0 if line["points"] is not None and entry["status"]=="已撤销" else line["points"]
        result["lines"].append(entry)
    return result

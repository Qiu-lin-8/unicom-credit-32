"""Only typed aggregates and constants cross the local process boundary."""
import json
import os
import re
import urllib.request
from collections import Counter
from importer import AUDIT, OWN, SOCIAL, SCHEMAS, OWN_KEYS

CATEGORIES = (AUDIT, SOCIAL, OWN)
PROMPTS = {
    "映射": "只根据标准字段简要建议表类型、责任人字段和匹配要点。不要声称检查过数据。",
    "复核": "根据扣罚类别、异议类型、分值和证据数，简述应复核的材料。不要裁决或假设事实。",
}

def assist(task, facts, fallback):
    key = os.getenv("DEEPSEEK_API_KEY")
    if key:
        try:
            body = {"model": os.getenv("DEEPSEEK_MODEL") or "deepseek-flash",
                    "stream": False, "max_tokens": 350, "thinking": {"type": "disabled"},
                    "messages": [{"role": "system", "content": PROMPTS[task] + "中文纯文本，100字以内。"},
                                 {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}]}
            req = urllib.request.Request("https://api.deepseek.com/chat/completions",
                  json.dumps(body).encode(), {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as res:
                answer = json.load(res)["choices"][0]["message"]["content"].strip()
            if answer and len(answer) <= 350 and not re.search(r"\d{7}|https?://", answer):
                return {"source": "DeepSeek", "text": answer}
        except Exception:
            # Never log request headers, prompts or provider error bodies.
            pass
    return {"source": "本地规则", "text": fallback}

def mapping_advice():
    standard = {k: list(v) for k, v in SCHEMAS.items()}
    standard.update(OWN_KEYS)
    return assist("映射", standard, "社会渠道按经理 HR、场景和渠道匹配。自有人员按场景选责任人，先升后降看升档发展人，新入网销户看系统编码。请核对下表再发布。")

def review_advice(row, reason):
    topic = next((k for k in ("重复", "归属", "户数", "号码", "分值", "文件") if k in reason), "其他")
    material = "原处罚通报和责任认定条款" if row["category"] == AUDIT else "责任人归属、原始明细及折算规则"
    facts = {"类别": row["category"], "原扣分": row["points"], "异议类型": topic,
             "已对账号码数": len(row["evidence"]), "有文件依据": bool(row["file"] and row["category"] == AUDIT)}
    return assist("复核", facts, f"员工对该笔扣罚提出异议（{topic}）。请比对{material}，核实是否应维持原扣分。")

def aggregate(rows):
    groups = []
    for kind in CATEGORIES:
        part = [r for r in rows if r["category"] == kind and r["effective"] > 0]
        groups.append({"category": kind, "count": len(part), "points": round(sum(r["effective"] for r in part), 5)})
    scenes = Counter(r["item"] for r in rows if r["effective"] > 0)
    return {"groups": groups, "scenes": scenes.most_common(6),
            "total": round(sum(g["points"] for g in groups), 5), "count": sum(g["count"] for g in groups)}

def explain(rows, is_staff, question, *, follow_up=False, requested_total=None):
    kind = next((c for c in CATEGORIES if c[:2] in question), None)
    scene = next((s for s in OWN_KEYS if s in question), None)
    if scene is None:
        scene = next((s for s in ("降套", "销户", "流失") if s in question), None)
    part = [r for r in rows if (not kind or r["category"] == kind) and (not scene or scene in r["item"])]
    stats = aggregate(part)
    active = [r for r in part if r["effective"] > 0]
    scope = "你" if is_staff else "本部门"
    scope = "上一问的结果里" if follow_up else f"{scope}在所选账期内"
    result = f"{scope}，" + (scene or kind or "") + f"有效扣罚共 {stats['count']} 笔，扣 {stats['total']:g} 分。"
    major = max(stats["groups"], key=lambda g: g["points"])
    if active:
        result += f"扣分最多的是{major['category']}（{major['points']} 分）。"
        name, count = stats["scenes"][0]
        result += f"最常见的是「{name}」，共 {count} 笔。"
        if not is_staff:
            result += "分类明细为" + "、".join(f"{v['category']} {v['count']} 笔、{v['points']} 分" for v in stats["groups"]) + "。"
    if is_staff and part:
        result += f"其中 {sum(r['status']=='已对账' for r in active)} 笔有效扣罚已匹配号码明细。"
        if len(part) > len(active):
            result += f"已撤销的 {len(part)-len(active)} 笔不计入扣分。"
        if len(part) == 1 and not follow_up and requested_total is None:
            r = part[0]
            result = (f"第 {r['row']} 行「{r['item']}」属于{r['category']}，涉及 {r['units']} 户，"
                      f"原扣 {r['points']} 分。")
            if r["status"] == "已对账":
                result += "户数" + ("和折算分值" if r["category"] == SOCIAL else "") + "已核对，可点击下方依据查看脱敏号码。"
            elif r["category"] == AUDIT:
                result += "请点击下方依据核对处罚文件。"
            else:
                result += "当前仅有汇总，暂无可展示的已核验明细。"
            if r["action"] and r["action"]["published"]:
                result += "正式复核后" + ("已撤销本笔扣罚。" if r["action"]["refund"] else "维持原扣罚。")
            if r.get("cases"):
                result += f"按明细已正式返还 {r['points']-r['effective']:g} 分，本笔当前扣 {r['effective']:g} 分。"
                if any(not case["published"] for case in r["cases"]):
                    result += "尚未发布的明细申请不改变扣分。"
    if requested_total is not None and stats["total"] != requested_total:
        result = f"按当前记录核算，合计为 {stats['total']:g} 分。" + result
    return {"source": "本地规则", "text": result, "basis": result,
            "evidence": [r["id"] for r in part] if is_staff else []}

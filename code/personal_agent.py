"""Read-only self-service queries shared by the employee UI and DingTalk.

Only operate on rows already authorised by the caller. No network or arbitrary SQL.
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from collections import defaultdict

from importer import EMPLOYEE_CATEGORIES, OWN_KEYS, AUDIT

FOLLOW = re.compile(r"其中|这里面|这当中|这些|刚才|上一问|上面|这几笔|这笔|这条|这一笔|那笔|那条|它的|这次的")
BLOCK = re.compile(r"别人|其他人|张三|李四|王五|同事|领导|公司|组织|部门|团队|全体|排名|他|她|姓名|谁|名单|编码|工号|手机号|电话|号码清单|(?:\d[\s-]*){7,}|[a-z]",re.I)
SCENES = (*OWN_KEYS,"新入网","降套","销户","流失","业务受理差错")
LABELS = {kind: title for kind,title in EMPLOYEE_CATEGORIES.values()}

class Clarify(ValueError):
    pass

def total(rows, field):
    return round(float(sum(Decimal(str(r[field])) for r in rows)),5)

def ledger(rows):
    raw, net = total(rows,"points"), total(rows,"effective")
    return dict(original=raw, effective=net, refund=round(raw-net,5),
                count=sum(r["effective"]>0 for r in rows))

def series(rows):
    buckets=defaultdict(list)
    for r in rows:
        buckets[r["period"]].append(r)
    return [dict(month=m, **ledger(buckets[m])) for m in sorted(buckets)]

def month_name(m):
    return f"{m[:4]}年{int(m[4:])}月"

def date_filter(q, months):
    values=[]
    if re.search("最近一期|最近一个月|最新账期|最近一个账期|最新一期",q):
        values=[months[-1]] if months else []
    elif re.search("这个月|上个月|上月|本月|当月",q):
        today=date.today()
        if "上个月" in q or "上月" in q:
            today=today.replace(day=1)-timedelta(days=1)
        values=[today.strftime("%Y%m")]
    for year,m in re.findall(r"(?:(\d{4})年)?(\d{1,2})月",q):
        if not 1<=int(m)<=12:
            raise Clarify("请填写 1 到 12 月之间的月份。")
        suffix=m.zfill(2)
        matches=[p for p in months if p.endswith(suffix) and (not year or p[:4]==year)]
        if len(matches)>1:
            raise Clarify("有多个年份包含该月份，请同时写出年份。")
        if not matches:
            raise Clarify("当前范围没有该月记录。请核对年份和所选账期。")
        values.extend(matches)
    if values and not set(values)<=set(months):
        raise Clarify("当前范围没有该月记录，可以问“最近一个账期扣了多少分”。")
    if len(values)==2 and re.search("至|到|[-~]",q):
        if values[0]>values[1]:
            raise Clarify("请先写起始月份，再写结束月份。")
        return [m for m in months if values[0]<=m<=values[1]]
    return sorted(set(values)) or months

def allocations(record):
    # Read verified values only; never split a summary evenly across subscribers.
    lines=record.get("lines",[])
    if record["status"]!="已对账" or not lines:
        return ""
    if any(line.get("points") is None for line in lines) or total(lines,"points")!=record["points"]:
        return "原表不足以逐户核算，请按汇总核对。"
    removed={item["id"] for case in record["cases"] if case["published"] and case["refund"]
             for item in case["items"]}
    kept=[line for line in lines if line["id"] not in removed and record["effective"]!=0]
    if total(kept,"points")!=record["effective"]:
        return "逐户合计和有效分值不一致，请联系稽核核实。"
    if len(lines)>5:
        return f"已核对 {len(lines)} 条明细，逐户合计与原扣相符。"
    return "逐户原扣为"+"、".join(f'{line["points"]:g} 分'+("（已撤销）" if line not in kept else "")
                              for line in lines)+"。"

def query(rows, text, previous=None, detail=None):
    """Choose a scope, resolve a record or category, reconcile then cite its sources."""
    q=re.sub(r"\s+","",text)
    if not q or len(text)>500 or BLOCK.search(q):
        raise PermissionError("仅能查询本人的扣分、复核与依据。")
    numerals="一 二 三 四 五 六 七 八 九 十 十一 十二".split()
    q=re.sub(r"(十二|十一|[一二三四五六七八九十])月",lambda m:str(numerals.index(m[1])+1)+"月",q)
    follow=bool(FOLLOW.search(q))
    if follow:
        if previous is None:
            raise Clarify("请先查询自己的扣分，再追问其中的记录。")
        ids=set(previous)
        rows=[r for r in rows if r["id"] in ids]
    if not re.search(r"扣|返|退|撤销|复核|申诉|异议|罚|号码|条款|制度|政策|依据|明细|证据|来源|失分|记录|折算|哪.*分|降套|销户|先升后降|流失|几户|哪些|最[多高]|趋势|#[0-9]",q):
        raise Clarify("我可以查扣分、依据和复核结果。试试“哪笔扣得最多？”")
    if re.search("姓名|代查|某人|小组|组员|其他|全员|同学|隔壁|老板|上级",q):
        raise PermissionError("仅能查询本人的扣分、复核与依据。")
    months=date_filter(q,sorted({r["period"] for r in rows}))
    rows=[r for r in rows if r["period"] in months]
    prefix=month_name(months[0]) if len(months)==1 else ("上一问的记录中" if follow else "所查账期内")
    kinds=[key for key,label in LABELS.items() if label[:2] in q]
    scene=next((key for key in SCENES if key in q),None)
    if kinds:
        rows=[r for r in rows if r["category"] in kinds]
    if scene:
        rows=[r for r in rows if scene in r["item"]]
    reference=re.search(r"#(\d+)",q)
    amount=re.search(r"(\d+(?:\.\d+)?)分",q)
    refund=bool(re.search("返|退|撤销|追回",q))
    review=bool(re.search("复核|申诉|异议",q))
    guide=bool(re.search("怎么|如何|能否|可以|能不能",q) and (review or '撤销' in q))
    if reference:
        rows=[r for r in rows if r["id"]==int(reference[1])]
    elif amount and not re.search("合计|一共|总共|共扣|累计",q):
        value=float(amount[1])
        match=[r for r in rows if value in (r["points"],r["effective"]) or
               (refund and round(r["points"]-r["effective"],5)==value)]
        if match:
            rows=match
        elif value!=total(rows,"effective"):
            raise Clarify("本人所选范围没有匹配该分值的记录。可先问“我为什么被扣分？”")
    if refund and not guide and not reference and not amount and not follow:
        rows=[r for r in rows if r["effective"]<r["points"]]
    elif review and not guide and not reference and not amount and not follow:
        rows=[r for r in rows if r["cases"] or (r["action"] and r["action"]["reason"])]
    if re.search(r"最大|最高|最多|最重",q) and not re.search("哪类|哪一类|哪种|类别|哪种渠道",q) and rows:
        peak=max(r["effective"] for r in rows)
        rows=[r for r in rows if r["effective"]==peak and peak>0]
    if re.search(r"复核中|待复核|还在处理",q):
        rows=[r for r in rows if any(not a["published"] for a in r["cases"]) or
              (r["action"] and r["action"]["reason"] and not r["action"]["published"])]
    rows=sorted(rows,key=lambda r:-r["effective"])
    stats=ledger(rows)
    groups=defaultdict(list)
    for r in rows:
        groups[LABELS[r["category"]]].append(r)
    parts=sorted([(k,total(v,"effective")) for k,v in groups.items()],key=lambda pair:-pair[1])
    if not rows:
        what="已发布的返分" if refund else "申诉复核" if review else "匹配的扣分"
        answer=f"{prefix}没有{what}记录。"
    elif len(rows)==1:
        r=rows[0]
        answer=(f'{month_name(r["period"])}「{r["item"]}」属于{LABELS[r["category"]]}，涉及 {r["units"]} 户。'
                f'原扣 {r["points"]:g} 分，正式返还 {stats["refund"]:g} 分，当前扣 {r["effective"]:g} 分。'
                f'依据为扣罚汇总第 {r["row"]} 行。')
        if r["category"]==AUDIT:
            answer+="稽核处罚以通报为准。"
        elif detail and r["status"]=="已对账":
            answer+=allocations(detail(r["id"]))
        elif r["status"]!="已对账":
            answer+="目前没有已核验的逐户明细。"
    else:
        answer=f'{prefix}共 {stats["count"]} 笔有效扣罚，合计扣 {stats["effective"]:g} 分，已返还 {stats["refund"]:g} 分。'
        if parts and stats["effective"]:
            answer+="按类别看，"+"、".join(f"{k} {v:g} 分" for k,v in parts)+"。"
        if re.search("哪里|为什么|哪儿|原因|哪些|明细|哪几笔|哪些地方|怎么扣",q) and stats["effective"]:
            top=rows[0]
            answer+=f'其中{month_name(top["period"])}「{top["item"]}」扣 {top["effective"]:g} 分。'
        if "趋势" in q or "每月" in q:
            answer+="分月合计为"+"、".join(month_name(v["month"])+f' {v["effective"]:g} 分' for v in series(rows))+"。"
    pending=sum(any(not a["published"] for a in r["cases"]) or
                bool(r["action"] and r["action"]["reason"] and not r["action"]["published"]) for r in rows)
    if pending:
        answer+=f"仍有 {pending} 笔复核未发布，暂不调整扣分。"
    elif review and rows and not guide:
        answer+="复核结果已发布。" if any(r["cases"] or (r["action"] and r["action"]["reason"]) for r in rows) else "暂无申诉记录。"
    if guide:
        answer+="请在员工页打开对应扣罚依据，按可选号码申请撤销，或在未处理的整笔记录上提出异议。"
    if re.search("条款|制度|政策",q):
        answer+="当前只能核对原表，无法确认具体制度条款。"
    keys=("id","item","period","points","effective","row","units")
    return dict(text=answer,source="本地核验",stats=stats,follow_up=follow,
                evidence=[r["id"] for r in rows],
                links=[{k:r[k] for k in keys} for r in rows])


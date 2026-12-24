"""Build a download from the same authorized, masked records as the employee panel."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from importer import AUDIT, SOCIAL, label

RECORDS = (
    ("账期",12), ("记录号",11), ("姓名",16), ("扣罚类别",15), ("违规事项",32), ("部门",18),
    ("涉及户数",13), ("原扣分",12), ("正式返还",13), ("有效扣分",13),
    ("处理状态",18), ("对账状态",22), ("扣罚文件名称",54), ("汇总工作表",22), ("汇总行号",13),
    ("姓名来源",34), ("单位全称",36), ("队伍类型",22), ("统计用队伍名称",24),
    ("违规大类备注",38), ("渠道系数",14),
)
PHONES = (
    ("账期",12), ("记录号",11), ("姓名",16), ("扣罚类别",15), ("违规事项",32),
    ("号码字段",22), ("脱敏号码",17), ("号码对应姓名",18), ("号码姓名来源",32),
    ("负责人姓名",17), ("负责人来源",32), ("关联角色",36), ("关联人员姓名",18),
    ("名单制客户经理",20), ("明细单位或部门",26), ("单位或部门来源",34),
    ("明细表序号",15), ("明细行号",13), ("涉及户数",13),
    ("原扣分",12), ("正式返还",13), ("有效扣分",13), ("处理状态",18), ("分值依据",24),
    ("姓名来源",40), ("部门",18), ("统计用队伍名称",24), ("明细工作表",46),
    ("业务类型字段",22), ("业务类型",24), ("渠道字段",32), ("渠道名称",40),
    ("渠道类型",22), ("岗位名称",20), ("折算系数",14),
)
SCORES = {"原扣分","正式返还","有效扣分"}
BODY = Font(name="微软雅黑",size=10,color="233B50")
EMPHASIS = Font(name="微软雅黑",size=10,color="233B50",bold=True)
STRIPE = PatternFill("solid",fgColor="F0F6FA")
WRAPPED = Alignment(vertical="center",wrap_text=True)
NORMAL = Alignment(vertical="center")


def status(action):
    if not action:
        return "待核对"
    if not action["reason"]:
        return "已确认"
    if not action["published"]:
        return "分值待核" if action.get("amount",0) is None else "复核中"
    return "已撤销" if action["refund"] else "维持扣罚"


def record_status(r):
    if not r["cases"]:
        return status(r["action"])
    pending = [c for c in r["cases"] if not c["published"]]
    if pending:
        return "明细分值待核" if any(c["amount"] is None for c in pending) else "明细复核中"
    if r["effective"] == 0:
        return "已撤销"
    return "部分已撤销" if r["effective"] < r["points"] else "明细已复核"


def owner_name(meta, detail=None):
    if meta.get("conflict"):
        return None,"同账期姓名待核"
    name = meta.get("name")
    if detail and detail.get("name"):
        if name and label(name)!=label(detail["name"]):
            return name,"扣罚汇总（明细姓名不一致）"
        if not name and detail["nameField"]=="网内循环号码发展人名称":
            return None,"发展人与责任人关系待核"
        return detail["name"],"明细 · "+detail["nameField"]
    return (name,"扣罚汇总 · 姓名") if name else (None,"缺少可核实姓名")


def linked_columns(detail, name):
    # An assessed employee, a subscriber and a supervisor can be three distinct people.
    related = detail.get("name")
    if not name or label(related) != label(name):
        related = None
    relation = detail.get("relation") if related else None
    supervisor = detail.get("supervisor")
    source = detail.get("supervisorSource","明细来源待核")
    if source == "原表未提供" and relation in ("单元负责人","部门负责人","负责人"):
        supervisor,source = related,"角色 · "+relation
    return (detail.get("customer"),detail.get("customerSource","明细来源待核"),
            supervisor,source,relation,related if relation else None,detail.get("accountManager"),
            detail.get("org"),detail.get("orgField"))


def phone_rows(record, common):
    if record["category"] == AUDIT or record["status"] != "已对账":
        return
    field = record.get("phoneField")
    cases = {item["id"]:case for case in record["cases"] for item in case["items"]}
    meta = record["export"]
    if not record["lines"]:
        # A legacy batch may contain verified suffixes without a recoverable source row.
        name,source = owner_name(meta)
        for phone in record["evidence"]:
            yield (*common(name),field,phone,*linked_columns({},name),None,None,None,None,None,None,"明细行待核","待核",
                   source,record["dept"],meta.get("statTeam"),None,None,None,None,None,None,None,None)
        return
    for line in record["lines"]:
        action = record["action"] or cases.get(line["id"])
        points = line["points"]
        cancelled = action and action["published"] and action["refund"]
        returned = None if points is None else points if cancelled else 0
        current = None if points is None else 0 if cancelled else points
        basis = "信誉分值" if record["category"]==SOCIAL else "扣分分值（/分）"
        detail = record["line_export"].get(line["id"],{})
        name,source = owner_name(meta,detail)
        yield (*common(name),field,line["phone"],*linked_columns(detail,name),line["sheetNo"],line["row"],line["units"],
               points,returned,current,status(action),basis if points is not None else "待核",
               source,record["dept"],meta.get("statTeam"),detail.get("sheet"),
               detail.get("businessField"),detail.get("business"),detail.get("channelField"),
               detail.get("channel"),detail.get("channelType"),
               detail.get("role") if name and label(detail.get("name"))==label(name) else None,detail.get("factor"))


def prepare_sheet(book, title, scope, columns, note):
    ws = book.create_sheet(title)
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A5"
    ws["A2"] = f"{title}    {scope}"
    ws["A2"].font = Font(name="微软雅黑",size=14,bold=True,color="233B50")
    ws.row_dimensions[2].height = 26
    ws["A3"] = note
    ws["A3"].font = Font(name="微软雅黑",size=10,color="435C70")
    ws.row_dimensions[3].height = 23
    for pos,(heading,width) in enumerate(columns,1):
        ws.column_dimensions[get_column_letter(pos)].width = width
        c = ws.cell(4,pos,heading)
        c.font = Font(name="微软雅黑",size=10,bold=True,color="FFFFFF")
        c.fill = PatternFill("solid",fgColor="336B87" if heading in SCORES else "233B50")
        c.alignment = Alignment(horizontal="center",vertical="center")
    ws.row_dimensions[4].height = 25
    return ws


def add_row(ws, index, columns, values):
    for pos,((heading,_),value) in enumerate(zip(columns,values,strict=True),1):
        c = ws.cell(index,pos,value)
        # Source text stays literal, including names beginning with '='.
        if isinstance(c.value,str):
            c.data_type = "s"
        c.font = EMPHASIS if heading=="有效扣分" else BODY
        c.alignment = WRAPPED if heading in ("违规事项","扣罚文件名称","单位全称","渠道名称","明细工作表","姓名来源") else NORMAL
        if index % 2 == 0:
            c.fill = STRIPE
        if heading in SCORES:
            c.number_format = "0.00###"


def make_workbook(records, labels, bid, period, scope, end_period=None):
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.creator = "信誉分管控系统"
    span = f"{period[:4]} 年 {int(period[4:])} 月"
    if end_period and end_period != period:
        span += f" 至 {end_period[:4]} 年 {int(end_period[4:])} 月"
    title = f"{span}    {scope}    批次 #{bid}"
    summary = prepare_sheet(wb,"扣罚记录",title,RECORDS,
        "每笔扣罚列一次，分值单位为分。有效扣分已扣除正式返还。稽核处罚按通报核对，无号码列。")
    phones = None
    phone_index = 5
    for index,r in enumerate(records,5):
        def common(name):
            return r["period"],r["id"],name,labels[r["category"]],r["item"]
        meta = r["export"]
        name,source = owner_name(meta)
        add_row(summary,index,RECORDS,(*common(name),r["dept"],r["units"],r["points"],
                round(r["points"]-r["effective"],5),r["effective"],record_status(r),
                r["status"],r["file"],r["sheet"],r["row"],source,meta.get("company"),
                meta.get("team"),meta.get("statTeam"),meta.get("category"),meta.get("factor")))
        for values in phone_rows(r,common):
            if phones is None:
                phones = prepare_sheet(wb,"号码明细",title,PHONES,
                    "姓名指扣罚员工。号码对应姓名与负责人分别核对，空白见来源列。按记录号关联，按明细行区分同尾号。合计以扣罚记录为准。")
            add_row(phones,phone_index,PHONES,values)
            phone_index += 1
    for ws in wb:
        ws.auto_filter.ref = f"A4:{get_column_letter(ws.max_column)}{ws.max_row}"
    result = BytesIO()
    wb.save(result)
    result.seek(0)
    return result

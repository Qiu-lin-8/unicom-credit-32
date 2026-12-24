"""Parse local assessment workbooks and reconcile a batch."""
import hashlib
import io
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

AUDIT, SOCIAL, OWN = "稽核处罚", "社会渠道违规", "自有人员违规"
PENDING = "待稽核核对"
CATEGORY_LABELS = {
    AUDIT: AUDIT, SOCIAL: SOCIAL, OWN: OWN,
    "社会渠道": SOCIAL, "自有人员": OWN,
    "社会渠道高质量发展管控(剔除后)": SOCIAL,
    "自有人员高质量发展管控(剔除后)": OWN,
}
# Each scene has one responsible role and one evidence number. Other numbers
# on the same row refer to different sides of the transaction.
OWN_KEYS = {
    "流失网内循环": ("HR人员编号", "被循环号码"),
    "降套网内循环": ("网内循环号码HR人员编号", "网内循环号码"),
    "新入网降套": ("HR人员编号", "DEVICE_NUMBER"),
    "先升后降": ("升档发展人HR人员编码", "DEVICE_NUMBER"),
    "新入网销户": ("系统编码", "号码"),
}
# Optional, local-only export fields in the order of responsible name, business type,
# channel name and channel type. Do not substitute the operator or a different developer.
DETAIL_FIELDS = {
    "社会渠道": ("对应渠道经理名字", "考核类型", "渠道名称", "渠道类型"),
    "流失网内循环": ("网内循环号码发展人名称", "网内循环类型", "发展渠道名称", "发展渠道类型"),
    "降套网内循环": ("网内循环号码发展人/渠道经理", "红线类型", "网内循环号码发展渠道名称", "网内循环号码发展渠道大类"),
    "新入网降套": ("发展人/渠道经理", "异常类型", "发展渠道名称", "发展渠道大类"),
    "先升后降": ("升档发展人/客户经理", "异常类型", "升档受理渠道", "升档受理渠道大类"),
    "新入网销户": ("姓名", "类型", "发展渠道名称", None),
}
# Only the role and organization for the assessed side of each scenario.
DETAIL_ROLES = {
    "社会渠道": ("对应渠道经理", "岗位名称", "归属部门"),
    "流失网内循环": ("网内循环号码发展人", "发展人岗位", "被循环号码收入归属部门"),
    "降套网内循环": ("网内循环号码发展人/渠道经理", "网内循环号码发展人岗位", "网内循环号码发展人部门"),
    "新入网降套": ("发展人/渠道经理", "发展人岗位", "发展人部门"),
    "先升后降": ("升档发展人/客户经理", None, "发展人归属部门"),
    "新入网销户": (None, "角色", "单位"),
}
SCHEMAS = {
    "扣罚汇总": ("账期", "HR编码", "违规事项", "违规大类备注", "总扣分", "涉及违规数量"),
    "历史排名": ("账期", "HR编码", "岗位", "截至2026年9月信誉分得分（分）", "队伍排名"),
    "社会渠道": ("业务号码", "渠道编码", "考核类型", "对应渠道经理HR编码", "信誉分值", "涉及户数"),
}

def clean(value):
    return unicodedata.normalize("NFKC", str(value)).strip() if value is not None else ""

def label(value):
    return re.sub(r"\s+", "", clean(value))

def period(value):
    match = re.fullmatch(r"(20\d{2})[-年/]?(0?[1-9]|1[0-2])月?(?:\.0)?", clean(value))
    if not match:
        raise ValueError("账期无法识别，请使用例如 202607 或 2026-07。")
    return f"{match[1]}{int(match[2]):02d}"

def number(value):
    try:
        amount = Decimal(clean(value))
    except InvalidOperation as exc:
        raise ValueError("发现无法识别的分值或户数。") from exc
    if not amount.is_finite() or abs(amount) > 1_000_000:
        raise ValueError("发现超出范围的分值或户数。")
    return amount

def integer(value):
    amount = number(value)
    if amount != int(amount) or amount < 0:
        raise ValueError("发现非整数或负数的户数。")
    return int(amount)

def masked(value):
    chars = re.sub(r"\s+", "", clean(value))
    if not chars:
        return "号码缺失"
    return "•••• " + chars[-4:] if len(chars) >= 7 else "号码已隐藏"

def read_source(payload):
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            items = archive.infolist()
            if len(items) > 500 or sum(entry.file_size for entry in items) > 128 * 1024 * 1024:
                raise ValueError("工作簿解压后体积过大。")
            for entry in items:
                if entry.filename.endswith((".xml", ".rels")):
                    xml = archive.read(entry)
                    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml or b"\x00" in xml[:128]:
                        raise ValueError("工作簿包含不支持的 XML 内容。")
        return load_workbook(io.BytesIO(payload), read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError) as exc:
        raise ValueError("文件无法读为 xlsx。") from exc

def recognize(sheet):
    body = sheet.values
    hits = []
    scenes = [name for name in OWN_KEYS if name in sheet.title]
    for row_number, row in enumerate(body, 1):
        headers = defaultdict(list)
        for i, name in enumerate(row):
            if label(name):
                headers[label(name)].append(i)
        for kind, schema in SCHEMAS.items():
            if all(label(field) in headers for field in schema):
                hits.append((kind, None))
        for scene in scenes:
            hr, phone = OWN_KEYS[scene]
            if label(hr) in headers and label(phone) in headers:
                if len(scenes) != 1:
                    raise ValueError("自有人员 Sheet 名包含多个场景，请核对后上传。")
                hits.append(("自有人员", scene))
        if hits:
            if len(hits) != 1:
                raise ValueError("存在多种可能的工作表类型，请先核对表头。")
            kind, scene = hits[0]
            return kind, scene, row_number, headers, body
        if row_number >= 12:
            break
    raise ValueError("存在无法识别的 Sheet。请核对工作表场景名和前 12 行的标准字段。")

def source_month(sheet_name, filename):
    # 流失月份、入网月及考核月账期不是本次处罚的账期。
    months = set()
    years = set()
    for title in (sheet_name, filename):
        for year, month in re.findall(r"(?<!\d)(?:(20\d{2})[年./_-]?)?(0?[1-9]|1[0-2])月", title):
            months.add(int(month))
            if year:
                years.add(year)
        for year, month in re.findall(r"(?<!\d)(20\d{2})[./_-]?(0[1-9]|1[0-2])(?!\d)", title):
            years.add(year)
            months.add(int(month))
    if len(years)>1 or len(months)>1:
        raise ValueError("明细文件名与工作表的考核年月存在冲突，请按月上传。")
    if years and months:
        return f"{years.pop()}{months.pop():02d}"


def key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def scene_name(item):
    return re.sub(r"^\d{1,2}月", "", item)


def verified_unit(value, coefficient, units, amount):
    # Use only an explicit, unadjusted rate. Never divide a group total.
    try:
        rate = number(value)
        if clean(coefficient) and number(coefficient) != 1:
            return None
    except ValueError:
        return None
    if rate < 0 and units > 0 and rate * units == amount:
        return float(-rate)


def check_month(item, batch, row_index):
    prefix = re.match(r"^(\d{1,2})月", item)
    if prefix and int(prefix[1]) != int(batch[-2:]):
        raise ValueError(f"第 {row_index} 行事项月份与考核账期不一致。")


def linked_name(value):
    """Keep already masked names. Never store an unmasked subscriber or related staff name."""
    if not value or label(value) in {"无","未知","为空","空白","未提供","未分配","未匹配","待确认","待核实","不涉及","不详","暂无","其他","非名单制"}:
        return None
    if re.fullmatch(r"[\u3400-\u9fff·*＊×某]{2,12}",value):
        if re.search(r"[*＊×某]",value):
            return value
        return value[0] + "*" * (len(value)-1)
    return None


def phone_name_columns(headers, phone_field, fields, aliases=()):
    # Never attach a generic name to one of several different numbers.
    specific = [phone_field + field for field in fields if label(phone_field + field) in headers]
    if specific:
        return specific
    generic = [field for field in fields + aliases if label(field) in headers]
    if generic and any(h != label(phone_field) and re.search(r"(?:号码|手机号|电话|DEVICE_NUMBER(?:_KD)?|PHONE|MOBILE)\d*$",h,re.I)
                       for h in headers):
        return None
    return generic


def linked_field(fields, extra):
    if fields is None:
        return None,"多号码，归属待核"
    if not fields:
        return None,"原表未提供"
    values = [extra(field) for field in fields]
    masked_name = linked_name(values[0])
    if len({label(value) for value in values}) != 1 or not masked_name:
        return None,"缺值或冲突，待核"
    return masked_name,fields[0]


def parse_sources(files):
    """Store reconciliation keys and specific export fields locally, without raw HR codes or full phones."""
    sources = {}
    for filename, payload in files:
        sheets, seen = [], set()
        workbook = read_source(payload)
        try:
            book_kinds = set()
            for sheet_no, sheet in enumerate(workbook, 1):
                kind, scene, row_number, headers, body = recognize(sheet)
                book_kinds.add(kind)
                data = []
                principal_header = {
                    "扣罚汇总": "HR编码", "历史排名": "HR编码",
                    "社会渠道": "对应渠道经理HR编码",
                }.get(kind)
                if scene:
                    principal_header, phone_field = OWN_KEYS[scene]
                mappings = [principal_header + " → 责任人 HR"]
                if kind == "社会渠道":
                    mappings += ["信誉分值 → 折算扣分", "渠道编码 → 渠道关联", "业务号码 → 号码尾号", "涉及户数 → 户数核验"]
                elif scene:
                    mappings += [phone_field + " → 号码尾号"]
                elif kind == "扣罚汇总":
                    mappings += ["违规大类备注 → 扣罚类别", "总扣分 → 扣罚分值", "涉及违规数量 → 户数", "扣罚文件名称 → 依据名称"]
                else:
                    mappings += ["截至2026年9月信誉分得分（分） → 累计得分", "队伍排名 → 岗位排名"]
                report = dict(name=sheet.title, kind=kind, row=row_number, columns=len(headers),
                              maps=mappings, filename=Path(filename).name)
                detail = kind in ("自有人员", "社会渠道")
                if detail:
                    if kind == "社会渠道":
                        phone_field = "业务号码"
                    name_col,type_col,channel_col,channel_type = DETAIL_FIELDS[scene or kind]
                    relation,job_col,dept_col = DETAIL_ROLES[scene or kind]
                    customer_cols = phone_name_columns(headers,phone_field,("机主姓名","客户姓名","用户姓名","户主姓名"),
                                                       ("号码对应姓名","手机号对应姓名"))
                    supervisor_cols = phone_name_columns(headers,phone_field,("负责人姓名","负责人"))
                    secondary = {"降套网内循环":"网内循环号码发展人名称","新入网降套":"发展人"}.get(scene)
                month_hint = source_month(sheet.title, filename) if detail else None
                for row_index, row in enumerate(body, row_number + 1):
                    if row_index > 30000:
                        raise ValueError("单个 Sheet 超过 30,000 行。")
                    if not any(value is not None for value in row):
                        continue

                    def get(field, *, optional=False):
                        indices = headers.get(label(field))
                        if not indices:
                            return None
                        value = row[indices[0]] if indices[0] < len(row) else None
                        if any(clean(row[i] if i < len(row) else None) != clean(value) for i in indices[1:]):
                            if optional:
                                return None
                            raise ValueError(f"{kind}第 {row_index} 行同名列「{field}」内容不一致，请核对。")
                        return value

                    def extra(field):
                        value = get(field, optional=True) if field else None
                        if value is None:
                            return None
                        if isinstance(value,(int,float)):
                            return value if field in ("渠道系数","折算系数") else None
                        text = str(value).strip()
                        if not text or key(clean(text)) == hr or re.search(r"\d{7,}",label(text)):
                            return None
                        return text

                    hr = clean(get(principal_header))
                    if not hr:
                        raise ValueError(f"{kind}存在缺少责任人编码的记录，请核对原表。")
                    hr = key(hr)
                    if detail:
                        explicit = get("账期") or get("MONTH_ID") or get("考核账期")
                        batch = period(explicit) if explicit else month_hint
                        if not batch:
                            raise ValueError("明细缺少考核账期，请在文件名注明年月，例如 2026年7月。")
                        if month_hint and batch != month_hint:
                            raise ValueError("明细账期与文件名或 Sheet 名称不一致，请核对考核年月。")
                        phone = get(phone_field)
                        # Never use the displayed suffix as a row identifier.
                        identity = (kind, sheet.title, sheet_no, row_index, batch, hr, clean(phone))
                        source = dict(row=row_index, sheetNo=sheet_no, phone=masked(phone),
                                      ref=key(repr(identity))[:32])
                        customer,customer_source = linked_field(customer_cols,extra)
                        supervisor,supervisor_source = linked_field(supervisor_cols,extra)
                        job = extra(job_col)
                        # Secondary developer names can differ from the assessed channel manager.
                        if secondary and label(extra(secondary)) != label(extra(name_col)):
                            job = None
                        account_manager = None
                        if scene == "新入网销户" and extra("是否名单制客户") == "是" and clean(get("名单制客户经理编码",optional=True)):
                            account_manager = linked_name(extra("名单制客户经理"))
                        source["export"] = dict(
                            sheet=None if re.search(r"\d{7,}",label(sheet.title)) else sheet.title,
                            name=extra(name_col),nameField=name_col,
                            business=extra(type_col),businessField=type_col if label(type_col) in headers else None,
                            channel=extra(channel_col),channelField=channel_col if label(channel_col) in headers else None,
                            channelType=extra(channel_type),
                            role=job,relation=relation or job,org=extra(dept_col),
                            orgField=dept_col if label(dept_col) in headers else None,
                            customer=customer,customerSource=customer_source,
                            supervisor=supervisor,supervisorSource=supervisor_source,
                            accountManager=account_manager,
                            factor=extra("折算系数") if kind=="社会渠道" else None)
                    if kind == "历史排名":
                        if hr in seen:
                            raise ValueError("历史排名出现重复人员，需确认岗位队伍。")
                        seen.add(hr)
                        data.append({"hr":hr, "score": float(number(get("截至2026年9月信誉分得分（分）"))),
                                      "baseline": clean(get("是否低于底线分值")),
                                      "rank": integer(get("队伍排名")),
                                      "team": clean(get("岗位")), "dept": clean(get("部门简称")) or "待确认部门",
                                      "roster_name": extra("人员姓名"),
                                      "period": period(get("账期"))})
                    elif kind == "扣罚汇总":
                        category = CATEGORY_LABELS.get(label(get("违规大类备注")))
                        if not category:
                            raise ValueError(f"扣罚汇总第 {row_index} 行的违规大类无法唯一识别。")
                        batch, item = period(get("账期")), clean(get("违规事项"))
                        if category != AUDIT:
                            check_month(item, batch, row_index)
                        amount = number(get("总扣分"))
                        if amount > 0:
                            raise ValueError("扣罚汇总应按原表负数扣分，请核对总扣分列。")
                        units = integer(get("涉及违规数量"))
                        unit = verified_unit(get("扣分分值（/分）"), get("渠道系数"), units, amount) if category == OWN else None
                        data.append({"hr": hr, "period": batch, "category": category, "unit": unit,
                                           "export":dict(name=extra("姓名"),company=extra("单位全称"),
                                               team=extra("队伍类型"),statTeam=extra("统计用队伍名称"),
                                               category=extra("违规大类备注"),factor=extra("渠道系数")),
                                           "item": item, "points": float(-amount),
                                           "units": units, "file": clean(get("扣罚文件名称")),
                                           "codes": [key(t.lower()) for t in re.findall("[A-Za-z0-9]+", clean(get("违规涉及事项/渠道备注")))] if category == SOCIAL else [],
                                           "dept": clean(get("部门简称")) or "待确认部门",
                                           "team": clean(get("统计用队伍名称")) or clean(get("队伍类型")),
                                           "row": row_index, "sheet": sheet.title})
                    elif kind == "社会渠道":
                        channel = clean(get("渠道编码")).lower()
                        item = clean(get("考核类型"))
                        if not channel or not item:
                            raise ValueError("社会渠道缺少渠道编码或考核类型。")
                        check_month(item, batch, row_index)
                        data.append(dict(period=batch, hr=hr, item=item, channel=key(channel),
                                         **source, units=integer(get("涉及户数")),
                                         points=str(number(get("信誉分值")))))
                    else:
                        for field in ("异常类型", "红线类型"):
                            marker = clean(get(field))
                            check_month(marker, batch, row_index)
                            if marker and scene_name(marker) != scene:
                                raise ValueError(f"自有人员第 {row_index} 行「{field}」与工作表场景不一致。")
                        data.append(dict(period=batch, hr=hr, **source))
                if not data:
                    raise ValueError(f"{kind}的工作表没有数据，未更新批次。")
                sheets.append(dict(report=report, scene=scene, data=data))
            if len(book_kinds) != 1:
                raise ValueError("一个文件中包含不同输入类型，请分开上传。")
            kind = book_kinds.pop()
            if kind in sources:
                raise ValueError(f"{kind}重复，请每种类型只选一份工作簿。")
            sources[kind] = sheets
        finally:
            workbook.close()
    return sources


KINDS = ("扣罚汇总", "历史排名", "社会渠道", "自有人员")


def combine(previous, incoming, mode):
    """Replace complete reporting periods (own staff: period and scene) without double counting."""
    sources = dict(previous)
    for kind, sheets in incoming.items():
        if mode == "replace" or kind == "历史排名":
            if mode == "append" and kind == "历史排名" and kind in previous:
                raise ValueError("历史排名是单独的快照，请选择更新或整表替换。")
            sources[kind] = sheets
            continue
        scopes = {(s["scene"], r["period"]) for s in sheets for r in s["data"]}
        kept = []
        for old in previous.get(kind, []):
            rows = [r for r in old["data"] if (old["scene"], r["period"]) not in scopes]
            if mode == "append" and len(rows) != len(old["data"]):
                raise ValueError(f"{kind}包含已有账期或场景，请核对后选择按账期更新。")
            if rows:
                kept.append(dict(old, data=rows))
        sources[kind] = kept + sheets
    if "扣罚汇总" not in sources:
        raise ValueError("请先导入扣罚汇总，或与明细一起上传。")
    return sources


def extract(files):
    sources = parse_sources(files)
    if set(sources) != set(KINDS):
        raise ValueError("请分别上传汇总、排名、社会渠道及自有人员各一份。")
    return assemble(sources)


def verified_lines(row, detail, social):
    if not all(r.get("ref") for r in detail):
        return []  # Old imports containing only suffixes cannot identify a household.
    if social:
        rates = [-Decimal(r["points"]) for r in detail]
        exact = sum(rates) == Decimal(str(row["points"])) and all(v >= 0 for v in rates)
        amounts = [float(v) if exact and r["units"] == 1 else None for r, v in zip(detail,rates)]
    else:
        amounts = [row.get("unit")] * len(detail)
    return [dict(id=r["ref"], sheetNo=r["sheetNo"], row=r["row"], phone=r["phone"],
                 points=value, units=r.get("units",1)) for r,value in zip(detail,amounts)]


def person_ids(sources):
    # The historical batch numbering is rank order followed by new HR keys in the summary.
    keys = dict.fromkeys(row["hr"] for kind in ("历史排名","扣罚汇总")
                         for sheet in sources.get(kind, []) for row in sheet["data"])
    return {hr: f"P{i:04}" for i, hr in enumerate(keys, 1)}


def assemble(sources):
    def rows(kind):
        for sheet in sources.get(kind, []):
            yield from sheet["data"]

    people = {r["hr"]: {k:v for k,v in r.items() if k not in ("hr","roster_name")} for r in rows("历史排名")}
    deductions = [dict(r) for r in rows("扣罚汇总")]
    names = defaultdict(set)
    sheet_reports = [dict(s["report"], periods=sorted({r["period"] for r in s["data"]}))
                     for kind in KINDS for s in sources.get(kind, [])]
    social, own = defaultdict(list), defaultdict(list)
    social_channel_codes = defaultdict(set)
    for r in rows("社会渠道"):
        social_channel_codes[r["period"]].add(r["channel"])
        social[r["period"], r["hr"], r["item"], r["channel"]].append(r)
    for sheet in sources.get("自有人员", []):
        for r in sheet["data"]:
            own[r["period"], r["hr"], sheet["scene"]].append(r)
    social_months = {key[0] for key in social}
    own_scopes = {(month, scene) for month, _, scene in own}
    metrics = Counter()
    joins = {}
    occurrence = Counter()
    for index, row in enumerate(deductions, 1):
        row["id"] = index
        name = row.get("export",{}).get("name")
        if name:
            names[row["period"],row["hr"]].add(label(name))
        row["evidence"] = []
        row["status"] = "文件依据"
        if row["category"] == AUDIT:
            continue
        month, hr, item = row["period"], row["hr"], row["item"]
        social_row = row["category"] == SOCIAL
        lookup = social if social_row else own
        scen = scene_name(item)
        if (social_row and month not in social_months) or (not social_row and (month, scen) not in own_scopes):
            row["status"] = "该月未导入明细"
            continue
        codes = set(row["codes"]) & social_channel_codes[month]
        channel = next(iter(codes)) if len(codes) == 1 else ""
        lookup_key = (month, hr, item, channel) if social_row else (month, hr, scen)
        row["status"] = PENDING
        joins[index] = lookup, lookup_key
        occurrence[lookup_key] += 1
    for row in deductions:
        if row["id"] not in joins:
            continue
        lookup, lookup_key = joins[row["id"]]
        detail = lookup.get(lookup_key, [])
        quantity = sum(item.get("units",1) for item in detail)
        counts_ok = detail and quantity == row["units"]
        point_check = True
        if lookup is social:
            point_check = abs(sum((Decimal(item["points"]) for item in detail), Decimal(0))
                              + Decimal(str(row["points"]))) < Decimal("0.00001")
        phones_ok = all(re.fullmatch(r"•••• [0-9]{4}", item["phone"]) for item in detail)
        if occurrence[lookup_key] == 1 and counts_ok and point_check and phones_ok:
            row["evidence"] = [item["phone"] for item in detail]
            row["lines"] = verified_lines(row, detail, lookup is social)
            if row["lines"]:
                row["line_export"] = {item["ref"]:item["export"] for item in detail if "export" in item}
            row["status"] = "已对账"
            metrics[row["category"]] += 1
            metrics["社会渠道明细"] += len(detail) if lookup is social else 0
        else:
            metrics["待核对"] += 1
            row["reason"] = ("汇总关联不唯一" if occurrence[lookup_key] != 1 else
                             "未匹配到明细" if not detail else
                             f"明细共 {quantity} 户，与汇总不一致" if not counts_ok else
                             "明细对应号码缺失或格式异常" if not phones_ok else
                             "折算分值不一致")
    # Compare verified names only to detect ambiguity. Never fill a blank from a different row.
    detail_names = defaultdict(set)
    for row in deductions:
        for meta in row.get("line_export",{}).values():
            if meta.get("name") and meta["nameField"] != "网内循环号码发展人名称":
                detail_names[row["period"],row["hr"]].add(label(meta["name"]))
    for row in deductions:
        hr = row["hr"]
        group = row["period"],hr
        meta = row.get("export",{})
        if len(names[group]) > 1 or (not meta.get("name") and
                len(names[group] | detail_names[group]) > 1):
            row["export"] = dict(meta,name=None,conflict=True)
        if hr not in people:
            people[hr] = {"dept": row["dept"], "team": row["team"], "score": None, "rank": None, "period": ""}
    ids = person_ids(sources)
    candidates = [r for r in deductions if r["period"] == "202607" and r["status"] == "已对账"]
    if not candidates:
        candidates = [r for r in deductions if r["status"] != PENDING]
    demo = min(candidates, key=lambda r: (
        r["category"] != SOCIAL,
        r["points"] != 3.9,
        people[r["hr"]]["score"] != 58.3,
        people[r["hr"]]["rank"] != 64,
        abs(r["points"] - 3.9),
    ), default=None)
    for row in deductions:
        person = ids[row.pop("hr")]
        row["person"] = None if row["status"] == PENDING else person
        del row["codes"]
    profiles = {ids[hr]: profile for hr, profile in people.items()}
    metrics["扣罚记录"] = len(deductions)
    metrics["排名人数"] = sum(info["rank"] is not None for info in people.values())
    return {"rows": deductions, "profiles": profiles, "demo": demo["person"] if demo else None,
            "demo_row": demo["id"] if demo else None, "demo_period": (demo or deductions[0])["period"],
            "reports": sheet_reports, "metrics": dict(metrics),
            "names": list(dict.fromkeys(r["filename"] for r in sheet_reports)), "seeded": False}

EMPLOYEE_CATEGORIES = {
    "social": (SOCIAL, "社会渠道"),
    "own": (OWN, "自有渠道"),
    "audit": (AUDIT, "稽核处罚"),
}

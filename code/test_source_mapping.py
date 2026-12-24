"""Synthetic same-name scenarios, including duplicate HR headings and decoy numbers."""
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from server import BASE, app, init
from test_categories import SOCIAL, OWN
from test_login import auth, login
from test_pending import sheet


# Phone fields are deliberately not the first number. Include other roles from the original headers.
SCENES = [
    ("流失网内循环", "HR人员编号", "被循环号码", "网内循环号码", "发展人编码", None),
    ("降套网内循环", "网内循环号码HR人员编号", "网内循环号码", "DEVICE_NUMBER", "HR人员编号", "红线类型"),
    ("新入网降套", "HR人员编号", "DEVICE_NUMBER", "网内循环号码", "网内循环号码HR人员编号", "异常类型"),
    ("先升后降", "升档发展人HR人员编码", "DEVICE_NUMBER", "MAIN_DEVICE_NUMBER", "升档受理人HR人员编码", "异常类型"),
    ("新入网销户", "系统编码", "号码", "发展人编码", "员工编码", None),
]
EMP = ("STAFF-A", "STAFF-B")
NAMES = ("甲＊一", "乙＊二")
NAME_FIELDS = ("网内循环号码发展人名称","网内循环号码发展人/渠道经理","发展人/渠道经理","升档发展人/客户经理","姓名")


def own_sheet(i, change=""):
    scene, hr, phone, other, alt_hr, kind = SCENES[i]
    headers = [alt_hr, other, hr, phone, "账期"]
    rows = [[EMP[1-n], "10100009999", who, f"1010000{n+1}20{i}", 202607] for n, who in enumerate(EMP)]
    if kind:
        headers += [kind, hr]
        for r in rows:
            r.extend([scene, r[2]])
    if change == "blank":
        rows[0][3] = None
    if change == "missing":
        headers[3] = "无关字段"
    if change == "conflict":
        rows[0][-1] = EMP[1]
    if change == "scene":
        rows[0][5] = "新入网降套"
    if change == "title":
        scene += "先升后降"
    if change == "update":
        rows[0][3] = "10100001888"
    channel = ("发展渠道名称","网内循环号码发展渠道名称","发展渠道名称","升档受理渠道","发展渠道名称")[i]
    headers += [NAME_FIELDS[i],"入网受理姓名","发展人名称","升档发展人",channel]
    for n,row in enumerate(rows):
        row.extend([NAMES[n] if i else NAMES[1-n],"干扰受理人","干扰发展人","干扰升档人",f"模拟渠道{n}-{i}"])
    if change=="update":
        rows[0][-1]="替换后网点"
    org = ("被循环号码收入归属部门","网内循环号码发展人部门","发展人部门","发展人归属部门","单位")[i]
    headers += [org, "客户姓名", other+"客户姓名"]
    if i==2:
        headers += [phone+"客户姓名",phone+"负责人姓名"]
    if i==4:
        headers += ["角色","是否名单制客户","名单制客户经理编码","名单制客户经理"]
    for n,row in enumerate(rows):
        row.extend([f"明细部门{n}-{i}","干扰机主" if i!=4 else None,"干扰另一侧"])
        if i==2:
            customer = "换新名" if change=="update" and n==0 else ("蓝小甲","绿小乙")[n]
            row.extend([customer,("金小甲","银小乙")[n]])
        if i==4:
            row.extend([("单元负责人","营业员")[n],("是","否")[n],"STAFF-OTHER","白经理"])
    return sheet("2026年7月"+scene, [headers, *reversed(rows)])


def inputs(first, invalid=None):
    summary = [["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量",
                "部门简称","违规涉及事项/渠道备注","扣罚文件名称","扣分分值（/分）"]]
    social = [["业务号码","渠道编码","考核类型","对应渠道经理HR编码","信誉分值",
               "涉及户数","考核月账期","总扣分","用户ID"]]
    rank = [["账期","HR编码","岗位","截至2026年9月信誉分得分（分）","队伍排名","6-9月信誉分扣分分值（分）"]]
    for n in (first, 1-first):
        who = EMP[n]
        rank.append([202609, who, "模拟岗位", 80+n, 10+n, -99])
        def add(item, category, points, channel="", units=1):
            summary.append([202607,who,item,category,-points,units,"同部门",channel,category+str(n)+".pdf",99])
        for i, (scene,*_) in enumerate(SCENES):
            item = "7月"+scene
            if i != 3:
                units = 13 if i == 0 else 1
                rate = 0.3 if i == 0 or n == 0 else 0.09
                add(item,SOCIAL,round(units*rate,2),"CH1",units)
                for k in range(units):
                    social.append([f"1010000{n+1}{i}{k:02}", "CH1", item, who, -rate, 1, 5, -9, "10100009999"])
            add(item,OWN,3+n)
        # Same employee, period, scenario and category on a different channel.
        add("7月新入网销户", SOCIAL, 0.09, "CH2")
        social.append([f"1010000{n+1}777","CH2","7月新入网销户",who,-0.09,1,3,-9,"10100009999"])
        add("7月流失网内循环","稽核处罚",1+n)
    if invalid == "category":
        summary[1][3] = "社会渠道/自有人员"
    if invalid == "period":
        summary[2][2] = "8月流失网内循环"
    if invalid == "social_month":
        social[1][2] = "8月流失网内循环"
    if invalid == "social_missing":
        social[1][0] = None
    if invalid == "social_invalid":
        social[1][0] = "无效号码XXXX"
    summary[0]+=["姓名","单位全称","队伍类型","统计用队伍名称","渠道系数"]
    for row in summary[1:]:
        n=EMP.index(row[1])
        row.extend([NAMES[n],f"模拟单位{n}",f"队伍{n}",f"统计岗{n}",0.1 if row[3]==SOCIAL else None])
    social[0]+=["对应渠道经理名字","渠道名称","渠道类型","岗位名称","折算系数","入网受理姓名","归属部门","机主姓名","负责人姓名"]
    for row in social[1:]:
        n=EMP.index(row[3])
        row.extend([NAMES[n],f"模拟网点{n}-{row[1]}","测试渠道","模拟渠道经理",0.03 if row[4]==-0.09 else 0.1,"干扰受理人"])
        row.extend([f"模拟归属{n}",("黄＊甲","紫＊乙")[n] if row[1]=="CH1" else ("朱＊甲","青＊乙")[n],("周主管","郑主管")[n]])
    rank[0].append("人员姓名")
    for row in rank[1:]:
        row.append("干扰排名姓名")
    return [sheet("汇总",summary),sheet("排名",[rank[0],*reversed(rank[1:])]),
            sheet("2026年7月社会渠道", social),own_sheet(0)]


def run(folder, first, browser):
    app.config.update(DB=folder/f"source{first}.sqlite", SAMPLES=folder, TESTING=True, JULY=60)
    init()
    client = app.test_client()
    admin, staff = (auth(client, r) for r in ("admin","employee"))
    def upload(files, mode="update", reject=False):
        before = client.get("/api/active", headers=staff).json["active"]
        res = client.post("/api/upload", headers=admin, data={"mode":mode,"files":files})
        if reject:
            assert res.status_code == 400, (res.status_code, before)
            assert client.get("/api/active", headers=staff).json["active"] == before
            return
        assert res.status_code == 200, res.json
        return res.json["active"]
    def read(path):
        active = client.get("/api/active", headers=staff).json["active"]
        res = client.get(f"/api/b/{active}/{path}", headers=staff)
        assert res.status_code == 200, res.json
        assert "STAFF-" not in res.text and "1010000" not in res.text
        return res.json
    def rows(kind):
        return read("categories/"+kind)["rows"]
    upload(inputs(first), "full")
    for i in range(1,5):
        upload([own_sheet(i)])
    info = read("overview")
    assert info["profile"]["score"] == 80+first and info["profile"]["rank"] == 10+first
    assert info["total"] == (20.89,26.26)[first], info["total"]
    social, own, audit = rows("social"), rows("own"), rows("audit")
    assert len(social)==5 and len(own)==5 and len(audit)==1
    assert audit[0]["file"]==f"稽核处罚{first}.pdf" and not audit[0]["evidence"]
    prefix = f"•••• {first+1}"
    for i, r in zip((0,1,2,4),social[:4],strict=True):
        assert r["item"] == "7月"+SCENES[i][0]
        assert r["evidence"] == [prefix+f"{i}{k:02}" for k in range(13 if i==0 else 1)]
    assert social[4]["evidence"] == [prefix+"777"]
    for i, r in enumerate(own):
        assert r["item"] == "7月"+SCENES[i][0] and r["evidence"] == [prefix+f"20{i}"]
        assert read("records/"+str(r["id"]))["evidence"] == r["evidence"]
    print("PASS",first,"same-name items, two channels, separate HR and nine scene mappings")
    if not first:
        for i in (0,1):
            upload([own_sheet(i,"blank")])
            assert len(rows("own")) == 4, "a blank primary number must not borrow another column"
            assert rows("social")==social and rows("audit")==audit
            upload([own_sheet(i)])
            upload([own_sheet(i,"missing")],reject=True)
        for i,change in [(3,"conflict"),(3,"scene"),(0,"title")]:
            upload([own_sheet(i,change)],reject=True)
        for change in ("category","period","social_month"):
            upload(inputs(first,change),"full",reject=True)
        for change in ("social_missing","social_invalid"):
            upload([inputs(first, change)[2]])
            assert len(rows("social")) == 4 and rows("own") == own and rows("audit") == audit
            preview = client.get("/api/state", headers=admin).json["preview"]
            assert len(preview["pending"]) == 1 and "号码" in preview["pending"][0]["reason"]
        upload([inputs(first)[2]])
        assert rows("social")==social
        assert rows("own")==own
        print("PASS missing/invalid columns, conflicts and rollback")
    with make_server("127.0.0.1",0,app,threaded=True) as http:
        Thread(target=http.serve_forever,daemon=True).start()
        p=browser.new_page()
        try:
            p.goto(f"http://127.0.0.1:{http.server_port}/")
            login(p,"employee")
            expect(p.locator(".deductionCard strong")).to_have_text(
                ["4.89 分","15 分","1 分"] if not first else ["4.26 分","20 分","2 分"])
            for kind, expected in (("social",social),("audit",audit),("own",own)):
                p.locator(f'.deductionCard[data-id="{kind}"]').click()
                panel = p.locator("#categoryDetail")
                expect(panel.locator(".deductionItem")).to_have_count(len(expected))
                expect(panel.locator(".phones span")).to_have_text([v for r in expected for v in r["evidence"]])
                for i,r in enumerate(expected):
                    block = panel.locator(".deductionItem").nth(i)
                    expect(block).to_contain_text(r["item"])
                    expect(block.locator(".phones span")).to_have_text(r["evidence"])
                    if kind!="audit":
                        expect(block).to_contain_text("业务号码" if kind=="social" else SCENES[i][2])
            if not first:
                upload([own_sheet(2,"update")])
                expect(panel.locator(".phones span").nth(2)).to_have_text("•••• 1888",timeout=16000)
                assert rows("social")==social and rows("audit")==audit
                assert [r["evidence"] for r in rows("own")] == [[prefix+s] for s in ("200","201","888","203","204")]
            print("PASS browser",first,"category clicks, per-item phone fields, scoped replacement")
        finally:
            p.close()
            http.shutdown()


if __name__ == "__main__":
    os.environ.pop("DEEPSEEK_API_KEY",None)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/"tmp") as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge",headless=True)
        try:
            for first in (0,1):
                run(Path(tmp),first,browser)
        finally:
            browser.close()

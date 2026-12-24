"""Only synthetic imports, disposable SQLite files and loopback browser sessions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json
import logging
import os
import sqlite3

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from server import app, BASE, init, fingerprint
from test_login import login, auth
from test_categories import SOCIAL, OWN
from test_pending import sheet


def files(replaced=False):
    h = ["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","部门简称",
         "违规涉及事项/渠道备注","扣分分值（/分）","扣罚文件名称"]
    a = "7月新入网销户"
    b = "7月先升后降"
    summary = [h,
        [202607,"A",a,SOCIAL,-.78,4,"模拟部门","X",-3,"社会依据"],
        [202607,"B",a,SOCIAL,-.3,1,"模拟部门","X",-3,"同事依据"],
        [202607,"A",b,OWN,-6,2,"模拟部门","",-3,"自有依据"],
        [202607,"A",a,"稽核处罚",-4,2,"模拟部门","",-2,"测试通报"],
        [202607,"A",a,SOCIAL,-.3,1,"模拟部门","Y",-3,"待核归属"],
        [202608,"A",b.replace("7","8"),OWN,-5,2,"模拟部门","",-3,"分值不符"]]
    h.extend(["姓名","单位全称","统计用队伍名称"])
    for row in summary[1:]:
        row.extend(["模拟甲" if row[1]=="A" else "模拟乙","验证单位","演示岗位"])
    social = [["业务号码","渠道编码","考核类型","对应渠道经理HR编码","信誉分值","涉及户数","对应渠道经理名字","渠道名称"]]
    for who, phone, points in [("A","10000001111",-.3),("B","10000004444",-.3),
                                ("A","10000021111" if replaced else "10000011111",-.09),
                                ("A","10000002222",-.3),("A","10000003333",-.09)]:
        social.append([phone,"X",a,who,points,1,"模拟甲" if who=="A" else "模拟乙","验证网点"])
    own = [["账期","升档发展人HR人员编码","DEVICE_NUMBER"]]
    for month in (202607,202608):
        for phone in ("10000005555","10000006666"):
            own.append([month,"A",phone])
    ranking = [["账期","岗位","HR编码","截至2026年9月信誉分得分（分）","队伍排名"],
               [202609,"模拟","A",50,1],[202609,"模拟","B",58,2]]
    return [sheet("汇总",summary),sheet("2026年7月社会渠道",social),sheet("先升后降",own),sheet("排名",ranking)]


def setup(folder):
    app.config.update(TESTING=True,DB=folder/"lines.sqlite",SAMPLES=folder,JULY=59.7)
    init()
    c=app.test_client()
    admin,staff,manager=(auth(c,r) for r in ("admin","employee","manager"))
    response=c.post("/api/upload",headers=admin,data={"mode":"full","files":files()})
    assert response.status_code==200,response.json
    return c, admin,staff,manager


def api(folder):
    c,admin,staff,manager=setup(folder)
    base="/api/b/1/records/"
    def read(rid,actor=staff):
        return c.get(base+str(rid),headers=actor).json
    def overview(actor=staff):
        return c.get("/api/b/1/overview",headers=actor).json
    def submit(rid,ids,actor=staff):
        return c.post(base+str(rid)+"/submit",headers=actor,
                      json={"kind":"lines","lineIds":ids,"reason":"模拟说明"})
    def decide(rid,case,actor=admin,decision="cancel"):
        with app.test_client() as cli:
            return cli.post(base+str(rid)+"/resolve",headers=actor,
                            json={"caseId":case,"decision":decision,"opinion":"模拟意见"})
    lines=read(1)["lines"]
    assert [r["row"] for r in lines]==[2,4,5,6]
    assert [r["points"] for r in lines]==[.3,.09,.3,.09]
    ids=[v["id"] for v in lines]
    assert len(set(ids))==4 and lines[0]["phone"]==lines[1]["phone"]
    assert not read(4)["lines"] and read(5,admin)["lines"]==[]
    assert submit(1,[],staff).status_code==400 and submit(1,[ids[0]]*2).status_code==400
    assert submit(1,[read(2,admin)["lines"][0]["id"]]).status_code==403
    for rid,actor in ((2,staff),(5,staff),(1,admin),(1,manager)):
        assert submit(rid,[ids[0]],actor).status_code==403
    single=submit(1,[ids[1]])
    assert single.status_code==200,single.json
    first=single.json["caseId"]
    assert submit(1,[ids[0],ids[1]]).status_code==409
    assert c.post(base+"1/submit",headers=staff,json={"kind":"appeal","reason":"重叠"}).status_code==409
    second=submit(1,[ids[2],ids[3]]).json["caseId"]
    assert overview()["score"]==59.7 and read(1)["effective"]==.78
    for actor in (staff,manager):
        assert decide(1,first,actor).status_code==403
    assert decide(3,first).status_code in (403,409)
    with ThreadPoolExecutor(max_workers=4) as pool:
        codes=list(pool.map(lambda _:decide(1,first).status_code,range(4)))
    assert sorted(codes)==[200,409,409,409],codes
    assert read(1)["effective"]==.69 and overview()["score"]==59.79
    explanation=c.post("/api/b/1/ask",headers=staff,json={"question":"为什么扣分","rid":1}).json
    assert "本笔当前扣 0.69 分" in explanation["text"]
    assert "1111" not in str(overview(manager)) and "模拟说明" not in str(overview(manager))
    assert c.get(base+"1/summary?caseId="+first,headers=staff).status_code==403
    assert c.post(base+"1/resolve",headers=admin,json={"decision":"cancel","opinion":"整笔"}).status_code==409
    assert decide(1,second,decision="keep").json["refund"]==0
    assert submit(1,[ids[2]]).status_code==409
    assert read(1)["effective"]==.69 and overview(manager)["total"]==10.99
    assert submit(1,[ids[0]]).status_code==200
    own=read(3)["lines"]
    assert [v["points"] for v in own]==[3,3]
    owncase=submit(3,[own[1]["id"]]).json["caseId"]
    assert decide(3,owncase).json["refund"]==3 and read(3)["effective"]==3
    unknown=read(6)["lines"]
    assert all(v["points"] is None for v in unknown)
    pending=submit(6,[unknown[0]["id"]]).json["caseId"]
    assert decide(6,pending).status_code==409 and read(6)["effective"]==5
    assert read(6)["cases"][0]["published"] is None
    events=c.get("/api/events",headers=admin).json["events"]
    tied=[r for r in events if first in r["detail"]]
    assert len(tied)==2 and all(r["rid"]==1 and "第4行" in r["detail"] and "1111" in r["detail"] and "第2行" not in r["detail"] for r in tied)
    assert "模拟说明" not in str(events) and "1000000" not in str(events)
    assert c.post(base+"4/submit",headers=staff,json={"kind":"appeal","reason":"整笔"}).status_code==200
    assert c.post(base+"4/resolve",headers=admin,json={"decision":"cancel","opinion":"整笔通过"}).json["refund"]==4
    assert overview()["score"]==66.79
    assert c.post("/api/upload",headers=admin,data={"mode":"full","files":files()}).status_code==200
    assert c.get("/api/b/2/overview",headers=staff).json["score"]==66.79
    assert decide(1,first).status_code==409
    assert c.post("/api/upload",headers=admin,data={"mode":"update","files":[files(True)[1]]}).status_code==200
    assert c.get("/api/b/3/records/1",headers=staff).json["effective"]==.78
    assert c.get("/api/b/3/records/3",headers=staff).json["effective"]==3
    with closing(sqlite3.connect(app.config["DB"])) as db:
        assert db.execute("SELECT COUNT(*) FROM line_appeals WHERE batch=1").fetchone()[0]==5
    print("PASS single, parallel disjoint, duplicate/scope, partial refund, hold, log, batch carry, same-tail replacement")


def legacy_fixture(folder):
    # Exercise recovery on an old-format snapshot built exclusively from synthetic files.
    c,admin,staff,_=setup(folder)
    raw = [(name, stream.read()) for stream,name in files()]
    for name,data in raw:
        (folder/name).write_bytes(data)
    with closing(sqlite3.connect(app.config["DB"])) as db, db:
        d=json.loads(db.execute("SELECT payload FROM batches WHERE id=1").fetchone()[0])
        d.pop("sources")
        for r in d["rows"]:
            r.pop("lines",None)
            r.pop("unit",None)
            r.pop("export",None)
            r.pop("line_export",None)
        db.execute("UPDATE batches SET digest=?,payload=? WHERE id=1",(fingerprint(raw),json.dumps(d)))
    init()
    return c,folder/raw[0][0],raw[0][1]


def browser_test(folder):
    c,sample,original=legacy_fixture(folder)
    sample.write_bytes(b"different")
    init()
    assert c.get("/api/b/1/records/1",headers=auth(c,"employee")).json["lines"]==[]
    sample.write_bytes(original)
    init()
    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        ctx=browser.new_context(viewport={"width":1320,"height":1160})
        e,a=ctx.new_page(),ctx.new_page()
        errors=[]
        for page,role in ((e,"employee"),(a,"admin")):
            page.on("pageerror",lambda err:errors.append(str(err)))
            page.goto(f"http://127.0.0.1:{http.server_port}/")
            login(page,role)
        try:
            e.get_by_role("button",name="查看扣罚记录").click()
            e.get_by_role("button",name="单月",exact=True).click()
            e.locator('[data-id="social"]').click()
            panel=e.locator("#categoryDetail")
            dialog=e.locator("dialog")
            select_all=dialog.get_by_role("checkbox",name="全选可申请号码")
            checked=dialog.locator("input[name=lineId]:checked")
            def request(indices,score,amount,reason):
                panel.get_by_role("button",name="按号码申请撤销").click()
                checks=dialog.locator("input[name=lineId]")
                expect(checks).to_have_count(4)
                expect(select_all).to_be_visible()
                select_all.check()
                expect(checked).to_have_count(4 if len(indices)==1 else 3)
                expect(dialog.locator("input:checked:disabled")).to_have_count(0)
                expect(dialog.locator("#chosenTotal")).to_contain_text("0.78 分" if len(indices)==1 else "0.69 分")
                checks.first.uncheck()
                assert select_all.evaluate("el=>el.indeterminate")
                dialog.get_by_role("button",name="清空选择").click()
                expect(checked).to_have_count(0)
                expect(select_all).not_to_be_checked()
                for i in indices:
                    checks.nth(i).check()
                expect(dialog.locator("#chosenTotal")).to_contain_text(amount)
                expect(dialog.locator("#wholeForm")).not_to_be_visible()
                dialog.locator("#lineReason").fill(reason)
                if os.environ.get("CAPTURE_LINE_DEMO") and len(indices)==2:
                    dialog.screenshot(path=BASE/"output"/"按号码申请_隔离样本_20261224.png")
                dialog.get_by_role("button",name="提交撤销申请").click()
                expect(dialog).not_to_be_visible()
                expect(panel).to_contain_text("明细复核中")
                expect(e.locator(".hero .value")).to_have_text(score)
            def review(phones,amount,opinion):
                a.locator('[data-act="queue"]').first.click()
                a.get_by_role("button",name="进入复核").click()
                box=a.locator("dialog")
                expect(box.locator(".phones span")).to_have_text(phones)
                expect(box.locator("#summary")).to_contain_text("复核摘要")
                expect(box.locator("#decision")).to_contain_text(amount)
                a.select_option("#decision","cancel")
                a.fill("#opinion",opinion)
                if os.environ.get("CAPTURE_LINE_DEMO") and amount=="0.39 分":
                    box.screenshot(path=BASE/"output"/"明细复核_隔离样本_20261224.png")
                box.get_by_role("button",name="发布正式结果").click()
                expect(box).not_to_be_visible()
                expect(e.locator("#main")).to_contain_text(opinion)
            request([1],"59.7","0.09 分","核对第二个同尾号明细")
            panel.get_by_role("button",name="查看依据").click()
            select_all.check()
            expect(checked).to_have_count(3)
            expect(dialog.locator("input[name=lineId]").nth(1)).not_to_be_checked()
            select_all.uncheck()
            expect(checked).to_have_count(0)
            dialog.get_by_role("button",name="×").click()
            review(["•••• 1111"],"0.09 分","仅撤销原表第四行")
            expect(e.locator(".hero .value")).to_have_text("59.79")
            expect(e.locator(".hero")).to_contain_text("低于 60 分")
            request([2,3],"59.79","0.39 分","请复核这两户的重复扣罚")
            review(["•••• 2222","•••• 3333"],"0.39 分","两条明细均已核实")
            e.reload()
            expect(e.locator(".hero .value")).to_have_text("60.18")
            expect(e.locator(".hero")).to_contain_text("提醒已解除")
            expect(e.locator(".deductionCard strong").first).to_have_text("0.3 分")
            e.locator('[data-id="social"]').click()
            panel.get_by_role("button",name="查看依据").click()
            expect(dialog.locator("input[name=lineId]:enabled")).to_have_count(1)
            expect(dialog.locator(".lineChoices label").first).to_contain_text("第2行")
            expect(dialog.locator("input[name=lineId]").first).to_be_enabled()
            expect(dialog).to_contain_text("仅撤销原表第四行")
            e.set_viewport_size({"width":360,"height":820})
            assert dialog.evaluate("(el)=>el.scrollWidth<=el.clientWidth")
            dialog.get_by_role("button",name="×").click()
            e.set_viewport_size({"width":1320,"height":1160})
            e.locator('[data-id="own"]').click()
            expect(panel).to_contain_text("先升后降")
            panel.get_by_role("button",name="按号码申请撤销").click()
            select_all.check()
            expect(checked).to_have_count(2)
            expect(dialog.locator("#chosenTotal")).to_contain_text("已选 2 条 · 涉及 6 分")
            dialog.locator("#lineReason").fill("请复核本笔全部号码")
            if os.environ.get("CAPTURE_LINE_DEMO"):
                dialog.screenshot(path=BASE/"output"/"全选号码_隔离样本_20261224.png")
            dialog.get_by_role("button",name="提交撤销申请").click()
            expect(panel).to_contain_text("明细复核中")
            expect(e.locator(".hero .value")).to_have_text("60.18")
            review(["•••• 5555","•••• 6666"],"6 分","仅撤销本笔所选两户")
            expect(e.locator(".hero .value")).to_have_text("66.18")
            expect(e.locator(".deductionCard strong")).to_have_text(["0.3 分","0 分","4 分"])
            expect(panel.get_by_role("button",name="按号码申请撤销")).to_have_count(0)
            a.locator('[data-act="logs"]').click()
            expect(a.locator("#eventRows")).to_contain_text("第4行")
            expect(a.locator("#eventRows")).to_contain_text("返还 0.39 分")
            expect(a.locator("#eventRows")).to_contain_text("返还 6 分")
            assert not errors,errors
        finally:
            browser.close()
            http.shutdown()
    init()
    assert c.get("/api/b/1/overview",headers=auth(c,"employee")).json["score"]==66.18
    print("PASS browser single, multi, all, clear, skip pending/processed, exact scope, logs, mobile, restart")


if __name__=="__main__":
    os.environ.pop("DEEPSEEK_API_KEY",None)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/"tmp") as tmp:
        api(Path(tmp))
    with TemporaryDirectory(dir=BASE/"tmp") as tmp:
        browser_test(Path(tmp))

"""Two synthetic employee fixtures and Excel files, never the demo database."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json
import logging
import os
import sqlite3

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from server import app, BASE, init
from test_login import auth, login
from test_pending import sheet

SOCIAL="社会渠道高质量发展管控（剔除后）"
OWN="自有人员高质量发展管控（剔除后）"


def files(updated=False, extra=False):
    summary=[["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","部门简称","统计用队伍名称",
              "违规涉及事项/渠道备注","扣罚文件名称","扣分分值（/分）"]]
    social=[["业务号码","渠道编码","考核类型","对应渠道经理HR编码","信誉分值","涉及户数"]]
    own=[["升档发展人HR人员编码","DEVICE_NUMBER"]]
    for key,s,o,a,tail in [("A",4.2 if updated else 3.9,3,1.25,"1111"),
                           ("B",8,6,4,"2222")]:
        def row(item,kind,amount,units,title,period="202607"):
            summary.append([period,"TEST-"+key,item,kind,-amount,units,"样本部门","模拟岗","CH"+key,title,99])
        row("7月流失网内循环",SOCIAL,s,2,"模拟社会依据"+key)
        row("7月先升后降",OWN,o,1,"模拟自有依据"+key)
        row("通报事项"+key,"稽核处罚",a,1,"模拟稽核通报"+key+".pdf")
        row("8月降套网内循环",SOCIAL,0.3,1,"八月模拟依据","202608")
        for phone in (("5555" if updated and key=="A" else tail), "3333" if key=="A" else "4444"):
            social.append(["1000000"+phone,"CH"+key,"7月流失网内循环","TEST-"+key,-s/2,1])
        own.append(["TEST-"+key,"1000000"+("6666" if key=="A" else "7777")])
    if extra:
        summary.append(["202607","TEST-B","第二笔通报","稽核处罚",-0.35,1,"样本部门","模拟岗","","另一份通报.pdf",99])
    return [sheet("扣罚汇总",summary),sheet("2026年7月社会渠道",social),sheet("2026年7月先升后降",own)]


def run(tmp):
    app.config.update(DB=tmp/"categories.sqlite",SAMPLES=tmp,TESTING=True,JULY=60)
    init()
    c=app.test_client()
    admin,emp,mgr=[auth(c,r) for r in ("admin","employee","manager")]
    def upload(updated=False, extra=False):
        result=c.post("/api/upload",headers=admin,data={"files":files(updated,extra),"mode":"update"})
        assert result.status_code==200,result.json
        return result.json["active"]
    def summary(bid):
        res=c.get(f"/api/b/{bid}/overview?period=202607&summary=1",headers=emp)
        assert res.status_code==200,res.json
        assert "rows" not in res.json and "evidence" not in res.json
        return res.json
    def scope_check(bid,values,own_ids,other_id):
        data=summary(bid)
        assert [g["points"] for g in data["groups"]]==values,data["groups"]
        assert data["total"]==round(sum(values),5)
        for i,key in enumerate(("social","own","audit")):
            path=f"/api/b/{bid}/categories/{key}?period=202607"
            r=c.get(path,headers=emp)
            assert [row["id"] for row in r.json["rows"]]==[own_ids[i]]
            assert "TEST-" not in str(r.json) and "1000000" not in str(r.json)
            for role in (mgr,admin):
                assert c.get(path,headers=role).status_code==403
            assert c.get(path+"&person=P0002",headers=emp).status_code==403
        base=f"/api/b/{bid}/records/{other_id}"
        assert c.get(base,headers=emp).status_code==403
        assert c.get(base+"/notice",headers=emp).status_code==403
        assert c.post(base+"/submit",headers=emp,json={"kind":"confirm"}).status_code==403
        assert c.post(f"/api/b/{bid}/ask",headers=emp,json={"question":"为什么扣分","rid":other_id}).status_code==403
    assert upload()==1
    scope_check(1,[3.9,3,1.25],[1,2,3],5)
    answer=c.post("/api/b/1/ask?period=202607",headers=emp,json={"question":"自有渠道扣了多少分"})
    assert answer.status_code==200 and answer.json["evidence"]==[2]
    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        try:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            ctx=browser.new_context(viewport={"width":1360,"height":940})
            errors=[]
            def open_page():
                page=ctx.new_page()
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{http.server_port}/")
                return page
            def employee_page(points):
                p=open_page()
                urls=[]
                p.on("request",lambda r:urls.append(r.url))
                login(p,"employee")
                p.get_by_role("button",name="单月",exact=True).click()
                expect(p.locator(".deductionCard strong")).to_have_text(points)
                expect(p.locator(".deductionCard .kindName")).to_have_text(["社会渠道","自有渠道","稽核处罚"])
                expect(p.locator(".hero")).to_contain_text("当月得分")
                expect(p.locator("#main")).to_contain_text("历史排名快照")
                expect(p.locator("#categoryDetail")).to_be_hidden()
                assert not any("/categories/" in u or "/records/" in u for u in urls)
                return p
            def select(p,key):
                p.locator(f'.deductionCard[data-id="{key}"]').click()
                expect(p.locator("#categoryDetail")).to_be_visible()
            p=employee_page(["3.9 分","3 分","1.25 分"])
            panel=p.locator("#categoryDetail")
            p.get_by_role("button",name="为什么扣了我 3.9 分？").click()
            p.locator("#answer").get_by_role("button",name="#1 · 3.9 分依据").click()
            expect(p.locator("dialog .phones span")).to_have_count(2)
            p.get_by_role("button",name="×").click()
            select(p,"social")
            expect(panel).to_contain_text("7月流失网内循环")
            expect(panel.locator(".phones span")).to_have_text(["•••• 1111","•••• 3333"])
            expect(panel).not_to_contain_text("2222")
            select(p,"own")
            expect(panel).to_contain_text("7月先升后降")
            expect(panel.locator(".phones span")).to_have_text(["•••• 6666"])
            expect(panel).not_to_contain_text("1111")
            p.locator('.deductionCard[data-id="own"]').click()
            expect(panel).to_be_hidden()
            expect(panel.locator(".phones")).to_have_count(0)
            select(p,"audit")
            expect(panel).to_contain_text("模拟稽核通报A.pdf")
            expect(panel.locator(".phones span")).to_have_count(0)
            panel.get_by_role("button",name="查看依据").click()
            expect(p.locator("#notice")).to_contain_text("模拟稽核通报A.pdf")
            p.get_by_role("button",name="×").click()
            p.select_option("#period","202608")
            expect(p.locator(".deductionCard strong")).to_have_text(["0.3 分","0 分","0 分"])
            expect(panel).to_be_hidden()
            select(p,"own")
            expect(panel).to_contain_text("暂无")
            select(p,"social")
            expect(panel).to_contain_text("未导入明细")
            expect(panel.locator(".phones span")).to_have_count(0)
            p.select_option("#period","202607")
            expect(p.locator(".deductionCard strong").first).to_have_text("3.9 分")
            select(p,"social")
            a=open_page()
            login(a,"admin")
            with a.expect_response("**/api/upload") as result:
                a.locator("#files").set_input_files([{"name":n,"mimeType":"application/octet-stream","buffer":f.read()} for f,n in files(True)])
            assert result.value.ok
            expect(p.locator(".deductionCard strong").first).to_have_text("4.2 分",timeout=16000)
            expect(panel.locator(".phones span").first).to_have_text("•••• 5555")
            assert c.get("/api/b/1/categories/social",headers=emp).status_code==409
            panel.get_by_role("button",name="查看依据").click()
            expect(p.locator("dialog .phones span").first).to_have_text("•••• 5555")
            p.locator("dialog").get_by_role("button",name="提出异议").click()
            p.fill("#reason","隔离核验")
            p.get_by_role("button",name="提交异议").click()
            expect(panel).to_contain_text("复核中")
            a.get_by_role("button",name="申诉复核",exact=False).first.click()
            a.get_by_role("button",name="进入复核").click()
            a.select_option("#decision","cancel")
            a.fill("#opinion","模拟撤销成功")
            a.get_by_role("button",name="发布正式结果").click()
            expect(a.locator("dialog")).not_to_be_visible()
            expect(p.locator(".deductionCard strong").first).to_have_text("0 分")
            expect(panel).to_contain_text("已撤销")
            p.reload()
            expect(p.locator(".deductionCard").first).to_contain_text("有复核结果")
            expect(panel).to_be_hidden()
            expect(p.locator("#main")).not_to_contain_text("模拟撤销成功")
            select(p,"social")
            expect(panel).to_contain_text("模拟撤销成功")
            scope_check(2,[0,3,1.25],[1,2,3],5)
            print("PASS A: 3 categories, matched numbers, audit file, missing month, empty group, update, appeal, cancellation",flush=True)
            p.click("#logout")
            a.click("#logout")
            expect(p.locator("#loginPage")).to_be_visible()
            expect(a.locator("#loginPage")).to_be_visible()
            # Rebind only the isolated fixture to the second employee, revoke all prior sessions.
            with closing(sqlite3.connect(app.config["DB"])) as db,db:
                d=json.loads(db.execute("SELECT payload FROM batches WHERE id=2").fetchone()[0])
                d.update(demo=d["rows"][4]["person"],demo_row=5,employee_key=d["sources"]["扣罚汇总"][0]["data"][4]["hr"])
                db.execute("UPDATE batches SET payload=? WHERE id=2",(json.dumps(d,ensure_ascii=False),))
            init()
            assert c.get("/api/state",headers=emp).status_code==401
            admin,emp,mgr=[auth(c,r) for r in ("admin","employee","manager")]
            scope_check(2,[8,6,4],[5,6,7],1)
            b=employee_page(["8 分","6 分","4 分"])
            select(b,"social")
            expect(b.locator("#categoryDetail .phones span")).to_have_text(["•••• 2222","•••• 4444"])
            select(b,"own")
            expect(b.locator("#categoryDetail .phones span")).to_have_text(["•••• 7777"])
            select(b,"audit")
            expect(b.locator("#categoryDetail")).to_contain_text("模拟稽核通报B.pdf")
            expect(b.locator("#main")).not_to_contain_text("模拟撤销成功")
            for width in (390,320):
                b.set_viewport_size({"width":width,"height":844})
                assert b.locator("body").evaluate("(el)=>el.scrollWidth<=innerWidth")
            assert upload(True,True)==3
            b.reload()
            expect(b.locator(".deductionCard strong").last).to_have_text("4.35 分")
            select(b,"audit")
            expect(b.locator(".deductionItem")).to_have_count(2)
            expect(b.locator("#categoryDetail")).to_contain_text("另一份通报.pdf")
            assert not errors,errors
            print("PASS B: separate employee binding, reverse isolation, role restrictions, logout, mobile",flush=True)
            browser.close()
        finally:
            http.shutdown()


if __name__=="__main__":
    os.environ.pop("DEEPSEEK_API_KEY",None)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/"tmp") as folder:
        run(Path(folder))

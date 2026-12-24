"""Browser and API checks only against the disposable synthetic preview."""
import json
import logging
import sqlite3
from contextlib import closing
from threading import Thread
from werkzeug.serving import make_server
from playwright.sync_api import expect, sync_playwright
from preview import ROOT, auth, sandbox
from server import init
from test_login import login


def verify(app):
    c = app.test_client()
    admin,employee,manager = (auth(c,r) for r in ("admin","employee","manager"))
    def team(**params):
        response = c.post("/api/b/1/team",headers=manager,json=params)
        assert response.status_code==200,(response.status_code,response.json)
        assert all(word not in response.text for word in
            ("FIX-","1030000","跨部门依据","外部同名","待核专属","9101","9102","外部专属事项",
             "示例二部","外部排名名","隔离员工私有申诉内容","隔离内部复核原文","202612","HR编码"))
        return response.json
    full=team()
    assert full["total"]==18.95 and full["headcount"]==5 and full["months"]==["202607","202608","202701"]
    assert [g["points"] for g in full["groups"]]==[5,9,4.95]
    assert [p["total"] for p in full["people"]]==[11.7,3.8,3,.45,0]
    assert full["people"][-2]["hint"]=="姓名未提供" and not full["people"][-2]["name"]
    assert full["people"][0]["source"]=="仅本部扣罚汇总"
    july=team(period="202607")
    assert july["withRecords"]==3 and len(july["people"])==5
    rank_only=team(query="赵",period="202607")["people"]
    assert len(rank_only)==1 and rank_only[0]["source"]=="仅排名表"
    assert team(person=rank_only[0]["person"],period="202607")["total"]==0
    assert not team(person=rank_only[0]["person"],category="social")["rows"]
    matches=team(query="李*华")["people"]
    assert len(matches)==2 and matches[0]["name"]==matches[1]["name"]
    p1,p2=[r["person"] for r in matches]
    assert p1!=p2 and team(query="外")["people"]==[]
    assert team(period="202607")["total"]==12.4
    assert team(start="202608",end="202701")["total"]==6.55
    assert team(person=p1)["total"]==11.7
    assert team(person=p1,period="202607")["total"]==9.6
    assert team(person=p1,start="202607",end="202608")["total"]==11.7
    assert team(person=p1,period="202701")["records"]==0
    assert team(person=p2)["total"]==3.8
    assert team(person=p2,period="202608")["total"]==3
    assert [r["phone"] for r in team(person=p2,category="own")["rows"][0]["lines"]]==["•••• 2201"]
    assert not team(person=p2,category="audit")["rows"]
    assert team(person=p1,category="audit")["rows"][0]["notice"]=="未上传"
    rows=team(person=p1,category="social")["rows"]
    assert [r["id"] for r in rows]==[1,4] and rows[0]["returned"]==.3
    assert rows[0]["notice"]=="单笔原件已上传" and rows[0]["uploaded"] and rows[1]["notice"]=="未上传"
    assert [ln["effective"] for ln in rows[0]["lines"]]==[0,3.6]
    assert [ln["phone"] for ln in rows[0]["lines"]]==["•••• 1101","•••• 1102"]
    assert rows[0]["phoneField"]=="业务号码"
    assert "18.95" in team(question="本部门扣罚分布如何？")["text"]
    assert c.post("/api/b/1/team",json={}).status_code==401
    for actor in (admin,employee):
        assert c.post("/api/b/1/team",headers=actor,json={"person":p1}).status_code==403
    for params in ({"person":"P0002"},{"person":"P0001"},{"person":"P9999"},
                   {"dept":"示例二部"},{"person":p1,"rid":10},{"question":"其他部门扣罚"}):
        assert c.post("/api/b/1/team",headers=manager,json=params).status_code==403,params
    for params in ({"period":"202612"},{"period":"202608","start":"202607"},{"start":"202607"},
                   {"person":p1,"start":"202607","end":"202612"},{"start":"202608","end":"202607"}):
        assert c.post("/api/b/1/team",headers=manager,json=params).status_code==400,params
    for header in ({"X-Forwarded-Host":"remote.example"},{"Origin":"https://qiu.uua2a.ai"}):
        assert c.post("/api/b/1/team",headers={**manager,**header},json={}).status_code==403
    for url in ("records/1","records/10","records/1/notice","categories/own","export/all.xlsx?period=202607"):
        assert c.get("/api/b/1/"+url,headers=manager).status_code==403,url
    for url in ("submit","resolve"):
        assert c.post("/api/b/1/records/1/"+url,headers=manager,json={}).status_code==403
    assert c.post("/api/upload",headers=admin).status_code==403
    assert c.post("/api/samples",headers=admin).status_code==403
    assert c.get("/api/b/1/records/5",headers=employee).status_code==403
    assert c.get("/api/b/1/overview?summary=1",headers=employee).json["total"]==102.7
    assert c.get("/api/b/1/overview?summary=1&period=202607",headers=employee).json["total"]==100.6
    assert c.post("/api/b/2/team",headers=manager,json={}).status_code==409
    print("PASS scoped directory, distinct identities, cross-dept same HR, masked evidence, refunds, role denials",flush=True)

    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            page=browser.new_page(viewport={"width":1376,"height":1000})
            page.set_default_timeout(7500)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{http.server_port}/")
            login(page,"manager")
            def button(title):
                return page.get_by_role("button",name=title,exact=True)
            def capture(suffix):
                page.screenshot(path=ROOT/"tmp"/("team32_"+suffix+".png"))
            directory=page.locator(".teamDirectory")
            expect(directory.locator("tbody tr")).to_have_count(5)
            expect(directory).to_contain_text("部门全员列表")
            expect(directory).to_contain_text("人员明细查询")
            expect(page.locator(".grid.four")).to_have_count(0)
            expect(directory).to_contain_text("18.95 分")
            capture("directory")
            button("本部门扣罚分布如何？").click()
            expect(page.locator("#answer")).to_contain_text("18.95")
            expect(page.locator(".ledger")).to_contain_text("19.25")
            expect(page.locator(".ledger")).to_contain_text("0.3")
            expect(page.locator(".columns button")).to_have_count(5)
            page.locator(".columns button").first.click()
            expect(page.locator("#teamTotal")).to_have_text("11.7 分")
            button("返回人员列表").click()
            directory.locator("summary").click()
            finder=page.get_by_role("searchbox",name="按姓名搜索")
            finder.fill("外")
            button("搜索").click()
            expect(directory).to_contain_text("未找到")
            finder.fill("李")
            button("搜索").click()
            expect(directory.locator("tbody tr")).to_have_count(2)
            directory.locator(".nameLink").first.click()
            expect(page.locator("#teamTotal")).to_have_text("11.7 分")
            expect(page.locator(".deductionCard strong")).to_have_text(["4.2 分","6 分","1.5 分"])
            expect(page.locator("#categoryDetail")).to_be_hidden()
            def card(kind):
                page.locator(f'.deductionCard[data-id="{kind}"]').click()
            panel=page.locator("#categoryDetail")
            card("social")
            expect(panel).to_contain_text("1101")
            expect(panel).to_contain_text("1103")
            expect(panel).not_to_contain_text("9101")
            expect(panel).not_to_contain_text("2101")
            expect(panel).to_contain_text("已撤销")
            capture("person")
            card("own")
            expect(panel).to_contain_text("1202")
            expect(panel).to_contain_text("DEVICE_NUMBER")
            card("audit")
            expect(panel).to_contain_text("八月业务差错通报")
            expect(panel).to_contain_text("未上传")
            expect(page.locator('#main [data-act="detail"],#main [data-act="object"],#main [data-act="exportDetails"]')).to_have_count(0)
            button("单月").click()
            expect(page.locator("#teamTotal")).to_have_text("9.6 分")
            expect(panel).to_contain_text("暂无")
            page.select_option("#teamMonth","202608")
            expect(page.locator("#teamTotal")).to_have_text("2.1 分")
            button("自选区间").click()
            expect(page.locator("#teamTotal")).to_have_text("11.7 分")
            page.select_option("#teamEnd","202607")
            expect(page.locator("#teamTotal")).to_have_text("9.6 分")
            button("返回人员列表").click()
            expect(directory.locator("tbody tr")).to_have_count(2)
            directory.locator(".nameLink").last.click()
            expect(page.locator("#teamTotal")).to_have_text("3.8 分")
            card("social")
            expect(panel).to_contain_text("2101")
            expect(panel).not_to_contain_text("1101")
            page.set_viewport_size({"width":360,"height":870})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            button("返回人员列表").click()
            button("清空").click()
            expect(directory.locator("tbody tr")).to_have_count(5)
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            button("单月").click()
            expect(directory).to_contain_text("12.4 分")
            expect(directory.locator("tbody tr")).to_have_count(5)
            expect(directory).to_contain_text("2 人无记录")
            finder.fill("赵")
            button("搜索").click()
            expect(directory.locator("tbody tr")).to_have_count(1)
            button("查看明细").click()
            expect(page.locator("#main")).to_contain_text("所选账期无已归属扣罚记录")
            expect(page.locator("#teamTotal")).to_have_text("0 分")
            button("返回人员列表").click()
            button("清空").click()
            expect(directory.locator("tbody tr")).to_have_count(5)
            directory.locator(".nameLink").first.click()
            expect(page.locator("#teamTotal")).to_have_text("9.6 分")
            expect(page.locator("#teamMonth")).to_have_value("202607")
            page.click("#logout")
            expect(page.locator("#loginPage")).to_be_visible()
            login(page,"employee")
            expect(page.locator("#deductionTotal")).to_have_text("102.7 分")
            expect(page.locator("#teamSearch")).to_have_count(0)
            assert not errors,errors
            print("PASS Edge search, click both same names, role details, month and range, QA, mobile and logout",flush=True)
        except Exception:
            print(errors,page.locator("#main").inner_text()[:290])
            raise
        finally:
            browser.close()
            http.shutdown()


def legacy(app):
    # Exercise the old batch format on the same disposable synthetic workbooks.
    folder=app.config["SAMPLES"]
    assert folder.parent==ROOT/"tmp" and app.config["DB"]==folder/"samples.sqlite"
    with closing(sqlite3.connect(app.config["DB"])) as db,db:
        payload=json.loads(db.execute("SELECT payload FROM batches WHERE id=1").fetchone()[0])
        del payload["sources"]
        for r in payload["rows"]:
            for key in ("export","lines","line_export"):
                r.pop(key,None)
        db.execute("UPDATE batches SET payload=? WHERE id=1",(json.dumps(payload),))
    init()
    c=app.test_client()
    manager=auth(c,"manager")
    def team(**params):
        return c.post("/api/b/1/team",headers=manager,json=params)
    page=team().json
    assert page["headcount"]==5 and page["total"]==18.95
    p=team(query="李").json["people"][0]
    assert p["total"]==11.7 and p["source"]=="仅本部扣罚汇总"
    record=team(person=p["person"],category="social").json["rows"][0]
    assert record["lines"][0]["effective"]==0 and record["lines"][0]["channel"]=="模拟门店X"
    (folder/"历史.xlsx").write_bytes(b"mismatch")
    init()
    manager=auth(c,"manager")
    assert team().status_code==409
    print("PASS legacy directory, source lookup, selected refund and mismatched workbooks blocked")


if __name__=="__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with sandbox() as app:
        verify(app)
        legacy(app)

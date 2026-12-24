"""Only synthetic source sheets, disposable database and a loopback Edge session."""
import os
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from server import app, BASE, init
from test_login import auth, login
from test_pending import sheet
from test_categories import SOCIAL, OWN
from test_exports import read_book

AUDIT="稽核处罚"


def books():
    summary=[["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量",
              "部门简称","违规涉及事项/渠道备注","扣分分值（/分）","扣罚文件名称","姓名"]]
    social=[["账期","对应渠道经理HR编码","考核类型","渠道编码","业务号码","涉及户数","信誉分值","对应渠道经理名字"]]
    own=[["账期","升档发展人HR人员编码","DEVICE_NUMBER","升档发展人/客户经理"]]
    rank=[["账期","HR编码","岗位","截至2026年9月信誉分得分（分）","队伍排名"],
          [202609,"B","模拟岗位",81,5],[202609,"A","模拟岗位",71,6]]
    def add(month,kind,points,details=(),*,who="A",channel="X"):
        item=str(month%100)+"月先升后降" if kind==OWN else str(month%100)+"月新入网销户"
        name={"A":"甲＊一","B":"乙＊二"}[who]
        summary.append([month,who,item,kind,-points,len(details) or 1,"同部门",channel,
                        -details[0][1] if kind==OWN else None,f"模拟通报{month}{who}",name])
        for tail,amount in details:
            phone="1010000"+tail
            if kind==SOCIAL:
                social.append([month,who,item,channel,phone,1,-amount,name])
            elif kind==OWN:
                own.append([month,who,phone,name])
    add(202607,SOCIAL,3.9,[("1111",.3),("1111",3.6)])
    social[-1][4]="10100011111"
    add(202607,OWN,6,[("2222",3),("2223",3)])
    add(202607,AUDIT,.1)
    add(202608,SOCIAL,.6,[("3333",.3),("3334",.3)])
    add(202608,OWN,1.25,[("4444",1.25)])
    add(202608,AUDIT,2.15)
    add(202701,AUDIT,3.5)
    add(202701,SOCIAL,.5,[("5555",.5)])
    add(202607,SOCIAL,50,channel="Y")
    add(202607,SOCIAL,9.9,[("9999",9.9)],who="B")
    add(202608,OWN,8.9,[("8888",8.9)],who="B")
    add(202612,AUDIT,9.9,who="B")
    return [sheet("汇总",summary),sheet("社会渠道",social),sheet("先升后降",own),sheet("排名",rank)]


def run(folder):
    app.config.update(DB=folder/"range.sqlite",SAMPLES=folder,TESTING=True,JULY=60)
    init()
    c=app.test_client()
    a,e,m=(auth(c,k) for k in ("admin","employee","manager"))
    uploaded=c.post("/api/upload",headers=a,data={"mode":"full","files":books()})
    assert uploaded.status_code==200,uploaded.json
    assert c.get("/api/state",headers=e).json["months"]==["202607","202608","202701"]
    base="/api/b/1/"
    path="from=202607&to=202608"
    def overview(query):
        res=c.get(base+"overview?summary=1&"+query,headers=e)
        assert res.status_code==200,res.json
        assert "rows" not in res.json and "reviews" not in res.json and "evidence" not in res.json
        return res.json
    def totals(query, expected, groups):
        data=overview(query)
        assert [g["points"] for g in data["groups"]]==groups,(query,data)
        assert data["total"]==expected
        for group in data["groups"]:
            rows=c.get(base+"categories/"+group["key"]+"?"+query,headers=e).json["rows"]
            assert len(set(r["id"] for r in rows))==len(rows)
            assert all(r["category"]==group["category"] and r["id"]<=8 for r in rows)
            assert round(sum(r["effective"] for r in rows),5)==group["points"]
        return data
    assert totals("all=1",18,[5,7.25,5.75])["monthlyTotal"]==10
    assert overview("")["total"]==18
    assert totals(path,14,[4.5,7.25,2.25])["monthlyTotal"]==10
    assert totals("from=202608&to=202608",4,[.6,1.25,2.15])["score"]==60
    for bad in ("all=1&period=202607","all=0","all=1&"+path,"from=202607","to=202608","from=&to=202607","from=202608&to=202607",
                "from=202607&to=202612","from=202600&to=202701","from=202607&to=202613",
                path+"&period=202607",path+"&from=202607","period=202607&period=202608"):
        for route in ("overview","categories/social","export/all.xlsx"):
            assert c.get(base+route+"?"+bad,headers=e).status_code==400,(route,bad)
    assert c.get(base+"overview?"+path+"&scorePeriod=202612",headers=e).status_code==400
    for actor in (a,m):
        for route in ("overview","categories/social","export/all.xlsx"):
            assert c.get(base+route+"?"+path,headers=actor).status_code==403
    assert c.get(base+"overview?period=202607",headers=m).json["total"]==19.9
    directory=c.post(base+"team",headers=m,json={"period":"202607"}).json
    assert directory["total"]==19.9 and directory["headcount"]==2
    assert c.post(base+"team",headers=e,json={}).status_code==403
    assert c.get("/preview/team.js").status_code==404
    assert c.get(base+"records/1",headers=m).status_code==403
    for route in ("overview","categories/own","export/all.xlsx"):
        assert c.get(base+route+"?"+path+"&person=P0001",headers=e).status_code==403
    for rid in (9,10,11,12):
        assert c.get(base+f"records/{rid}",headers=e).status_code==403
    def ask(query,**data):
        return c.post(base+"ask?"+query,headers=e,json={"question":"为什么扣分",**data})
    answer=ask(path)
    assert answer.status_code==200 and set(answer.json["evidence"])==set(range(1,7))
    assert ask(path,rid=7).status_code==403 and ask(path,rid=10).status_code==403
    assert ask(path,question="7月扣了多少分").status_code==400
    assert ask("from=202608&to=202701",question="其中哪些",context=answer.json["context"]).status_code==400
    print("PASS synthetic cross-month scopes, invalid inputs, hidden months, pending and other identities")

    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            p=browser.new_page(viewport={"width":1360,"height":924},accept_downloads=True)
            errors=[]
            p.on("pageerror",lambda err:errors.append(str(err)))
            p.goto(f"http://127.0.0.1:{http.server_port}/")
            login(p,"employee")
            total=p.locator("#deductionTotal")
            panel=p.locator("#categoryDetail")
            cards=p.locator(".deductionCard strong")
            def button(text):
                return p.get_by_role("button",name=text,exact=True)
            def card(key):
                p.locator(f'.deductionCard[data-id="{key}"]').click()
            def screenshot(name):
                if os.environ.get("CHECK_RANGE_LAYOUT"):
                    p.screenshot(path=BASE/"tmp"/("range32_"+name+".png"))
            expect(total).to_have_text("18 分")
            expect(cards).to_have_text(["5 分","7.25 分","5.75 分"])
            expect(p.locator(".deductionFilter")).to_contain_text("3 个账期")
            expect(p.locator(".hero h2")).to_have_text("10 分")
            screenshot("all")
            button("单月").click()
            expect(total).to_have_text("10 分")
            expect(p.locator("dialog")).not_to_be_visible()
            expect(p.locator(".deductionItem, #main table")).to_have_count(0)
            expect(p.locator(".hero .value")).to_have_text("60")
            expect(p.locator(".snapshot .value")).to_have_text(["71","6"])
            button("自选区间").click()
            expect(total).to_have_text("18 分")
            expect(panel).to_be_hidden()
            expect(p.locator("#fromMonth option")).to_have_count(3)
            p.select_option("#toMonth","202608")
            expect(total).to_have_text("14 分")
            expect(cards).to_have_text(["4.5 分","7.25 分","2.25 分"])
            expect(p.locator('#fromMonth option[value="202701"]')).to_be_disabled()
            expect(p.locator(".hero h2")).to_have_text("10 分")
            screenshot("overview")
            card("social")
            expect(panel.locator(".phones span")).to_have_text(["•••• 1111","•••• 1111","•••• 3333","•••• 3334"])
            expect(panel.locator(".deductionItem").last).to_contain_text("2026 年 8 月")
            card("own")
            expect(panel.locator(".phones span")).to_have_text(["•••• 2222","•••• 2223","•••• 4444"])
            card("audit")
            expect(panel.locator(".deductionItem")).to_have_count(2)
            expect(panel.locator(".phones span")).to_have_count(0)
            panel.get_by_role("button",name="查看依据").last.click()
            expect(p.locator("dialog")).to_contain_text("模拟通报202608A")
            p.locator("dialog").get_by_role("button",name="提出异议").click()
            p.fill("#reason","审核八月")
            button("提交异议").click()
            expect(panel).to_contain_text("复核中")
            expect(total).to_have_text("14 分")
            def cancel(rid,**data):
                result=c.post(base+f"records/{rid}/resolve",headers=a,
                              json={"decision":"cancel","opinion":"样本复核"+str(rid),**data})
                assert result.status_code==200,result.json
            cancel(6)
            button("刷新").click()
            expect(panel).to_contain_text("样本复核6")
            expect(total).to_have_text("11.85 分")
            expect(p.locator(".hero .value")).to_have_text("60")
            line=c.get(base+"records/1",headers=e).json["lines"][0]
            case=c.post(base+"records/1/submit",headers=e,json={"kind":"lines","reason":"仅第一户","lineIds":[line["id"]]}).json
            cancel(1,caseId=case["caseId"])
            p.reload()
            expect(total).to_have_text("11.55 分")
            expect(cards).to_have_text(["4.2 分","7.25 分","0.1 分"])
            expect(panel).to_be_hidden()
            expect(p.locator("#main")).not_to_contain_text("样本复核")
            expect(p.locator(".hero .value")).to_have_text("60.3")
            expect(p.locator(".hero h2")).to_have_text("9.7 分")
            expect(p.locator(".snapshot .value")).to_have_text(["71","6"])
            card("social")
            expect(panel).to_contain_text("样本复核1")
            expect(panel).not_to_contain_text("样本复核6")
            with p.expect_download() as download:
                button("导出区间全部").click()
            file=download.value
            assert "202607-202608" in file.suggested_filename
            file.save_as(folder/"range.xlsx")
            records,phones=read_book((folder/"range.xlsx").read_bytes())
            assert {r["账期"] for r in records}=={"202607","202608"} and len(records)==6
            assert len(phones)==7 and round(sum(r["有效扣分"] for r in records),5)==11.55
            assert all(r["姓名"]=="甲＊一" for r in records+phones)
            assert totals(path,11.55,[4.2,7.25,.1])["refund"]==.3
            assert totals("from=202608&to=202701",5.85,[1.1,1.25,3.5])["monthlyTotal"]==9.7
            p.select_option("#fromMonth","202608")
            expect(total).to_have_text("1.85 分")
            expect(panel.locator(".phones span")).to_have_text(["•••• 3333","•••• 3334"])
            p.select_option("#toMonth","202701")
            expect(total).to_have_text("5.85 分")
            expect(panel.locator(".phones span")).to_have_text(["•••• 3333","•••• 3334","•••• 5555"])
            button("我为什么被扣分？").click()
            expect(p.locator("#answer")).to_contain_text("5.85 分")
            expect(p.locator(".hero .value")).to_have_text("60.3")
            for w in (390,320):
                p.set_viewport_size({"width":w,"height":920})
                p.evaluate("scrollTo(0,0)")
                screenshot(str(w))
                overflow=p.evaluate("""()=>Array.from(document.querySelectorAll('body *')).filter(el=>
                    el.getBoundingClientRect().right>innerWidth+1).map(el=>el.tagName+'.'+el.className)""")
                assert p.locator("body").evaluate("el=>el.scrollWidth<=innerWidth"),overflow
            button("单月").click()
            expect(total).to_have_text("9.7 分")
            expect(panel.locator(".phones span")).to_have_text(["•••• 1111","•••• 1111"])
            button("全部月份").click()
            expect(total).to_have_text("15.55 分")
            expect(cards).to_have_text(["4.7 分","7.25 分","3.6 分"])
            expect(panel.locator(".phones span")).to_have_count(5)
            p.select_option("#period","202608")
            expect(p.locator(".hero h2")).to_have_text("1.85 分")
            expect(total).to_have_text("15.55 分")
            button("单月").click()
            expect(total).to_have_text("1.85 分")
            p.click("#logout")
            expect(p.locator("#loginPage")).to_be_visible()
            login(p,"employee")
            expect(total).to_have_text("15.55 分")
            expect(p.locator(".hero .value")).to_have_text("60.3")
            expect(panel).to_be_hidden()
            p.click("#logout")
            expect(p.locator("#loginPage")).to_be_visible()
            login(p,"manager")
            expect(p.locator("#main")).to_contain_text("扣罚分布")
            p.locator(".teamDirectory summary").click()
            expect(p.locator("#teamSearch")).to_be_visible()
            button("单月").click()
            expect(p.locator("#main")).to_contain_text("19.6 分")
            expect(p.locator(".grid.four,.metric,.deductionCard")).to_have_count(0)
            expect(p.locator("#main")).to_contain_text("甲＊一")
            expect(p.locator("#main")).not_to_contain_text("1111")
            assert not errors,errors
            print("PASS Edge inclusive endpoints, totals, category-only details, refund isolation, reload, Excel, QA and mobile")
        finally:
            browser.close()
            http.shutdown()


if __name__=="__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    os.environ.pop("DEEPSEEK_API_KEY",None)
    with TemporaryDirectory(dir=BASE/"tmp") as folder:
        run(Path(folder))

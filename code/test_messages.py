"""Exercise only an ephemeral database, local HTTP server and invented assessment rows."""
from contextlib import closing
from io import BytesIO
import logging
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from openpyxl import Workbook
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from server import BASE, app, init
from test_login import auth, login


def workbook(prefix):
    book=Workbook()
    sheet=book.active
    sheet.append(["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","部门简称","统计用队伍名称"])
    for code,dept,points in [("A","测试甲",3.9),("B","测试乙",2),("C","测试丙",1),("A","测试甲",3)]:
        sheet.append(["202607",prefix+code,"验收事项","稽核处罚",-points,1,dept,"演示岗位"])
    data=BytesIO()
    book.save(data)
    data.seek(0)
    return data


def run(tmp):
    app.config.update(TESTING=True,DB=tmp/"mail.sqlite",SAMPLES=tmp/"no-files",JULY=60)
    init()
    c=app.test_client()
    admin=auth(c,"admin")
    staff=auth(c,"employee")
    manager=auth(c,"manager")
    def upload(prefix):
        res=c.post("/api/upload",headers=admin,data={"mode":"replace","files":(workbook(prefix),"测试.xlsx")})
        assert res.status_code==200,res.json
        return res.json["preview"]["id"]
    def events():
        return c.get("/api/events",headers=admin).json["events"]
    def messages():
        return c.get("/api/inbox",headers=staff).json["messages"]
    def counts():
        with closing(sqlite3.connect(app.config["DB"])) as db:
            return tuple(db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in
                         ("notifications","deliveries","business_events"))
    def sql(statement):
        with closing(sqlite3.connect(app.config["DB"])) as db,db:
            db.execute(statement)

    assert upload("SIM-")==1
    assert c.get("/api/state",headers=admin).json["active"]==1
    assert c.get("/api/b/2/recipients",headers=admin).status_code==409
    recipients=c.get("/api/b/1/recipients",headers=admin).json["people"]
    assert len(recipients)==3 and recipients[0]["records"]==[1,4] and "SIM-" not in str(recipients)
    initial=events()
    endpoint="/api/b/1/notifications"
    example=dict(title="测试",content="仅临时库",scope="selected",people=["P0001"],request_id="sample-00000000001")
    for change in [dict(title=" "),dict(content=""),dict(title="x"*81),dict(content="x"*2001),
                   dict(people=[]),dict(people=["P0001","P9999"]),dict(scope="all"),dict(scope="bad")]:
        assert c.post(endpoint,headers=admin,json={**example,**change}).status_code==400
    for who in (staff,manager):
        assert c.get("/api/b/1/recipients",headers=who).status_code==403
        assert c.post(endpoint,headers=who,json=example).status_code==403
        assert c.get("/api/events",headers=who).status_code==403
    for who in (manager,admin):
        assert c.get("/api/inbox",headers=who).status_code==403
    assert c.get("/api/inbox?person=P0002",headers=staff).status_code==403
    assert events()==initial and not messages()
    print("PASS invalid, empty, unpublished, staff and manager checks; no deliveries or events",flush=True)

    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        url=f"http://127.0.0.1:{http.server_port}/"
        browser=pw.chromium.launch(channel="msedge",headless=True)
        ctx=browser.new_context(viewport={"width":1380,"height":940})
        errors=[]
        def page():
            p=ctx.new_page()
            p.set_default_timeout(6000)
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.goto(url)
            return p
        a,e=page(),page()
        login(a,"admin")
        login(e,"employee")
        def click(label):
            a.get_by_role("button",name=label,exact=True).first.click()
        def issue(pid):
            with a.expect_response("**/access") as response:
                a.locator('#mailDelivered button[value="'+pid+'"]').click()
            assert response.value.ok
            credentials=response.value.json()
            expect(a.locator("#mailAccess")).to_contain_text(credentials["username"])
            return credentials
        def read_only_login(credentials):
            p=page()
            p.fill("#username",credentials["username"])
            p.fill("#password",credentials["code"])
            p.click("#enter")
            expect(p.locator("#main h1")).to_have_text("我的站内通知")
            expect(p.locator("#main")).not_to_contain_text("扣罚记录")
            assert c.post("/api/login",json=dict(username=credentials["username"],password=credentials["code"])).status_code==401
            return p

        expect(e.locator("#inbox")).to_contain_text("暂无站内通知")
        click("发送通知")
        expect(a.locator(".mailScope")).to_contain_text("生效批次 #1")
        expect(a.locator("#mailChoices label")).to_have_count(3)
        click("预览通知")
        expect(a.locator("#modalError")).to_contain_text("至少选择")
        templates=set()
        for i in ("0","1","2"):
            a.select_option("#mailTemplate",i)
            templates.add(a.locator("#mailTitle").input_value())
            assert a.locator("#mailText").input_value()
        assert len(templates)==3
        a.fill("#mailTitle","验收专属提醒")
        a.fill("#mailText","第一行\n第二行 <b>按文本展示</b>")
        a.fill("#mailChoices input[type=search]","#4")
        a.locator("#mailChoices input[value=P0001]").check()
        a.fill("#mailChoices input[type=search]","测试乙")
        a.locator("#mailChoices input[value=P0002]").check()
        click("预览通知")
        expect(a.locator("#mailTargets .mailList>div")).to_have_count(2)
        expect(a.locator("#mailCheck")).not_to_contain_text("P0003")
        assert events()==initial and not messages()
        click("返回编辑")
        expect(a.locator("#mailTitle")).to_have_value("验收专属提醒")
        a.fill("#mailTitle","编辑后专属提醒")
        click("预览通知")
        with a.expect_response("**/notifications") as sent:
            click("确认发送")
        assert sent.value.ok
        first=sent.value.json()
        assert first["count"]==2 and first["batch"]==1
        eid=first["id"]
        expect(e.locator("#inbox")).to_contain_text("编辑后专属提醒")
        expect(e.locator("#inbox p")).to_have_text("第一行\n第二行 <b>按文本展示</b>")
        expect(e.locator("#inbox p b")).to_have_count(0)
        click("完成")
        click("业务交互日志")
        expect(a.locator("#eventRows")).to_contain_text("指定员工 · 2 人")
        latest=events()[0]
        assert latest["event"]=="发送站内通知" and latest["time"]==first["time"]==messages()[0]["time"]
        assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}",first["time"])
        body=sent.value.request.post_data_json
        assert c.post(endpoint,headers=admin,json=body).json==first
        assert c.post(endpoint,headers=admin,json={**body,"title":"换标题"}).status_code==409
        assert counts()==(1,2,len(initial)+1)
        detail=f"/api/notifications/{eid}"
        for who in (manager,staff):
            assert c.get(detail,headers=who).status_code==403
            assert c.post(detail+"/access",headers=who,json={"person":"P0001"}).status_code==403
        assert c.post(detail+"/access",headers=admin,json={"person":"P0003"}).status_code==400
        a.locator("#eventRows").get_by_role("button",name="收件明细").click()
        second=read_only_login(issue("P0002"))
        expect(second.locator("#inbox")).to_contain_text("编辑后专属提醒")
        second.reload()
        expect(second.locator("#inbox")).to_contain_text("编辑后专属提醒")
        click("×")
        print("PASS templates, edit after preview, 2 of 3 delivered, matching log time, login, replay, escaped text",flush=True)

        sql("""CREATE TRIGGER fail_delivery BEFORE INSERT ON deliveries WHEN NEW.person='P0002'
             BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
        click("发送通知")
        a.select_option("#mailScope","all")
        a.fill("#mailTitle","隔离库全员通知")
        a.fill("#mailText","所有模拟员工均可查看")
        click("预览通知")
        with a.expect_response("**/notifications") as failed:
            click("确认发送")
        assert failed.value.status==500
        expect(a.locator("#modalError")).to_contain_text("保存失败")
        assert counts()==(1,2,len(initial)+1) and len(messages())==1
        sql("DROP TRIGGER fail_delivery")
        click("确认发送")
        expect(a.locator("#modal")).to_contain_text("3 个员工收件箱")
        expect(second.locator("#inbox")).to_contain_text("隔离库全员通知")
        a.locator("dialog").get_by_role("button",name="收件明细").click()
        third=read_only_login(issue("P0003"))
        expect(third.locator("#inbox")).to_contain_text("隔离库全员通知")
        expect(third.locator("#inbox")).not_to_contain_text("编辑后专属提醒")
        third.click("#logout")
        expect(third.locator("#loginPage")).to_be_visible()
        click("×")
        expect(a.locator("#eventRows")).to_contain_text("本批次涉及员工 · 3 人")
        assert counts()==(2,5,len(initial)+2)
        e.click("#logout")
        login(e,"employee")
        expect(e.locator("#inbox")).to_contain_text("隔离库全员通知")
        expect(e.locator("#inbox")).to_contain_text("编辑后专属提醒")
        print("PASS injected delivery failure rolls back, retry, all, third only gets all, logout and re-login",flush=True)
        assert not errors,errors
        browser.close()
        http.shutdown()

    init()
    staff,admin=auth(c,"employee"),auth(c,"admin")
    assert len(messages())==2 and len(events())==len(initial)+2
    assert upload("OTHER-")==2
    assert not messages()  # P0001 was reused in the new batch.
    assert c.post(endpoint,headers=admin,json=example).status_code==409
    assert counts()==(2,5,len(initial)+3)
    data=c.post(detail+"/access",headers=admin,json={"person":"P0002"}).json
    auth_result=c.post("/api/login",json={"username":data["username"],"password":data["code"]})
    mailbox={"X-Demo-Session":auth_result.json["token"]}
    result=c.get("/api/inbox",headers=mailbox).json
    assert result["batch"]==1 and result["person"]=="P0002" and len(result["messages"])==2
    for path in ("b/2/overview","b/1/records/1","events","b/2/recipients","inbox?person=P0003"):
        assert c.get("/api/"+path,headers=mailbox).status_code==403
    print("PASS restart persistence, stale batch, reused employee numbers, inbox-only permissions",flush=True)


if __name__=="__main__":
    os.environ.pop("DEEPSEEK_API_KEY",None)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/"tmp") as folder:
        run(Path(folder))

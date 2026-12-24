"""Synthetic workbooks only. No requests to the running demo or external services."""
from contextlib import closing
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from openpyxl import Workbook
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from server import BASE, app, init, payload
from test_login import login, auth


def sheet(name, rows):
    book=Workbook()
    ws=book.active
    ws.title=name
    for values in rows:
        ws.append(values)
    stream=BytesIO()
    book.save(stream)
    stream.seek(0)
    return stream,name+".xlsx"


def summary(mixed):
    header=["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","部门简称","统计用队伍名称"]
    rows=[["202607",key,"7月先升后降","自有人员违规",-3,1,"测试甲","测试岗"] for key in ("A","B")]
    if mixed:
        rows.insert(0,["202607","A","测试核对","稽核处罚",-3.9,1,"测试甲","测试岗"])
        rows.append(["202607","C","测试事项","稽核处罚",-2,1,"测试乙","测试岗"])
    return sheet("测试汇总",[header]+rows)


def details(verified):
    rows=[["升档发展人HR人员编码","升档受理人HR人员编码","DEVICE_NUMBER"]]
    for i,key in enumerate(("A","B")):
        rows.append([key if verified else "OTHER-"+key,key,"0000000123"+str(i)])
    return sheet("2026年7月先升后降",rows)


def run(tmp):
    app.config.update(DB=tmp/"pending.sqlite",SAMPLES=tmp,TESTING=True,JULY=60)
    init()
    client=app.test_client()
    admin,employee,manager=[auth(client,role) for role in ("admin","employee","manager")]
    def upload(files):
        result=client.post("/api/upload",headers=admin,data={"mode":"update","files":files})
        assert result.status_code==200,result.json
        return result.json["active"]
    def read(path,who=admin):
        r=client.get("/api/"+path,headers=who)
        assert r.status_code==200,(path,r.json)
        return r.json
    def events():
        return [e for e in read("events")["events"] if e["event"]=="发送站内通知"]
    def get_batch(bid):
        with closing(sqlite3.connect(app.config["DB"])) as db:
            return json.loads(db.execute("SELECT payload FROM batches WHERE id=?",(bid,)).fetchone()[0])
    assert upload([summary(True),details(False)])==1
    preview=read("state")["preview"]
    assert len(preview["pending"])==2 and preview["deductions"]["total"]==11.9
    def verify_scope():
        emp=read("b/1/overview",employee)
        assert [r["id"] for r in emp["rows"]]==[1] and emp["total"]==3.9
        assert read("b/1/overview",manager)["total"]==3.9
        recipients=read("b/1/recipients")["people"]
        assert {p["id"]:p["records"] for p in recipients}=={"P0001":[1],"P0003":[4]}
        for rid in (2,3):
            path=f"/api/b/1/records/{rid}"
            assert client.get(path,headers=admin).json["status"]=="待稽核核对"
            for who in (employee,manager):
                assert client.get(path,headers=who).status_code==403
                assert client.get(path+"/notice",headers=who).status_code==403
                assert client.post("/api/b/1/ask",headers=who,json={"question":"为什么扣分","rid":rid}).status_code==403
                for kind in ("confirm","appeal"):
                    assert client.post(path+"/submit",headers=who,json={"kind":kind,"reason":"测试"}).status_code==403
        answer=client.post("/api/b/1/ask",headers=employee,json={"question":"我为什么被扣分"}).json
        assert answer["evidence"]==[1]
    verify_scope()
    data=get_batch(1)
    assert all(data["rows"][i]["person"] is None for i in (1,2))
    # Older payloads contain a person number even for a disputed row.
    data["rows"][1]["person"]="P0001"
    data["rows"][2]["person"]="P0002"
    with closing(sqlite3.connect(app.config["DB"])) as db,db:
        db.execute("UPDATE batches SET payload=? WHERE id=1",(json.dumps(data),))
        db.execute("INSERT INTO actions(batch,rid,reason,submitted) VALUES(1,2,'历史模拟申诉','test')")
    payload.cache_clear()
    verify_scope()
    res=client.post("/api/b/1/records/2/resolve",headers=admin,json={"decision":"cancel","opinion":"测试"})
    assert res.status_code==409 and "待核" in res.json["error"]
    item=dict(request_id="pending-test-0001",title="模拟提醒",content="隔离样本",scope="selected",people=["P0002"])
    assert client.post("/api/b/1/notifications",headers=admin,json=item).status_code==400
    assert not events() and not read("inbox",employee)["messages"]
    print("PASS new and legacy disputed rows admin-only, totals, questions, evidence, actions and recipients",flush=True)

    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        try:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            ctx=browser.new_context()
            def open_page(role):
                p=ctx.new_page()
                p.goto(f"http://127.0.0.1:{http.server_port}/")
                login(p,role)
                return p
            a=open_page("admin")
            e=open_page("employee")
            m=open_page("manager")
            expect(e.locator("#categoryDetail")).to_be_hidden()
            e.locator('.deductionCard[data-id="audit"]').click()
            expect(e.locator(".deductionItem")).to_have_count(1)
            expect(m.locator(".teamDirectory .row b")).to_have_text("3.9 分")
            expect(m.locator(".nameLink")).to_have_count(1)
            a.get_by_role("button",name="待核记录 · 2").click()
            expect(a.locator("#main table tbody tr")).to_have_count(2)
            a.get_by_role("button",name="核对依据").first.click()
            expect(a.locator("dialog")).to_contain_text("未匹配到明细")
            a.get_by_role("button",name="×").click()
            a.get_by_role("button",name="发送通知").click()
            a.select_option("#mailScope","all")
            a.fill("#mailTitle","核验范围")
            a.fill("#mailText","只投递给有有效扣罚记录的模拟员工")
            a.click("#mailPreview")
            expect(a.locator("#mailCheck")).to_contain_text("实际收件 2 人")
            expect(a.locator("#mailCheck")).not_to_contain_text("P0002")
            assert not events()
            a.click("#mailSend")
            expect(a.locator("#modal")).to_contain_text("2 个员工收件箱")
            expect(e.locator("#inbox")).to_contain_text("核验范围")
            assert len(events())==1 and events()[0]["time"]==read("inbox",employee)["messages"][0]["time"]
            assert {p["id"] for p in read("notifications/"+str(events()[0]["id"]))["people"]}=={"P0001","P0003"}
            browser.close()
        finally:
            http.shutdown()
    assert upload([details(True)])==2
    assert read("state")["preview"]["pending"]==[]
    assert read("b/2/overview",employee)["total"]==6.9 and read("b/2/overview",manager)["total"]==9.9
    assert read("b/2/records/2",employee)["evidence"]==["•••• 1230"]
    assert len(read("b/2/recipients")["people"])==3 and len(events())==1
    assert get_batch(1)==data
    with closing(sqlite3.connect(app.config["DB"])) as db:
        assert db.execute("SELECT batch,rid,reason,published FROM actions").fetchall()==[(1,2,"历史模拟申诉",None)]
    print("PASS admin verification, manual delivery only, correction via replacement details, history intact",flush=True)

    app.config.update(DB=tmp/"only_pending.sqlite")
    init()
    admin.update(auth(client,"admin"))
    employee.update(auth(client,"employee"))
    manager.update(auth(client,"manager"))
    assert upload([summary(False),details(False)])==1
    assert read("state",employee)["missing"] and not read("b/1/recipients")["people"]
    assert not read("b/1/overview",employee)["rows"] and not read("b/1/overview",employee)["low"]
    assert read("b/1/overview",manager)["total"]==0
    assert client.post("/api/b/1/notifications",headers=admin,json={**item,"scope":"all","people":[]}).status_code==400
    assert not events()
    assert upload([details(True)])==2
    assert read("b/2/overview",employee)["total"]==3 and len(read("b/2/recipients")["people"])==2
    print("PASS pending-only batch, empty audience, no low-score alert, activation after correction",flush=True)


if __name__=="__main__":
    os.environ.pop("DEEPSEEK_API_KEY",None)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/"tmp") as tmp:
        run(Path(tmp))

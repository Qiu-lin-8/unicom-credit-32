"""No live requests. Use a synthetic workbook, independent database and random loopback port."""
import json
import logging
import os
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from openpyxl import load_workbook
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from server import BASE, app, init
from test_login import auth, login
from test_messages import workbook


def changed_book(points, *, exclude=False):
    book = load_workbook(workbook("SIM-"))
    s = book.active
    rows = list(s.values)
    s.delete_rows(2,4)
    for index in ([2,3] if exclude else [2,3,4,1]):
        values = list(rows[index])
        if index == 2:
            values[4] = -3.9  # The first 3.9 now belongs to somebody else.
        if index == 4:
            values[4] = -points
        s.append(values)
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def run(folder):
    app.config.update(DB=folder/"effective.sqlite",SAMPLES=folder,TESTING=True,JULY=58)
    init()
    c=app.test_client()
    admin,staff,manager=[auth(c,r) for r in ("admin","employee","manager")]
    def post(path,body,who=None):
        return c.post("/api/"+path,headers=who or admin,json=body)
    def read(path,who=None):
        r=c.get("/api/"+path,headers=who or admin)
        assert r.status_code==200,(path,r.json)
        return r.json
    def upload(data,base,who=None):
        return c.post("/api/upload",headers=who or admin,data={"base":str(base),"mode":"update",
                                                      "files":(BytesIO(data),"测试汇总.xlsx")})
    def snapshot():
        with closing(sqlite3.connect(app.config["DB"])) as db:
            return [db.execute("SELECT * FROM "+table+" ORDER BY rowid").fetchall()
                    for table in ("batches","actions","business_events")]
    initial=workbook("SIM-").getvalue()
    assert upload(initial,0).status_code==200
    assert read("state")["active"]==1, "upload must take effect immediately"
    assert read("state",staff)["active"]==1
    assert read("b/1/overview",manager)["total"]==6.9
    assert post("b/1/records/1/submit",dict(kind="appeal",reason="测试撤销"),staff).status_code==200
    assert post("b/1/records/1/resolve",dict(decision="cancel",opinion="撤销测试"),admin).status_code==200
    assert post("b/1/records/4/submit",dict(kind="appeal",reason="待处理"),staff).status_code==200
    # A legacy draft with a different owner must never become the active batch or the merge base.
    with closing(sqlite3.connect(app.config["DB"])) as db,db:
        draft=json.loads(db.execute("SELECT payload FROM batches WHERE id=1").fetchone()[0])
        draft["demo"]="P0002"
        draft["sources"]["扣罚汇总"][0]["data"][0]["period"]="202611"
        db.execute("INSERT INTO batches(payload,created) VALUES(?,?)",(json.dumps(draft),"legacy"))
    init()
    admin,staff,manager=[auth(c,r) for r in ("admin","employee","manager")]
    before=snapshot()
    assert read("state")["preview"]["id"]==read("state",staff)["active"]==1
    assert post("b/2/publish",{"confirmed":True}).status_code==404
    for who in (staff,manager):
        assert upload(initial,1,who).status_code==403
        assert post("samples",{},who).status_code==403
    assert upload(b"bad",1).status_code==400
    assert upload(initial,2).status_code==409
    assert snapshot()==before
    print("PASS immediate upload, old draft inert, legacy route removed, invalid/unauthorized writes unchanged",flush=True)

    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        try:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            ctx=browser.new_context(viewport={"width":1440,"height":940})
            errors=[]
            def open_role(role):
                page=ctx.new_page()
                page.on("pageerror",lambda err:errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{http.server_port}/")
                login(page,role)
                return page
            a,e,m=map(open_role,("admin","employee","manager"))
            expect(a.locator("#main")).not_to_contain_text("发布核对版")
            expect(a.locator("#main")).to_contain_text("当前生效")
            expect(e.locator(".hero .value")).to_have_text("61.9")
            expect(m.locator(".teamDirectory .row b")).to_have_text("3 分")
            m.locator(".teamDirectory summary").click()
            m.locator(".nameLink").click()
            expect(m.locator("#teamTotal")).to_have_text("3 分")
            def put(data):
                a.get_by_role("button",name="上传表格").click()
                expect(a.locator("dialog")).to_contain_text("立即生效")
                with a.expect_file_chooser() as chooser:
                    a.get_by_role("button",name="选择 Excel 文件").click()
                with a.expect_response("**/api/upload") as upload_result:
                    chooser.value.set_files({"name":"测试汇总.xlsx","mimeType":"application/octet-stream","buffer":data})
                assert upload_result.value.ok,upload_result.value.text()[:200]
                expect(a.locator("dialog")).not_to_be_visible()
            put(changed_book(3))
            expect(m.locator(".heading")).to_contain_text("批次 #3")
            expect(m.locator(".teamDirectory .row b")).to_have_text("3 分")
            expect(m.locator("#teamTotal")).to_have_count(0)
            expect(a.locator(".heading")).to_contain_text("批次 #3")
            expect(e.locator(".heading")).to_contain_text("批次 #3")
            expect(e.locator(".hero .value")).to_have_text("61.9")
            assert read("state")["months"]==["202607"]
            assert read("b/3/records/4",staff)["action"]["refund"]==3.9
            assert read("b/3/records/3",staff)["action"]["reason"]=="待处理"
            assert c.get("/api/b/3/records/1",headers=staff).status_code==403
            assert post("b/3/records/1/submit",dict(kind="confirm"),staff).status_code==403
            assert post("b/1/records/4/submit",dict(kind="confirm"),staff).status_code==409
            assert c.get("/api/b/1/overview",headers=manager).status_code==409
            assert c.get("/api/b/3/records/4",headers=manager).status_code==403
            assert post("b/3/records/4/resolve",dict(decision="cancel",opinion="重复")).status_code==409
            put(changed_book(5))
            expect(a.locator(".metric strong").first).to_have_text("13.8分")
            expect(m.locator(".teamDirectory .row b")).to_have_text("5 分")
            expect(e.locator(".heading")).to_contain_text("批次 #4")
            expect(e.locator("#deductionTotal")).to_have_text("5 分")
            e.locator('.deductionCard[data-id="audit"]').click()
            e.locator('[data-act="object"][data-id="3"]').click()
            e.fill("#reason","新批次本人异议")
            e.get_by_role("button",name="提交异议").click()
            expect(e.locator("#main")).to_contain_text("复核中")
            a.get_by_role("button",name="申诉复核",exact=False).first.click()
            a.get_by_role("button",name="进入复核").click()
            expect(a.locator("dialog")).to_contain_text("新批次本人异议")
            a.select_option("#decision","keep")
            a.fill("#opinion","复核通过，维持")
            a.get_by_role("button",name="发布正式结果").click()
            expect(a.locator("dialog")).not_to_be_visible()
            e.reload()
            e.locator('.deductionCard[data-id="audit"]').click()
            expect(e.locator("#categoryDetail")).to_contain_text("复核通过，维持")
            assert not errors,errors
            browser.close()
        finally:
            http.shutdown()
    print("PASS automatic 3-role refresh, reorder and owner isolation, refund and pending appeal, changed record and review",flush=True)
    after=snapshot()
    for old,new in zip(before,after):
        assert new[:len(old)]==old
    assert not any(r[3] in ("发布核对版","发送站内通知") for r in after[2])
    assert upload(changed_book(0,exclude=True),4).status_code==200
    assert post("b/5/team",{},manager).json["people"]==[]
    assert not read("b/5/overview",staff)["rows"] and read("b/5/overview",manager)["total"]==0
    assert post("b/5/records/1/submit",dict(kind="appeal",reason="其他"),staff).status_code==403
    assert upload(changed_book(6),5).status_code==200
    assert len(read("b/6/overview",staff)["rows"])==2
    assert read("state")["active"]==6
    print("PASS original snapshots intact; no automatic notices; missing employee and department do not switch owners",flush=True)


if __name__=="__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    os.environ.pop("DEEPSEEK_API_KEY",None)
    with TemporaryDirectory(dir=BASE/"tmp") as folder:
        run(Path(folder))

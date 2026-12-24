"""Use the disposable preview and a mocked Stream session. Never sends a message."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import asyncio
import logging
import json
import os
from threading import Thread

from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright, expect
from preview import ROOT, sandbox, auth
from test_login import login
from ding_stream import Inbox, UNBOUND, main
import dingtalk_stream as sdk

def check(app):
    c = app.test_client()
    e = auth(c,"employee")
    def ask(q,ctx=None,headers=e,period="all=1"):
        return c.post("/api/b/1/ask?"+period,headers=headers,
            json={"guided":True,"question":q,**({"context":ctx} if ctx else {})})
    a=ask("7 月为什么扣了我 3.9 分？")
    assert a.status_code==200,a.json
    a=a.json
    assert a["evidence"]==[1] and a["stats"]==dict(original=3.9,effective=3.6,refund=.3,count=1)
    assert "第 2 行" in a["text"] and "0.3 分（已撤销）" in a["text"]
    assert ask("七月哪里被扣分了").json["stats"]["effective"]==100.6
    assert ask("这笔退了多少分？",a["context"]).json["evidence"]==[1]
    assert ask("这笔退了多少分？",a["context"],period="period=202608").status_code==400
    assert ask("这笔退了多少分？",a["context"]+"x").status_code==400
    assert ask("7 月扣在哪里？").json["stats"]["effective"]==100.6
    assert ask("8月扣得最多的是哪笔").json["evidence"]==[3]
    assert ask("为什么扣了我99分").status_code==400
    assert ask("8月扣了多少",period="period=202607").status_code==400
    assert ask("查同事扣分").status_code==403
    assert ask("查扣分",headers=auth(c,"manager")).status_code==403
    assert ask("查扣分",headers=auth(c,"admin")).status_code==403
    assert not ask("查 #5 的依据").json["evidence"]
    assert ask("查 #1 的依据").json["evidence"]==[1]
    assert not any(t in str(a) for t in ["1101","1102","申请说明","隔离内部复核原文"])
    print("PASS employee scope, month, evidence, follow-up, identity and totals",flush=True)
    db=app.config["DB"]
    bindings={"uA":"FIX-A","uB":"FIX-B","uC":"NO_MATCH"}
    box=Inbox(db,"testCo","demoBot",bindings)
    def msg(q="7月为什么扣了我3.9分",staff="uA",**extra):
        return dict({"conversationType":"1","senderCorpId":"testCo","robotCode":"demoBot",
             "msgtype":"text","text":{"content":q},"senderStaffId":staff,
             "sessionWebhook":"https://oapi.dingtalk.com/robot/sendBySession?session=synthetic"},**extra)
    result=box.answer(msg())
    assert result.startswith(a["text"]),result
    assert "返还 0.3 分" in box.answer(msg("这笔返还了多少分"))
    assert "请先" in box.answer(msg("这笔返还了多少分","uB"))
    assert "0.8 分" in box.answer(msg("7月扣在哪里？","uB"))
    assert "没有" in box.answer(msg("查 #1 的依据","uB"))
    assert "仅能" in box.answer(msg("查同事的扣分"))
    assert box.answer(msg(staff="uC"))==box.answer(msg(staff="unknown"))==UNBOUND
    for key,val in [("conversationType","2"),("senderCorpId","other"),("robotCode","other"),("msgtype","picture")]:
        assert box.answer(msg(**{key:val})) is None
    cfg=Path(app.config["SAMPLES"])/"mock-binding.json"
    cfg.write_text(json.dumps(bindings))
    with patch.dict(os.environ,dict(DING_CLIENT_ID="example",DING_CLIENT_SECRET="testonly",
            DING_ROBOT_CODE="demoBot",DING_CORP_ID="testCo",YUJIAN_BINDINGS=str(cfg))), \
            patch.object(sdk,"DingTalkStreamClient") as client,patch("requests.post") as send:
        main()
        handler=client.return_value.register_callback_handler.call_args.args[1]
        send.return_value.status_code=200
        send.return_value.json.return_value={"errcode":0}
        for item in [msg(conversationType="2"),msg(sessionWebhook="https://invalid.example/path"),msg()]:
            code,_=asyncio.run(handler.process(SimpleNamespace(data=item)))
            assert code==200
        assert send.call_count==1
        assert send.call_args.kwargs["json"]["text"]["content"]==result
    print("PASS isolated DingTalk private message, different employees, wrong tenant and mock response",flush=True)

def browser_check(app):
    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            p=browser.new_page(viewport={"width":1360,"height":960},reduced_motion="reduce")
            p.set_default_timeout(6000)
            errors=[]
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.goto(f"http://127.0.0.1:{http.server_port}/")
            login(p,"employee")
            expect(p.locator("#deductionTotal")).to_have_text("102.7 分")
            p.screenshot(path=ROOT/"tmp"/"staff-home.png")
            q=p.get_by_role("textbox",name="问题")
            q.fill("7月为什么扣了我3.9分？")
            q.press("Enter")
            expect(p.locator(".mathReceipt")).to_contain_text("3.6")
            q.fill("这笔返还了多少分？")
            p.get_by_role("button",name="提问",exact=True).click()
            expect(p.locator(".mathReceipt")).to_have_count(2)
            p.locator(".proofTile button").first.click()
            expect(p.locator("dialog")).to_contain_text("1101")
            expect(p.locator("dialog")).to_contain_text("已撤销")
            p.get_by_role("button",name="×").click()
            p.locator(".timeline button").last.click()
            expect(p.locator("#deductionTotal")).to_have_text("2.1 分")
            p.get_by_role("button",name="全部月份",exact=True).click()
            expect(p.locator("#deductionTotal")).to_have_text("102.7 分")
            p.set_viewport_size({"width":390,"height":860})
            p.get_by_role("button",name="为什么扣了我 3.9 分？",exact=True).click()
            expect(p.locator(".mathReceipt")).to_contain_text("3.6")
            p.screenshot(path=ROOT/"tmp"/"staff-mobile.png")
            for w in (320,390,755,950,1200):
                p.set_viewport_size({"width":w,"height":840})
                assert p.locator("body").evaluate("e=>e.scrollWidth<=innerWidth"),w
            assert not errors, errors
            print("PASS charts, employee lookup, follow-up and detail on desktop and mobile",flush=True)
        finally:
            browser.close()
            http.shutdown()

if __name__=="__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with sandbox() as app:
        check(app)
        browser_check(app)


"""Isolated threshold, concurrency and model-payload checks using the imported fixture."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
import json
import os
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from server import BASE, app, init
from test_login import login, auth as login_headers

def test_boundary(directory):
    with closing(sqlite3.connect(app.config["DB"])) as db:
        row = db.execute("SELECT payload FROM batches WHERE published IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        assert row, "Run test_browser.py before this test"
    app.config.update(DB=directory+"/limits.sqlite", JULY=60)
    init()
    d = json.loads(row[0])
    with closing(sqlite3.connect(app.config["DB"])) as db:
        db.execute("INSERT INTO batches(id,digest,payload,published) VALUES(1,'test',?,'test')",row)
        db.commit()
    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width":1366,"height":900})
        page.goto(f"http://127.0.0.1:{http.server_port}/#employee")
        login(page,"employee")
        expect(page.locator(".hero .value")).to_have_text("60")
        expect(page.locator(".hero")).to_contain_text("未触发提醒")
        expect(page.locator("dialog")).not_to_be_visible()
        page.reload()
        expect(page.locator(".hero .value")).to_have_text("60")
        expect(page.locator("dialog")).not_to_be_visible()
        page.screenshot(path=BASE/"output"/"06_六十分边界.png")
        app.config["JULY"]=59.99
        page.reload()
        expect(page.locator("dialog")).to_be_visible()
        expect(page.locator("dialog")).to_contain_text("59.99")
        browser.close()
        http.shutdown()
        print("PASS: browser 60 no popup before and after reload, 59.99 popup")
    app.config["JULY"]=58
    def auth(role):
        return login_headers(client,role)
    client=app.test_client()
    emp=auth("employee")
    admin=auth("admin")
    path="/api/b/1/records/"+str(d["demo_row"])
    reason="异议原文仅留本机，怀疑重复"
    assert client.post(path+"/submit",headers=emp,json={"kind":"appeal","reason":reason}).status_code==200
    with patch.dict(os.environ,{"DEEPSEEK_API_KEY":"dummy-for-local-mock"}), patch("assistant_ai.urllib.request.urlopen") as remote:
        remote.side_effect=lambda *a,**kw:io.BytesIO(b'{"choices":[{"message":{"content":"sample"}}]}')
        assert client.post("/api/b/1/ask",headers=emp,json={"question":"查其他人的扣分"}).status_code==403
        assert client.get(path+"/summary",headers=emp).status_code==403
        assert remote.call_count==0
        question="为什么扣了我 3.9 分？"
        response=client.post("/api/b/1/ask",headers=emp,json={"question":question}).get_json()
        assert response["source"]=="本地规则" and response["evidence"]==[d["demo_row"]]
        assert remote.call_count==0
        assert client.get(path+"/summary",headers=admin).json["source"]=="DeepSeek"
        from assistant_ai import mapping_advice
        assert mapping_advice()["source"]=="DeepSeek"
        for item in remote.call_args_list:
            facts=json.loads(json.loads(item.args[0].data)["messages"][1]["content"])
            raw=str(facts)
            assert not any(v in raw for v in (reason,question,d["demo"],"••••",d["department"],".xlsx"))
        remote.side_effect=TimeoutError
        assert client.get(path+"/summary",headers=admin).json["source"]=="本地规则"
        print("PASS: offline questions; denied before model; mocked summary/mapping payloads and timeout fallback")
    def publish(_):
        with app.test_client() as c:
            return c.post(path+"/resolve",headers=admin,json={"decision":"cancel","opinion":"撤销测试"}).status_code
    with ThreadPoolExecutor(max_workers=8) as pool:
        codes=list(pool.map(publish,range(8)))
    result=client.get("/api/b/1/overview",headers=emp).json
    assert codes.count(200)==1 and codes.count(409)==7 and result["score"]==61.9 and not result["low"]
    print("PASS: concurrent publish",codes,"score",result["score"])
    second="/api/b/1/records/"+str(result["rows"][1]["id"])
    assert client.post(second+"/submit",headers=emp,json={"kind":"appeal","reason":"核对户数"}).status_code==200
    assert client.post(second+"/resolve",headers=admin,json={"decision":"keep","opinion":"确认原扣分"}).json["refund"]==0
    assert client.get("/api/b/1/overview",headers=emp).json["score"]==61.9
    ask = "/api/b/1/ask?period=202607"
    first = client.post(ask, headers=emp, json={"question":"为什么扣了 12 分"}).json
    assert len(first["evidence"]) == 8 and d["demo_row"] not in first["evidence"]
    assert "扣 12 分" in first["text"]
    follow = {"question":"这里面哪几笔是降套", "context":first["context"]}
    answer = client.post(ask, headers=emp, json=follow).json
    assert answer["source"] == "本地规则" and "共 3 笔" in answer["text"] and "扣 0.9 分" in answer["text"]
    assert len(answer["evidence"]) == 3 and set(answer["evidence"]) < set(first["evidence"])
    for rid in answer["evidence"]:
        detail = client.get(f"/api/b/1/records/{rid}", headers=emp).json
        assert "降套" in detail["item"] and detail["evidence"]
    single = client.post(ask, headers=emp, json={"question":f"为什么扣分 #{answer['evidence'][0]}"}).json
    narrowed = client.post(ask, headers=emp, json={**follow,"context":single["context"]}).json
    assert narrowed["evidence"] == single["evidence"]
    assert client.post(ask, headers=auth("manager"), json=follow).status_code == 403
    assert client.post("/api/b/1/ask?period=202608", headers=emp, json=follow).status_code == 400
    assert client.post(ask, headers=emp, json={**follow,"context":first["context"]+"x"}).status_code == 400
    assert client.post(ask, headers=emp, json={"question":follow["question"]}).status_code == 400
    assert client.post(ask, headers=emp, json={**follow,"question":"这里面查别人的扣分"}).status_code == 403
    print("PASS: local follow-ups, 12 points → three downgrade records totaling 0.9, links and context boundaries")
    for r in d["rows"]:
        if r["status"]=="待稽核核对":
            assert not client.get("/api/b/1/records/"+str(r["id"]),headers=admin).json["evidence"]
    print("PASS: upheld appeal, no unverified numbers")

if __name__=="__main__":
    with TemporaryDirectory(dir=BASE/"logs") as tmp:
        test_boundary(tmp)

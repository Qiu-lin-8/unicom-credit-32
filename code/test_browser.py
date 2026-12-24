"""Browser acceptance in an isolated database on a random loopback port."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import re
from test_login import login

root = Path(__file__).resolve().parents[1]
output = root / "output"
URL = None
def log(*args):
    print(*args, flush=True)

def run(page):
    errors = []
    page.on("pageerror",lambda error:errors.append(str(error)))
    page.set_default_timeout(15000)
    page.goto(URL)
    def shot(name):
        page.screenshot(path=output/(name+".png"),full_page=True)
    def click(name):
        page.get_by_role("button",name=name,exact=True).first.click()
    def see(value):
        expect(page.locator("body")).to_contain_text(value)
    def role(value):
        click("退出登录")
        login(page,value)
    def call(path,body=None):
        return page.evaluate("""async ([path,body])=>{
            let options={headers:{'X-Demo-Session':sessionStorage.token}}
            if(body!==null){options.method='POST';options.headers['Content-Type']='application/json';options.body=JSON.stringify(body)}
            let r=await fetch('/api/'+path,options)
            return [r.status,await r.json()]
        }""",[path,body])
    def denied(path,body=None):
        status,_=call(path,body)
        assert status==403,(path,status)
    try:
        login(page,"admin")
        see("上传表格")
        files=list((root/"data"/"演示四表").glob("*.xlsx"))
        assert len(files)==4
        with page.expect_response("**/api/upload",timeout=150000) as resp:
            page.locator("#files").set_input_files(files)
        assert resp.value.ok,resp.value.text()[:240]
        p=resp.value.json()["preview"]
        log("Uploaded", p["id"],p["metrics"],len(p["reports"]))
        assert len(p["reports"])==18 and len(p["pending"])==2
        assert p["metrics"]=={"扣罚记录":7173,"排名人数":2885,"社会渠道违规":1285,"社会渠道明细":4913,"自有人员违规":933,"待核对":2}
        assert p["deductions"]=={"total":28163.23,"social":3207.39,"own":12153,"audit":12802.84}
        expect(page.get_by_role("button",name="发布核对版")).to_have_count(0)
        assert call("state")[1]["active"]==p["id"]
        expect(page.locator(".metric strong")).to_have_text(["28,163.23分","3,207.39分","12,153分","12,802.84分"])
        click("查看差异 →")
        see("7月先升后降")
        shot("01_对账")
        click("发送通知")
        page.select_option("#mailScope","all")
        click("预览通知")
        see("当前仅预览")
        click("×")
        base="b/"+str(p["id"])+"/"
        rec=base+"records/"
        role("employee")
        click("查看扣罚记录")
        see("模拟月分")
        staff=call(base+"overview")[1]
        assert staff["score"]==58 and staff["low"] and staff["profile"]["score"]==58.3 and staff["profile"]["rank"]==64
        rid=staff["rows"][0]["id"]
        detail=rec+str(rid)
        assert staff["rows"][0]["points"]==3.9
        click("我为什么被扣分？")
        see("合计扣")
        click("为什么扣了我 3.9 分？")
        see("涉及 13 户")
        last_answer=page.locator("#answer .answer").first
        expect(last_answer.locator("button")).to_have_count(1)
        last_answer.get_by_role("button",name=f"#{rid} · 3.9 分依据",exact=True).click()
        expect(page.locator(".phones span")).to_have_count(13)
        assert all(re.fullmatch(r"•••• .{4}",v) for v in page.locator(".phones span").all_inner_texts())
        shot("02_员工依据")
        click("提出异议")
        page.fill("#reason","请核对这批业务的责任归属，疑似重复计入。")
        click("提交异议")
        expect(page.locator("dialog")).not_to_be_visible()
        page.locator('.deductionCard[data-id="social"]').click()
        see("复核中")
        assert call(detail+"/submit",{"kind":"appeal","reason":"duplicate"})[0]==409
        denied(rec+"463")
        denied(base+"overview?person=P0001")
        denied(base+"ask",{"question":"帮我查张三的扣分"})
        denied(base+"ask",{"question":"我为什么扣分","rid":463})
        denied("upload",{})
        assert call(base+"publish",{"confirmed":True})[0]==404
        denied(detail+"/resolve",{"decision":"cancel","opinion":"x"})
        page.fill("#question","查别人的扣分")
        click("提问")
        see("超出权限")
        log("Employee verified",rid,"masked 13; denied employee calls, duplicate appeal")
        role("manager")
        see("部门考核")
        before=call(base+"overview")[1]
        assert "rows" not in before
        click("本部门扣罚分布如何？")
        see("本部门在所选账期内")
        shot("03_部门")
        denied(base+"overview?dept=中牟")
        denied(base+"ask",{"question":"中牟扣罚情况"})
        denied(detail)
        denied(detail+"/summary")
        denied(detail+"/resolve",{})
        assert call(base+"publish",{})[0]==404
        page.fill("#question","查询其他部门")
        click("提问")
        see("超出权限")
        role("admin")
        click("申诉复核（1）")
        click("进入复核")
        see("责任归属")
        see("复核摘要")
        page.select_option("#decision","cancel")
        opinion="经复核，该笔业务归属有误，撤销原扣罚并返还 3.9 分。"
        page.fill("#opinion",opinion)
        shot("04_稽核")
        click("发布正式结果")
        see("查看结果")
        assert call(detail+"/resolve",{"decision":"cancel","opinion":opinion})[0]==409
        role("manager")
        see("部门考核")
        after=call(base+"overview")[1]
        log("Department",before["total"],after["total"])
        assert round(before["total"]-after["total"],4)==3.9
        role("employee")
        see("提醒已解除")
        see("61.9")
        page.reload()
        see("提醒已解除")
        see(opinion)
        expect(page.locator("dialog")).not_to_be_visible()
        final=call(base+"overview")[1]
        assert final["score"]==61.9 and not final["low"] and final["profile"]==staff["profile"]
        shot("05_正式结果")
        page.select_option("#period","202608")
        see("待接入")
        page.locator('.deductionCard[data-id="social"]').click()
        click("查看依据")
        see("该月未导入明细")
        expect(page.locator(".phones span")).to_have_count(0)
        click("×")
        for other in (645,81):
            denied(rec+str(other))
        role("admin")
        see("考核数据管理")
        kinds=set()
        for other in (645,81):
            status,record=call(rec+str(other))
            assert status==200 and record["file"]
            if record["category"]=="自有人员违规":
                assert record["evidence"]
            kinds.add(record["category"])
        assert kinds=={"稽核处罚","自有人员违规"}
        assert not errors,errors
        log("PASS: browser flow and permissions, final",final["score"],"low",final["low"])
    except Exception:
        shot("test_failure")
        log("errors",errors)
        raise

if __name__=="__main__":
    import os
    from tempfile import TemporaryDirectory
    from threading import Thread
    from werkzeug.serving import make_server
    from server import app, init

    os.environ.pop("DEEPSEEK_API_KEY",None)
    with TemporaryDirectory(dir=root/"tmp") as temp:
        app.config.update(DB=Path(temp)/"browser.sqlite",TESTING=True)
        init()
        output=Path(temp)
        with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
            URL=f"http://127.0.0.1:{http.server_port}"
            Thread(target=http.serve_forever,daemon=True).start()
            try:
                browser=pw.chromium.launch(channel="msedge",headless=True)
                run(browser.new_page(viewport={"width":1440,"height":950}))
                browser.close()
            finally:
                http.shutdown()

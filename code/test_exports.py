"""Read back downloads made from synthetic workbooks. Never use the demo database."""
import logging
import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from zipfile import ZipFile

from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from server import app, BASE, init
from test_login import auth, login
from test_line_appeals import setup, legacy_fixture
from test_source_mapping import SCENES, NAME_FIELDS, NAMES, inputs, own_sheet
from test_categories import files
from test_pending import sheet


def read_book(data):
    with ZipFile(BytesIO(data)) as archive:
        assert archive.testzip() is None
        xml=b"".join(archive.read(n) for n in archive.namelist() if n.endswith(".xml"))
        for forbidden in (b"STAFF-",b"1010000",b"1000000",b"TEST-",b"<f>",b"externalLink"):
            assert forbidden not in xml, forbidden
    wb=load_workbook(BytesIO(data),read_only=True,data_only=False)
    result={}
    for ws in wb:
        rows=ws.iter_rows(min_row=4,values_only=True)
        fields=next(rows)
        result[ws.title]=[dict(zip(fields,r,strict=True)) for r in rows]
    wb.close()
    return result["扣罚记录"],result.get("号码明细",[])


def export(c, staff, bid, kind="all", period="202607"):
    response=c.get(f"/api/b/{bid}/export/{kind}.xlsx?period={period}",headers=staff)
    assert response.status_code==200,(response.status_code,response.json)
    assert response.mimetype=="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert "attachment" in response.headers["Content-Disposition"]
    assert response.headers["Cache-Control"]=="no-store"
    return read_book(response.data)


def verify_reviews(folder):
    c,admin,staff,manager=setup(folder)
    path="/api/b/1/export/all.xlsx?period=202607"
    summaries,phones=export(c,staff,1)
    assert [r["记录号"] for r in summaries]==[1,3,4]
    assert [r["有效扣分"] for r in summaries]==[.78,6,4]
    assert [r["明细行号"] for r in phones[:4]]==[2,4,5,6]
    assert [r["原扣分"] for r in phones]==[.3,.09,.3,.09,3,3]
    assert all(r["业务类型字段"] is None and r["渠道字段"] is None for r in phones[4:])
    assert all(r["记录号"] not in (2,4,5,6) for r in phones)
    assert phones[0]["脱敏号码"]==phones[1]["脱敏号码"]=="•••• 1111"
    assert all(r["号码对应姓名"] is None and r["号码姓名来源"]=="原表未提供" for r in phones)
    assert all(r["负责人姓名"] is None and r["负责人来源"]=="原表未提供" for r in phones)
    assert c.get(path).status_code==401
    for actor in (manager,admin):
        assert c.get(path,headers=actor).status_code==403
    for suffix in ("&person=P0002","&rid=2","&employee=B","&role=admin","&dept=other"):
        assert c.get(path+suffix,headers=staff).status_code==403
    assert c.get(path+"&period=202608",headers=staff).status_code==400
    record="/api/b/1/records/1"
    items=c.get(record,headers=staff).json["lines"]
    case=c.post(record+"/submit",headers=staff,json={"kind":"lines","lineIds":[items[1]["id"],items[3]["id"]],
                                                      "reason":"不要导出这段说明"}).json["caseId"]
    before,details=export(c,staff,1,"social")
    assert before[0]["有效扣分"]==.78 and details[1]["处理状态"]=="复核中"
    assert c.post(record+"/resolve",headers=admin,json={"caseId":case,"decision":"cancel","opinion":"模拟撤销"}).status_code==200
    after,details=export(c,staff,1,"social")
    assert after[0]["有效扣分"]==.6 and after[0]["正式返还"]==.18
    assert [r["有效扣分"] for r in details]==[.3,0,.3,0]
    assert [r["正式返还"] for r in details]==[0,.09,0,.09]
    assert "不要导出" not in str((after,details))
    summary,unknown=export(c,staff,1,"own","202608")
    assert summary[0]["有效扣分"]==5 and len(unknown)==2
    assert all(r["原扣分"] is None and r["有效扣分"] is None and r["分值依据"]=="待核" for r in unknown)
    whole="/api/b/1/records/3"
    assert c.post(whole+"/submit",headers=staff,json={"kind":"appeal","reason":"整笔"}).status_code==200
    assert c.post(whole+"/resolve",headers=admin,json={"decision":"cancel","opinion":"整笔撤销"}).status_code==200
    s,p=export(c,staff,1,"own")
    assert s[0]["有效扣分"]==0 and [r["有效扣分"] for r in p]==[0,0]
    print("PASS exact partial and whole refunds, same suffix, unknown rate, pending exclusion, role and scope")
    header=["业务号码","渠道编码","考核类型","对应渠道经理HR编码","信誉分值","涉及户数",
            "号码对应姓名","负责人","负责人","对应渠道经理名字","入网受理姓名"]
    source=[header]
    for who,phone,points,customer,leader,confirm in [
        ("A","10000001111",-.3,"李小甲","杨主管","杨主管"),
        ("B","10000004444",-.3,"赵小乙","钱主管","钱主管"),
        ("A","10000011111",-.09,"王小甲","孙主管","孙主管"),
        ("A","10000002222",-.3,"待核实","韩主管","沈主管"),
        ("A","10000003333",-.09,"10000003333","未知","未知")]:
        source.append([phone,"X","7月新入网销户",who,points,1,customer,leader,confirm,
                       "模拟甲" if who=="A" else "模拟乙","干扰受理人"])
    update=sheet("2026年7月社会渠道",source)
    result=c.post("/api/upload",headers=admin,data={"files":[update]})
    assert result.status_code==200,result.json
    bid=result.json["active"]
    _,linked=export(c,staff,bid,"social")
    assert [r["号码对应姓名"] for r in linked]==["李**","王**",None,None]
    assert [r["负责人姓名"] for r in linked]==["杨**","孙**",None,None]
    assert linked[0]["脱敏号码"]==linked[1]["脱敏号码"]
    assert "待核" in linked[2]["负责人来源"] and "待核" in linked[3]["号码姓名来源"]
    assert "李**" not in str(c.get(f"/api/b/{bid}/records/1",headers=staff).json)
    print("PASS same-tail distinct subscribers, unrelated row excluded, conflicting heads and placeholders")


def verify_employee(folder, first, browser):
    app.config.update(TESTING=True,DB=folder/f"export{first}.sqlite",SAMPLES=folder,JULY=60)
    init()
    c=app.test_client()
    admin,staff=(auth(c,r) for r in ("admin","employee"))
    def upload(parts,mode="update"):
        resp=c.post("/api/upload",headers=admin,data={"mode":mode,"files":parts})
        assert resp.status_code==200,resp.json
        return resp.json["active"]
    upload(inputs(first),"full")
    for i in range(1,5):
        bid=upload([own_sheet(i)])
    groups={"social":"社会渠道","own":"自有渠道","audit":"稽核处罚"}
    summary,lines=export(c,staff,bid)
    assert len(summary)==11 and len(lines)==22
    assert all(r["姓名"]==NAMES[first] for r in summary+lines)
    assert all(r["单位全称"]==f"模拟单位{first}" and r["队伍类型"]==f"队伍{first}" for r in summary)
    assert all(r["统计用队伍名称"]==f"统计岗{first}" for r in summary+lines)
    assert "干扰" not in str((summary,lines)) and NAMES[1-first] not in str((summary,lines))
    assert all(v not in str(lines) for v in ("蓝小甲","绿小乙","白经理","干***","周主管","郑主管"))
    assert round(sum(r["有效扣分"] for r in summary),2)==(20.89,26.26)[first]
    assert all(r["脱敏号码"].startswith(f"•••• {first+1}") for r in lines)
    assert all(r["扣罚文件名称"].endswith(f"{first}.pdf") for r in summary)
    other = "STAFF-B" if first==0 else "STAFF-A"
    assert c.get(f"/api/b/{bid}/export/all.xlsx?period=202607&employee={other}",headers=staff).status_code==403
    for key,name in groups.items():
        rows=c.get(f"/api/b/{bid}/categories/{key}?period=202607",headers=staff).json["rows"]
        assert NAMES[first] not in str(rows) and "模拟网点" not in str(rows)
        records,details=export(c,staff,bid,key)
        assert records==[r for r in summary if r["扣罚类别"]==name]
        assert details==[r for r in lines if r["扣罚类别"]==name]
        assert [r["记录号"] for r in records]==[r["id"] for r in rows]
        for x,r in zip(records,rows,strict=True):
            assert (x["违规事项"],x["有效扣分"],x["汇总行号"])==(r["item"],r["effective"],r["row"])
            data=[v for v in details if v["记录号"]==r["id"]]
            assert [v["脱敏号码"] for v in data]==r["evidence"]
            assert [v["原扣分"] for v in data]==[v["points"] for v in r["lines"]]
        if key=="own":
            assert [r["号码字段"] for r in details]==[s[2] for s in SCENES]
            assert "扣罚汇总" in details[0]["姓名来源"] and "不一致" in details[0]["姓名来源"]
            assert all(NAME_FIELDS[i] in r["姓名来源"] for i,r in enumerate(details) if i)
            assert [r["渠道名称"] for r in details]==[f"模拟渠道{first}-{i}" for i in range(5)]
            assert all(SCENES[i][0] in r["明细工作表"] for i,r in enumerate(details))
            assert [r["明细单位或部门"] for r in details]==[f"明细部门{first}-{i}" for i in range(5)]
            assert details[0]["关联人员姓名"] is None
            assert all(details[i]["号码对应姓名"] is None and "多号码" in details[i]["号码姓名来源"] for i in (0,1,3))
            assert details[2]["号码对应姓名"]==("蓝**","绿**")[first]
            assert details[2]["号码姓名来源"]=="DEVICE_NUMBER客户姓名"
            assert details[2]["负责人姓名"]==("金**","银**")[first]
            assert details[3]["关联角色"]=="升档发展人/客户经理"
            assert details[4]["号码对应姓名"] is None
            assert details[4]["关联角色"]==("单元负责人","营业员")[first]
            assert details[4]["关联人员姓名"]==NAMES[first]
            assert details[4]["负责人姓名"]==(NAMES[0],None)[first]
            assert details[4]["名单制客户经理"]==("白**",None)[first]
        if key=="social":
            assert all(r["号码字段"]=="业务号码" for r in details)
            assert all("对应渠道经理名字" in r["姓名来源"] and r["岗位名称"]=="模拟渠道经理" for r in details)
            assert all(r["业务类型"]==r["违规事项"] for r in details)
            assert details[-1]["渠道名称"]==f"模拟网点{first}-CH2" and details[-1]["折算系数"]==.03
            assert all(r["关联角色"]=="对应渠道经理" and r["关联人员姓名"]==NAMES[first] for r in details)
            assert all(r["负责人姓名"]==("周**","郑**")[first] and r["负责人来源"]=="负责人姓名" for r in details)
            assert all(r["号码对应姓名"]==("黄＊甲","紫＊乙")[first] for r in details[:-1])
            assert details[-1]["号码对应姓名"]==("朱＊甲","青＊乙")[first]
            assert all(r["明细单位或部门"]==f"模拟归属{first}" for r in details)
        if key=="audit":
            assert not details and records[0]["扣罚文件名称"]==f"稽核处罚{first}.pdf"
    print("PASS two-source labels, all nine scenes, per-user values, files and numbers",first)
    with make_server("127.0.0.1",0,app,threaded=True) as http:
        Thread(target=http.serve_forever,daemon=True).start()
        p=browser.new_page(viewport={"width":1360,"height":940},accept_downloads=True)
        errors=[]
        p.on("pageerror",lambda err:errors.append(str(err)))
        try:
            p.goto(f"http://127.0.0.1:{http.server_port}/")
            login(p,"employee")
            def download(button,name):
                with p.expect_download(timeout=10000) as result:
                    button.click()
                download=result.value
                assert name in download.suggested_filename and download.suggested_filename.endswith(".xlsx")
                file=folder/f"fixture_{first}_{name}.xlsx"
                download.save_as(file)
                return read_book(file.read_bytes())
            assert download(p.get_by_role("button",name="导出全部月份"),"全部类别")== (summary,lines)
            panel=p.locator("#categoryDetail")
            for key,name in groups.items():
                p.locator(f'.deductionCard[data-id="{key}"]').click()
                expect(panel.locator("h2")).to_have_text(name+"扣罚明细")
                records,details=download(panel.get_by_role("button",name="明细导出"),name)
                assert [v["脱敏号码"] for v in details]==panel.locator(".phones span").all_text_contents()
                assert round(sum(v["有效扣分"] for v in records),2)==float(p.locator(f'.deductionCard[data-id="{key}"] strong').inner_text().split()[0])
            p.set_viewport_size({"width":360,"height":820})
            assert p.locator("body").evaluate("(el)=>el.scrollWidth<=innerWidth")
            assert not errors,errors
        finally:
            p.close()
            http.shutdown()
    current=upload([own_sheet(2,"update")])
    assert c.get(f"/api/b/{bid}/export/all.xlsx?period=202607",headers=staff).status_code==409
    _,changed=export(c,staff,current,"own")
    assert changed[2]["渠道名称"]==("替换后网点" if first==0 else "模拟渠道1-2")
    assert changed[2]["脱敏号码"]==("•••• 1888" if first==0 else "•••• 2202")
    assert changed[2]["号码对应姓名"]==("换**","绿**")[first]
    print("PASS real Edge downloads agree with panel, mobile, update and stale batch",first)


def verify_legacy(folder):
    c,sample,original=legacy_fixture(folder)
    sample.write_bytes(b"unrelated")
    missing,incomplete=export(c,auth(c,"employee"),1)
    assert all(r["姓名"] is None for r in missing+incomplete)
    assert len(incomplete)==6
    assert all(r["明细行号"] is None and r["原扣分"] is None for r in incomplete)
    sample.write_bytes(original)
    init()
    records,restored=export(c,auth(c,"employee"),1)
    assert all(r["姓名"]=="模拟甲" for r in records+restored)
    assert restored[0]["渠道名称"]=="验证网点"
    assert [r["脱敏号码"] for r in incomplete]==[r["脱敏号码"] for r in restored]
    assert [r["原扣分"] for r in restored]==[.3,.09,.3,.09,3,3]
    assert [r["明细行号"] for r in restored]==[2,4,5,6,2,3]
    print("PASS legacy verified source restored, mismatch keeps only existing masked evidence")


def missing_month(folder):
    app.config.update(DB=folder/"missing.sqlite",SAMPLES=folder,TESTING=True)
    init()
    c=app.test_client()
    admin,staff=(auth(c,r) for r in ("admin","employee"))
    assert c.post("/api/upload",headers=admin,data={"files":files()}).status_code==200
    records,numbers=export(c,staff,1,"social","202608")
    assert not numbers and records[0]["对账状态"]=="该月未导入明细"
    assert c.get("/api/b/1/export/own.xlsx?period=202608",headers=staff).status_code==404
    literal=sheet("输入文本",[["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","扣罚文件名称"],
                             [202607,"TEST-A"," =2+2","稽核处罚",-1,1," =3+3"]])
    assert c.post("/api/upload",headers=admin,data={"files":[literal]}).status_code==200
    records,_=export(c,staff,2)
    assert records[0]["违规事项"]=="=2+2" and records[0]["扣罚文件名称"]=="=3+3"
    assert records[0]["姓名"] is None
    conflict=sheet("姓名冲突",[["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","姓名"],
                              [202607,"TEST-A","模拟通报","稽核处罚",-1,1,"测试甲"],
                              [202607,"TEST-A","模拟通报二","稽核处罚",-2,1,"测试乙"]])
    assert c.post("/api/upload",headers=admin,data={"files":[conflict]}).status_code==200
    conflict_rows,_=export(c,staff,3)
    assert len(conflict_rows)==2 and all(r["姓名"] is None and "待核" in r["姓名来源"] for r in conflict_rows)
    partial=sheet("缺姓名",[["账期","HR编码","违规事项","违规大类备注","总扣分","涉及违规数量","姓名"],
                           [202607,"TEST-A","7月先升后降","自有人员",-3,1,None],
                           [202607,"TEST-A","模拟通报","稽核处罚",-2,1,"测试甲"]])
    def own(name):
        return sheet("2026年7月先升后降",[["升档发展人HR人员编码","DEVICE_NUMBER","升档发展人/客户经理"],
                                              ["TEST-A","10000006666",name]])
    assert c.post("/api/upload",headers=admin,data={"files":[partial,own("测试乙")]}).status_code==200
    records,lines=export(c,staff,4)
    assert [r["姓名"] for r in records]==[None,"测试甲"]
    assert len(lines)==1 and lines[0]["姓名"] is None and "待核" in lines[0]["姓名来源"]
    assert c.post("/api/upload",headers=admin,data={"files":[own("测试甲")]}).status_code==200
    records,lines=export(c,staff,5)
    assert records[0]["姓名"] is None and lines[0]["姓名"]=="测试甲" and "升档发展人" in lines[0]["姓名来源"]
    print("PASS missing fields, ambiguous names, corrected detail, empty category and literal text")


if __name__=="__main__":
    os.environ.pop("DEEPSEEK_API_KEY",None)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/"tmp") as tmp:
        verify_legacy(Path(tmp))
    with TemporaryDirectory(dir=BASE/"tmp") as tmp:
        folder=Path(tmp)
        verify_reviews(folder)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            try:
                for first in (0,1):
                    verify_employee(folder,first,browser)
            finally:
                browser.close()
        missing_month(folder)

"""Exercise upload and access against an isolated copy of the four-table fixture."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
import json
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from server import BASE, app, init, payload
from test_login import login, auth as login_headers


def run(tmp):
    with closing(sqlite3.connect(f"file:{app.config['DB']}?mode=ro", uri=True)) as source:
        sample = source.execute(
            "SELECT payload FROM batches WHERE published IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
    app.config["DB"] = tmp / "test.sqlite"
    init()
    with closing(sqlite3.connect(app.config["DB"])) as db:
        db.execute("INSERT INTO batches(id,payload,published) VALUES(1,?,'test')", (sample,))
        db.commit()
    # Test other evidence types by changing only the isolated fixture's employee binding.
    def fixture_owner(rid):
        d = json.loads(sample)
        d["demo"] = d["rows"][rid-1]["person"]
        d["demo_row"] = rid
        with closing(sqlite3.connect(tmp / "test.sqlite")) as db:
            db.execute("UPDATE batches SET payload=? WHERE id=1",(json.dumps(d,ensure_ascii=False),))
            db.commit()
        payload.cache_clear()

    with make_server("127.0.0.1", 0, app, threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{http.server_port}/"
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        def click(label):
            page.get_by_role("button", name=label, exact=True).first.click()

        def employee_detail(rid, title, count):
            fixture_owner(rid)
            page.goto(base + "?check=" + str(rid))
            login(page, "employee")
            click("查看扣罚记录")
            key={645:"own",81:"audit"}.get(rid,"social")
            page.locator(f'.deductionCard[data-id="{key}"]').click()
            page.locator(f'button[data-act="detail"][data-id="{rid}"]').click()
            expect(page.locator("#notice")).to_contain_text(title)
            expect(page.locator("#modal .phones span")).to_have_count(count)

        samples = [
            (1527, "社会渠道高质量发展管控(剔除后)", 1),
            (645, "自有人员高质量发展管控", 1),
            (81, "关于对社会渠道违规收取用户费用的处罚通报", 0),
        ]
        for rid, title, count in samples:
            page.goto("about:blank")
            page.set_content(f"<h1>Synthetic attachment test {rid}</h1>")
            pdf = page.pdf()
            employee_detail(rid, title, count)
            expect(page.locator("#notice")).to_contain_text("未上传")
            expect(page.locator("#notice button")).to_have_count(0)
            page.goto(base + "?admin")
            login(page,"admin")
            click("扣罚原件")
            expect(page.locator("#noticeCount")).to_contain_text("7173")
            page.fill("#noticeSearch", f"#{rid}")
            expect(page.locator("#noticeRows tbody tr")).to_have_count(1)
            click("补传原件")
            expect(page.locator("#dialogTitle")).to_contain_text(f"#{rid}")
            page.locator("#noticeFile").set_input_files(
                {"name": "test.pdf", "mimeType": "application/pdf", "buffer": pdf})
            page.check("#verified")
            click("确认上传")
            expect(page.locator("#notice")).to_contain_text("已上传")
            employee_detail(rid, title, count)
            expect(page.locator("#notice")).to_contain_text("已上传")
            with page.expect_popup() as popup:
                click("打开原件")
            viewer = popup.value
            viewer.wait_for_url("blob:**")
            viewer.wait_for_load_state("load")
            assert viewer.evaluate("document.contentType") == "application/pdf"
            viewer.close()
            with page.expect_download() as download:
                click("下载原件")
            assert download.value.suggested_filename.endswith(f"_{rid}.pdf")
            assert Path(download.value.path()).read_bytes() == pdf
            print(f"PASS #{rid}: {count} numbers, title, upload, open and download")
        employee_detail(1276, "社会渠道高质量发展管控(剔除后)", 24)
        expect(page.locator("#notice")).to_contain_text("未上传")
        page.goto("about:blank")
        page.set_content("<h1>Common policy - test only</h1>")
        common = page.pdf()
        page.goto(base + "?shared")
        login(page,"admin")
        click("扣罚原件")
        expect(page.locator("#noticeCount")).to_contain_text("31 个文件名")
        expect(page.locator("#noticeRows tbody tr")).to_have_count(31)
        with page.expect_file_chooser() as chooser:
            click("批量上传通用版")
        names = ["社会渠道高质量发展管控（剔除后）", "关于对社会渠道违规收取用户费用的处罚通报(实名制-2026 年第 13 期)", "未匹配"]
        chooser.value.set_files([{"name": name+".pdf", "mimeType":"application/pdf", "buffer":common}
                                 for name in names])
        cards = page.locator("#sharedPlan fieldset")
        expect(cards).to_have_count(3)
        expect(cards.nth(0).locator("input:checked")).to_have_count(0)
        expect(cards.nth(1).locator("input:checked")).to_have_count(1)
        expect(cards.nth(2).locator("select")).to_have_value("")
        cards.nth(0).locator('input[value="202607"]').check()
        expect(page.locator("#sharedTotal")).to_contain_text("2 份，关联 1285 笔")
        expect(page.locator("#shareSubmit")).to_be_disabled()
        page.check("#commonVerified")
        click("确认关联")
        expect(page.locator("#modalError")).to_contain_text("本次成功 2 份", timeout=25000)
        click("取消")
        employee_detail(1276, "社会渠道高质量发展管控(剔除后)", 24)
        expect(page.locator("#notice")).to_contain_text("通用版")
        with page.expect_download() as shared_download:
            click("下载原件")
        assert Path(shared_download.value.path()).read_bytes() == common
        employee_detail(1527, "社会渠道高质量发展管控(剔除后)", 1)
        expect(page.locator("#notice")).not_to_contain_text("通用版")
        print("PASS: grouped view, multi-file matching, month choice, unmatched skip, personal priority")
        assert not errors, errors
        browser.close()
        http.shutdown()
        print("PASS Edge: missing, admin upload, employee PDF viewer, exact download")

    path = "/api/b/1/records/81/notice"
    with app.test_client() as client:
        def auth(role):
            return login_headers(client,role)
        admin = auth("admin")
        staff = auth("employee")
        assert client.get(path).status_code == 401
        for role in ["employee", "manager"]:
            assert client.get(path, headers=auth(role)).status_code == 403
        for role in ["employee", "manager"]:
            assert client.post(path, headers=auth(role)).status_code == 403
            assert client.get("/api/b/1/notices", headers=auth(role)).status_code == 403
        # Same title and issue number as #81, but the employee is different.
        other = "/api/b/1/records/160/notice"
        fixture_owner(81)
        assert client.get(other, headers=staff).status_code == 403
        assert client.get(other, headers=admin).data == common
        assert client.get(path, headers=staff).data == pdf
        fixture_owner(1527)
        shared_path = "/api/b/1/notices/shared/1276"
        for role in ("employee","manager"):
            assert client.post(shared_path, headers=auth(role)).status_code == 403
            assert client.post(shared_path+"/withdraw", headers=auth(role)).status_code == 403
        assert client.get("/api/b/1/records/3656/notice", headers=admin).status_code == 404
        assert client.post(shared_path, headers=admin, data={
            "verified":"common", "months":'{"202608":null,"202607":null}',
            "notice":(BytesIO(common),"copy.pdf")}).status_code==409
        assert client.get("/api/b/1/records/3656/notice", headers=admin).status_code == 404
        rev=client.get("/api/b/1/records/1276", headers=admin).json["notice"]["revision"]
        assert client.post(shared_path+"/withdraw", headers=admin,
                           json={"period":"202607","revision":rev}).status_code==200
        assert client.get("/api/b/1/records/1276/notice", headers=admin).status_code==404
        assert client.get("/api/b/1/records/1527/notice", headers=auth("employee")).status_code==200
        print("PASS: scope restrictions, duplicate rollback and withdrawal")
        for rid, other_rid in [(1527, 645), (645, 1527)]:
            fixture_owner(other_rid)
            url = f"/api/b/1/records/{rid}/notice"
            for role in ("employee", "manager"):
                assert client.get(url, headers=auth(role)).status_code == 403
                assert client.post(url, headers=auth(role)).status_code == 403
        assert client.get("/api/b/1/records/1163/notice", headers=admin).status_code == 404
        for rid in (463, 3656):
            row = client.get(f"/api/b/1/records/{rid}", headers=admin).json
            assert row["file"] and not row["evidence"] and row["notice"] is None
        fixture_owner(81)
        assert client.get(path.replace("/b/1/", "/b/2/"), headers=staff).status_code == 409
        assert client.post(path, headers=admin, data={
            "verified":"yes", "notice": (BytesIO(pdf), "test.pdf")}).status_code == 409
        assert client.post(other, headers=admin, data={
            "verified":"yes", "notice": (BytesIO(b"not pdf"), "test.pdf")}).status_code == 400
        assert client.get(path, headers=staff).data == pdf
        print("PASS: access control, same-title isolation, stale batch and replacement, format checks")


if __name__ == "__main__":
    with TemporaryDirectory(dir=BASE / "logs") as folder:
        run(Path(folder))

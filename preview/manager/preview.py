"""Run the regular department page with disposable local fixtures."""
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import abort, g, request
from waitress import serve

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT/"code"))
from fixtures import DEPT, sample, workbook
from server import app, init, deny, payload
from test_login import auth


def register(folder):
    # This process has a single demo manager account. Its scope is independent of input or search.
    bindings = {"manager":DEPT}
    @app.before_request
    def sandbox_only():
        if app.config["DB"] != folder/"samples.sqlite" or app.config["SAMPLES"] != folder:
            abort(403)
        if request.host.split(":")[0] not in ("127.0.0.1","localhost"):
            abort(403)
        if request.endpoint in {"upload","upload_notice"} and not app.config["LOADING_FIXTURES"]:
            abort(403)
        if request.endpoint in {"samples","send_notification","share_notice","unshare_notice"}:
            abort(403)
        if getattr(g,"role",None)=="manager" and g.active:
            dept = bindings.get(g.role)
            if not dept or payload(g.active)["department"]!=dept:
                deny()
            g.dept = dept
    def page():
        html = (ROOT/"code/static/index.html").read_text(encoding="utf8")
        return html.replace('<div class="space">','<span class="unit">隔离预览 · 合成数据</span><div class="space">',1)
    app.view_functions["index"] = page


@contextmanager
def sandbox():
    os.environ.pop("DEEPSEEK_API_KEY",None)
    with TemporaryDirectory(dir=ROOT/"tmp",prefix="manager_scope_") as temp:
        folder = Path(temp)
        app.config.update(DB=folder/"samples.sqlite",SAMPLES=folder,TESTING=True,JULY=60,LOADING_FIXTURES=True)
        init()
        register(folder)
        # Upload the synthetic four workbooks only during local setup.
        client = app.test_client()
        admin = auth(client,"admin")
        employee = auth(client,"employee")
        files = sample()
        for stream,name in files:
            (folder/name).write_bytes(stream.getvalue())
        upload = client.post("/api/upload",headers=admin,data={"mode":"full","files":files})
        if upload.status_code!=200:
            raise RuntimeError("隔离样本导入失败")
        attachment = workbook("七月渠道考核",{"合成依据":[["号码尾号","扣分"],["1101",.3],["1102",3.6]]})
        saved = client.post("/api/b/1/records/1/notice",headers=admin,data={"verified":"yes","notice":attachment})
        app.config["LOADING_FIXTURES"] = False
        if saved.status_code!=200:
            raise RuntimeError("隔离样本依据未保存")
        response = client.get("/api/b/1/records/1",headers=employee)
        line = response.json["lines"][0]
        requested = client.post("/api/b/1/records/1/submit",headers=employee,
            json={"kind":"lines","reason":"隔离员工私有申诉内容","lineIds":[line["id"]]})
        resolved = client.post("/api/b/1/records/1/resolve",headers=admin,
            json={"caseId":requested.json["caseId"],"decision":"cancel","opinion":"隔离内部复核原文"})
        if resolved.status_code!=200:
            raise RuntimeError("模拟复核未完成")
        init()
        yield app


if __name__=="__main__":
    with sandbox() as local:
        serve(local,host="127.0.0.1",port=18032,threads=4)

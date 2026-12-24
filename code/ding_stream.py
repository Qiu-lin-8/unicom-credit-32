"""Optional outbound DingTalk Stream worker. Never imports the web demo identity."""
import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlparse

from flask import g
from server import app, active_batch, public_row, assigned, one
from importer import person_ids, key
from line_appeals import grouped
from personal_agent import query, Clarify

UNBOUND="当前账号未绑定有效员工记录，请联系稽核管理员核对。"

def own_records(db_path, hr):
    # Resolve HR anew for every active batch. A P-number is never an identity.
    with app.app_context(), closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        g.db=db
        db.row_factory=sqlite3.Row
        db.execute("BEGIN")
        bid=active_batch()
        if not bid:
            return None
        batch=one("SELECT payload,digest FROM batches WHERE id=?",bid)
        data=json.loads(batch["payload"])
        sources=data.get("sources")
        pid=person_ids(sources).get(key(hr)) if sources else None
        if not pid or not batch["digest"]:
            return None
        cases=grouped(bid)
        actions={r["rid"]:r for r in db.execute("SELECT * FROM actions WHERE batch=?",(bid,))}
        rows=[public_row(r,actions.get(r["id"]),cases[r["id"]],detail=True) for r in data["rows"]
              if assigned(r) and r["person"]==pid]
        return (bid,batch["digest"]),rows

class Inbox:
    def __init__(self,db,corp,robot,bindings):
        if (not corp or not robot or not isinstance(bindings,dict) or not bindings or
            any(not isinstance(v,str) or not v.strip() or v!=v.strip()
                for v in (*bindings.keys(),*bindings.values())) or
            len(set(bindings.values()))!=len(bindings)):
            raise ValueError("请核对企业、机器人和一一对应的员工绑定。")
        self.db,self.corp,self.robot,self.bindings=db,corp,robot,bindings
        self.context={}

    def answer(self,event):
        if (event.get("conversationType")!="1" or event.get("senderCorpId")!=self.corp
                or event.get("robotCode")!=self.robot or event.get("msgtype")!="text"):
            return None
        staff=event.get("senderStaffId")
        if not isinstance(staff,str) or staff not in self.bindings:
            return UNBOUND
        text=(event.get("text") or {}).get("content","")
        if not isinstance(text,str) or not text.strip():
            return "请用文字提问，例如“最近一个账期扣了多少分？”"
        scope=own_records(self.db,self.bindings[staff])
        if scope is None:
            return UNBOUND
        batch,rows=scope
        if not rows:
            return "当前批次没有已归属本人的扣罚记录。"
        prior,expiry,ids=self.context.get(staff,(None,0,None))
        previous=ids if prior==batch and time.monotonic()<expiry else None
        try:
            by_id={r["id"]:r for r in rows}
            result=query(rows,text,previous,detail=by_id.__getitem__)
        except (Clarify,PermissionError) as exc:
            return str(exc)
        self.context[staff]=(batch,time.monotonic()+300,result["evidence"])
        # Text only. No names, HR codes, customer numbers, opinions, attachments or download links.
        answer=result["text"]
        if len(result["links"])>1:
            for row in result["links"][:3]:
                answer+=f'\n#{row["id"]} · {row["item"][:30]} · {row["effective"]:g} 分 · 汇总第 {row["row"]} 行'
            answer+="\n回复“查 #记录号 的依据”可查看单笔。"
        elif result["links"]:
            answer+="\n可追问“这笔返还了多少分？”或登录员工页核对逐户明细。"
        return answer

def main():
    import dingtalk_stream as sdk
    import requests
    config=Path(os.environ.get("YUJIAN_BINDINGS",app.config["DB"].parent/"ding-bindings.json"))
    inbox=Inbox(app.config["DB"],os.environ["DING_CORP_ID"],os.environ["DING_ROBOT_CODE"],
                json.loads(config.read_text(encoding="utf-8-sig")))
    if not inbox.db.is_file():
        raise SystemExit("请先导入本地考核批次。")
    class Handler(sdk.ChatbotHandler):
        def __init__(self):
            super().__init__()
            self.lock=asyncio.Lock()

        async def process(self,callback):
            event=callback.data
            try:
                dest=event.get("sessionWebhook","")
                parsed=urlparse(dest)
                if (parsed.scheme!="https" or parsed.netloc!="oapi.dingtalk.com" or
                    parsed.path!="/robot/sendBySession"):
                    return sdk.AckMessage.STATUS_OK,"OK"
                async with self.lock:
                    reply=await asyncio.to_thread(inbox.answer,event)
                    if reply:
                        response=await asyncio.to_thread(requests.post,dest,
                            json={"msgtype":"text","text":{"content":reply}},
                            timeout=(3,5),allow_redirects=False)
                        if response.status_code!=200 or response.json().get("errcode")!=0:
                            raise ValueError("send failed")
            except Exception:
                logging.warning("单聊查询或回复未完成。请检查应用配置及本地批次。")
                return sdk.AckMessage.STATUS_SYSTEM_EXCEPTION,"Unavailable"
            return sdk.AckMessage.STATUS_OK,"OK"

    client=sdk.DingTalkStreamClient(sdk.Credential(os.environ["DING_CLIENT_ID"],os.environ["DING_CLIENT_SECRET"]))
    client.register_callback_handler(sdk.ChatbotMessage.TOPIC,Handler())
    client.start_forever()

if __name__=="__main__":
    main()


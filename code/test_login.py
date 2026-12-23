"""Exercise the actual login flow against an isolated snapshot of the published batch."""
from contextlib import closing
import logging
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from server import BASE, DEMO_ACCOUNTS, app, init

def login(page, role):
    page.locator(f'.demoList [data-user="{role}"]').click()
    expect(page.locator("#username")).to_have_value(role)
    assert page.locator("#password").input_value() == DEMO_ACCOUNTS[role]
    page.locator("#enter").click()
    expect(page.locator("#logout")).to_be_visible()
    expect(page.locator("#loginPage")).to_be_hidden()

def auth(client, role):
    result=client.post('/api/login', json={'username':role,'password':DEMO_ACCOUNTS[role]})
    assert result.status_code==200
    return {'X-Demo-Session':result.json['token']}

def run(tmp):
    with closing(sqlite3.connect((BASE/'data/credit.sqlite').as_uri()+'?mode=ro',uri=True)) as original:
        sample=original.execute('SELECT payload FROM batches WHERE published IS NOT NULL ORDER BY id DESC LIMIT 1').fetchone()[0]
    app.config.update(DB=tmp/'login.sqlite',TESTING=True)
    init()
    with closing(sqlite3.connect(app.config['DB'])) as db:
        db.execute("INSERT INTO batches(id,payload,published) VALUES(1,?,'test')",(sample,))
        db.commit()
    client=app.test_client()
    assert set(DEMO_ACCOUNTS)=={'admin','employee','manager'}
    assert client.get('/api/state').status_code==401
    assert client.post('/api/login',json={'role':'admin'}).status_code==400
    assert client.post('/api/login',json={'username':'example','password':'demo-04'}).status_code==401
    for role in DEMO_ACCOUNTS:
        headers=auth(client, role)
        result=client.get('/api/state',headers=headers).json
        assert result['role']==role and ('preview' in result)==(role=='admin')
        assert client.get('/api/events',headers=headers).status_code==(200 if role=='admin' else 403)
        response=client.get('/api/b/1/overview',headers=headers)
        if role=='admin':
            assert response.status_code==403
        else:
            assert response.status_code==200 and ('rows' in response.json)==(role=='employee')
            assert client.post('/api/upload',headers=headers).status_code==403
            assert client.post('/api/b/1/publish',headers=headers,json={'confirmed':True}).status_code==404
        assert client.post('/api/logout',headers=headers,json={}).status_code==200
        assert client.get('/api/state',headers=headers).status_code==401
    print("PASS only 3 accounts, role scope, logout revokes server access",flush=True)
    with make_server("127.0.0.1",0,app,threaded=True) as http, sync_playwright() as pw:
        Thread(target=http.serve_forever,daemon=True).start()
        try:
            base=f"http://127.0.0.1:{http.server_port}/"
            browser=pw.chromium.launch(channel="msedge",headless=True)
            ctx=browser.new_context(viewport={"width":1260,"height":780})
            titles={'admin':'考核数据管理','employee':'我的信誉分','manager':'部门考核'}
            pages={}
            for role in DEMO_ACCOUNTS:
                p=pages[role]=ctx.new_page()
                p.goto(base+'#'+role)
                expect(p.locator('#loginPage')).to_be_visible()
                expect(p.locator('.demoList button')).to_have_text(['稽核管理员','员工·高效经理','部门负责人'])
                expect(p.locator('#main')).to_be_empty()
                if role=='admin':
                    p.fill('#username','admin')
                    p.fill('#password','invalid')
                    p.click('#enter')
                    expect(p.locator('#loginError')).to_contain_text('不正确')
                    expect(p.locator('#main')).to_be_empty()
                login(p,role)
                expect(p.locator('#main h1')).to_contain_text(titles[role])
                expect(p.locator('#role')).to_have_count(0)
                p.reload()
                expect(p.locator('#main h1')).to_contain_text(titles[role])
                print('PASS login & reload',role,flush=True)
            for role,p in pages.items():
                expect(p.locator('#main h1')).to_contain_text(titles[role])
                for other in titles:
                    if other!=role:expect(p.locator('#main')).not_to_contain_text(titles[other])
                if p.locator('dialog').is_visible():p.get_by_role('button',name='查看扣罚记录').click()
                p.click('#logout')
                expect(p.locator('#loginPage')).to_be_visible()
                expect(p.locator('#main')).to_be_empty()
                expect(p.locator('#password')).to_have_value('')
            p=pages['admin']
            login(p,'manager')
            expect(p.locator('#main h1')).to_contain_text(titles['manager'])
            expect(p.get_by_text('上传表格')).to_have_count(0)
            p.click('#logout')
            expect(p.locator('#loginPage')).to_be_visible()
            for w,h in [(1280,740),(390,844),(320,640)]:
                p.set_viewport_size(dict(width=w,height=h))
                assert p.locator('body').evaluate('(el)=>el.scrollWidth<=innerWidth'),w
            print('PASS concurrent tabs, logout, different account re-login, no horizontal overflow')
            browser.close()
        finally:
            http.shutdown()

if __name__=='__main__':
    os.environ.pop('DEEPSEEK_API_KEY',None)
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with TemporaryDirectory(dir=BASE/'tmp') as tmp:
        run(Path(tmp))

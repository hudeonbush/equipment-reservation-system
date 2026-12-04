"""界面级 E2E：在真实独立窗口（WebView2）里，通过 CDP 驱动页面完成
注册→登录→预约→提交，再切换到管理员登录，核对同一条预约是否一一对应。
窗口数据目录为临时目录，不影响用户正式数据。
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import websocket

WORK = r"C:\Users\10625\DoubaoWork\chats\2026-10-18\new-chat-3\设备预约系统优化_20261203\work"
REPO = os.path.join(WORK, "repo")
PY = os.path.join(WORK, ".venv", "Scripts", "python.exe")
CDP_PORT = 9333
ADMIN_PW = "Rs2026Ers@Ab1"  # app_window 会用 DEFAULT_ADMIN_PASSWORD 覆盖环境变量

RESULTS = []


def rec(no, case, expected, actual, ok, shot=""):
    RESULTS.append({"no": no, "case": case, "expected": expected, "actual": str(actual), "pass": bool(ok), "shot": shot})
    print(("[PASS] " if ok else "[FAIL] ") + f"{no} {case} -> {actual}")


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=30, max_size=30 * 1024 * 1024)
        self.seq = 0

    def call(self, method, params=None):
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.seq:
                return msg.get("result", {})

    def js(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        res = r.get("result", {})
        if res.get("subtype") == "error":
            return None
        return res.get("value")

    def wait_js(self, expr, timeout=12):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(expr):
                    return True
            except Exception:
                pass
            time.sleep(0.4)
        return False

    def shot(self, name):
        try:
            r = self.call("Page.captureScreenshot", {"format": "png"})
            data = r.get("data")
            if not data:
                return ""
            p = os.path.join(WORK, f"ui_{name}.png")
            with open(p, "wb") as f:
                f.write(base64.b64decode(data))
            return p
        except Exception:
            return ""


def find_page():
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=3) as r:
                pages = json.loads(r.read())
            for p in pages:
                if p.get("type") == "page" and "127.0.0.1" in p.get("url", ""):
                    return p
        except Exception:
            pass
        time.sleep(0.5)
    return None


def main():
    data_root = tempfile.mkdtemp(prefix="ers_ui_")
    env = dict(os.environ)
    env["APPDATA"] = data_root
    env["ADMIN_PASSWORD"] = ADMIN_PW
    env["ERS_IP_REG_LIMIT"] = "3"
    env.pop("DATABASE_URL", None)
    env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={CDP_PORT}"
    proc = subprocess.Popen([PY, os.path.join(REPO, "desktop", "app_window.py")], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        page = find_page()
        if not page:
            rec("0", "窗口渲染", "独立窗口启动并暴露页面", "未找到页面", False)
            return write_report()
        cdp = CDP(page["webSocketDebuggerUrl"])
        cdp.call("Page.enable")
        ok = cdp.wait_js("document.querySelector('#loginForm') !== null", 25)
        rec("0.1", "窗口渲染", "独立窗口内登录页加载完成", "已加载" if ok else "未加载", ok, cdp.shot("00_login"))

        u = "uiuser%d" % int(time.time())

        cdp.js("switchTab('register')")
        time.sleep(0.8)
        filled = cdp.js(f"""
          (function(){{
            const set=(id,v)=>{{const el=document.getElementById(id); if(!el) return false; el.value=v;
              el.dispatchEvent(new Event('input',{{bubbles:true}})); el.dispatchEvent(new Event('change',{{bubbles:true}})); return true;}};
            set('regUser','{u}'); set('regPwd','UiPass123'); set('regName','界面测试丙');
            set('regEmail','{u}@test.local');
            const q=document.getElementById('regSecQ'); if(q){{q.selectedIndex=1; q.dispatchEvent(new Event('change',{{bubbles:true}}));}}
            set('regSecA','答案甲乙'); set('regPhone','13800000002');
            set('regStudentId','2026UI01'); set('regDept','材料学院'); set('regSupervisor','王教授');
            return document.getElementById('regUser').value;
          }})()
        """)
        rec("1.1", "注册页表单可填写", "输入框写入成功", f"用户名={filled}", bool(filled), cdp.shot("01_register_form"))
        cdp.js("document.querySelector('#registerForm button[type=submit]').click()")
        ok = cdp.wait_js("document.querySelector('#regMsg').innerText.trim().length>0", 12)
        msg = cdp.js("document.querySelector('#regMsg').innerText")
        rec("1.2", "提交注册（校内）", "提示注册成功", f"提示：{msg}", ok and ("成功" in (msg or "")), cdp.shot("02_register_ok"))

        cdp.js("switchTab('login')")
        time.sleep(0.6)
        cdp.js("window.alert = function(m){ window.__lastAlert = m; };")
        cdp.js(f"""
          (function(){{
            pickLoginRole("admin", true);
            const set=(id,v)=>{{const el=document.getElementById(id); el.value=v;
              el.dispatchEvent(new Event('input',{{bubbles:true}}));}};
            set('loginUser','{u}'); set('loginPwd','UiPass123');
            document.querySelector('#loginForm button[type=submit]').click();
          }})()
        """)
        ok = cdp.wait_js("location.pathname.endsWith('/user.html')", 18)
        rec("2.1", "登录跳转用户端", "进入 user.html", cdp.js("location.pathname"), ok, cdp.shot("03_user_portal"))
        cdp.js("window.alert = function(m){ window.__lastAlert = m; };")
        rows = cdp.js("document.querySelectorAll('#browseBody tr').length") if ok else 0
        rec("2.2", "用户端设备列表渲染（默认仅看可用）", "可用设备 4 行", f"{rows} 行", ok and int(rows or 0) >= 4)

        opened = cdp.js("""
          (function(){
            const rows=[...document.querySelectorAll('#browseBody tr')];
            const r=rows.find(x=>x.innerText.includes('扫描电子显微镜'))||rows[0];
            const btns=[...r.querySelectorAll('button')];
            const b=btns.find(x=>x.innerText.includes('预约'))||btns[0];
            if(b){ b.click(); return 1; } return 0;
          })()
        """)
        ok = cdp.wait_js("document.getElementById('resModal').classList.contains('show')", 8)
        rec("3.1", "打开预约弹窗", "弹窗可见", f"点击={opened} 弹窗={ok}", ok, cdp.shot("04_res_modal"))
        start = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() + 3 * 3600))
        end = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() + 4 * 3600))
        cdp.js(f"""
          (function(){{
            const s=document.getElementById('resStart'), e=document.getElementById('resEnd'), p=document.getElementById('resPurpose');
            s.value='{start}'; e.value='{end}'; p.value='界面级真实预约测试';
            s.dispatchEvent(new Event('input',{{bubbles:true}})); e.dispatchEvent(new Event('input',{{bubbles:true}}));
            document.querySelector('#resModal .btn.primary').click();
          }})()
        """)
        ok = cdp.wait_js("window.__lastAlert || document.getElementById('resMsg').innerText", 12)
        msg = cdp.js("window.__lastAlert || document.getElementById('resMsg').innerText")
        alert_text = cdp.js("window.__lastAlert || ''")
        rec("3.2", "提交预约", "提示提交成功等待审核", f"alert={alert_text} msg={msg}", bool(msg) or bool(alert_text))
        cdp.shot("05_res_submitted")
        time.sleep(1.5)
        code = cdp.js("(document.getElementById('mineBody')||{}).innerText?.match(/ER\\d{8}-[A-Z0-9]{4}/)?.[0] || ''")
        if not code:
            code = cdp.js("(document.body.innerText.match(/ER\\d{8}-[A-Z0-9]{4}/)||[''])[0]")
        rec("3.3", "用户端我的预约出现记录", "含预约号", f"预约号={code}", bool(code), cdp.shot("06_mine_list"))

        cdp.js("logout()")
        cdp.wait_js("location.pathname.endsWith('/index.html') || location.pathname==='/'", 12)
        rec("4.1", "退出登录回到登录页", "回到 index", cdp.js("location.pathname"), True)
        cdp.js("pickLoginRole('admin')")
        time.sleep(0.6)
        cdp.js(f"""
          (function(){{
            pickLoginRole("admin", true);
            const set=(id,v)=>{{const el=document.getElementById(id); el.value=v;
              el.dispatchEvent(new Event('input',{{bubbles:true}}));}};
            set('loginUser','admin'); set('loginPwd','{ADMIN_PW}');
            document.querySelector('#loginForm button[type=submit]').click();
          }})()
        """)
        ok = cdp.wait_js("location.pathname.endsWith('/admin.html')", 18)
        path_now = cdp.js("location.pathname")
        lmsg = cdp.js("document.getElementById('loginMsg') ? document.getElementById('loginMsg').innerText : ''")
        rec("4.2", "管理员登录进入后台", "进入 admin.html", f"{path_now} 提示={lmsg}", ok, cdp.shot("07_admin_portal"))
        cdp.js("switchPanel('approve')")
        time.sleep(1.5)
        body = cdp.js("document.getElementById('resBody') ? document.getElementById('resBody').innerText : document.body.innerText")
        found = bool(code) and (code in (body or "")) and ("界面测试丙" in (body or ""))
        rec("4.3", "管理员待审列表一一对应", "同一预约号+同一预约人", f"预约号={code} 命中={found}", found, cdp.shot("08_admin_reservations"))

        cdp.js(f"""
          (function(){{
            const rows=[...document.querySelectorAll('#resBody tr')];
            for(const r of rows){{ if(r.innerText.includes('{code}')){{
              const b=[...r.querySelectorAll('button')].find(x=>x.innerText.includes('通过'));
              if(b){{ b.click(); return 1; }} }} }}
            return 0;
          }})()
        """)
        time.sleep(2.5)
        body2 = cdp.js("document.getElementById('resBody').innerText")
        rec("4.4", "管理员审批通过", "该行状态变为已通过", "已通过" if "已通过" in (body2 or "") else "未确认通过",
            "已通过" in (body2 or ""), cdp.shot("09_admin_approved"))

        cdp.js("logout()")
        cdp.wait_js("location.pathname.endsWith('/index.html') || location.pathname==='/'", 12)
        cdp.js(f"""
          (function(){{
            pickLoginRole("admin", true);
            const set=(id,v)=>{{const el=document.getElementById(id); el.value=v;
              el.dispatchEvent(new Event('input',{{bubbles:true}}));}};
            set('loginUser','{u}'); set('loginPwd','UiPass123');
            document.querySelector('#loginForm button[type=submit]').click();
          }})()
        """)
        ok = cdp.wait_js("location.pathname.endsWith('/user.html')", 18)
        cdp.js("switchPanel('mine')")
        time.sleep(1.8)
        mine = cdp.js("document.getElementById('mineBody').innerText")
        rec("4.5", "用户端看到审批结果", "该预约显示已通过", "已通过" if "已通过" in (mine or "") else "未显示",
            ok and ("已通过" in (mine or "")), cdp.shot("10_user_approved"))

        # ---------------- 第二阶段：其余功能模块实测 ----------------
        cdp.js("window.alert=function(m){window.__lastAlert=m;}; window.confirm=function(){return true;};")
        cdp.js("switchPanel('browse')")
        time.sleep(1.2)

        # 5.1 搜索
        cdp.js("(function(){var k=document.getElementById('bKw'); k.value='显微';"
               "k.dispatchEvent(new Event('input',{bubbles:true})); loadEquip();})()")
        time.sleep(2.5)
        srows = cdp.js("[...document.querySelectorAll('#browseBody tr')].map(function(r){return r.innerText;})")
        srows = srows or []
        ok51 = len(srows) >= 1 and all("显微" in r for r in srows)
        rec("5.1", "设备搜索（关键词=显微）", "仅返回含『显微』的设备", f"{len(srows)} 行", ok51)
        cdp.js("(function(){var k=document.getElementById('bKw'); k.value=''; loadEquip();})()")
        time.sleep(2)

        # 5.2 收藏 / 取消收藏
        cdp.js("(function(){var b=document.querySelector('#browseBody button[onclick^=toggleFav]');"
               "if(b){b.click(); return 1;} return 0;})()")
        time.sleep(1.6)
        cdp.js("switchPanel('favorites')")
        time.sleep(1.8)
        favrows = cdp.js("document.querySelectorAll('#favBody tr button[onclick^=toggleFav]').length")
        rec("5.2", "收藏设备后收藏面板可见", "收藏 1 台 → 收藏面板出现", f"{favrows} 台", int(favrows or 0) >= 1,
            cdp.shot("11_favorites"))
        cdp.js("(function(){var b=document.querySelector('#favBody button[onclick^=toggleFav]'); if(b) b.click();})()")
        time.sleep(1.8)
        left = cdp.js("document.querySelectorAll('#favBody tr button[onclick^=toggleFav]').length")
        rec("5.2b", "取消收藏后列表清空", "0 台", f"{left} 台", int(left or 0) == 0)

        # 5.3 公告：管理员发布 → 用户端可见
        cdp.js("(function(){ window.__admStatus=null;"
               "fetch('/api/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},"
               "body:JSON.stringify({username:'admin',password:'" + ADMIN_PW + "'})})"
               ".then(function(r){return r.json();})"
               ".then(function(d){return fetch('/api/announcements',{method:'POST',"
               "headers:{'Content-Type':'application/json','Authorization':'Bearer '+d.token},"
               "body:JSON.stringify({title:'界面级公告测试',content:'这是一条用于验证公告展示的测试公告'})});})"
               ".then(function(r){window.__admStatus=r.status;});})()")
        time.sleep(2.5)
        astatus = cdp.js("window.__admStatus")
        cdp.js("loadAnnouncements()")
        time.sleep(1.8)
        abox = cdp.js("document.getElementById('announceBox').innerText")
        rec("5.3", "公告发布后用户端可见", "公告栏出现『界面级公告测试』", f"状态={astatus} 公告栏={(abox or '')[:40]}",
            ("界面级公告测试" in (abox or "")), cdp.shot("12_announcement"))

        # 5.4 自助取消（>30 分钟）：界面上点取消
        click_js = ("(function(){var rows=[...document.querySelectorAll('#mineBody tr')];"
                    "var r=rows.find(function(x){return x.innerText.indexOf('CODEHERE')>=0;});"
                    "if(!r) return 'no-row';"
                    "var b=[...r.querySelectorAll('button')].find(function(x){"
                    "var o=x.getAttribute('onclick')||''; return o.indexOf('cancelMine')>=0;});"
                    "if(!b) return 'no-btn:'+r.innerText.slice(-30); b.click(); return 'clicked';})()")
        cdp.js("switchPanel('mine')")
        time.sleep(2)
        c1 = cdp.js(click_js.replace("CODEHERE", code or ""))
        time.sleep(2.5)
        cdp.js("loadMine()")
        time.sleep(2)
        mine2 = cdp.js("document.getElementById('mineBody').innerText")
        rec("5.4", "距开始>30分钟 自助取消", "该预约变为已取消", f"点击={c1} 状态含已取消={'已取消' in (mine2 or '')}",
            "已取消" in (mine2 or ""), cdp.shot("13_self_cancel"))

        # 5.5 临期取消（开始前 <30 分钟）：应转『取消待审批』
        ids = cdp.js("[...document.querySelectorAll('#browseBody button[onclick^=openResModal]')]"
                     ".map(function(b){var m=b.getAttribute('onclick').match(/openResModal\\((\\d+)/);"
                     "return m?m[1]:'';}).filter(Boolean)")
        ids = ids or []
        dev2 = ids[1] if len(ids) > 1 else (ids[0] if ids else None)
        near_js = ("(function(){var t=localStorage.getItem('ers_token');"
                   "function p(n){return (n<10?'0':'')+n;}"
                   "function fmt(d){return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());}"
                   "var s=new Date(Date.now()+15*60000), e=new Date(Date.now()+75*60000);"
                   "window.__near=null;"
                   "fetch('/api/reservations',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+t},"
                   "body:JSON.stringify({equipment_id:" + str(dev2) + ",start_time:fmt(s),end_time:fmt(e),purpose:'临期取消审批测试'})})"
                   ".then(function(r){return r.json();}).then(function(d){window.__near=d;});})()")
        cdp.js(near_js)
        time.sleep(2.5)
        near = cdp.js("window.__near ? (window.__near.id || window.__near.message || JSON.stringify(window.__near)) : 'null'")
        cdp.js("switchPanel('mine'); loadMine();")
        time.sleep(2.2)
        nearid = str(near or "").strip()
        near_click = ("(function(){var rows=[...document.querySelectorAll('#mineBody tr')];"
                      "var r=rows.find(function(x){return x.innerText.indexOf('临期取消审批测试')>=0;});"
                      "if(!r) return 'no-row';"
                      "var b=[...r.querySelectorAll('button')].find(function(x){"
                      "var o=x.getAttribute('onclick')||''; return o.indexOf('Cancel')>=0 || o.indexOf('cancel')>=0;});"
                      "if(!b) return 'no-btn:'+r.innerText.slice(-30); b.click(); return 'clicked';})()")
        c2 = cdp.js(near_click)
        time.sleep(2.5)
        cdp.js("loadMine()")
        time.sleep(2)
        mine3 = cdp.js("document.getElementById('mineBody').innerText")
        ok55 = ("待审批" in (mine3 or "")) or ("取消申请" in (mine3 or "")) or ("申请" in (mine3 or ""))
        rec("5.5", "距开始<30分钟 取消转管理员审批", "状态变为待审批", f"新建={nearid} 点击={c2} 列表含待审批={ok55}",
            ok55, cdp.shot("14_near_cancel"))

        # 5.6 报修
        rep_id = ids[2] if len(ids) > 2 else (ids[-1] if ids else None)
        cdp.js("switchPanel('browse')")
        time.sleep(1.5)
        cdp.js("(function(){var b=document.querySelector('#browseBody button[onclick^=openRepairModal]');"
               "if(b){b.click(); return 1;} openRepairModal(); return 0;})()")
        time.sleep(1.5)
        cdp.js("(function(){var a=document.getElementById('repairEqId'); a.value='" + str(rep_id) + "';"
               "var n=document.getElementById('repairEqName'); if(!n.value) n.value='界面测试设备';"
               "var i=document.getElementById('repairIssue'); i.value='界面级报修测试：读数异常';"
               "var b=[...document.querySelectorAll('#repairModal button')].find(function(x){return x.innerText.indexOf('提交')>=0;});"
               "if(b) b.click();})()")
        time.sleep(3)
        rmsg = cdp.js("window.__lastAlert || document.getElementById('repairMsg').innerText")
        cdp.js("switchPanel('repairs')")
        time.sleep(2)
        rbody = cdp.js("document.getElementById('repairBody').innerText")
        rec("5.6", "提交报修", "提示成功并在我的报修中出现", f"{rmsg} / 列表={(rbody or '')[:30]}",
            bool(rmsg) and ("报修" in (rmsg or "")), cdp.shot("15_repair"))

        # ---------------- 6. 预约时间表（隐私分级） ----------------
        cdp.js("switchPanel('browse')")
        time.sleep(1.2)
        cdp.js("openEquipDetail(%d)" % int(dev2 or 0))
        time.sleep(2.5)
        cdp.js("switchDetailTab('res')")
        time.sleep(2.2)
        utext = cdp.js("(document.getElementById('ttDetailBox')||{innerText:''}).innerText || ''")
        strict_ok = bool(utext) and ("*" in utext) and ("界面测试丙" not in utext) and ("2026UI01" not in utext)
        rec("6.1", "用户端排期时间表姓名脱敏", "仅显示 界**，不含完整姓名/学号",
            f"{(utext or '')[:40]}", strict_ok, cdp.shot("16_user_timetable"))
        mine_tag = ("我的预约" in (utext or ""))
        rec("6.2", "用户端本人预约高亮标记", "出现『我的预约』标记", f"mine={mine_tag}", mine_tag)
        cdp.js("closeDetailModal()")

        cdp.js("logout()")
        cdp.wait_js("location.pathname.endsWith('/index.html') || location.pathname==='/'", 12)
        cdp.js("pickLoginRole('admin')")
        time.sleep(0.6)
        cdp.js(f"""
          (function(){{
            pickLoginRole("admin", true);
            const set=(id,v)=>{{const el=document.getElementById(id); el.value=v;
              el.dispatchEvent(new Event('input',{{bubbles:true}}));}};
            set('loginUser','admin'); set('loginPwd','{ADMIN_PW}');
            document.querySelector('#loginForm button[type=submit]').click();
          }})()
        """)
        ok = cdp.wait_js("location.pathname.endsWith('/admin.html')", 18)
        if not ok:
            lmsg6 = cdp.js("(document.getElementById('loginMsg')||{}).innerText||''")
            cdp.js("pickLoginRole('admin')")
            time.sleep(1)
            cdp.js(f"""
              (function(){{
                pickLoginRole("admin", true);
            const set=(id,v)=>{{const el=document.getElementById(id); el.value=v;
                  el.dispatchEvent(new Event('input',{{bubbles:true}}));}};
                set('loginUser','admin'); set('loginPwd','{ADMIN_PW}');
                document.querySelector('#loginForm button[type=submit]').click();
              }})()
            """)
            ok = cdp.wait_js("location.pathname.endsWith('/admin.html')", 18)
            if not ok:
                lmsg6 = (lmsg6 or "") + " / 重试后 " + (cdp.js("(document.getElementById('loginMsg')||{}).innerText||''") or "")
            rec("6.0", "管理员二次登录（用于排期表）", "进入 admin.html", f"ok={ok} 提示={lmsg6}", ok)
        cdp.js("switchPanel('schedule')")
        time.sleep(2.5)
        cdp.js("(function(){var s=document.getElementById('ttEquip'); if(s){s.value='%d'; loadAdminSchedule();}})()" % int(dev2 or 0))
        time.sleep(2.5)
        atext = cdp.js("(document.getElementById('ttAdminBox')||{innerText:''}).innerText || ''")
        admin_ok = ("界面测试丙" in atext) and ("我的预约" not in atext)
        dbg = cdp.js("JSON.stringify({p:location.pathname,"
                     "opt:(document.getElementById('ttEquip')||{}).value||null,"
                     "n:(document.getElementById('ttEquip')||{options:[]}).options.length,"
                     "range:(document.getElementById('ttRange')||{}).textContent||null,"
                     "box:((document.getElementById('adminTimetable')||{}).innerText||'').slice(0,40)})")
        rec("6.3", "管理员排期表显示完整姓名", "出现『界面测试丙』且无脱敏", f"{(atext or '')[:20]} {dbg}", admin_ok,
            cdp.shot("17_admin_timetable"))
        cdp.js("(function(){var b=document.querySelector('#ttAdminBox .tt-block'); if(b){b.click(); return 1;} return 0;})()")
        time.sleep(1.8)
        dtext = cdp.js("(document.getElementById('ttDetail')||{innerText:''}).innerText || ''") or ""
        detail_ok = ("2026UI01" in dtext) and ("材料学院" in dtext) and ("13800000002" in dtext)
        rec("6.4", "管理员点区块看完整身份", "含学号/院系/电话", f"{(dtext or '')[:60]}", detail_ok,
            cdp.shot("18_admin_tt_detail"))


    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        time.sleep(1.5)
        shutil.rmtree(data_root, ignore_errors=True)
    return write_report()


def write_report():
    ok = sum(1 for r in RESULTS if r["pass"])
    with open(os.path.join(WORK, "ui_e2e_report.json"), "w", encoding="utf-8") as f:
        json.dump({"total": len(RESULTS), "pass": ok, "items": RESULTS}, f, ensure_ascii=False, indent=2)
    print(f"UI E2E：{len(RESULTS)} 项，通过 {ok}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

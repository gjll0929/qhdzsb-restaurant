# -*- coding: utf-8 -*-
"""v1.0.4 回归：新补贴时段规则（上下午各计一次+中午交集叠加）、补贴现场照片、
登记明细页管理员确认大按钮、保存自动提交审核、确认通过自动关闭、费用结算 bug 修复。
用法: python test_v104.py [BASE_URL]
"""
import sys, json, urllib.request, urllib.error, http.cookiejar

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
DAY = "2026-12-24"
passed = failed = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("OK   " + name + ((" | " + extra) if extra else ""))
    else:
        failed += 1
        print("FAIL " + name + ((" | " + extra) if extra else ""))


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(op, method, path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        r = op.open(req, timeout=20)
        raw = r.read()
        ct = r.headers.get("Content-Type", "")
        try:
            return r.status, (json.loads(raw.decode()) if "json" in ct else raw.decode("utf-8", "ignore"))
        except Exception:
            return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode())
        except Exception:
            return e.code, raw


admin, cashier = client(), client()
s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录", s == 200 and d.get("ok"))
s, d = call(cashier, "POST", "/api/login", {"username": "cashier_v103", "password": "cashier123"})
check("结算员登录", s == 200 and d.get("ok"))

# 人员名单（幂等准备与清理）
TEST_NAMES = ("时段测试人", "照片测试人")
def clean_persons():
    s, d = call(cashier, "GET", "/api/overtime/persons")
    for p in d.get("persons", []):
        if p["name"] in TEST_NAMES:
            call(cashier, "DELETE", "/api/overtime/persons/" + str(p["id"]))

clean_persons()
for nm in TEST_NAMES:
    s, d = call(cashier, "POST", "/api/overtime/persons", {"name": nm})
    check("录入测试人员 " + nm, s == 200)

# ---------- 1. 页面 / 脚本 / 样式结构 ----------
s, page = call(admin, "GET", "/")
check("页面：登记明细页管理员确认大按钮", 'id="otAdminConfirmBar"' in page and 'id="otAdminConfirmBtn"' in page
      and page.find('id="otRecordsTab"') < page.find('id="otAdminConfirmBar"') < page.find('id="otList"'))
check("页面：补贴编辑弹窗含现场照片区", 'id="otPhotos"' in page and '现场照片' in page)
check("页面：新时段规则文案", "6:55前" in page and "8:55前" in page and "21:05后" in page
      and "22:35后" in page and "13:35" in page and "15:55" in page)
s, js = call(admin, "GET", "/static/app.js")
js = js if isinstance(js, str) else ""
check("脚本：保存后自动提交审核", "api('/api/overtime/day-review', { method: 'POST', body: { date: wd } })" in js)
check("脚本：确认通过后自动关闭弹窗", "if (action === 'approve') {" in js and "closeModal('otDayModal');" in js)
check("脚本：登记明细页确认按钮绑定", "$('otAdminConfirmBtn').addEventListener('click'" in js)
check("脚本：确认通过按钮加大", 'class="btn btn-primary btn-lg" id="otDayApprove"' in js)
check("脚本：补贴照片渲染与提交", "renderPhotos('otPhotos', otState.editPhotos)" in js and "photos: otState.editPhotos.slice()" in js)
check("脚本：费用结算 ret 未定义 bug 已修复",
      "clampRet(ret);" not in js and "clampRet(orderState.settleQty[sid] || 0);" in js)
s, css = call(admin, "GET", "/static/app.css")
css = css if isinstance(css, str) else ""
check("样式：大按钮与确认条样式", ".btn-lg" in css and ".ot-admin-confirm-bar" in css)

# ---------- 2. 新补贴时段规则（每档 10 元，上午/下午/中午可叠加） ----------
cases = [
    ("06:00", "23:00", 5, 50, "上午2+下午2+中午1=5档"),
    ("06:55", "12:00", 2, 20, "上午6:55含 2档"),
    ("06:54", "12:00", 2, 20, "上午6:54 2档"),
    ("06:56", "08:55", 1, 10, "上午8:55含 1档"),
    ("08:56", "12:00", None, None, "上午超8:55且无中午交集 → 拒绝"),
    ("09:00", "13:35", 1, 10, "中午13:35含交集 1档"),
    ("13:00", "14:00", 1, 10, "中午部分交集 1档"),
    ("13:35", "15:55", 1, 10, "中午完整时段 1档"),
    ("09:00", "21:05", 2, 20, "下午21:05含1档+中午1档=2档"),
    ("09:00", "22:35", 3, 30, "下午22:35含2档+中午1档=3档"),
    ("16:00", "22:00", 1, 10, "下午1档，中午无交集"),
    ("15:56", "21:04", None, None, "全不命中 → 拒绝"),
    ("09:00", "12:00", None, None, "白天短时段 → 拒绝"),
]
created_batches = []
for st, et, tier, amount, label in cases:
    s, d = call(cashier, "POST", "/api/overtime", {
        "work_date": DAY, "type": "日加补贴", "start_time": st, "end_time": et,
        "persons": ["时段测试人"], "note": label,
    })
    if tier is None:
        check("拒绝：" + label, s == 400 and d.get("ok") is False, str(d)[:100])
    else:
        check("计发：" + label + " → " + str(amount) + "元",
              s == 200 and d.get("tier") == tier and abs(d.get("amount_per_person", -1) - amount) < 0.01,
              "tier=%s amount=%s" % (d.get("tier"), d.get("amount_per_person")))
        if d.get("batch_no"):
            created_batches.append(d["batch_no"])

# 值班仍固定 10 元
s, d = call(cashier, "POST", "/api/overtime", {
    "work_date": DAY, "type": "值班", "persons": ["时段测试人"], "note": "值班校验",
})
check("值班固定 10 元/人·次", s == 200 and d.get("amount_per_person") == 10 and d.get("tier") == 1)
if d.get("batch_no"):
    created_batches.append(d["batch_no"])

# ---------- 3. 补贴现场照片上传 / 编辑 / 校验 ----------
s, d = call(cashier, "POST", "/api/overtime", {
    "work_date": DAY, "type": "日加补贴", "start_time": "06:30", "end_time": "22:40",
    "persons": ["照片测试人"], "note": "照片校验", "photos": [PNG, PNG],
})
check("补贴登记带照片成功", s == 200)
if s == 200:
    bno = d["batch_no"]
    created_batches.append(bno)
    rec = d["records"][0]
    check("照片已保存到 /uploads/", len(rec.get("photos") or []) == 2
          and all(p.startswith("/uploads/ot_") for p in rec["photos"]), str(rec.get("photos"))[:160])
    for p in rec["photos"]:
        s2, _ = call(cashier, "GET", p)
        check("照片可访问 " + p[-16:], s2 == 200)
    s, d2 = call(cashier, "PUT", "/api/overtime/batch/" + bno, {
        "work_date": DAY, "type": "日加补贴", "start_time": "06:30", "end_time": "22:40",
        "persons": ["照片测试人"], "note": "照片编辑", "photos": rec["photos"],
    })
    check("编辑保留已存照片", s == 200 and (d2["records"][0].get("photos") or []) == rec["photos"])
    s, d3 = call(cashier, "POST", "/api/overtime", {
        "work_date": DAY, "type": "值班", "persons": ["照片测试人"], "photos": [PNG] * 5,
    })
    check("超过 4 张照片被拒", s == 400 and "最多上传" in str(d3.get("error", "")))
    s, d4 = call(cashier, "POST", "/api/overtime", {
        "work_date": DAY, "type": "值班", "persons": ["照片测试人"], "photos": ["not-an-image"],
    })
    check("非法图片数据被拒", s == 400)

# ---------- 4. 每日汇总提交 → 管理员确认（含确认后锁定与撤销） ----------
s, d = call(cashier, "POST", "/api/overtime/day-review", {"date": DAY})
check("自动提交对应的每日汇总审核接口可用", s == 200 and d.get("review", {}).get("status") == "pending", str(d)[:120])
s, d = call(cashier, "POST", "/api/overtime/day-review/" + DAY + "/approve", {})
check("结算员无权确认", s == 403)
s, d = call(admin, "POST", "/api/overtime/day-review/" + DAY + "/approve", {"note": "核对无误"})
check("管理员确认通过", s == 200 and d.get("review", {}).get("status") == "approved")
s, d = call(cashier, "POST", "/api/overtime", {
    "work_date": DAY, "type": "值班", "persons": ["时段测试人"],
})
check("已确认日禁止新增记录", s == 400 and "已由管理员确认" in str(d.get("error", "")))
s, d = call(admin, "POST", "/api/overtime/day-review/" + DAY + "/reopen", {})
check("管理员可撤销确认以更正", s == 200)

# ---------- 5. 清理测试数据 ----------
for bno in created_batches:
    call(cashier, "DELETE", "/api/overtime/batch/" + bno)
s, d = call(cashier, "GET", "/api/overtime?month=" + DAY[:7])
check("测试数据已清理", not any(r.get("person_name") in TEST_NAMES for r in d.get("records", [])))
clean_persons()

print("\n=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

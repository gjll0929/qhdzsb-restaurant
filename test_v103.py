# -*- coding: utf-8 -*-
"""v1.0.3 回归：出库明细去logo/快捷数字、牡丹厅候选移除、低库存点击筛选、客存酒水分类、
添加酒水按钮置顶、待扣库单据追加酒水（数量累加/独立签字/费用同步/扣库）。
用法: python test_v103.py [BASE_URL]
"""
import sys, json, urllib.request, urllib.error, http.cookiejar

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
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


admin, keeper, cashier, viewer = client(), client(), client(), client()
s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录", s == 200 and d.get("ok"))

# ---------- 0. 准备账号 ----------
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v103", "cashier_v103", "viewer_v103"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
call(admin, "POST", "/api/users", {"username": "keeper_v103", "password": "keeper123", "role": "keeper"})
call(admin, "POST", "/api/users", {"username": "cashier_v103", "password": "cashier123", "role": "cashier"})
call(admin, "POST", "/api/users", {"username": "viewer_v103", "password": "viewer123", "role": "viewer"})
for op, u, p in ((keeper, "keeper_v103", "keeper123"), (cashier, "cashier_v103", "cashier123"), (viewer, "viewer_v103", "viewer123")):
    s, d = call(op, "POST", "/api/login", {"username": u, "password": p})
    check("登录 " + u, s == 200)

# ---------- 1. 页面 / 脚本 / 样式结构 ----------
s, page = call(admin, "GET", "/")
check("页面：追加弹窗与按钮", "appendModal" in page and "ap_signCanvas" in page and "ap_saveBtn" in page)
check("页面：低库存卡片可点击", 'id="statLowCard"' in page and "clickable" in page[page.find("statLowCard") - 120:page.find("statLowCard")])
check("页面：客存酒水分类可在脚本取到（由 window.CATEGORIES 注入）", "CATEGORIES" in page)
# 添加酒水按钮位于统计卡片之前
ia, ib = page.find('id="stockToolbar"'), page.find('id="statsGrid"')
check("页面：添加酒水按钮置于统计卡片上方", 0 <= ia < ib, "toolbar=%d stats=%d" % (ia, ib))
s, js = call(admin, "GET", "/static/app.js")
js = js if isinstance(js, str) else ""
check("脚本：出库明细无 logo 与快捷数字", "oe-photo-cell" not in js and "data-setqty" not in js and "oe-qty-quick" not in js)
check("脚本：低库存筛选函数与绑定", "function toggleLowOnly" in js and "state.lowOnly" in js and "$('statLowCard').addEventListener('click', toggleLowOnly)" in js)
check("脚本：分类栏取消全部", "['全部'].concat(CATEGORIES)" not in js)
check("脚本：追加流程", "function openAppend" in js and "function submitAppend" in js and "/append" in js)
check("脚本：牡丹厅候选移除", "RETIRED_ROOMS = ['牡丹厅']" in js)
s, css = call(admin, "GET", "/static/app.css")
css = css if isinstance(css, str) else ""
check("样式：追加记录样式存在", ".append-record" in css and ".ap-sign" in css)
check("样式：低库存选中高亮", ".stat-card.warn.active" in css)
# 追加签字板必须与结算签字板同款尺寸/禁用触摸滚动，否则手机上签不出字
check("样式：追加签字板 canvas 尺寸与触摸锁定",
      "#oe_signCanvas, #ap_signCanvas" in css and "touch-action: none" in css)
check("脚本：追加签字板按实际尺寸初始化",
      "function setupAppendSignPad" in js and "var height = rect.height || 140" in js
      and "setupAppendSignPad();" in js)

# ---------- 2. 分类包含客存酒水 ----------
s, d = call(admin, "GET", "/api/items")
check("分类：客存酒水可用", any("客存酒水" in str(u) for u in [page]) or "客存酒水" in js, "后端见创建用例")

# 清理测试库存
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V103"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, d = call(admin, "POST", "/api/items", {"name": "验证V103白酒", "category": "客存酒水", "unit": "瓶", "quantity": 100, "purchase_price": 10, "sale_price": 20})
check("建立客存酒水分类库存", s == 200 and d.get("item", {}).get("category") == "客存酒水", str(d)[:120])
item_a = d["item"]["id"]
s, d = call(admin, "POST", "/api/items", {"name": "验证V103红酒", "category": "红酒", "unit": "瓶", "quantity": 100, "purchase_price": 8, "sale_price": 30})
item_b = d["item"]["id"]

# ---------- 3. 牡丹厅仅从候选项移除 ----------
s, d = call(keeper, "GET", "/api/temp-orders/meta")
rooms = d.get("rooms", [])
check("meta 候选项不含牡丹厅", "牡丹厅" not in rooms, str(rooms)[:160])

# ---------- 4. 建单 → 结算 → 审核 → 待扣库 ----------
DAY = "2027-09-01"
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": DAY, "room_name": "北戴河", "meal_unit": "验证V103单位", "note": "验证V103-追加",
    "signature": PNG, "items": [{"item_id": item_a, "out_qty": 2}, {"item_id": item_b, "out_qty": 1}],
})
check("建单成功", s == 200 and d.get("order", {}).get("status") == "open", str(d)[:120])
oid = d["order"]["id"]
s, d = call(keeper, "GET", "/api/temp-orders/" + str(oid))
orig = {i["item_name"]: i for i in d["order"]["items"]}
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % oid, {
    "returns": [], "meal_standard": 0, "headcount": 0, "billing_type": "挂账", "other_fees": [],
})
check("提交结算 → 待审核", s == 200 and d.get("order", {}).get("status") == "pending", str(d)[:120])
s, d = call(admin, "POST", "/api/temp-orders/%d/review" % oid, {"action": "approve", "note": "通过"})
check("管理员审核 → 待扣库", s == 200 and d.get("order", {}).get("status") == "approved", str(d)[:120])

# ---------- 5. 追加 API ----------
# 非待扣库不可追加
s, d = call(keeper, "POST", "/api/temp-orders/%d/append" % oid, {"items": [{"item_id": item_a, "out_qty": 1}], "signature": PNG})
check("待扣库可追加", s == 200 and d.get("order", {}).get("status") == "approved", str(d)[:140])
o = d["order"]
# 累加校验
it_a = next(i for i in o["items"] if i["item_id"] == item_a)
it_b = next(i for i in o["items"] if i["item_id"] == item_b)
check("同名酒水数量自动累加 2→3", it_a["out_qty"] == 3 and it_a["used_qty"] == 3, "out=%s used=%s" % (it_a["out_qty"], it_a["used_qty"]))
check("未追加酒水数量不变", it_b["out_qty"] == 1)
# 费用同步：原单 2×20+1×30=70，追加 1 瓶 × ¥20 → 90
check("追加费用同步（wine_fee/total_fee 70→90）", abs(o["wine_fee"] - 90) < 0.01 and abs(o["total_fee"] - 90) < 0.01, "wine=%s total=%s" % (o["wine_fee"], o["total_fee"]))
# 追加记录与独立签字
check("追加记录 1 条含独立签字", len(o.get("appends", [])) == 1 and o["appends"][0]["signature"] and o["appends"][0]["items"][0]["out_qty"] == 1, str(o.get("appends", []))[:200])
check("追加经手人为库管员", o["appends"][0]["operator"] == "keeper_v103" and o["appends"][0]["role"] == "keeper")
check("追加写日志 action=append", any(l["action"] == "append" for l in o.get("logs", [])))
check("使用人签字与追加签字各自独立存为图片", bool(o["signature"]) and bool(o["appends"][0]["signature"]) and o["signature"] != o["appends"][0]["signature"])
# 原单签字保持
s, d = call(keeper, "GET", "/api/temp-orders/" + str(oid))
check("详情返回追加记录", len(d["order"].get("appends", [])) == 1)

# 第二次追加：新酒水 → 新增明细行
s, d = call(keeper, "POST", "/api/temp-orders/%d/append" % oid, {
    "items": [{"item_id": item_b, "out_qty": 2}], "signature": PNG, "note": "再加红酒",
})
check("第二次追加成功", s == 200, str(d)[:120])
o = d["order"]
it_b = next(i for i in o["items"] if i["item_id"] == item_b)
check("第二次追加累加 1→3", it_b["out_qty"] == 3 and it_b["used_qty"] == 3)
check("两次追加独立留痕", len(o.get("appends", [])) == 2 and o["appends"][1]["note"] == "再加红酒")

# 校验失败场景
s, d = call(keeper, "POST", "/api/temp-orders/%d/append" % oid, {"items": [{"item_id": item_a, "out_qty": 1}]})
check("无签字拒绝追加", s == 400 and "签字" in d.get("error", ""), str(d)[:120])
s, d = call(keeper, "POST", "/api/temp-orders/%d/append" % oid, {"items": [{"item_id": 999999, "out_qty": 1}], "signature": PNG})
check("不存在酒水拒绝追加", s == 400, str(d)[:120])
s, d = call(viewer, "POST", "/api/temp-orders/%d/append" % oid, {"items": [{"item_id": item_a, "out_qty": 1}], "signature": PNG})
check("只读无权追加", s == 403, str(s))

# ---------- 6. 扣库：按累加后的实用量扣减 ----------
s, d = call(admin, "GET", "/api/items")
qa = next(i["quantity"] for i in d["items"] if i["id"] == item_a)
qb = next(i["quantity"] for i in d["items"] if i["id"] == item_b)
s, d = call(keeper, "POST", "/api/temp-orders/%d/deduct" % oid, {"note": "追加后扣库"})
check("追加后扣库成功", s == 200 and d.get("order", {}).get("status") == "settled", str(d)[:140])
s, d = call(admin, "GET", "/api/items")
qa2 = next(i["quantity"] for i in d["items"] if i["id"] == item_a)
qb2 = next(i["quantity"] for i in d["items"] if i["id"] == item_b)
check("库存按累加量扣减（A 3、B 3）", qa - qa2 == 3 and qb - qb2 == 3, "A %d→%d B %d→%d" % (qa, qa2, qb, qb2))
s, d = call(keeper, "POST", "/api/temp-orders/%d/append" % oid, {"items": [{"item_id": item_a, "out_qty": 1}], "signature": PNG})
check("已扣库单据不可追加", s == 400 and "待扣库" in d.get("error", ""), str(d)[:120])

print("\n通过 %d 项，失败 %d 项" % (passed, failed))
sys.exit(1 if failed else 0)

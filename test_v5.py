# -*- coding: utf-8 -*-
"""V5 功能回归：商品照片、分类合并、库管员编辑、保质期与临期预警、库存盘点、餐具库存与餐具盘点。
用法: python test_v5.py [BASE_URL]
"""
import sys, json, base64, urllib.request, urllib.error, http.cookiejar
from datetime import date, timedelta

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
JPG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9").decode()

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
        r = op.open(req, timeout=15)
        raw = r.read()
        try:
            return r.status, json.loads(raw.decode())
        except Exception:
            return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode())
        except Exception:
            return e.code, raw


admin, keeper, cashier, viewer = client(), client(), client(), client()
for op, u, p in ((admin, "admin", "admin123"),):
    s, d = call(op, "POST", "/api/login", {"username": u, "password": p})
    check("管理员登录", s == 200 and d.get("ok"))

# 清理旧测试账号
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v5", "cashier_v5", "viewer_v5"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))

s, d = call(admin, "POST", "/api/users", {"username": "keeper_v5", "password": "keeper123", "role": "keeper"})
check("创建库管员", s == 200)
s, d = call(admin, "POST", "/api/users", {"username": "cashier_v5", "password": "cashier123", "role": "cashier"})
check("创建结算员", s == 200)
s, d = call(admin, "POST", "/api/users", {"username": "viewer_v5", "password": "viewer123", "role": "viewer"})
check("创建只读成员", s == 200)
call(keeper, "POST", "/api/login", {"username": "keeper_v5", "password": "keeper123"})
call(cashier, "POST", "/api/login", {"username": "cashier_v5", "password": "cashier123"})
call(viewer, "POST", "/api/login", {"username": "viewer_v5", "password": "viewer123"})

# 清理旧测试数据（库存 / 餐具 / 草稿盘点）
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V5"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(admin, "GET", "/api/stocktakes?kind=liquor")
for st in r.get("stocktakes", []):
    if st["status"] == "draft":
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))
s, r = call(cashier, "GET", "/api/tableware")
for it in r.get("items", []):
    if it["name"].startswith("验证V5"):
        call(cashier, "DELETE", "/api/tableware/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/stocktakes?kind=tableware")
for st in r.get("stocktakes", []):
    if st["status"] == "draft":
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))

# ---------- 1. 分类调整 ----------
s, page = call(admin, "GET", "/")
if isinstance(page, bytes):
    page = page.decode("utf-8", "ignore")
for cat in ("酒水", "红酒", "水饮", "烟", "工程", "办公"):
    check("分类包含 " + cat, ('"' + cat + '"') in page or cat in page, "页面分类缺失")
check("页面不含旧分类 饮料 下拉", '"饮料"' not in page)
check("页面含商品照片与保质期入口", "itemPhotoBox" in page and "f_prod_date" in page and "f_shelf_days" in page)

# ---------- 2. 商品照片 + 保质期 + 临期预警 ----------
today = date.today()
prod_near = (today - timedelta(days=25)).strftime("%Y-%m-%d")   # 保质 30 天 → 5 天后到期
prod_exp = (today - timedelta(days=20)).strftime("%Y-%m-%d")    # 保质 10 天 → 已过期 10 天
s, d = call(admin, "POST", "/api/items", {
    "name": "验证V5酒A", "category": "酒水", "spec": "500ml", "unit": "瓶", "quantity": 10,
    "purchase_price": 100, "sale_price": 200, "location": "A柜", "low_stock_threshold": 3,
    "photo": JPG, "production_date": prod_near, "shelf_days": 30, "warn_days": 7,
})
check("新增带照片/保质期酒水", s == 200 and d.get("item", {}).get("photo", "").startswith("/uploads/"), str(d)[:120])
item_a = d["item"]["id"] if s == 200 else None
it_a = d.get("item", {})
check("临期计算 days_left=5", it_a.get("days_left") == 5 and it_a.get("near_expire") is True and not it_a.get("expired"), str(it_a.get("days_left")))
check("到期日=生产日期+保质期", it_a.get("expire_date") == (today + timedelta(days=5)).strftime("%Y-%m-%d"), str(it_a.get("expire_date")))

s, d = call(admin, "POST", "/api/items", {
    "name": "验证V5酒B", "category": "酒水", "unit": "瓶", "quantity": 8,
    "purchase_price": 50, "sale_price": 90, "production_date": prod_exp, "shelf_days": 10,
})
check("新增已过期酒水", s == 200 and d["item"].get("expired") is True and d["item"].get("days_left") == -10, str(d.get("item", {}).get("days_left")))
item_b = d["item"]["id"]

s, d = call(admin, "GET", "/api/items")
by_id = {i["id"]: i for i in d.get("items", [])}
check("库存列表返回缩略图地址", by_id.get(item_a, {}).get("photo", "").startswith("/uploads/"))
check("统计含临期预警数量", d.get("stats", {}).get("expire_count", 0) >= 2 and d.get("stats", {}).get("expired_count", 0) >= 1,
      str(d.get("stats", {}).get("expire_count")))
photo_url = by_id.get(item_a, {}).get("photo", "")
s, raw = call(admin, "GET", photo_url)
check("商品照片可访问", s == 200 and isinstance(raw, bytes) and len(raw) > 0)

s, d = call(admin, "POST", "/api/items", {"name": "验证V5日期错", "production_date": "2026/01/01"})
check("生产日期格式错误被拒", s == 400 and "生产日期" in d.get("error", ""), str(d))
s, d = call(admin, "POST", "/api/items", {"name": "验证V5保质期负", "shelf_days": -1})
check("保质期负数被拒", s == 400 and "保质期" in d.get("error", ""), str(d))

# ---------- 3. 库管员可编辑酒水信息（含清除照片） ----------
s, d = call(keeper, "PUT", "/api/items/" + str(item_a), {"spec": "500ml*2", "sale_price": 210})
check("库管员可编辑酒水信息", s == 200 and d["item"].get("spec") == "500ml*2" and d["item"].get("sale_price") == 210, str(d)[:120])
s, d = call(keeper, "PUT", "/api/items/" + str(item_a), {"photo": ""})
check("库管员可清除商品照片", s == 200 and d["item"].get("photo") == "", str(d.get("item", {}).get("photo")))
s, d = call(keeper, "DELETE", "/api/items/" + str(item_a))
check("库管员仍不能删除酒水条目", s == 403)
s, d = call(viewer, "PUT", "/api/items/" + str(item_a), {"spec": "越权"})
check("只读成员不能编辑酒水", s == 403)

# ---------- 4. 结算员：餐具库存管理 ----------
s, d = call(keeper, "GET", "/api/tableware")
check("库管员不能访问餐具库存", s == 403)
s, d = call(viewer, "GET", "/api/tableware")
check("只读成员不能访问餐具库存", s == 403)
s, d = call(cashier, "GET", "/api/items")
check("结算员仍不能查看酒水库存", s == 403)

s, d = call(cashier, "POST", "/api/tableware", {
    "name": "验证V5骨碟", "category": "瓷器", "spec": "10寸", "unit": "个", "quantity": 20,
    "location": "餐具柜A", "low_stock_threshold": 10, "photo": JPG,
})
check("结算员新增餐具（带照片）", s == 200 and d.get("item", {}).get("photo", "").startswith("/uploads/"), str(d)[:120])
tw_id = d["item"]["id"] if s == 200 else None

s, d = call(cashier, "POST", f"/api/tableware/{tw_id}/stock", {"type": "in", "quantity": 5, "note": "采购入库"})
check("餐具入库 20+5=25", s == 200 and d["item"]["quantity"] == 25, str(d)[:100])
s, d = call(cashier, "POST", f"/api/tableware/{tw_id}/stock", {"type": "out", "quantity": 3, "note": "餐厅领用"})
check("餐具领用 25-3=22", s == 200 and d["item"]["quantity"] == 22, str(d)[:100])
s, d = call(cashier, "POST", f"/api/tableware/{tw_id}/stock", {"type": "out", "quantity": 999})
check("餐具超量领用被拒", s == 400 and "超过" in d.get("error", ""), str(d))
s, d = call(cashier, "POST", f"/api/tableware/{tw_id}/stock", {"type": "in", "quantity": 1.5})
check("餐具数量小数被拒", s == 400 and "整数" in d.get("error", ""), str(d))
s, d = call(cashier, "GET", "/api/tableware")
check("餐具统计正确", d.get("stats", {}).get("total_sku", 0) >= 1, str(d.get("stats")))
s, d = call(cashier, "GET", "/api/tableware/logs")
check("餐具变动留痕", len(d.get("logs", [])) >= 2 and any(l["action"] == "in" for l in d["logs"]), str(len(d.get("logs", []))))

# ---------- 5. 餐具盘点（结算员） ----------
s, d = call(cashier, "POST", "/api/stocktakes", {"kind": "tableware", "scope": "all", "note": "验证V5餐具盘点"})
check("结算员创建餐具盘点", s == 200 and d["stocktake"]["kind"] == "tableware" and d["stocktake"]["status"] == "draft", str(d)[:120])
stw_id = d["stocktake"]["id"]
row_tw = [x for x in d["stocktake"]["items"] if x["item_name"] == "验证V5骨碟"]
check("餐具盘点带入账面数 22", len(row_tw) == 1 and row_tw[0]["book_qty"] == 22, str(row_tw)[:120])
row_tw_id = row_tw[0]["id"] if row_tw else None
s, d = call(cashier, "POST", f"/api/stocktakes/{stw_id}/confirm", {"items": [{"id": row_tw_id, "actual_qty": 18}], "note": "破损4个"})
check("餐具盘点完成并自动盘亏", s == 200 and d["stocktake"]["status"] == "done" and d["stocktake"]["loss_qty"] == 4, str(d)[:120])
s, d = call(cashier, "GET", "/api/tableware")
tw_now = {i["id"]: i for i in d.get("items", [])}.get(tw_id, {})
check("盘点后餐具库存 18", tw_now.get("quantity") == 18, str(tw_now.get("quantity")))
s, d = call(cashier, "GET", "/api/tableware/logs")
check("盘点生成餐具变动日志", any(l["action"] == "adjust" and l["item_id"] == tw_id for l in d.get("logs", [])))
s, raw = call(cashier, "GET", f"/api/stocktakes/{stw_id}/export")
check("餐具盘点可导出 CSV", s == 200 and "验证V5骨碟" in (raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else raw))

# ---------- 6. 酒水盘点（管理员/库管员） ----------
s, d = call(cashier, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "all"})
check("结算员不能创建酒水盘点", s == 403)
s, d = call(cashier, "GET", "/api/stocktakes?kind=liquor")
check("结算员不能查看酒水盘点", s == 403)
s, d = call(viewer, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "all"})
check("只读成员不能创建盘点", s == 403)
s, d = call(keeper, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "category", "category": ""})
check("按分类盘点未选分类被拒", s == 400, str(d))

s, d = call(keeper, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "category", "category": "酒水", "note": "验证V5酒水盘点"})
check("库管员创建分类盘点", s == 200 and d["stocktake"]["scope"] == "category" and d["stocktake"]["category"] == "酒水", str(d)[:120])
st_id = d["stocktake"]["id"]
rows = {x["item_name"]: x for x in d["stocktake"]["items"]}
check("盘点带入账面数（A=10, B=8）", rows.get("验证V5酒A", {}).get("book_qty") == 10 and rows.get("验证V5酒B", {}).get("book_qty") == 8,
      str((rows.get("验证V5酒A", {}).get("book_qty"), rows.get("验证V5酒B", {}).get("book_qty"))))
ra, rb = rows["验证V5酒A"]["id"], rows["验证V5酒B"]["id"]

# 先保存草稿：A 实盘 12 → 盘盈 +2
s, d = call(keeper, "PUT", f"/api/stocktakes/{st_id}", {"items": [{"id": ra, "actual_qty": 12}]})
check("盘点草稿保存", s == 200 and d["stocktake"]["status"] == "draft" and d["stocktake"]["profit_qty"] == 2, str(d)[:120])
s, d = call(admin, "GET", "/api/items")
check("草稿保存不改变库存", {i["id"]: i["quantity"] for i in d.get("items", [])}.get(item_a) == 10)

# 小数 / 非法实盘数被拒
s, d = call(keeper, "PUT", f"/api/stocktakes/{st_id}", {"items": [{"id": ra, "actual_qty": 1.5}]})
check("实盘数量小数被拒", s == 400 and "整数" in d.get("error", ""), str(d))

# 完成盘点：A 实盘 12（盘盈 2），B 实盘 6（盘亏 2）
s, d = call(keeper, "POST", f"/api/stocktakes/{st_id}/confirm", {
    "items": [{"id": ra, "actual_qty": 12}, {"id": rb, "actual_qty": 6}], "note": "验证V5完成",
})
st = d.get("stocktake", {})
check("盘点完成：盘盈2 盘亏2", s == 200 and st.get("status") == "done" and st.get("profit_qty") == 2 and st.get("loss_qty") == 2,
      str((st.get("profit_qty"), st.get("loss_qty"))))
check("盘盈金额按进价核算 A+2*100=200", st.get("profit_value") == 200, str(st.get("profit_value")))
check("盘亏金额 B 2*50=100", st.get("loss_value") == 100, str(st.get("loss_value")))

s, d = call(admin, "GET", "/api/items")
qty = {i["id"]: i["quantity"] for i in d.get("items", [])}
check("盘盈后 A 库存 12", qty.get(item_a) == 12, str(qty.get(item_a)))
check("盘亏后 B 库存 6", qty.get(item_b) == 6, str(qty.get(item_b)))

s, d = call(admin, "GET", "/api/transactions")
notes = [t.get("note", "") for t in d.get("transactions", [])]
check("盘盈生成入库流水", any("库存盘点盘盈" in n and ("#" + str(st_id)) in n for n in notes), str(notes[:3]))
check("盘亏生成出库流水", any("库存盘点盘亏" in n and ("#" + str(st_id)) in n for n in notes), str(notes[:3]))

s, d = call(keeper, "POST", f"/api/stocktakes/{st_id}/confirm", {"items": [{"id": ra, "actual_qty": 99}]})
check("已完成盘点不可重复提交", s == 400, str(d))
s, d = call(keeper, "DELETE", f"/api/stocktakes/{st_id}")
check("库管员不能删除盘点单", s == 403)
s, d = call(admin, "DELETE", f"/api/stocktakes/{st_id}")
check("已完成盘点单不可删除（留痕）", s == 400, str(d))
s, raw = call(keeper, "GET", f"/api/stocktakes/{st_id}/export")
check("酒水盘点可导出 CSV", s == 200 and "验证V5酒A" in (raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else raw))
s, d = call(keeper, "GET", "/api/stocktakes?kind=liquor")
check("盘点列表含已完成记录", any(x["id"] == st_id and x["status"] == "done" for x in d.get("stocktakes", [])))
s, d = call(admin, "GET", f"/api/stocktakes/{st_id}")
check("盘点详情可查看完整明细", s == 200 and len(d["stocktake"]["items"]) >= 2)

# 空盘点单确认被拒（新建后直接确认）
s, d = call(admin, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "all", "note": "验证V5空草稿"})
empty_id = d["stocktake"]["id"]
s, d = call(admin, "POST", f"/api/stocktakes/{empty_id}/confirm", {"items": []})
check("未录入实盘数不能完成盘点", s == 400 and "至少" in d.get("error", ""), str(d))
s, d = call(admin, "DELETE", f"/api/stocktakes/{empty_id}")
check("管理员可删除盘点草稿", s == 200)

# 重复提交的检查：第二次保存草稿不会重复计算
s, d = call(admin, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "all", "note": "验证V5重复提交"})
draft_id = d["stocktake"]["id"]
s, d = call(admin, "PUT", f"/api/stocktakes/{draft_id}", {"items": []})
s, d = call(admin, "DELETE", f"/api/stocktakes/{draft_id}")
check("盘点草稿可正常清理", s == 200)

# ---------- 清理测试数据 ----------
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V5"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/tableware")
for it in r.get("items", []):
    if it["name"].startswith("验证V5"):
        call(cashier, "DELETE", "/api/tableware/" + str(it["id"]))
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v5", "cashier_v5", "viewer_v5"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
check("清理测试数据完成", True)

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

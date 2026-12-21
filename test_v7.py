# -*- coding: utf-8 -*-
"""V7 功能回归：入库 / 出库 / 结算 / 审核 / 库存盘点 的商品照片核对（照片快照 + 旧数据回退）。
用法: python test_v7.py [BASE_URL]
"""
import sys, json, base64, urllib.request, urllib.error, http.cookiejar

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
JPG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"7" * 64 + b"\xff\xd9").decode()
JPG2 = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"8" * 64 + b"\xff\xd9").decode()
SIG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="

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


admin, keeper, cashier = client(), client(), client()
s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录", s == 200 and d.get("ok"))

# 清理旧测试账号
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v7", "cashier_v7"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
call(admin, "POST", "/api/users", {"username": "keeper_v7", "password": "keeper123", "role": "keeper"})
call(admin, "POST", "/api/users", {"username": "cashier_v7", "password": "cashier123", "role": "cashier"})
call(keeper, "POST", "/api/login", {"username": "keeper_v7", "password": "keeper123"})
call(cashier, "POST", "/api/login", {"username": "cashier_v7", "password": "cashier123"})

# 清理旧测试数据
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V7"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(admin, "GET", "/api/temp-orders?status=open")
for o in r.get("orders", []):
    if o["room_name"] == "V7厅房":
        call(admin, "DELETE", "/api/temp-orders/" + str(o["id"]))
s, r = call(admin, "GET", "/api/stocktakes?kind=liquor")
for st in r.get("stocktakes", []):
    if st["status"] == "draft" and str(st.get("note", "")).startswith("验证V7"):
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))
s, r = call(cashier, "GET", "/api/tableware")
for it in r.get("items", []):
    if it["name"].startswith("验证V7"):
        call(cashier, "DELETE", "/api/tableware/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/stocktakes?kind=tableware")
for st in r.get("stocktakes", []):
    if st["status"] == "draft" and str(st.get("note", "")).startswith("验证V7"):
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))

# ---------- 准备商品 ----------
s, d = call(admin, "POST", "/api/items", {
    "name": "验证V7酒A", "category": "酒水", "spec": "500ml", "unit": "瓶", "quantity": 20,
    "purchase_price": 100, "sale_price": 200, "location": "A柜", "low_stock_threshold": 3, "photo": JPG,
})
check("新增带照片酒水 A", s == 200 and d["item"]["photo"].startswith("/uploads/"))
item_a = d["item"]["id"]
photo_a = d["item"]["photo"]
s, d = call(admin, "POST", "/api/items", {
    "name": "验证V7酒B", "category": "酒水", "spec": "500ml", "unit": "瓶", "quantity": 15,
    "purchase_price": 80, "sale_price": 150, "location": "A柜", "low_stock_threshold": 3,
})
check("新增无照片酒水 B", s == 200 and d["item"]["photo"] == "")
item_b = d["item"]["id"]

# ---------- 1. 出库单：明细带商品照片快照 ----------
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-17", "room_name": "V7厅房", "meal_unit": "验证单位", "note": "验证V7出库",
    "signature": SIG, "items": [{"item_id": item_a, "out_qty": 3}, {"item_id": item_b, "out_qty": 2}],
})
check("库管员创建出库单", s == 200 and d.get("ok"), str(d)[:120])
oid = d["order"]["id"]
rows = {x["item_name"]: x for x in d["order"]["items"]}
check("出库单返回明细照片（有照片商品）", rows.get("验证V7酒A", {}).get("photo") == photo_a, str(rows.get("验证V7酒A", {}).get("photo")))
check("出库单返回明细照片（无照片商品为空）", rows.get("验证V7酒B", {}).get("photo") == "", str(rows.get("验证V7酒B", {}).get("photo")))

s, d = call(admin, "GET", "/api/temp-orders/" + str(oid))
rows = {x["item_name"]: x for x in d["order"]["items"]}
check("单据详情接口返回明细照片", rows.get("验证V7酒A", {}).get("photo") == photo_a)

# 修改商品照片后：已建单据仍保留当时快照，便于事后核对
s, d = call(admin, "PUT", "/api/items/" + str(item_a), {"photo": JPG2})
new_photo_a = d["item"]["photo"]
check("商品 A 更换照片", s == 200 and new_photo_a.startswith("/uploads/") and new_photo_a != photo_a)
s, d = call(admin, "GET", "/api/temp-orders/" + str(oid))
rows = {x["item_name"]: x for x in d["order"]["items"]}
check("出库单保留下单时照片快照", rows.get("验证V7酒A", {}).get("photo") == photo_a, str(rows.get("验证V7酒A", {}).get("photo")))
# 无照片商品后来补拍：旧单据回退显示当前照片
s, d = call(admin, "PUT", "/api/items/" + str(item_b), {"photo": JPG})
photo_b = d["item"]["photo"]
s, d = call(admin, "GET", "/api/temp-orders/" + str(oid))
rows = {x["item_name"]: x for x in d["order"]["items"]}
check("旧明细无快照时回退当前商品照片", rows.get("验证V7酒B", {}).get("photo") == photo_b, str(rows.get("验证V7酒B", {}).get("photo")))

# 编辑出库单后照片快照按最新商品照片刷新
s, d = call(keeper, "PUT", "/api/temp-orders/" + str(oid), {
    "bill_date": "2026-12-17", "room_name": "V7厅房", "meal_unit": "验证单位", "note": "验证V7出库-改",
    "signature": SIG, "items": [{"item_id": item_a, "out_qty": 4}],
})
rows = {x["item_name"]: x for x in d.get("order", {}).get("items", [])}
check("编辑出库单后照片快照更新为当前照片", s == 200 and rows.get("验证V7酒A", {}).get("photo") == new_photo_a,
      str(rows.get("验证V7酒A", {}).get("photo")))

# 出库单列表也带明细（列表卡片/详情使用）
s, d = call(admin, "GET", "/api/temp-orders?status=open")
o = next((x for x in d.get("orders", []) if x["id"] == oid), None)
check("出库单列表返回明细照片", o is not None and o["items"][0].get("photo") == new_photo_a)

# ---------- 2. 库存盘点：明细带照片快照 ----------
s, d = call(keeper, "POST", "/api/stocktakes", {"kind": "liquor", "scope": "category", "category": "酒水", "note": "验证V7盘点"})
check("创建酒水盘点", s == 200 and d["stocktake"]["status"] == "draft")
st_id = d["stocktake"]["id"]
st_rows = {x["item_name"]: x for x in d["stocktake"]["items"]}
check("盘点明细带商品照片（A）", st_rows.get("验证V7酒A", {}).get("photo") == new_photo_a, str(st_rows.get("验证V7酒A", {}).get("photo")))
check("盘点明细带商品照片（B）", st_rows.get("验证V7酒B", {}).get("photo") == photo_b, str(st_rows.get("验证V7酒B", {}).get("photo")))

# 盘点创建后商品换图：盘点单仍保留当时快照
s, d = call(admin, "PUT", "/api/items/" + str(item_a), {"photo": JPG})
photo_a3 = d["item"]["photo"]
s, d = call(keeper, "GET", "/api/stocktakes/" + str(st_id))
st_rows = {x["item_name"]: x for x in d["stocktake"]["items"]}
check("盘点单保留创建时照片快照", st_rows.get("验证V7酒A", {}).get("photo") == new_photo_a, str(st_rows.get("验证V7酒A", {}).get("photo")))
# 保存草稿 / 完成盘点后照片仍在
row_a = st_rows.get("验证V7酒A", {})
s, d = call(keeper, "PUT", "/api/stocktakes/" + str(st_id), {"items": [{"id": row_a["id"], "actual_qty": 18}], "note": "验证V7盘点"})
st_rows = {x["item_name"]: x for x in d.get("stocktake", {}).get("items", [])}
check("保存盘点草稿后照片仍在", s == 200 and st_rows.get("验证V7酒A", {}).get("photo") == new_photo_a)
s, d = call(keeper, "POST", "/api/stocktakes/" + str(st_id) + "/confirm", {"items": [{"id": row_a["id"], "actual_qty": 18}], "note": "验证V7盘点"})
st_rows = {x["item_name"]: x for x in d.get("stocktake", {}).get("items", [])}
check("完成盘点后照片仍在", s == 200 and d["stocktake"]["status"] == "done" and st_rows.get("验证V7酒A", {}).get("photo") == new_photo_a)
s, d = call(keeper, "GET", "/api/stocktakes/" + str(st_id))
st_rows = {x["item_name"]: x for x in d["stocktake"]["items"]}
check("盘点详情接口返回明细照片", st_rows.get("验证V7酒A", {}).get("photo") == new_photo_a)

# ---------- 3. 餐具入库/领用与餐具盘点：带照片 ----------
s, d = call(cashier, "POST", "/api/tableware", {
    "name": "验证V7骨碟", "category": "餐厅", "spec": "10寸", "unit": "个", "quantity": 30,
    "location": "餐具柜A", "low_stock_threshold": 5, "photo": JPG,
})
check("结算员新增带照片餐具", s == 200 and d["item"]["photo"].startswith("/uploads/"))
tw_id = d["item"]["id"]
tw_photo = d["item"]["photo"]
s, d = call(cashier, "GET", "/api/tableware")
tw = next((x for x in d.get("items", []) if x["id"] == tw_id), None)
check("餐具列表返回照片", tw is not None and tw.get("photo") == tw_photo)

s, d = call(cashier, "POST", "/api/stocktakes", {"kind": "tableware", "scope": "category", "category": "餐厅", "note": "验证V7餐具盘点"})
check("创建餐具盘点", s == 200 and d["stocktake"]["status"] == "draft")
stw_id = d["stocktake"]["id"]
tw_rows = {x["item_name"]: x for x in d["stocktake"]["items"]}
check("餐具盘点明细带照片", tw_rows.get("验证V7骨碟", {}).get("photo") == tw_photo, str(tw_rows.get("验证V7骨碟", {}).get("photo")))
# 餐具换图后盘点单仍保留快照
s, d = call(cashier, "PUT", "/api/tableware/" + str(tw_id), {"photo": JPG2})
tw_photo2 = d["item"]["photo"]
s, d = call(cashier, "GET", "/api/stocktakes/" + str(stw_id))
tw_rows = {x["item_name"]: x for x in d["stocktake"]["items"]}
check("餐具盘点保留创建时照片快照", tw_rows.get("验证V7骨碟", {}).get("photo") == tw_photo, str(tw_rows.get("验证V7骨碟", {}).get("photo")))
call(admin, "DELETE", "/api/stocktakes/" + str(stw_id))

# ---------- 4. 页面与静态资源包含照片核对入口 ----------
s, page = call(admin, "GET", "/")
if isinstance(page, bytes):
    page = page.decode("utf-8", "ignore")
check("页面含大图查看器", 'id="photoViewer"' in page and "photoViewerImg" in page)
check("页面版本号 v1.0.1", "v1.0.1" in page)
s, js = call(admin, "GET", "/static/app.js")
if isinstance(js, bytes):
    js = js.decode("utf-8", "ignore")
for key, label in (("bigPhotoHtml", "入库大图"), ("prodThumbHtml", "缩略图"), ("data-zoom", "点击放大"),
                   ("sr-photo", "结算行照片"), ("td-prod", "单据/审核照片"), ("st-item", "盘点行照片")):
    check("前端包含" + label, key in js)
check("出库单行照片已移除（v1.0.3 需求）", "oe-photo-cell" not in js)
s, css = call(admin, "GET", "/static/app.css")
if isinstance(css, bytes):
    css = css.decode("utf-8", "ignore")
check("样式含大图与缩略图", ".photo-viewer" in css and ".stock-photo" in css and ".prod-thumb" in css)

# ---------- 清理草稿/测试单据 ----------
call(admin, "DELETE", "/api/temp-orders/" + str(oid))
s, r = call(admin, "GET", "/api/stocktakes?kind=liquor")
for st in r.get("stocktakes", []):
    if st["status"] == "draft" and str(st.get("note", "")).startswith("验证V7"):
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))
print("\n=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

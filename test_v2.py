# -*- coding: utf-8 -*-
"""V2 功能回归：库管员、删记录审批、清空密码确认、入库拍照、整数数量、出库单限制。
用法: python test_v2.py [BASE_URL]
"""
import sys, json, base64, urllib.request, urllib.error, http.cookiejar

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


admin, keeper, viewer = client(), client(), client()

s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录", s == 200 and d.get("ok"))

# 清理旧测试账号
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v2", "viewer_v2"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))

s, d = call(admin, "POST", "/api/users", {"username": "keeper_v2", "password": "keeper123", "role": "keeper"})
check("创建库管员", s == 200 and d.get("ok"), str(d))
s, d = call(admin, "POST", "/api/users", {"username": "viewer_v2", "password": "viewer123", "role": "viewer"})
check("创建只读成员", s == 200 and d.get("ok"), str(d))
s, d = call(admin, "GET", "/api/users")
roles = {u["username"]: u["role"] for u in d.get("users", [])}
check("用户列表含库管员角色", roles.get("keeper_v2") == "keeper", str(roles))

# 清理旧测试库存/记录
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V2"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
call(admin, "POST", "/api/transactions/clear", {"password": "admin123"})

# 建库存
s, d = call(admin, "POST", "/api/items", {
    "name": "验证V2白酒", "category": "白酒", "unit": "瓶", "quantity": 10,
    "purchase_price": 100, "sale_price": 200, "low_stock_threshold": 2,
})
check("管理员建库存", s == 200)
item_id = d["item"]["id"]

# 管理员入库带照片
s, d = call(admin, "POST", f"/api/items/{item_id}/stock", {
    "type": "in", "quantity": 2, "note": "验证V2入库拍照", "photos": [JPG],
})
check("入库成功 10+2=12", s == 200 and d["item"]["quantity"] == 12, str(d)[:100])
s, d = call(admin, "GET", "/api/transactions")
tx0 = d["transactions"][0] if d.get("transactions") else {}
check("入库记录含照片", len(tx0.get("photos", [])) == 1 and tx0["photos"][0].startswith("/uploads/in_"), str(tx0.get("photos")))
photo_url = tx0["photos"][0] if tx0.get("photos") else ""
s, _ = call(admin, "GET", photo_url)
check("入库照片可访问", s == 200)
s, _ = call(client(), "GET", photo_url)
check("未登录看不了入库照片", s == 401)

# 整数与出库限制
s, d = call(admin, "POST", f"/api/items/{item_id}/stock", {"type": "in", "quantity": 1.5})
check("入库小数被拒绝", s == 400 and "整数" in d.get("error", ""), str(d))
s, d = call(admin, "POST", f"/api/items/{item_id}/stock", {"type": "out", "quantity": 1})
check("库存出库接口被禁用", s == 400 and "出库单" in d.get("error", ""), str(d))
s, d = call(admin, "POST", "/api/items", {"name": "验证V2小数", "quantity": 1.5})
check("新增库存小数数量被拒绝", s == 400 and "整数" in d.get("error", ""), str(d))

# 库管员权限
s, d = call(keeper, "POST", "/api/login", {"username": "keeper_v2", "password": "keeper123"})
check("库管员登录", s == 200 and d["user"]["role"] == "keeper")

s, d = call(keeper, "POST", "/api/items", {
    "name": "验证V2库管新增", "category": "白酒", "unit": "瓶",
    "quantity": 1, "purchase_price": 10, "sale_price": 20,
})
check("库管员可新增库存条目", s == 200 and d.get("item", {}).get("name") == "验证V2库管新增", str(d)[:120])
keeper_item_id = d.get("item", {}).get("id") if s == 200 else None
s, d = call(keeper, "PUT", f"/api/items/{item_id}", {"sale_price": 1})
check("库管员可编辑库存条目", s == 200 and d.get("item", {}).get("sale_price") == 1, str(d)[:100])
if keeper_item_id:
    s, d = call(keeper, "DELETE", f"/api/items/{keeper_item_id}")
    check("库管员不能删除库存条目", s == 403)
    s, d = call(admin, "DELETE", f"/api/items/{keeper_item_id}")
    check("管理员可删除库管新增条目", s == 200)
s, d = call(keeper, "POST", f"/api/items/{item_id}/stock", {
    "type": "in", "quantity": 3, "note": "库管员入库", "photos": [JPG],
})
check("库管员可入库 12+3=15", s == 200 and d["item"]["quantity"] == 15, str(d)[:100])

# 库管员开临时出库单 + 结算
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-16", "room_name": "北戴河", "note": "验证V2-库管员出库单",
    "signature": PNG, "items": [{"item_id": item_id, "out_qty": 2}],
})
check("库管员可建出库单", s == 200, str(d)[:120])
oid = d["order"]["id"]
s, dd = call(keeper, "GET", "/api/temp-orders/" + str(oid))
det_id = dd["order"]["items"][0]["id"]
s, d = call(keeper, "POST", f"/api/temp-orders/{oid}/settle", {
    "returns": [{"id": det_id, "return_qty": 1}], "photos": [],
})
check("库管员可结算", s == 200 and d["order"]["total_used"] == 1, str(d)[:120])
s, d = call(admin, "GET", "/api/items")
qty = {i["id"]: i["quantity"] for i in d["items"]}.get(item_id)
check("结算后库存 15-1=14", qty == 14, "qty=%s" % qty)

s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-16", "room_name": "北戴河", "signature": PNG,
    "items": [{"item_id": item_id, "out_qty": 1.5}],
})
check("出库数量小数被拒绝", s == 400 and "整数" in d.get("error", ""), str(d))
s, d = call(viewer, "POST", "/api/login", {"username": "viewer_v2", "password": "viewer123"})
check("只读登录", s == 200)
s, d = call(viewer, "POST", f"/api/items/{item_id}/stock", {"type": "in", "quantity": 1})
check("只读不能入库", s == 403)
s, d = call(viewer, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-16", "room_name": "北戴河", "signature": PNG,
    "items": [{"item_id": item_id, "out_qty": 1}],
})
check("只读不能建单", s == 403)

# 删除记录审批
s, d = call(keeper, "GET", "/api/transactions")
t_list = d.get("transactions", [])
check("库管员可看记录", s == 200 and len(t_list) >= 3, "count=%d" % len(t_list))
tx_a = t_list[0]["id"]
tx_b = t_list[1]["id"]

s, d = call(keeper, "DELETE", f"/api/transactions/{tx_a}")
check("库管员不能直接删记录", s == 403)
s, d = call(keeper, "POST", "/api/transaction-delete-requests", {"transaction_id": tx_a})
check("库管员提交删除申请", s == 200 and d.get("ok"), str(d))
s, d = call(keeper, "POST", "/api/transaction-delete-requests", {"transaction_id": tx_a})
check("重复申请被拒", s == 400)
s, d = call(keeper, "GET", "/api/transactions")
pend = [t for t in d["transactions"] if t["id"] == tx_a]
check("记录显示审批中", bool(pend) and pend[0].get("pending_delete") is True)
s, d = call(keeper, "GET", "/api/transaction-delete-requests")
check("库管员不能看审批列表", s == 403)
s, d = call(viewer, "POST", "/api/transaction-delete-requests", {"transaction_id": tx_a})
check("只读不能提交删除申请", s == 403)

s, d = call(admin, "GET", "/api/transaction-delete-requests")
reqs = d.get("requests", [])
check("管理员看到待审批", s == 200 and any(r["transaction_id"] == tx_a for r in reqs), "count=%d" % len(reqs))
req_id = [r["id"] for r in reqs if r["transaction_id"] == tx_a][0]
s, d = call(admin, "POST", f"/api/transaction-delete-requests/{req_id}/approve")
check("管理员同意删除", s == 200)
s, d = call(admin, "GET", "/api/transactions")
ids_now = [t["id"] for t in d["transactions"]]
check("同意的记录已删除", tx_a not in ids_now, str(ids_now))

s, d = call(keeper, "POST", "/api/transaction-delete-requests", {"transaction_id": tx_b})
check("库管员再次提交申请", s == 200)
s, d = call(admin, "GET", "/api/transaction-delete-requests")
req_id = [r["id"] for r in d["requests"] if r["transaction_id"] == tx_b][0]
s, d = call(admin, "POST", f"/api/transaction-delete-requests/{req_id}/reject")
check("管理员驳回申请", s == 200)
s, d = call(admin, "GET", "/api/transactions")
check("驳回后记录仍在", tx_b in [t["id"] for t in d["transactions"]])

s, d = call(keeper, "POST", "/api/transaction-delete-requests", {"transaction_id": tx_b})
check("驳回后可重新申请", s == 200)
s, d = call(admin, "GET", "/api/transaction-delete-requests")
req_id = [r["id"] for r in d["requests"] if r["transaction_id"] == tx_b][0]
s, d = call(admin, "DELETE", f"/api/transactions/{tx_b}")
check("管理员直接删记录", s == 200)
s, d = call(admin, "GET", "/api/transaction-delete-requests")
check("直接删除后待审批自动清掉", all(r["transaction_id"] != tx_b for r in d.get("requests", [])))

# 清空全部记录：需密码
s, d = call(admin, "GET", "/api/transactions")
before = len(d["transactions"])
s, d = call(admin, "POST", "/api/transactions/clear", {"password": "wrong"})
check("清空-密码错误被拒", s == 400 and not d.get("ok"))
s, d = call(admin, "GET", "/api/transactions")
check("密码错误未清数据", len(d["transactions"]) == before, "before=%d after=%d" % (before, len(d["transactions"])))
s, d = call(keeper, "POST", "/api/transactions/clear", {"password": "keeper123"})
check("库管员不能清空记录", s == 403)
s, d = call(admin, "POST", "/api/transactions/clear", {"password": "admin123"})
check("清空-密码正确成功", s == 200 and d.get("deleted") == before, str(d))
s, d = call(admin, "GET", "/api/transactions")
check("清空后记录为 0", len(d["transactions"]) == 0)

# 清理测试数据
call(admin, "DELETE", f"/api/items/{item_id}")
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v2", "viewer_v2"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

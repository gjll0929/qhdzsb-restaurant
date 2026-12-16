# -*- coding: utf-8 -*-
"""临时出库单（签字/照片/厅房）回归测试。用法: python test_temp_order.py [BASE_URL]"""
import sys, json, base64, urllib.request, urllib.error, http.cookiejar

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"

# 1x1 像素的合法 PNG（作签字用）
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
# 极小的 JPEG 头尾（作照片用，服务端只校验文件头前缀与大小）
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


admin = client()
viewer = client()
anon = client()

s, d = call(admin, "GET", "/api/items")
check("未登录拒绝", s == 401)

s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录", s == 200 and d.get("ok"))

# 清理历史测试残留
for p, key in [("temp-orders", "orders"), ("items", "items")]:
    s, r = call(admin, "GET", "/api/" + p)
    for x in r.get(key, []):
        nm = str(x.get("name", "")) + str(x.get("room_name", "")) + str(x.get("note", ""))
        if "验证" in nm or "牡丹厅" in nm:
            call(admin, "DELETE", "/api/" + p + "/" + str(x["id"]))
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] == "viewer_test":
        call(admin, "DELETE", "/api/users/" + str(u["id"]))

# 准备库存
ids = {}
for name, cat, qty in [("验证白酒A", "白酒", 10), ("验证烟A", "烟", 10), ("验证饮料A", "饮料", 20)]:
    s, d = call(admin, "POST", "/api/items", {
        "name": name, "category": cat, "unit": "瓶", "quantity": qty,
        "purchase_price": 10, "sale_price": 20, "low_stock_threshold": 2,
    })
    check("建库存 " + name, s == 200)
    ids[name] = d["item"]["id"]

# 不签字不能建单
s, d = call(admin, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-15", "room_name": "北戴河",
    "items": [{"item_id": ids["验证白酒A"], "out_qty": 4}],
})
check("无签字被拒", s == 400 and "签字" in d.get("error", ""), str(d))

# 正常建单（签字 + 照片）
s, d = call(admin, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-15", "room_name": "北戴河", "note": "验证单",
    "signature": PNG, "photos": [JPG],
    "items": [
        {"item_id": ids["验证白酒A"], "out_qty": 5},
        {"item_id": ids["验证烟A"], "out_qty": 3},
        {"item_id": ids["验证饮料A"], "out_qty": 10},
    ],
})
check("建单成功", s == 200, str(d)[:120])
o = d.get("order", {})
check("签字已保存为地址", str(o.get("signature", "")).startswith("/uploads/sig_"), o.get("signature", ""))
check("酒水照片已保存", len(o.get("photos", [])) == 1 and o["photos"][0].startswith("/uploads/ph_"), str(o.get("photos")))
check("出库合计18", o.get("total_out") == 18, str(o.get("total_out")))
check("厅房北戴河", o.get("room_name") == "北戴河")

# 列表包含聚合与签字照片字段
s, d = call(admin, "GET", "/api/temp-orders?status=open")
found = [x for x in d.get("orders", []) if x["id"] == o["id"]]
check("列表含明细聚合", bool(found) and found[0].get("item_count") == 3 and found[0].get("total_out") == 18,
      str(found[0].get("item_count")) if found else "not found")
check("列表含签字与照片", bool(found) and found[0].get("signature", "").startswith("/uploads/") and len(found[0].get("photos", [])) == 1)

# 签字/照片可访问，未登录不可访问
s, _ = call(admin, "GET", o["signature"])
check("登录后可看签字图", s == 200)
s, _ = call(anon, "GET", o["signature"])
check("未登录看不了签字图", s == 401)
s, _ = call(admin, "GET", o["photos"][0])
check("登录后可看酒水照片", s == 200)

# 编辑：保留原签字，追加一张照片，厅房改为自定义
s, d = call(admin, "PUT", "/api/temp-orders/" + str(o["id"]), {
    "bill_date": "2026-12-15", "room_name": "牡丹厅", "note": "验证单-改",
    "signature": o["signature"], "photos": o["photos"] + [JPG],
    "items": [{"item_id": ids["验证白酒A"], "out_qty": 5}, {"item_id": ids["验证烟A"], "out_qty": 3}, {"item_id": ids["验证饮料A"], "out_qty": 10}],
})
check("编辑成功", s == 200 and d["order"]["room_name"] == "牡丹厅", str(d)[:120])
check("编辑后照片2张", len(d["order"]["photos"]) == 2)

# 不存在的旧图路径应被拒绝
s, d = call(admin, "PUT", "/api/temp-orders/" + str(o["id"]), {
    "bill_date": "2026-12-15", "room_name": "牡丹厅", "signature": "/uploads/not_exist.png",
})
check("非法图片路径被拒", s == 400, str(d)[:80])

# 结算：退回 白酒1、烟2、饮料0 => 实用 4+1+10=15；带 2 张现场照片
s, dd = call(admin, "GET", "/api/temp-orders/" + str(o["id"]))
items = dd["order"]["items"]
ret_map = {items[0]["id"]: 1, items[1]["id"]: 2, items[2]["id"]: 0}
s, d = call(admin, "POST", "/api/temp-orders/" + str(o["id"]) + "/settle", {
    "returns": [{"id": k, "return_qty": v} for k, v in ret_map.items()],
    "photos": [JPG, JPG],
})
check("结算成功", s == 200 and d["order"]["status"] == "settled", str(d)[:120])
check("实用合计15", d["order"]["total_used"] == 15, str(d["order"].get("total_used")))
check("结算现场照片已存", len(d["order"].get("settle_photos", [])) == 2, str(len(d["order"].get("settle_photos", []))))
s, dd = call(admin, "GET", "/api/temp-orders/" + str(o["id"]))
so = dd["order"]
check("结算信息可回读", so["status"] == "settled" and len(so.get("settle_photos", [])) == 2 and so.get("signature", "").startswith("/uploads/"))

s, d = call(admin, "GET", "/api/items")
q = {i["name"]: i["quantity"] for i in d["items"]}
check("白酒 10-4=6", q.get("验证白酒A") == 6, str(q.get("验证白酒A")))
check("烟 10-1=9", q.get("验证烟A") == 9, str(q.get("验证烟A")))
check("饮料 20-10=10", q.get("验证饮料A") == 10, str(q.get("验证饮料A")))

# 已结算不可改/删
s, d = call(admin, "PUT", "/api/temp-orders/" + str(o["id"]), {"bill_date": "2026-12-15", "room_name": "北戴河", "signature": PNG})
check("已结算不可编辑", s == 400)
s, d = call(admin, "DELETE", "/api/temp-orders/" + str(o["id"]))
check("已结算不可删除", s == 400)

# 只读成员权限
s, d = call(admin, "POST", "/api/users", {"username": "viewer_test", "password": "viewer123", "role": "viewer"})
check("建只读账号", s == 200)
s, d = call(viewer, "POST", "/api/login", {"username": "viewer_test", "password": "viewer123"})
check("只读登录", s == 200)
s, d = call(viewer, "POST", "/api/temp-orders", {"bill_date": "2026-12-15", "room_name": "北戴河", "signature": PNG, "items": [{"item_id": ids["验证白酒A"], "out_qty": 1}]})
check("只读不能建单", s == 403)
s, d = call(viewer, "GET", "/api/temp-orders")
check("只读可查看单据", s == 200)

# 清理测试数据
s, r = call(admin, "GET", "/api/temp-orders?status=all")
for x in r.get("orders", []):
    note = str(x.get("note") or "")
    if "验证" in note and x.get("status") == "open":
        call(admin, "DELETE", "/api/temp-orders/" + str(x["id"]))
for name, iid in ids.items():
    call(admin, "DELETE", "/api/items/" + str(iid))
s, d = call(admin, "GET", "/api/items")
check("测试库存已清理", all("验证" not in i["name"] for i in d["items"]))
s, r = call(admin, "GET", "/api/users")
for u in r["users"]:
    if u["username"] == "viewer_test":
        call(admin, "DELETE", "/api/users/" + str(u["id"]))

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

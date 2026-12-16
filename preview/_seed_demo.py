# -*- coding: utf-8 -*-
"""为本地截图验收准备一组演示数据（仅本地开发库使用）。"""
import json, base64, urllib.request, http.cookiejar
from datetime import date

BASE = "http://127.0.0.1:5000"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
TODAY = date.today().strftime("%Y-%m-%d")

jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(m, p, d=None):
    b = json.dumps(d).encode() if d is not None else None
    h = {"Content-Type": "application/json"} if d is not None else {}
    r = op.open(urllib.request.Request(BASE + p, data=b, headers=h, method=m), timeout=15)
    return json.loads(r.read().decode())


call("POST", "/api/login", {"username": "admin", "password": "admin123"})

# 清理旧演示数据
for it in call("GET", "/api/items")["items"]:
    if it["name"].startswith("演示"):
        call("DELETE", f"/api/items/{it['id']}")
for u in call("GET", "/api/users")["users"]:
    if u["username"] in ("cashier_demo", "keeper_demo"):
        call("DELETE", f"/api/users/{u['id']}")

call("POST", "/api/users", {"username": "keeper_demo", "password": "keeper123", "role": "keeper"})
call("POST", "/api/users", {"username": "cashier_demo", "password": "cashier123", "role": "cashier"})

items = {}
for name, cat, spec, unit, qty, pp, sp in [
    ("演示-飞天茅台", "白酒", "500ml", "瓶", 24, 1500, 2499),
    ("演示-国窖1573", "白酒", "500ml", "瓶", 18, 700, 1099),
    ("演示-青岛啤酒", "啤酒", "330ml", "箱", 40, 40, 60),
    ("演示-农夫山泉", "饮料", "550ml", "瓶", 60, 1, 3),
    ("演示-软中华", "烟", "条", "条", 10, 55, 70),
]:
    r = call("POST", "/api/items", {
        "name": name, "category": cat, "spec": spec, "unit": unit, "quantity": qty,
        "purchase_price": pp, "sale_price": sp, "low_stock_threshold": 5,
    })
    items[name] = r["item"]["id"]

# 1) 待结算
o1 = call("POST", "/api/temp-orders", {
    "bill_date": TODAY, "room_name": "北戴河", "meal_unit": "市财政局", "note": "演示-待结算",
    "signature": PNG,
    "items": [{"item_id": items["演示-飞天茅台"], "out_qty": 2},
              {"item_id": items["演示-国窖1573"], "out_qty": 1},
              {"item_id": items["演示-农夫山泉"], "out_qty": 10}],
})["order"]

# 2) 待审核（结算员提交）
o2 = call("POST", "/api/temp-orders", {
    "bill_date": TODAY, "room_name": "山海关", "meal_unit": "市财政局", "note": "演示-待审核",
    "signature": PNG,
    "items": [{"item_id": items["演示-国窖1573"], "out_qty": 2},
              {"item_id": items["演示-青岛啤酒"], "out_qty": 6},
              {"item_id": items["演示-农夫山泉"], "out_qty": 6}],
})["order"]

# 3) 已驳回
o3 = call("POST", "/api/temp-orders", {
    "bill_date": TODAY, "room_name": "天马", "meal_unit": "某某集团", "note": "演示-已驳回",
    "signature": PNG,
    "items": [{"item_id": items["演示-飞天茅台"], "out_qty": 1},
              {"item_id": items["演示-软中华"], "out_qty": 2}],
})["order"]

# 4) 已完成
o4 = call("POST", "/api/temp-orders", {
    "bill_date": TODAY, "room_name": "15楼", "meal_unit": "某某集团", "note": "演示-已完成",
    "signature": PNG,
    "items": [{"item_id": items["演示-国窖1573"], "out_qty": 1},
              {"item_id": items["演示-青岛啤酒"], "out_qty": 12}],
})["order"]

# 切换结算员提交 2/3/4
call("POST", "/api/login", {"username": "cashier_demo", "password": "cashier123"})


def submit(oid, returns, std, hc, others, billing):
    o = call("GET", f"/api/temp-orders/{oid}")["order"]
    rets = []
    for idx, r in returns.items():
        rets.append({"id": o["items"][idx]["id"], "return_qty": r})
    return call("POST", f"/api/temp-orders/{oid}/settlement", {
        "returns": rets, "meal_standard": std, "headcount": hc,
        "other_fees": others, "billing_type": billing,
    })


submit(o2["id"], {0: 0, 1: 2, 2: 2}, 120, 10, [{"name": "服务费", "amount": 100}], "挂账")
submit(o3["id"], {0: 1, 1: 1}, 150, 8, [{"name": "茶位费", "amount": 40}], "内部")
submit(o4["id"], {0: 0, 1: 10}, 100, 12, [], "内部")

# 库管员：驳回 3、通过 4
call("POST", "/api/login", {"username": "keeper_demo", "password": "keeper123"})
call("POST", f"/api/temp-orders/{o3['id']}/review", {"action": "reject", "note": "软中华退回数量与实物不符，请核对"})
call("POST", f"/api/temp-orders/{o4['id']}/review", {"action": "approve", "note": "实物核对无误"})
print("demo data ready", o1["id"], o2["id"], o3["id"], o4["id"])

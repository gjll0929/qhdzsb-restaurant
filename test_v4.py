# -*- coding: utf-8 -*-
"""V4 功能回归：结算员角色、费用结算、审核扣库、状态流转、月报汇总。
用法: python test_v4.py [BASE_URL]
"""
import sys, json, base64, urllib.request, urllib.error, urllib.parse, http.cookiejar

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
        r = op.open(req, timeout=15)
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

# 清理旧测试账号与库存
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v4", "cashier_v4", "viewer_v4"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V4"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))

s, d = call(admin, "POST", "/api/users", {"username": "keeper_v4", "password": "keeper123", "role": "keeper"})
check("创建库管员", s == 200)
s, d = call(admin, "POST", "/api/users", {"username": "cashier_v4", "password": "cashier123", "role": "cashier"})
check("创建结算员角色", s == 200)
s, d = call(admin, "POST", "/api/users", {"username": "viewer_v4", "password": "viewer123", "role": "viewer"})
check("创建只读成员", s == 200)
s, d = call(admin, "GET", "/api/users")
roles = {u["username"]: u["role"] for u in d.get("users", [])}
check("用户列表含结算员角色", roles.get("cashier_v4") == "cashier", str(roles))

# 库存准备：进价 100 售价 200；进价 5 售价 15
s, d = call(admin, "POST", "/api/items", {
    "name": "验证V4白酒", "category": "白酒", "unit": "瓶", "quantity": 20,
    "purchase_price": 100, "sale_price": 200, "low_stock_threshold": 2,
})
white_id = d["item"]["id"]
s, d = call(admin, "POST", "/api/items", {
    "name": "验证V4饮料", "category": "饮料", "unit": "瓶", "quantity": 30,
    "purchase_price": 5, "sale_price": 15, "low_stock_threshold": 2,
})
drink_id = d["item"]["id"]
check("建测试库存", bool(white_id and drink_id))

# 库管员建出库单（含用餐单位）
s, d = call(keeper, "POST", "/api/login", {"username": "keeper_v4", "password": "keeper123"})
check("库管员登录", s == 200)
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-16", "room_name": "北戴河", "meal_unit": "验证V4单位",
    "note": "验证V4-结算流程", "signature": PNG,
    "items": [{"item_id": white_id, "out_qty": 5}, {"item_id": drink_id, "out_qty": 10}],
})
check("建单含用餐单位", s == 200 and d["order"].get("meal_unit") == "验证V4单位", str(d)[:160])
oid = d["order"]["id"]
s, d = call(keeper, "GET", "/api/temp-orders/meta")
check("用餐单位快捷选项已记录", "验证V4单位" in d.get("meal_units", []), str(d.get("meal_units")))

# 结算员登录与权限边界
s, d = call(cashier, "POST", "/api/login", {"username": "cashier_v4", "password": "cashier123"})
check("结算员登录", s == 200 and d["user"]["role"] == "cashier")
for path, label in [("/api/items", "库存"), ("/api/transactions", "记录"), ("/api/stats", "统计"),
                    ("/api/users", "成员"), ("/api/transaction-delete-requests", "删除审批")]:
    s, d = call(cashier, "GET", path)
    check("结算员不能查看" + label, s == 403, str(s))
s, d = call(cashier, "POST", "/api/temp-orders", {
    "bill_date": "2026-12-16", "room_name": "北戴河", "signature": PNG,
    "items": [{"item_id": white_id, "out_qty": 1}],
})
check("结算员不能新建出库单", s == 403)
s, d = call(cashier, "DELETE", f"/api/temp-orders/{oid}")
check("结算员不能删除出库单", s == 403)
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settle", {"returns": []})
check("结算员不能走旧结算接口", s == 403)

s, raw = call(cashier, "GET", f"/api/temp-orders/{oid}")
check("结算员可看单据详情", s == 200 and raw["order"]["id"] == oid)
raw_txt = json.dumps(raw, ensure_ascii=False)
check("详情不含进价字段", "purchase_price" not in raw_txt and "stock_value" not in raw_txt)
check("详情返回售价", raw["order"]["items"][0]["sale_price"] == 200, str(raw["order"]["items"][0].get("sale_price")))
s, d = call(cashier, "GET", "/api/temp-orders?status=open&date=2026-12-16&room=" + urllib.parse.quote("北戴河"))
check("结算员可按日期厅房筛选", s == 200 and any(o["id"] == oid for o in d.get("orders", [])))

# 提交结算校验
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [{"id": raw["order"]["items"][0]["id"], "return_qty": 2}],
    "meal_standard": 100, "headcount": 8, "billing_type": "",
})
check("未选结算类型被拒", s == 400 and "结算类型" in d.get("error", ""), str(d))
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [{"id": raw["order"]["items"][0]["id"], "return_qty": 9}],
    "meal_standard": 100, "headcount": 8, "billing_type": "挂账",
})
check("退回数超过出库数被拒", s == 400 and "超过" in d.get("error", ""), str(d))
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [{"id": raw["order"]["items"][0]["id"], "return_qty": 2.5}],
    "meal_standard": 100, "headcount": 8, "billing_type": "挂账",
})
check("退回数小数被拒", s == 400 and "整数" in d.get("error", ""), str(d))

items = raw["order"]["items"]
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [{"id": items[0]["id"], "return_qty": 2}, {"id": items[1]["id"], "return_qty": 4}],
    "meal_standard": 100, "headcount": 8,
    "other_fees": [{"name": "服务费", "amount": 50}, {"name": "纸巾", "amount": 10}],
    "billing_type": "挂账",
})
o = d.get("order", {})
check("结算员提交审核成功", s == 200 and o.get("status") == "pending", str(d)[:160])
check("酒水费用=3*200+6*15=690", o.get("wine_fee") == 690, str(o.get("wine_fee")))
check("餐费=100*8=800", o.get("meal_fee") == 800, str(o.get("meal_fee")))
check("其他费用=60", o.get("other_fee") == 60, str(o.get("other_fee")))
check("总费用=1550", o.get("total_fee") == 1550, str(o.get("total_fee")))
check("结算单号已生成", str(o.get("settle_no", "")).startswith("JS20261216-"), str(o.get("settle_no")))
s, d = call(admin, "GET", "/api/items")
qty = {i["id"]: i["quantity"] for i in d["items"]}
check("提交审核不扣库存", qty.get(white_id) == 20 and qty.get(drink_id) == 30, str(qty))
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [], "meal_standard": 0, "headcount": 0, "billing_type": "内部",
})
check("待审核状态不可重复提交", s == 400)

# v1.0.1：管理员审核（库管员不再审核）→ 通过后以正式出库单转库管员扣库
s, d = call(keeper, "GET", "/api/temp-orders?status=pending")
check("库管员待审核列表含该单", s == 200 and any(x["id"] == oid for x in d.get("orders", [])))
s, d = call(keeper, "POST", f"/api/temp-orders/{oid}/review", {"action": "reject", "note": "饮料退回数量不符"})
check("库管员不能审核结算", s == 403, str(d))
s, d = call(admin, "POST", f"/api/temp-orders/{oid}/review", {"action": "reject", "note": ""})
check("驳回必须填原因", s == 400 and "驳回原因" in d.get("error", ""), str(d))
s, d = call(admin, "POST", f"/api/temp-orders/{oid}/review", {"action": "reject", "note": "饮料退回数量不符"})
check("管理员驳回成功", s == 200 and d["order"]["status"] == "rejected", str(d)[:140])
check("驳回原因已记录", d["order"].get("review_note") == "饮料退回数量不符")
s, d = call(admin, "POST", f"/api/temp-orders/{oid}/review", {"action": "approve"})
check("已驳回单据不能再审核通过", s == 400)

# 结算员查看驳回原因并修改重提
s, d = call(cashier, "GET", f"/api/temp-orders/{oid}")
check("结算员可见驳回原因", d["order"]["review_note"] == "饮料退回数量不符")
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [{"id": items[0]["id"], "return_qty": 2}, {"id": items[1]["id"], "return_qty": 3}],
    "meal_standard": 100, "headcount": 8,
    "other_fees": [{"name": "服务费", "amount": 50}, {"name": "纸巾", "amount": 10}],
    "billing_type": "内部",
})
o = d.get("order", {})
check("驳回后修改重提成功", s == 200 and o.get("status") == "pending", str(d)[:140])
check("重提后酒水费用=3*200+7*15=705", o.get("wine_fee") == 705, str(o.get("wine_fee")))
check("重提后总费用=1565", o.get("total_fee") == 1565, str(o.get("total_fee")))
check("操作日志记录完整", len(o.get("logs", [])) >= 3, str(len(o.get("logs", []))))

# 扣库前校验：未审核通过不可扣库
s, d = call(keeper, "POST", f"/api/temp-orders/{oid}/deduct", {"note": "越权扣库"})
check("未审核通过不能扣库", s == 400, str(d))

# 管理员审核通过 → 待扣库（审核环节不扣库存）
s, d = call(admin, "POST", f"/api/temp-orders/{oid}/review", {"action": "approve", "note": "实物核对无误"})
o = d.get("order", {})
check("管理员审核通过转待扣库", s == 200 and o.get("status") == "approved", str(d)[:140])
check("审核留痕（管理员）", o.get("reviewed_by") == "admin" and o.get("review_note") == "实物核对无误")
s, d = call(admin, "GET", "/api/items")
qty = {i["id"]: i["quantity"] for i in d["items"]}
check("审核通过不扣库存", qty.get(white_id) == 20 and qty.get(drink_id) == 30, str(qty))
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/deduct", {"note": "结算员越权"})
check("结算员不能扣库", s == 403, str(d))
s, d = call(admin, "POST", f"/api/temp-orders/{oid}/review", {"action": "approve"})
check("待扣库不可重复审核", s == 400, str(d))

# 库管员依据审核通过的结算单（正式出库单）扣库 + 流水
s, d = call(keeper, "POST", f"/api/temp-orders/{oid}/deduct", {"note": "实物核对无误，扣库"})
o = d.get("order", {})
check("库管员扣库完成", s == 200 and o.get("status") == "settled", str(d)[:140])
check("扣库留痕", o.get("deducted_by") == "keeper_v4")
s, d = call(admin, "GET", "/api/items")
qty = {i["id"]: i["quantity"] for i in d["items"]}
check("扣库后库存 白酒20-3=17", qty.get(white_id) == 17, str(qty.get(white_id)))
check("扣库后库存 饮料30-7=23", qty.get(drink_id) == 23, str(qty.get(drink_id)))
s, d = call(admin, "GET", "/api/transactions")
txs = d.get("transactions", [])
tx_note = txs[0]["note"] if txs else ""
check("生成出库流水备注含厅房/日期/单号",
      o.get("settle_no", "") in tx_note and "北戴河" in tx_note and "2026-12-16" in tx_note, tx_note)
tx_qty = sorted(t["quantity"] for t in txs[:2])
check("流水数量为实用量 3 与 7", tx_qty == [3, 7], str(tx_qty))
s, d = call(keeper, "POST", f"/api/temp-orders/{oid}/deduct", {"note": "重复扣库"})
check("已完成不可重复扣库", s == 400, str(d))

# 已完成单据锁定
s, d = call(admin, "PUT", f"/api/temp-orders/{oid}", {"bill_date": "2026-12-16", "room_name": "北戴河", "signature": PNG})
check("已完成不可编辑", s == 400)
s, d = call(admin, "DELETE", f"/api/temp-orders/{oid}")
check("已完成不可删除", s == 400)
s, d = call(cashier, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [], "meal_standard": 0, "headcount": 0, "billing_type": "内部",
})
check("已完成不可再提交结算", s == 400)

# 角色越权
s, d = call(keeper, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [], "meal_standard": 0, "headcount": 0, "billing_type": "内部",
})
check("库管员不能录入费用结算", s in (400, 403), str(s))
s, d = call(viewer, "POST", "/api/login", {"username": "viewer_v4", "password": "viewer123"})
check("只读登录", s == 200)
s, d = call(viewer, "POST", f"/api/temp-orders/{oid}/settlement", {
    "returns": [], "meal_standard": 0, "headcount": 0, "billing_type": "内部",
})
check("只读不能提交结算", s == 403)
s, d = call(viewer, "POST", f"/api/temp-orders/{oid}/review", {"action": "approve"})
check("只读不能审核", s == 403)

# 月报汇总
s, d = call(admin, "GET", "/api/reports/monthly?month=2026-12")
rep = d.get("report", {})
check("管理员查看月报", s == 200 and rep.get("month") == "2026-12", str(d)[:120])
mine = [x for x in rep.get("orders", []) if x["id"] == oid]
check("月报包含该已完成单", len(mine) == 1 and mine[0]["total_fee"] == 1565, str(mine))
check("月报按厅房/单位/类型汇总",
      any(x["key"] == "北戴河" for x in rep.get("by_room", [])) and
      any(x["key"] == "验证V4单位" for x in rep.get("by_meal_unit", [])) and
      any(x["key"] == "内部" for x in rep.get("by_billing_type", [])))
v4_white = [x for x in rep.get("by_item", []) if x["key"] == "验证V4白酒"]
v4_drink = [x for x in rep.get("by_item", []) if x["key"] == "验证V4饮料"]
check("月报酒水使用汇总",
      bool(v4_white) and bool(v4_drink)
      and v4_white[0]["qty"] >= 3 and v4_white[0]["amount"] == v4_white[0]["qty"] * 200
      and v4_drink[0]["qty"] >= 7 and v4_drink[0]["amount"] == v4_drink[0]["qty"] * 15,
      str(rep.get("by_item")))
s, csv_text = call(admin, "GET", "/api/reports/monthly/export?month=2026-12")
check("月报导出 CSV", s == 200 and isinstance(csv_text, str) and o.get("settle_no", "") in csv_text and "北戴河" in csv_text)
s, d = call(keeper, "GET", "/api/reports/monthly?month=2026-12")
check("库管员不能看月报", s == 403)
s, d = call(cashier, "GET", "/api/reports/monthly?month=2026-12")
check("结算员不能看月报", s == 403)

# 清理测试数据
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V4"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v4", "cashier_v4", "viewer_v4"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

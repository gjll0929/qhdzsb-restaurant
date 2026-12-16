# -*- coding: utf-8 -*-
"""V6 功能回归：加班计算（登记/计算/汇总/导出/权限）、餐饮结算单日/周/月汇总与导出。
用法: python test_v6.py [BASE_URL]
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

# ---------- 0. 准备账号与清理 ----------
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v6", "cashier_v6", "viewer_v6"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
call(admin, "POST", "/api/users", {"username": "keeper_v6", "password": "keeper123", "role": "keeper"})
call(admin, "POST", "/api/users", {"username": "cashier_v6", "password": "cashier123", "role": "cashier"})
call(admin, "POST", "/api/users", {"username": "viewer_v6", "password": "viewer123", "role": "viewer"})
call(keeper, "POST", "/api/login", {"username": "keeper_v6", "password": "keeper123"})
s, d = call(cashier, "POST", "/api/login", {"username": "cashier_v6", "password": "cashier123"})
check("结算员登录", s == 200 and d.get("user", {}).get("role") == "cashier")
s, d = call(viewer, "POST", "/api/login", {"username": "viewer_v6", "password": "viewer123"})
check("只读登录", s == 200)

s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V6"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
# 清理加班测试月份历史数据
s, r = call(cashier, "GET", "/api/overtime?month=2027-06")
for rec in r.get("records", []):
    call(cashier, "DELETE", "/api/overtime/" + str(rec["id"]))

# 页面入口检查
s, page = call(admin, "GET", "/")
if isinstance(page, bytes):
    page = page.decode("utf-8", "ignore")
check("页面含加班计算入口与弹窗", "overtimePanel" in page and "otModal" in page and "加班计算" in page)
check("页面含日/周/月汇总控件", "reportPeriodBar" in page and 'data-period="week"' in page and 'data-period="month"' in page)
check("页面不再使用旧月报月份控件", "reportMonth" not in page)

# ---------- 1. 加班计算：权限 ----------
s, d = call(cashier, "GET", "/api/overtime?month=2027-06")
check("结算员可查看加班列表", s == 200 and d.get("ok") and isinstance(d.get("records"), list), str(d)[:100])
s, d = call(admin, "GET", "/api/overtime?month=2027-06")
check("管理员可查看加班列表", s == 200)
s, d = call(keeper, "GET", "/api/overtime?month=2027-06")
check("库管员不能查看加班", s == 403, str(s))
s, d = call(viewer, "GET", "/api/overtime?month=2027-06")
check("只读成员不能查看加班", s == 403, str(s))
s, d = call(keeper, "POST", "/api/overtime", {"person_name": "张加班", "work_date": "2027-06-15", "ot_type": "工作日", "hours": 2, "base_rate": 30})
check("库管员不能登记加班", s == 403, str(s))
s, d = call(cashier, "GET", "/api/overtime?month=2027-13")
check("非法月份被拒", s == 400, str(d))

# ---------- 2. 加班计算：校验与计算 ----------
base = {"person_name": "张加班", "work_date": "2027-06-15", "ot_type": "工作日", "hours": 2, "base_rate": 30}
for bad, label in [
    (dict(base, person_name=""), "缺姓名"),
    (dict(base, work_date="2027/06/15"), "日期格式错"),
    (dict(base, work_date="2027-02-30"), "日期不存在"),
    (dict(base, ot_type="普通"), "加班类型非法"),
    (dict(base, hours=0), "时长≤0"),
    (dict(base, hours=25), "时长>24"),
    (dict(base, hours="abc"), "时长非数字"),
    (dict(base, base_rate=-1), "基数为负"),
    (dict(base, base_rate=""), "基数为空"),
    (dict(base, multiplier=0), "倍率≤0"),
    (dict(base, multiplier=20), "倍率过大"),
]:
    s, d = call(cashier, "POST", "/api/overtime", bad)
    check("加班校验：" + label + " 被拒", s == 400, str(d)[:100])

s, d = call(cashier, "POST", "/api/overtime", base)
rec1 = d.get("record", {})
check("新增工作日加班成功", s == 200 and rec1.get("id"), str(d)[:120])
check("工作日默认倍率 1.5，加班费=2*30*1.5=90", rec1.get("multiplier") == 1.5 and rec1.get("amount") == 90, str(rec1))
s, d = call(admin, "POST", "/api/overtime", {
    "person_name": "李加班", "work_date": "2027-06-19", "ot_type": "休息日", "hours": 4, "base_rate": 25,
})
rec2 = d.get("record", {})
check("休息日默认倍率 2，加班费=4*25*2=200", s == 200 and rec2.get("multiplier") == 2 and rec2.get("amount") == 200, str(rec2))
s, d = call(cashier, "POST", "/api/overtime", {
    "person_name": "张加班", "work_date": "2027-06-16", "ot_type": "法定节假日", "hours": 3, "base_rate": 30,
})
rec3 = d.get("record", {})
check("法定节假日默认倍率 3，加班费=3*30*3=270", s == 200 and rec3.get("multiplier") == 3 and rec3.get("amount") == 270, str(rec3))
s, d = call(cashier, "POST", "/api/overtime", {
    "person_name": "张加班", "work_date": "2027-06-17", "ot_type": "工作日", "hours": 2, "base_rate": 30, "multiplier": 1,
})
rec4 = d.get("record", {})
check("倍率可手动修改，加班费=2*30*1=60", s == 200 and rec4.get("multiplier") == 1 and rec4.get("amount") == 60, str(rec4))

# ---------- 3. 加班计算：列表 / 汇总 / 编辑 / 删除 / 导出 ----------
s, d = call(cashier, "GET", "/api/overtime?month=2027-06")
sm = d.get("summary", {})
check("按月汇总：4 人次", sm.get("count") == 4, str(sm))
check("按月汇总：总时长 11 小时", sm.get("total_hours") == 11, str(sm))
check("按月汇总：加班费合计 620", sm.get("total_amount") == 620, str(sm))
bp = {x["key"]: x for x in sm.get("by_person", [])}
check("按人汇总：张加班 3 次 7 小时 420 元",
      bp.get("张加班", {}).get("count") == 3 and bp["张加班"]["hours"] == 7 and bp["张加班"]["amount"] == 420, str(bp))
check("按人汇总：李加班 1 次 4 小时 200 元",
      bp.get("李加班", {}).get("count") == 1 and bp["李加班"]["hours"] == 4 and bp["李加班"]["amount"] == 200, str(bp))
check("列表按日期倒序", [r["work_date"] for r in d.get("records", [])] == ["2027-06-19", "2027-06-17", "2027-06-16", "2027-06-15"],
      str([r["work_date"] for r in d.get("records", [])]))
s, d = call(cashier, "GET", "/api/overtime?month=2027-06&keyword=" + urllib.parse.quote("李加班"))
check("按姓名搜索", s == 200 and d.get("summary", {}).get("count") == 1 and d["records"][0]["person_name"] == "李加班")

# 编辑：时长 2→3，加班费 3*30*1.5=135
s, d = call(cashier, "PUT", "/api/overtime/" + str(rec1["id"]), {"hours": 3})
check("编辑时长后自动重算 135", s == 200 and d["record"]["amount"] == 135 and d["record"]["hours"] == 3, str(d)[:140])
# 仅改类型未传倍率 → 自动用新类型标准倍率 2：3*30*2=180
s, d = call(cashier, "PUT", "/api/overtime/" + str(rec1["id"]), {"ot_type": "休息日"})
check("仅改类型自动套用休息日倍率 2，重算 180", s == 200 and d["record"]["multiplier"] == 2 and d["record"]["amount"] == 180, str(d)[:140])
s, d = call(admin, "PUT", "/api/overtime/" + str(rec1["id"]), {"person_name": "", "hours": 3})
check("编辑校验空姓名被拒", s == 400)
s, d = call(admin, "PUT", "/api/overtime/999999", {"hours": 3})
check("编辑不存在记录 404", s == 404)

s, csv_text = call(cashier, "GET", "/api/overtime/export?month=2027-06")
check("加班导出 CSV 含表头与记录",
      s == 200 and isinstance(csv_text, str) and "加班费(元)" in csv_text and "张加班" in csv_text and "李加班" in csv_text,
      str(csv_text)[:80])

s, d = call(cashier, "DELETE", "/api/overtime/" + str(rec4["id"]))
check("删除加班记录", s == 200 and d.get("ok"))
s, d = call(viewer, "DELETE", "/api/overtime/" + str(rec1["id"]))
check("只读不能删除加班", s == 403)
s, d = call(cashier, "GET", "/api/overtime?month=2027-06")
sm = d.get("summary", {})
check("删除后重新汇总：3 人次 / 10 小时 / 650 元",
      sm.get("count") == 3 and sm.get("total_hours") == 10 and sm.get("total_amount") == 650, str(sm))

# ---------- 4. 餐饮结算单 日 / 周 / 月 汇总 ----------
D1, D2 = "2027-05-12", "2027-05-13"   # 周三 / 周四，同一周 2027-05-10 ~ 2027-05-16


def rep(op, period, date):
    s, d = call(op, "GET", "/api/reports/settlements?period=%s&date=%s" % (period, date))
    return s, d.get("report", {}) if isinstance(d, dict) else {}


# 基线（可重复运行）
_, b_day1 = rep(cashier, "day", D1)
_, b_day2 = rep(cashier, "day", D2)
_, b_week = rep(cashier, "week", D1)
_, b_month = rep(cashier, "month", D1)
_, b_month2 = rep(cashier, "month", "2027-06-15")

s, d = call(admin, "POST", "/api/items", {
    "name": "验证V6酒", "category": "酒水", "spec": "500ml", "unit": "瓶", "quantity": 20,
    "purchase_price": 50, "sale_price": 100, "low_stock_threshold": 2,
})
item_id = d["item"]["id"]
check("建立 V6 测试库存", s == 200 and bool(item_id))

# 单据 A：D1，出库 4 瓶，退 1，实用 3 → 酒水 300；餐标 50×4=200；其他 20；合计 520
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": D1, "room_name": "北戴河", "meal_unit": "验证V6单位", "note": "验证V6-A",
    "signature": PNG, "items": [{"item_id": item_id, "out_qty": 4}],
})
a_id = d["order"]["id"]
s, a_items = call(cashier, "GET", "/api/temp-orders/%d" % a_id)
a_item_row = a_items["order"]["items"][0]["id"]
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % a_id, {
    "returns": [{"id": a_item_row, "return_qty": 1}], "meal_standard": 50, "headcount": 4,
    "other_fees": [{"name": "服务费", "amount": 20}], "billing_type": "挂账",
})
oa = d.get("order", {})
check("单据 A 提交结算", s == 200 and oa.get("total_fee") == 520 and oa.get("wine_fee") == 300 and oa.get("meal_fee") == 200,
      str(d)[:160])
s, d = call(keeper, "POST", "/api/temp-orders/%d/review" % a_id, {"action": "approve"})
check("单据 A 审核完成", s == 200 and d["order"]["status"] == "settled")

# 单据 B：D2，出库 2 瓶，不退，实用 2 → 酒水 200；餐标 50×2=100；合计 300
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": D2, "room_name": "山海关", "meal_unit": "验证V6单位二", "note": "验证V6-B",
    "signature": PNG, "items": [{"item_id": item_id, "out_qty": 2}],
})
b_id = d["order"]["id"]
s, b_items = call(cashier, "GET", "/api/temp-orders/%d" % b_id)
b_item_row = b_items["order"]["items"][0]["id"]
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % b_id, {
    "returns": [{"id": b_item_row, "return_qty": 0}], "meal_standard": 50, "headcount": 2, "billing_type": "内部",
})
ob = d.get("order", {})
check("单据 B 提交结算", s == 200 and ob.get("total_fee") == 300, str(d)[:160])
s, d = call(keeper, "POST", "/api/temp-orders/%d/review" % b_id, {"action": "approve"})
check("单据 B 审核完成", s == 200 and d["order"]["status"] == "settled")

# 日汇总 D1
s, rp = rep(cashier, "day", D1)
s1 = rp.get("summary", {})
check("结算员可看日汇总", s == 200 and rp.get("period") == "day" and rp.get("start_date") == D1 and rp.get("end_date") == D1)
check("日汇总标签 2027-05-12（周三）", rp.get("label") == "2027-05-12（周三）", str(rp.get("label")))
check("日汇总 D1：已完成单 +1、总费用 +520、酒水 +300、餐费 +200、其他 +20",
      s1.get("completed_count", 0) - b_day1.get("summary", {}).get("completed_count", 0) == 1 and
      round(s1.get("total_fee", 0) - b_day1.get("summary", {}).get("total_fee", 0), 2) == 520 and
      round(s1.get("wine_fee", 0) - b_day1.get("summary", {}).get("wine_fee", 0), 2) == 300 and
      round(s1.get("meal_fee", 0) - b_day1.get("summary", {}).get("meal_fee", 0), 2) == 200 and
      round(s1.get("other_fee", 0) - b_day1.get("summary", {}).get("other_fee", 0), 2) == 20,
      str(s1))
order_ids = [o["id"] for o in rp.get("orders", [])]
check("日汇总 D1 含单据 A 不含单据 B", a_id in order_ids and b_id not in order_ids, str(order_ids))
check("日汇总 D1 按厅房/单位/类型/酒水汇总",
      any(x["key"] == "北戴河" and x["total_fee"] >= 520 for x in rp.get("by_room", [])) and
      any(x["key"] == "验证V6单位" for x in rp.get("by_meal_unit", [])) and
      any(x["key"] == "挂账" for x in rp.get("by_billing_type", [])) and
      any(x["key"] == "验证V6酒" and x["qty"] >= 3 and x["amount"] >= 300 for x in rp.get("by_item", [])),
      str(rp.get("by_room"))[:120])

# 日汇总 D2
s, rp2 = rep(cashier, "day", D2)
s2 = rp2.get("summary", {})
check("日汇总 D2：已完成单 +1、总费用 +300",
      s2.get("completed_count", 0) - b_day2.get("summary", {}).get("completed_count", 0) == 1 and
      round(s2.get("total_fee", 0) - b_day2.get("summary", {}).get("total_fee", 0), 2) == 300, str(s2))

# 周汇总
s, rw = rep(cashier, "week", D1)
sw = rw.get("summary", {})
check("周汇总范围为周一至周日",
      s == 200 and rw.get("period") == "week" and rw.get("start_date") == "2027-05-10" and rw.get("end_date") == "2027-05-16",
      str(rw.get("start_date")) + "~" + str(rw.get("end_date")))
check("周汇总标签 2027-05-10 ~ 2027-05-16", rw.get("label") == "2027-05-10 ~ 2027-05-16", str(rw.get("label")))
check("周汇总：已完成单 +2、总费用 +820",
      sw.get("completed_count", 0) - b_week.get("summary", {}).get("completed_count", 0) == 2 and
      round(sw.get("total_fee", 0) - b_week.get("summary", {}).get("total_fee", 0), 2) == 820, str(sw)[:120])
daily = {x["key"]: x for x in rw.get("daily", [])}
check("周汇总每日明细含 D1=520（周三）、D2=300（周四）",
      daily.get(D1, {}).get("weekday") == "周三" and daily.get(D1, {}).get("total_fee", 0) >= 520 and
      daily.get(D2, {}).get("weekday") == "周四" and daily.get(D2, {}).get("total_fee", 0) >= 300,
      str(daily.get(D1)) + " | " + str(daily.get(D2)))
s, rw2 = rep(cashier, "week", D2)
check("周内任意日期锚点得到同一周", rw2.get("start_date") == "2027-05-10" and rw2.get("end_date") == "2027-05-16")

# 月汇总
s, rm = rep(cashier, "month", "2027-05-20")
sm = rm.get("summary", {})
check("月汇总范围为整月",
      s == 200 and rm.get("period") == "month" and rm.get("start_date") == "2027-05-01" and rm.get("end_date") == "2027-05-31" and
      rm.get("label") == "2027年5月", str(rm.get("label")))
check("月汇总：已完成单 +2、总费用 +820",
      sm.get("completed_count", 0) - b_month.get("summary", {}).get("completed_count", 0) == 2 and
      round(sm.get("total_fee", 0) - b_month.get("summary", {}).get("total_fee", 0), 2) == 820, str(sm)[:120])
s, rm2 = rep(cashier, "month", "2027-06-15")
sm2 = rm2.get("summary", {})
check("月汇总不跨月（6 月不含 5 月单据）",
      round(sm2.get("total_fee", 0) - b_month2.get("summary", {}).get("total_fee", 0), 2) == 0 and
      sm2.get("completed_count", 0) - b_month2.get("summary", {}).get("completed_count", 0) == 0, str(sm2)[:120])

# 导出与权限
s, csv_text = call(cashier, "GET", "/api/reports/settlements/export?period=week&date=" + D1)
check("周汇总导出 CSV 含单号与厅房",
      s == 200 and isinstance(csv_text, str) and oa.get("settle_no", "") in csv_text and ob.get("settle_no", "") in csv_text and
      "北戴河" in csv_text and "总费用" in csv_text, str(csv_text)[:80])
s, csv_day = call(admin, "GET", "/api/reports/settlements/export?period=day&date=" + D1)
check("日汇总导出 CSV 仅含当日单据", s == 200 and oa.get("settle_no", "") in csv_day and ob.get("settle_no", "") not in csv_day)

s, rp = rep(keeper, "day", D1)
check("库管员不能看结算汇总", s == 403, str(s))
s, rp = rep(viewer, "day", D1)
check("只读成员不能看结算汇总", s == 403, str(s))
s, rp = rep(admin, "week", D1)
check("管理员可看结算汇总", s == 200)
s, d = call(cashier, "GET", "/api/reports/settlements?period=year&date=" + D1)
check("非法 period 被拒", s == 400, str(d))
s, d = call(cashier, "GET", "/api/reports/settlements?period=day&date=2027-13-01")
check("非法 date 被拒", s == 400, str(d))
s, d = call(cashier, "GET", "/api/reports/monthly?month=2027-05")
check("旧月报接口仍仅管理员可看（结算员 403）", s == 403, str(s))
s, d = call(keeper, "GET", "/api/reports/settlements/export?period=day&date=" + D1)
check("库管员不能导出结算汇总", s == 403, str(s))

# ---------- 5. 清理 ----------
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V6"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/overtime?month=2027-06")
for rec in r.get("records", []):
    call(cashier, "DELETE", "/api/overtime/" + str(rec["id"]))
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v6", "cashier_v6", "viewer_v6"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
check("测试数据清理完成", True)

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

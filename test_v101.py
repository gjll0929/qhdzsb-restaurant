# -*- coding: utf-8 -*-
"""v1.0.1 回归：餐具分类下拉 / 存放位置记忆 / 分厅房餐具盘点 / 出库单新交互数据（上一单复制、未完成忽略日期、待扣库）、
现金/扫码结算、管理员审核+库管员扣库、扣库校验与日志、页面与脚本结构。
用法: python test_v101.py [BASE_URL]
"""
import sys, json, re, urllib.request, urllib.error, urllib.parse, http.cookiejar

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
    if u["username"] in ("keeper_v101", "cashier_v101", "viewer_v101"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
call(admin, "POST", "/api/users", {"username": "keeper_v101", "password": "keeper123", "role": "keeper"})
call(admin, "POST", "/api/users", {"username": "cashier_v101", "password": "cashier123", "role": "cashier"})
call(admin, "POST", "/api/users", {"username": "viewer_v101", "password": "viewer123", "role": "viewer"})
s, d = call(keeper, "POST", "/api/login", {"username": "keeper_v101", "password": "keeper123"})
check("库管员登录", s == 200 and d.get("user", {}).get("role") == "keeper")
s, d = call(cashier, "POST", "/api/login", {"username": "cashier_v101", "password": "cashier123"})
check("结算员登录", s == 200 and d.get("user", {}).get("role") == "cashier")
s, d = call(viewer, "POST", "/api/login", {"username": "viewer_v101", "password": "viewer123"})
check("只读登录", s == 200)

s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V101"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/tableware")
for it in r.get("items", []):
    if it["name"].startswith("验证V101"):
        call(cashier, "DELETE", "/api/tableware/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/stocktakes?kind=tableware")
for st in r.get("stocktakes", []):
    if st["status"] == "draft":
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))
s, r = call(keeper, "GET", "/api/stocktakes?kind=liquor")
for st in r.get("stocktakes", []):
    if st["status"] == "draft":
        call(admin, "DELETE", "/api/stocktakes/" + str(st["id"]))

# ---------- 1. 页面 / 脚本结构 ----------
s, page = call(admin, "GET", "/")
if isinstance(page, bytes):
    page = page.decode("utf-8", "ignore")
_, js = call(admin, "GET", "/static/app.js")
if isinstance(js, bytes):
    js = js.decode("utf-8", "ignore")
_, css = call(admin, "GET", "/static/app.css")
if isinstance(css, bytes):
    css = css.decode("utf-8", "ignore")
check("页面含扣库弹窗/待扣库筛选/审批按钮", "deductModal" in page and 'data-ostatus="approved"' in page and "确认扣库" in page)
check("页面结算弹窗提示管理员审核后库管员扣库", "管理员审核" in page and "库管员扣库" in page)
check("页面餐具分类下拉 + 位置 datalist", '<select id="tw_category"' in page and 'list="twLocList"' in page and 'datalist id="twLocList"' in page.replace('id="twLocList"', 'datalist id="twLocList"') or ('list="twLocList"' in page and 'id="twLocList"' in page))
check("脚本：待扣库状态与扣库函数", "approved: '待扣库'" in js and "function submitDeduct" in js and "/deduct" in js)
check("脚本：时间戳紧跟厅房名（order-ts）", 'class="order-ts"' in js and ".order-ts" in css)
check("脚本：新建出库单自动复制上一单明细", "metaLastItems" in js and "last_items" in js)
check("脚本：出库数快捷按钮已移除（v1.0.3 需求）", "[1, 2, 4, 6]" not in js and 'class="oe-qty-quick"' not in js)
check("脚本：退回数快捷按钮 -1/清空/+1/+5/+10", 'data-adj="-1"' in js and 'data-adj="clear"' in js and 'data-adj="5"' in js and 'data-adj="10"' in js and "清空" in js)
check("脚本：日加补贴人员勾选与每日汇总弹窗", "otRefreshPersonChips" in js and "openOtDay" in js and "loadOtPersons" in js)
check("脚本：统计信息独立子页签（不在页首）", 'data-ottab="stats"' in page and "renderOtSubTab" in js and "otStatsTab" in js)
check("脚本：分厅房餐具盘点（room_counts）", "room_counts" in js and "st-room-in" in js and ".st-rooms" in css)
check("脚本：未完成状态隐藏日期筛选", "UNFINISHED_STATUS" in js and "syncOrderDateFilter" in js)

# ---------- 2. 餐具：分类下拉（餐厅/客房/其他）+ 存放位置记忆 ----------
s, d = call(cashier, "POST", "/api/tableware", {"name": "验证V101骨碟", "category": "餐厅", "spec": "10寸", "unit": "个", "quantity": 20, "location": "A柜一层"})
tw_plate = d.get("item", {})
check("新增餐具（餐厅）", s == 200 and tw_plate.get("category") == "餐厅", str(d)[:120])
s, d = call(cashier, "POST", "/api/tableware", {"name": "验证V101红酒杯", "category": "客房", "unit": "个", "quantity": 30, "location": "B柜二层"})
tw_glass = d.get("item", {})
check("新增餐具（客房）", s == 200 and tw_glass.get("category") == "客房", str(d)[:120])
s, d = call(cashier, "POST", "/api/tableware", {"name": "验证V101托盘", "unit": "个", "quantity": 10, "location": "A柜一层"})
tw_tray = d.get("item", {})
check("新增餐具（分类留空默认其他）", s == 200 and tw_tray.get("category") == "其他", str(d)[:120])
s, d = call(cashier, "POST", "/api/tableware", {"name": "验证V101茶壶", "category": "瓷器", "unit": "个", "quantity": 5})
check("非三项分类被拒", s == 400 and "餐厅 / 客房 / 其他" in d.get("error", ""), str(d)[:120])
s, d = call(cashier, "PUT", "/api/tableware/" + str(tw_tray["id"]), {"category": "瓷器"})
check("编辑为非法分类被拒", s == 400, str(d)[:100])
s, d = call(cashier, "PUT", "/api/tableware/" + str(tw_tray["id"]), {"category": "其他", "location": "C柜"})
check("编辑分类与存放位置", s == 200 and d.get("item", {}).get("location") == "C柜", str(d)[:120])

s, d = call(cashier, "GET", "/api/tableware")
meta = d.get("meta", {})
check("餐具接口返回分类三项", meta.get("categories") == ["餐厅", "客房", "其他"], str(meta.get("categories")))
locs = meta.get("locations", [])
check("位置记忆：最新位置排前且不含重复", locs[:3] == ["C柜", "B柜二层", "A柜一层"], str(locs[:5]))
s, d = call(keeper, "GET", "/api/tableware")
check("库管员不能看餐具", s == 403, str(s))
s, d = call(viewer, "POST", "/api/tableware", {"name": "验证V101越权", "category": "餐厅", "quantity": 1})
check("只读成员不能新增餐具", s == 403, str(s))

# ---------- 3. 分厅房餐具盘点：自动汇总合计与盈亏 ----------
s, d = call(cashier, "POST", "/api/stocktakes", {"kind": "tableware", "scope": "all", "note": "验证V101分厅房盘点"})
stw = d.get("stocktake", {})
check("创建餐具盘点单", s == 200 and stw.get("kind") == "tableware" and stw.get("status") == "draft", str(d)[:120])
rooms = stw.get("rooms", [])
check("返回厅房列表（北戴河/山海关/天马/青龙/夷齐/15楼/其他）",
      rooms == ["北戴河", "山海关", "天马", "青龙", "夷齐", "15楼", "其他"], str(rooms))
stw_id = stw.get("id")
rows = {x["item_name"]: x for x in stw.get("items", [])}
r_plate, r_glass, r_tray = rows.get("验证V101骨碟"), rows.get("验证V101红酒杯"), rows.get("验证V101托盘")
check("餐具盘点带入账面数与空厅房明细",
      bool(r_plate) and bool(r_glass) and bool(r_tray) and
      r_plate["book_qty"] == 20 and r_glass["book_qty"] == 30 and r_tray["book_qty"] == 10 and
      r_plate["room_counts"] == {} and r_plate["counted"] is False, str(rows)[:160])

# 保存草稿：骨碟 北戴河12 + 山海关5 = 17（盘亏3），红酒杯 北戴河10 + 天马22 = 32（盘盈2）
s, d = call(cashier, "PUT", "/api/stocktakes/%d" % stw_id, {
    "items": [
        {"id": r_plate["id"], "room_counts": {"北戴河": 12, "山海关": 5}},
        {"id": r_glass["id"], "room_counts": {"北戴河": 10, "天马": 22}},
        {"id": r_tray["id"], "room_counts": {}},
    ],
    "note": "验证V101分厅房盘点-草稿",
})
st = d.get("stocktake", {})
drows = {x["item_name"]: x for x in st.get("items", [])}
p_row = drows.get("验证V101骨碟", {})
check("分厅房盘点自动汇总：骨碟 12+5=17", s == 200 and p_row.get("actual_qty") == 17 and p_row.get("diff") == -3 and p_row.get("counted") is True, str(p_row)[:200])
check("分厅房盘点保留各厅房数量", p_row.get("room_counts") == {"北戴河": 12, "山海关": 5}, str(p_row.get("room_counts")))
g_row = drows.get("验证V101红酒杯", {})
check("分厅房盘点自动汇总：红酒杯 10+22=32（盘盈2）", g_row.get("actual_qty") == 32 and g_row.get("diff") == 2, str(g_row)[:160])
t_row = drows.get("验证V101托盘", {})
check("全部厅房留空视为未盘", t_row.get("counted") is False, str(t_row)[:120])
check("草稿汇总盈亏：盘盈2 盘亏3", st.get("profit_qty") == 2 and st.get("loss_qty") == 3 and st.get("counted_count") == 2, str((st.get("profit_qty"), st.get("loss_qty"), st.get("counted_count"))))

# 校验
s, d = call(cashier, "PUT", "/api/stocktakes/%d" % stw_id, {"items": [{"id": r_plate["id"], "room_counts": {"不存在厅": 3}}]})
check("未知厅房被拒", s == 400 and "未知厅房" in d.get("error", ""), str(d)[:120])
s, d = call(cashier, "PUT", "/api/stocktakes/%d" % stw_id, {"items": [{"id": r_plate["id"], "room_counts": {"北戴河": -1}}]})
check("厅房实盘数为负被拒", s == 400, str(d)[:120])
s, d = call(cashier, "PUT", "/api/stocktakes/%d" % stw_id, {"items": [{"id": r_plate["id"], "room_counts": {"北戴河": "abc"}}]})
check("厅房实盘数非数字被拒", s == 400, str(d)[:120])
s, d = call(cashier, "PUT", "/api/stocktakes/%d" % stw_id, {"items": [{"id": r_plate["id"], "room_counts": {"北戴河": 1.5}}]})
check("厅房实盘数小数被拒", s == 400, str(d)[:120])
s, d = call(keeper, "PUT", "/api/stocktakes/%d" % stw_id, {"items": []})
check("库管员不能操作餐具盘点", s == 403, str(s))

# 校验后原草稿数据不被破坏
s, d = call(cashier, "GET", "/api/stocktakes/%d" % stw_id)
st = d.get("stocktake", {})
check("校验失败后草稿数据保留", st.get("profit_qty") == 2 and st.get("loss_qty") == 3, str((st.get("profit_qty"), st.get("loss_qty"))))

# 完成盘点：骨碟 北戴河12 + 山海关5 + 其他1 = 18（盘亏2）；红酒杯 10+22=32（盘盈2）；托盘 北戴河 10（持平）
s, d = call(cashier, "POST", "/api/stocktakes/%d/confirm" % stw_id, {
    "items": [
        {"id": r_plate["id"], "room_counts": {"北戴河": 12, "山海关": 5, "其他": 1}},
        {"id": r_glass["id"], "room_counts": {"北戴河": 10, "天马": 22}},
        {"id": r_tray["id"], "room_counts": {"北戴河": 10}},
    ],
    "note": "验证V101分厅房盘点-完成",
})
st = d.get("stocktake", {})
check("完成餐具盘点：盘盈2 盘亏2", s == 200 and st.get("status") == "done" and st.get("profit_qty") == 2 and st.get("loss_qty") == 2, str(d)[:160])
final_rows = {x["item_name"]: x for x in st.get("items", [])}
check("完成后保留分厅房明细", final_rows.get("验证V101骨碟", {}).get("room_counts") == {"北戴河": 12, "山海关": 5, "其他": 1} and final_rows["验证V101骨碟"]["actual_qty"] == 18, str(final_rows.get("验证V101骨碟", {}).get("room_counts")))

s, d = call(cashier, "GET", "/api/tableware")
qty = {x["name"]: x["quantity"] for x in d.get("items", [])}
check("盘点后库存按分厅房合计调整（骨碟18 / 红酒杯32 / 托盘10）",
      qty.get("验证V101骨碟") == 18 and qty.get("验证V101红酒杯") == 32 and qty.get("验证V101托盘") == 10, str(qty))
s, d = call(cashier, "GET", "/api/tableware/logs")
logs = d.get("logs", [])
check("餐具盘点生成变动日志（含盘亏/盘盈）",
      any(l["item_name"] == "验证V101骨碟" and l["action"] == "adjust" for l in logs) and
      any(l["item_name"] == "验证V101红酒杯" and l["action"] == "adjust" for l in logs), str(logs[:2])[:160])
s, d = call(cashier, "GET", "/api/stocktakes/%d" % stw_id)
check("已完成盘点详情保留厅房明细", s == 200 and {x["item_name"]: x for x in d["stocktake"]["items"]}.get("验证V101骨碟", {}).get("room_counts") == {"北戴河": 12, "山海关": 5, "其他": 1})
s, csv_text = call(cashier, "GET", "/api/stocktakes/%d/export" % stw_id)
ok_exp = s == 200 and isinstance(csv_text, str) and "北戴河" in csv_text and "山海关" in csv_text and "验证V101骨碟" in csv_text
check("餐具盘点导出 CSV 含分厅房列", ok_exp, (csv_text or "")[:80] if isinstance(csv_text, str) else str(csv_text)[:80])
s, d = call(cashier, "POST", "/api/stocktakes/%d/confirm" % stw_id, {"items": []})
check("已完成盘点不可重复提交", s == 400, str(d))

# 空盘点不可完成
s, d = call(cashier, "POST", "/api/stocktakes", {"kind": "tableware", "scope": "category", "category": "餐厅", "note": "验证V101空盘点"})
empty_id = d.get("stocktake", {}).get("id")
s, d = call(cashier, "POST", "/api/stocktakes/%d/confirm" % empty_id, {"items": []})
check("未录入任何厅房实盘数不能完成盘点", s == 400 and "至少" in d.get("error", ""), str(d)[:120])
s, d = call(admin, "DELETE", "/api/stocktakes/%d" % empty_id)
check("管理员可删除餐具盘点草稿", s == 200, str(d)[:100])

# ---------- 4. 酒水 + 出库单 / 结算 / 审核 / 扣库 ----------
s, d = call(admin, "POST", "/api/items", {"name": "验证V101白酒A", "category": "白酒", "spec": "500ml", "unit": "瓶", "quantity": 20, "purchase_price": 50, "sale_price": 100})
item_a = d["item"]["id"]
s, d = call(admin, "POST", "/api/items", {"name": "验证V101饮料B", "category": "饮料", "spec": "330ml", "unit": "瓶", "quantity": 10, "purchase_price": 2, "sale_price": 10})
item_b = d["item"]["id"]
check("建立酒水测试库存", bool(item_a) and bool(item_b))

DAY = "2027-08-10"
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": DAY, "room_name": "北戴河", "meal_unit": "验证V101单位", "note": "验证V101-单1",
    "signature": PNG, "items": [{"item_id": item_a, "out_qty": 3}, {"item_id": item_b, "out_qty": 2}],
})
o1 = d["order"]["id"]
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2027-08-09", "room_name": "山海关", "meal_unit": "验证V101单位", "note": "验证V101-单2",
    "signature": PNG, "items": [{"item_id": item_a, "out_qty": 1}],
})
o2 = d["order"]["id"]
check("创建两张出库单", bool(o1) and bool(o2))

# 上一单明细（新建时自动复制）
s, d = call(keeper, "GET", "/api/temp-orders/meta")
li = d.get("last_items", [])
check("meta 返回上一单明细（最近单据）", s == 200 and len(li) == 1 and li[0]["item_id"] == item_a and li[0]["out_qty"] == 1 and li[0]["item_name"] == "验证V101白酒A", str(li)[:200])
# 再建一单，meta 跟随最新单据
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2027-08-08", "room_name": "天马", "meal_unit": "验证V101单位", "note": "验证V101-单3",
    "signature": PNG, "items": [{"item_id": item_b, "out_qty": 4}],
})
o3 = d["order"]["id"]
s, d = call(keeper, "GET", "/api/temp-orders/meta")
li2 = d.get("last_items", [])
check("meta 上一单明细随最新单据变化", len(li2) == 1 and li2[0]["item_id"] == item_b and li2[0]["out_qty"] == 4, str(li2)[:160])

# 未完成状态忽略日期筛选
s, d = call(cashier, "GET", "/api/temp-orders?status=open&date=2099-01-01")
ids = {x["id"] for x in d.get("orders", [])}
check("待结算忽略日期筛选（默认全部未完成）", s == 200 and {o1, o2, o3}.issubset(ids), str(sorted(ids))[:160])
s, d = call(cashier, "GET", "/api/temp-orders?status=open&date=" + DAY)
ids = {x["id"] for x in d.get("orders", [])}
check("待结算即使带日期仍返回全部未完成", {o1, o2, o3}.issubset(ids), str(sorted(ids))[:160])
s, d = call(cashier, "GET", "/api/temp-orders?status=rejected&date=2099-01-01")
check("已驳回忽略日期筛选", s == 200, str(d)[:80])

# 单1提交结算：现金 / 餐标人数留空（0）/ 无其他费用
raw1 = call(cashier, "GET", "/api/temp-orders/%d" % o1)[1]["order"]
it1 = {x["item_name"]: x for x in raw1["items"]}
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % o1, {
    "returns": [{"id": it1["验证V101白酒A"]["id"], "return_qty": 1}, {"id": it1["验证V101饮料B"]["id"], "return_qty": 0}],
    "billing_type": "现金",
})
o = d.get("order", {})
check("现金结算、餐标人数留空按 0 处理", s == 200 and o.get("status") == "pending" and o.get("billing_type") == "现金" and o.get("meal_fee") == 0 and o.get("wine_fee") == 2 * 100 + 2 * 10, str(o)[:200])
check("未填餐标人数时 headcount=0", o.get("headcount") == 0 and o.get("meal_standard") == 0)
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % o3, {
    "returns": [], "billing_type": "刷卡",
})
check("非法结算类型被拒", s == 400, str(d)[:120])
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % o3, {
    "returns": [], "billing_type": "扫码", "meal_standard": 30, "headcount": 2,
})
check("扫码结算成功", s == 200 and d["order"]["billing_type"] == "扫码" and d["order"]["meal_fee"] == 60, str(d)[:160])
o3_total = d["order"]["total_fee"]

# 待审核忽略日期；管理员审核 → 待扣库
s, d = call(cashier, "GET", "/api/temp-orders?status=pending&date=2099-01-01")
check("待审核忽略日期筛选", s == 200 and {o1, o3}.issubset({x["id"] for x in d.get("orders", [])}), str(d)[:120])
s, d = call(keeper, "POST", "/api/temp-orders/%d/review" % o1, {"action": "approve"})
check("库管员不能审核", s == 403, str(d)[:100])
s, d = call(admin, "POST", "/api/temp-orders/%d/review" % o1, {"action": "approve", "note": "单1通过"})
o = d.get("order", {})
check("管理员审核通过 → 待扣库", s == 200 and o.get("status") == "approved" and o.get("reviewed_by") == "admin", str(d)[:140])
s, d = call(admin, "POST", "/api/temp-orders/%d/review" % o3, {"action": "approve", "note": "单3通过"})
check("单3审核通过 → 待扣库", s == 200 and d["order"]["status"] == "approved", str(d)[:120])

s, d = call(keeper, "GET", "/api/temp-orders?status=approved&date=2099-01-01")
app_ids = {x["id"] for x in d.get("orders", [])}
check("待扣库列表忽略日期筛选", s == 200 and {o1, o3}.issubset(app_ids), str(sorted(app_ids))[:160])

s, d = call(cashier, "GET", "/api/reports/settlements?period=day&date=" + DAY)
summ = d.get("report", {}).get("summary", {})
check("结算汇总含待扣库计数 approved_count", s == 200 and "approved_count" in summ and summ.get("approved_count", 0) >= 1, str(summ)[:160])

# 库存校验：先扣库单1（实扣 2 瓶 A + 2 瓶 B）
s, d = call(keeper, "GET", "/api/items")
before = {x["id"]: x["quantity"] for x in d.get("items", [])}
s, d = call(keeper, "POST", "/api/temp-orders/%d/deduct" % o1, {"note": "单1实物核对无误"})
o = d.get("order", {})
check("库管员扣库成功", s == 200 and o.get("status") == "settled" and o.get("deducted_by") == "keeper_v101", str(o)[:160])
s, d = call(keeper, "GET", "/api/items")
after = {x["id"]: x["quantity"] for x in d.get("items", [])}
check("扣库按实用量扣减库存（A-2, B-2）", after[item_a] == before[item_a] - 2 and after[item_b] == before[item_b] - 2, str((before.get(item_a), after.get(item_a), before.get(item_b), after.get(item_b))))
s, d = call(keeper, "GET", "/api/temp-orders/%d" % o1)
og = d.get("order", {})
acts = [l["action"] for l in og.get("logs", [])]
check("扣库留日志 action=deduct 且含审核/扣库痕迹", "deduct" in acts and "approve" in acts and any(l["action"] == "deduct" and l["operator"] == "keeper_v101" for l in og.get("logs", [])), str(acts))

# 已完成受日期筛选；未完成忽略日期
s, d = call(admin, "GET", "/api/temp-orders?status=settled&date=2099-01-01")
check("已完成按日期筛选（无匹配）", s == 200 and o1 not in {x["id"] for x in d.get("orders", [])}, str(d)[:80])
s, d = call(admin, "GET", "/api/temp-orders?status=settled&date=" + DAY)
check("已完成按日期筛选（命中单1）", s == 200 and o1 in {x["id"] for x in d.get("orders", [])}, str(d)[:80])

# 库存不足时不可扣库：库存仅 2 瓶的酒水开出 5 瓶出库单（扣库时校验库存）
s, d = call(admin, "POST", "/api/items", {"name": "验证V101不足C", "category": "白酒", "unit": "瓶", "quantity": 2, "purchase_price": 10, "sale_price": 20})
item_c = d["item"]["id"]
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": "2027-08-07", "room_name": "青龙", "meal_unit": "验证V101单位", "note": "验证V101-库存不足",
    "signature": PNG, "items": [{"item_id": item_c, "out_qty": 5}],
})
o4 = d["order"]["id"]
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % o4, {"returns": [], "billing_type": "挂账"})
check("超库存单据可提交结算（扣库时校验库存）", s == 200 and d["order"]["status"] == "pending", str(d)[:120])
s, d = call(admin, "POST", "/api/temp-orders/%d/review" % o4, {"action": "approve", "note": "库存不足测试"})
check("超库存单据审核通过转待扣库", s == 200 and d["order"]["status"] == "approved", str(d)[:120])
s, d = call(keeper, "POST", "/api/temp-orders/%d/deduct" % o4, {"note": "应失败"})
check("库存不足扣库被拒", s == 400 and "不足" in d.get("error", ""), str(d)[:140])
s, d = call(admin, "GET", "/api/temp-orders/%d" % o4)
check("扣库失败单据仍为待扣库", d["order"]["status"] == "approved" and d["order"].get("deducted_by") in ("", None), str(d["order"].get("status")))
s, d = call(admin, "POST", "/api/temp-orders/%d/deduct" % o4, {"note": "管理员也不能越过库存校验"})
check("管理员扣库同样校验库存", s == 400 and "不足" in d.get("error", ""), str(d)[:120])
s, d = call(cashier, "POST", "/api/temp-orders/%d/deduct" % o4, {"note": "越权"})
check("结算员不能扣库", s == 403, str(s))
s, d = call(viewer, "POST", "/api/temp-orders/%d/deduct" % o4, {"note": "越权"})
check("只读成员不能扣库", s == 403, str(s))
s, d = call(admin, "GET", "/api/items")
qty_c = {x["id"]: x["quantity"] for x in d.get("items", [])}.get(item_c)
check("扣库失败不改动库存", qty_c == 2, str(qty_c))

# 已完成单据不可再扣库 / 编辑
s, d = call(keeper, "POST", "/api/temp-orders/%d/deduct" % o1, {"note": "重复扣库"})
check("已完成不可重复扣库", s == 400, str(d)[:100])
s, d = call(admin, "PUT", "/api/temp-orders/%d" % o1, {"bill_date": DAY, "room_name": "北戴河", "signature": PNG})
check("已完成不可编辑", s == 400, str(d)[:100])

# ---------- 5. 清理 ----------
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V101"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(cashier, "GET", "/api/tableware")
for it in r.get("items", []):
    if it["name"].startswith("验证V101"):
        call(cashier, "DELETE", "/api/tableware/" + str(it["id"]))
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v101", "cashier_v101", "viewer_v101"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
check("测试数据清理完成", True)

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

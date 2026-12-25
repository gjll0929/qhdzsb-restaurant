# -*- coding: utf-8 -*-
"""V6 回归（v1.0.1 改版）：日加补贴（人员名单 / 勾选登记 / 分档计算 / 每日汇总表提交与管理员确认）、餐饮结算单日/周/月汇总。
用法: python test_v6.py [BASE_URL]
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

MONTH = "2027-06"
D1, D2 = "2027-06-15", "2027-06-16"


def clean_ot():
    s, r = call(cashier, "GET", "/api/overtime?month=" + MONTH)
    if s != 200:
        return
    dates = {x["work_date"] for x in r.get("records", [])} | {x["date"] for x in r.get("days", [])}
    for d in dates:
        call(admin, "POST", f"/api/overtime/day-review/{d}/reopen", {})
    s, r = call(cashier, "GET", "/api/overtime?month=" + MONTH)
    for rec in r.get("records", []):
        call(cashier, "DELETE", "/api/overtime/" + str(rec["id"]))


def clean_persons():
    s, r = call(cashier, "GET", "/api/overtime/persons")
    for p in r.get("persons", []):
        call(cashier, "DELETE", "/api/overtime/persons/" + str(p["id"]))


clean_ot()
clean_persons()

# 页面入口检查
s, page = call(admin, "GET", "/")
if isinstance(page, bytes):
    page = page.decode("utf-8", "ignore")
_, js = call(admin, "GET", "/static/app.js")
if isinstance(js, bytes):
    js = js.decode("utf-8", "ignore")
check("页面含日加补贴入口/人员名单/每日汇总弹窗",
      "overtimePanel" in page and "otRosterModal" in page and "otDayModal" in page and "日加补贴" in page)
check("页面已取消旧加班类型（工作日/休息日/法定节假日）",
      "工作日" not in page and "休息日" not in page and "法定节假日" not in page and "加班计算" not in page)
check("页面含登记明细 / 统计汇总子页签", 'data-ottab="records"' in page and 'data-ottab="stats"' in page)
check("页面含待扣库筛选与扣库弹窗", 'data-ostatus="approved"' in page and "deductModal" in page)
check("页面对账流程文案管理员审核+库管员扣库", "管理员审核" in page and "扣库" in page)
check("页面结算类型含 现金 / 扫码", 'data-billing="现金"' in page and 'data-billing="扫码"' in page)
tag_std = re.search(r'<input[^>]*id="fee_standard"[^>]*>', page)
tag_hc = re.search(r'<input[^>]*id="fee_headcount"[^>]*>', page)
check("页面餐标 / 用餐人数默认为空（无 value=0）",
      bool(tag_std) and bool(tag_hc) and "value=" not in tag_std.group(0) and "value=" not in tag_hc.group(0),
      (tag_std.group(0) if tag_std else "")[:120])
nav_order = [page.find('data-tab="%s"' % t) for t in ("orders", "overtime", "stocktake", "stock", "tableware", "records", "settings")]
check("页面库存页签位于第 4 个", all(x > 0 for x in nav_order) and nav_order == sorted(nav_order), str(nav_order))
check("页面餐具分类为下拉三项（餐厅/客房/其他）",
      '<select id="tw_category"' in page and all(('value="%s"' % c) in page for c in ("餐厅", "客房", "其他")))
check("页面存放位置带记忆下拉 datalist", 'list="twLocList"' in page and 'id="twLocList"' in page)
check("出库数快捷按钮已移除（v1.0.3 需求）", "data-setqty" not in js and "oe-qty-quick" not in js)
check("页面含退回数快捷按钮 -1/清空/+1/+5/+10（脚本）",
      'data-adj="-1"' in js and "sr-adj-clear" in js and 'data-adj="5"' in js and 'data-adj="10"' in js)
check("脚本含新建出库单自动复制上一单明细", "metaLastItems" in js)
check("页面含日/周/月汇总控件", "reportPeriodBar" in page and 'data-period="week"' in page and 'data-period="month"' in page)
check("页面不再使用旧月报月份控件", "reportMonth" not in page)

# ---------- 1. 权限 ----------
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("结算员可查看补贴列表", s == 200 and d.get("ok") and isinstance(d.get("records"), list) and "days" in d, str(d)[:100])
s, d = call(admin, "GET", "/api/overtime?month=" + MONTH)
check("管理员可查看补贴列表", s == 200)
s, d = call(keeper, "GET", "/api/overtime?month=" + MONTH)
check("库管员不能查看补贴", s == 403, str(s))
s, d = call(viewer, "GET", "/api/overtime?month=" + MONTH)
check("只读成员不能查看补贴", s == 403, str(s))
s, d = call(keeper, "POST", "/api/overtime", {"work_date": D1, "type": "值班", "persons": ["张补贴"]})
check("库管员不能登记补贴", s == 403, str(s))
s, d = call(viewer, "POST", "/api/overtime", {"work_date": D1, "type": "值班", "persons": ["张补贴"]})
check("只读成员不能登记补贴", s == 403, str(s))
s, d = call(cashier, "GET", "/api/overtime?month=2027-13")
check("非法月份被拒", s == 400, str(d))

# ---------- 2. 人员名单（结算员提前录入，登记时勾选） ----------
s, d = call(cashier, "GET", "/api/overtime/persons")
check("人员名单初始为空", s == 200 and d.get("persons") == [], str(d)[:100])
s, d = call(keeper, "GET", "/api/overtime/persons")
check("库管员不能看人员名单", s == 403, str(s))
for nm in ("张补贴", "李补贴", "王补贴"):
    s, d = call(cashier, "POST", "/api/overtime/persons", {"name": nm})
    check("录入人员 " + nm, s == 200 and d.get("person", {}).get("name") == nm, str(d)[:100])
s, d = call(cashier, "POST", "/api/overtime/persons", {"name": "张补贴"})
check("重复录入人员被拒", s == 400 and "已在名单" in d.get("error", ""), str(d))
s, d = call(cashier, "POST", "/api/overtime/persons", {"name": ""})
check("空姓名被拒", s == 400, str(d))
s, d = call(cashier, "POST", "/api/overtime/persons", {"name": "长" * 31})
check("姓名过长被拒", s == 400, str(d))
s, d = call(keeper, "POST", "/api/overtime/persons", {"name": "库管加的"})
check("库管员不能维护人员名单", s == 403, str(s))
s, d = call(viewer, "DELETE", "/api/overtime/persons/1")
check("只读成员不能删除人员", s == 403, str(s))

# ---------- 3. 登记校验与分档计算 ----------
bad_cases = [
    ({"work_date": D1, "type": "日加补贴", "start_time": "09:00", "end_time": "12:00", "persons": ["张补贴"]}, "未达补贴时段被拒"),
    ({"work_date": D1, "type": "日加补贴", "start_time": "09:00", "end_time": "13:00", "persons": ["张补贴"]}, "9:00起13:00止未达时段被拒"),
    ({"work_date": D1, "type": "工作日", "persons": ["张补贴"]}, "旧加班类型被拒"),
    ({"work_date": D1, "type": "休息日", "persons": ["张补贴"]}, "休息日类型被拒"),
    ({"work_date": D1, "type": "值班"}, "未勾选人员被拒"),
    ({"work_date": D1, "type": "值班", "persons": []}, "空人员数组被拒"),
    ({"work_date": D1, "type": "值班", "persons": ["未录人员"]}, "名单外人员被拒"),
    ({"work_date": D1, "type": "日加补贴", "persons": ["张补贴"]}, "日加补贴缺起止时间被拒"),
    ({"work_date": D1, "type": "日加补贴", "start_time": "8:2", "end_time": "12:00", "persons": ["张补贴"]}, "时间格式错被拒"),
    ({"work_date": D1, "type": "日加补贴", "start_time": "25:00", "end_time": "12:00", "persons": ["张补贴"]}, "时间越界被拒"),
    ({"work_date": "2027/06/15", "type": "值班", "persons": ["张补贴"]}, "日期格式错被拒"),
    ({"work_date": "2027-02-30", "type": "值班", "persons": ["张补贴"]}, "日期不存在被拒"),
]
for payload, label in bad_cases:
    s, d = call(cashier, "POST", "/api/overtime", payload)
    check("登记校验：" + label, s == 400, str(d)[:100])
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("校验失败不产生记录", s == 200 and len(d.get("records", [])) == 0, str(len(d.get("records", []))))

# 分档边界（以对客服务起止时间为计算点，v1.0.4 新时段规则）
tier_cases = [
    ("08:20", "12:00", 1, 10, "上午8:55前一档（8:20 起）"),
    ("08:29", "12:00", 1, 10, "上午8:29 一档"),
    ("14:00", "18:31", 1, 10, "中午交集一档"),
    ("14:00", "18:40", 1, 10, "中午交集一档（下午班）"),
    ("06:20", "12:00", 2, 20, "上午6:55前双档"),
    ("06:29", "12:00", 2, 20, "上午6:29 双档"),
    ("09:00", "21:40", 2, 20, "下午21:05后一档 + 中午一档 = 2档"),
    ("09:00", "21:31", 2, 20, "下午21:31 一档 + 中午一档 = 2档"),
    ("07:00", "12:00", 1, 10, "上午7:00 一档，无中午交集"),
]
for st, et, tier, amt, label in tier_cases:
    s, d = call(cashier, "POST", "/api/overtime", {
        "work_date": D1, "type": "日加补贴", "start_time": st, "end_time": et, "persons": ["张补贴"],
    })
    ok = s == 200 and d.get("tier") == tier and round(d.get("amount_per_person", 0), 2) == amt and len(d.get("records", [])) == 1
    check("分档：" + label + " → 档位%d / %d元" % (tier, amt), ok, str(d)[:140])

clean_ot()
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("分档测试后清理", len(d.get("records", [])) == 0, str(len(d.get("records", []))))

# 值班：固定 10 元/人·次，可多选（同一批次）
s, d = call(cashier, "POST", "/api/overtime", {"work_date": D1, "type": "值班", "persons": ["张补贴", "李补贴", "王补贴"], "note": "值班三班"})
duty_batch = d.get("batch_no", "")
duty_recs = d.get("records", [])
check("值班登记：3 人同批次", s == 200 and len(duty_recs) == 3 and d.get("amount_per_person") == 10 and d.get("total_amount") == 30 and d.get("tier") == 1, str(d)[:140])
check("同批次共用 batch_no 且各自 10 元", len({r["batch_no"] for r in duty_recs}) == 1 and all(r["amount"] == 10 for r in duty_recs))
check("值班无需起止时间", all(r["start_time"] == "" and r["end_time"] == "" for r in duty_recs))
check("登记留痕登记人", all(r["operator"] == "cashier_v6" for r in duty_recs))

# 批量编辑：3 人 → 2 人 + 改类型为日加补贴双档
s, d = call(cashier, "PUT", "/api/overtime/batch/" + duty_batch, {
    "work_date": D1, "type": "日加补贴", "start_time": "06:00", "end_time": "08:00",
    "persons": ["张补贴", "王补贴"], "note": "改为早班双档",
})
edit_recs = d.get("records", [])
check("批量编辑：改为 2 人日加补贴双档", s == 200 and len(edit_recs) == 2 and d.get("tier") == 2 and d.get("total_amount") == 40, str(d)[:140])
check("批量编辑保留批次号且人员/金额已重算",
      all(r["batch_no"] == duty_batch and r["amount"] == 20 and r["ot_type"] == "日加补贴" for r in edit_recs) and
      {r["person_name"] for r in edit_recs} == {"张补贴", "王补贴"}, str([(r["person_name"], r["amount"]) for r in edit_recs]))
s, d = call(cashier, "PUT", "/api/overtime/batch/" + duty_batch, {
    "work_date": D1, "type": "值班", "persons": ["未录人员"],
})
check("批量编辑校验名单外人员被拒", s == 400 and "名单" in d.get("error", ""), str(d))
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH + "&keyword=" + urllib.parse.quote("改为早班双档"))
check("批量编辑校验失败不破坏原数据", s == 200 and len(d.get("records", [])) == 2, str(len(d.get("records", []))))
s, d = call(cashier, "PUT", "/api/overtime/batch/notexist123", {"work_date": D1, "type": "值班", "persons": ["张补贴"]})
check("编辑不存在批次 404", s == 404, str(s))
s, d = call(viewer, "PUT", "/api/overtime/batch/" + duty_batch, {"work_date": D1, "type": "值班", "persons": ["张补贴"]})
check("只读成员不能批量编辑", s == 403, str(s))

# 单条删除 / 整批删除
one_id = edit_recs[0]["id"]
s, d = call(cashier, "DELETE", "/api/overtime/" + str(one_id))
check("删除单条补贴记录", s == 200 and d.get("ok"))
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("删除单条后剩余 1 条", len(d.get("records", [])) == 1, str(len(d.get("records", []))))
s, d = call(viewer, "DELETE", "/api/overtime/batch/" + duty_batch)
check("只读成员不能删除批次", s == 403, str(s))
s, d = call(cashier, "DELETE", "/api/overtime/batch/" + duty_batch)
check("整批删除剩余记录", s == 200 and d.get("deleted") == 1, str(d))

clean_ot()
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("阶段清理后本月无记录无汇总日", len(d.get("records", [])) == 0 and len(d.get("days", [])) == 0, str(d.get("days"))[:120])

# ---------- 4. 汇总 / 搜索 / 导出 ----------
s, d1 = call(cashier, "POST", "/api/overtime", {"work_date": D1, "type": "日加补贴", "start_time": "08:00", "end_time": "12:00", "persons": ["张补贴", "李补贴"], "note": "早班服务"})
b1 = d1.get("batch_no", "")
s, d2 = call(cashier, "POST", "/api/overtime", {"work_date": D1, "type": "值班", "persons": ["张补贴"], "note": "午间值班"})
b2 = d2.get("batch_no", "")
s, d3 = call(cashier, "POST", "/api/overtime", {"work_date": D2, "type": "日加补贴", "start_time": "06:00", "end_time": "09:00", "persons": ["张补贴", "李补贴", "王补贴"], "note": "接待早班"})
b3 = d3.get("batch_no", "")
check("准备汇总数据（3 批 6 人次 90 元）", s == 200 and round(d1.get("total_amount", 0), 2) == 20 and round(d2.get("total_amount", 0), 2) == 10 and round(d3.get("total_amount", 0), 2) == 60, str([d1.get("total_amount"), d2.get("total_amount"), d3.get("total_amount")]))

s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
sm = d.get("summary", {})
check("月汇总：6 人次 / 合计 90 元", sm.get("count") == 6 and sm.get("total_amount") == 90, str(sm)[:140])
check("月汇总：已确认 0 / 待确认 90", sm.get("approved_amount") == 0 and sm.get("pending_amount") == 90, str(sm)[:140])
bp = {x["key"]: x for x in sm.get("by_person", [])}
check("按人汇总：张补贴 3 次 40 元", bp.get("张补贴", {}).get("count") == 3 and bp["张补贴"]["amount"] == 40, str(bp))
check("按人汇总：李补贴 2 次 30 元", bp.get("李补贴", {}).get("count") == 2 and bp["李补贴"]["amount"] == 30, str(bp))
check("按人汇总：王补贴 1 次 20 元", bp.get("王补贴", {}).get("count") == 1 and bp["王补贴"]["amount"] == 20, str(bp))
bt = {x["key"]: x for x in sm.get("by_type", [])}
check("按类型汇总：日加补贴 5 次 80 元 / 值班 1 次 10 元",
      bt.get("日加补贴", {}).get("count") == 5 and bt["日加补贴"]["amount"] == 80 and
      bt.get("值班", {}).get("count") == 1 and bt["值班"]["amount"] == 10, str(bt))
days = {x["date"]: x for x in d.get("days", [])}
check("每日汇总列表含 D1=30 元 / D2=60 元",
      days.get(D1, {}).get("total_amount") == 30 and days[D1]["status"] == "unsubmitted" and
      days.get(D2, {}).get("total_amount") == 60 and days[D2]["status"] == "unsubmitted", str(days))
check("记录带日汇总状态字段", all(x.get("day_status") == "unsubmitted" and x.get("day_status_text") == "待提交" for x in d.get("records", [])))
check("列表按日期倒序", [r["work_date"] for r in d.get("records", [])][0] == D2)

s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH + "&keyword=" + urllib.parse.quote("张补贴"))
check("按姓名搜索", s == 200 and d.get("summary", {}).get("count") == 3, str(d.get("summary", {}).get("count")))
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH + "&keyword=" + urllib.parse.quote("早班服务"))
check("按备注搜索", s == 200 and d.get("summary", {}).get("count") == 2, str(d.get("summary", {}).get("count")))

s, csv_text = call(cashier, "GET", "/api/overtime/export?month=" + MONTH)
ok_csv = s == 200 and isinstance(csv_text, str) and "姓名" in csv_text and "档位" in csv_text and "张补贴" in csv_text and "日汇总状态" in csv_text
check("补贴明细导出 CSV", ok_csv, (csv_text or "")[:100] if isinstance(csv_text, str) else str(csv_text)[:100])
s, csv_day = call(cashier, "GET", "/api/overtime/day-summary/export?date=" + D1)
check("每日汇总表导出 CSV（含按人汇总/明细/状态）",
      s == 200 and isinstance(csv_day, str) and "每日汇总表" in csv_day and "待提交" in csv_day and "张补贴" in csv_day and "合计" in csv_day,
      (csv_day or "")[:80] if isinstance(csv_day, str) else str(csv_day)[:80])

# ---------- 5. 每日汇总表：提交 → 管理员确认审核 ----------
s, d = call(cashier, "GET", "/api/overtime/day-summary?date=" + D1)
sd = d.get("summary", {})
check("每日汇总表 D1：3 人次 / 30 元 / 待提交",
      s == 200 and sd.get("count") == 3 and sd.get("total_amount") == 30 and sd.get("review", {}).get("status") == "unsubmitted", str(sd)[:140])
check("每日汇总表按人汇总", {p["name"]: (p["count"], p["amount"]) for p in sd.get("by_person", [])} == {"张补贴": (2, 20), "李补贴": (1, 10)}, str(sd.get("by_person")))
s, d = call(keeper, "GET", "/api/overtime/day-summary?date=" + D1)
check("库管员不能看每日汇总表", s == 403, str(s))
s, d = call(cashier, "GET", "/api/overtime/day-summary?date=2027-07-01")
check("无记录日期汇总为空", s == 200 and d.get("summary", {}).get("count") == 0, str(d)[:80])

s, d = call(keeper, "POST", "/api/overtime/day-review", {"date": D1})
check("库管员不能提交汇总表", s == 403, str(s))
s, d = call(viewer, "POST", "/api/overtime/day-review", {"date": D1})
check("只读成员不能提交汇总表", s == 403, str(s))
s, d = call(cashier, "POST", "/api/overtime/day-review", {"date": "2027-07-01"})
check("无记录日期不能提交汇总", s == 400 and "暂无" in d.get("error", ""), str(d))
s, d = call(cashier, "POST", "/api/overtime/day-review", {"date": D1})
check("结算员提交 D1 汇总给管理员确认",
      s == 200 and d.get("review", {}).get("status") == "pending" and d["review"].get("submitted_by") == "cashier_v6", str(d)[:140])

s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
st_map = {x["date"]: x for x in d.get("days", [])}
check("提交后 D1 待管理员确认 / D2 仍待提交",
      st_map.get(D1, {}).get("status") == "pending" and st_map[D1].get("status_text") == "待管理员确认" and
      st_map.get(D2, {}).get("status") == "unsubmitted", str(st_map)[:140])
check("提交后记录带待管理员确认状态",
      all(x["day_status"] == "pending" for x in d.get("records", []) if x["work_date"] == D1))

s, d = call(keeper, "POST", f"/api/overtime/day-review/{D1}/approve", {"note": "x"})
check("库管员不能确认汇总", s == 403, str(s))
s, d = call(cashier, "POST", f"/api/overtime/day-review/{D1}/approve", {"note": "x"})
check("结算员不能确认汇总", s == 403, str(s))
s, d = call(viewer, "POST", f"/api/overtime/day-review/{D1}/reject", {"note": "x"})
check("只读成员不能驳回汇总", s == 403, str(s))

s, d = call(admin, "POST", f"/api/overtime/day-review/{D1}/reject", {"note": ""})
check("驳回汇总必须填原因", s == 400 and "驳回原因" in d.get("error", ""), str(d))
s, d = call(admin, "POST", f"/api/overtime/day-review/{D1}/reject", {"note": "李补贴值班时段有误"})
check("管理员驳回汇总", s == 200 and d.get("review", {}).get("status") == "rejected" and d["review"].get("note") == "李补贴值班时段有误", str(d)[:160])

s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("驳回后汇总日状态为已驳回", {x["date"]: x for x in d.get("days", [])}.get(D1, {}).get("status") == "rejected")

# 驳回后允许结算员修改记录，修改会重置当日提交状态
s, d = call(cashier, "PUT", "/api/overtime/batch/" + b1, {
    "work_date": D1, "type": "日加补贴", "start_time": "08:00", "end_time": "12:00",
    "persons": ["张补贴", "李补贴"], "note": "早班服务（已核对）",
})
check("驳回后可修改当日记录", s == 200 and d.get("tier") == 1, str(d)[:140])
s, d = call(cashier, "GET", "/api/overtime/day-summary?date=" + D1)
check("修改记录后当日汇总重置为待提交", d.get("summary", {}).get("review", {}).get("status") == "unsubmitted", str(d.get("summary", {}).get("review")))

s, d = call(cashier, "POST", "/api/overtime/day-review", {"date": D1})
check("结算员重新提交 D1 汇总", s == 200 and d.get("review", {}).get("status") == "pending", str(d)[:120])
s, d = call(admin, "POST", f"/api/overtime/day-review/{D1}/approve", {"note": "核对无误"})
rv = d.get("review", {})
check("管理员确认通过 D1 汇总",
      s == 200 and rv.get("status") == "approved" and rv.get("reviewed_by") == "admin" and rv.get("note") == "核对无误" and rv.get("reviewed_at"),
      str(d)[:160])
s, d = call(cashier, "GET", "/api/overtime/day-summary?date=" + D1)
check("确认后当日状态为已确认", d.get("summary", {}).get("review", {}).get("status_text") == "已确认", str(d.get("summary", {}).get("review")))

# 确认后当日锁定
s, d = call(cashier, "POST", "/api/overtime", {"work_date": D1, "type": "值班", "persons": ["王补贴"]})
check("已确认日不可新增补贴", s == 400 and ("已由管理员确认" in d.get("error", "") or "不能再修改" in d.get("error", "")), str(d))
s, d = call(cashier, "PUT", "/api/overtime/batch/" + b2, {"work_date": D1, "type": "值班", "persons": ["张补贴", "王补贴"]})
check("已确认日不可编辑批次", s == 400 and "已由管理员确认" in d.get("error", ""), str(d))
s, d = call(cashier, "DELETE", "/api/overtime/batch/" + b2)
check("已确认日不可删除批次", s == 400 and "已由管理员确认" in d.get("error", ""), str(d))
s, dr = call(cashier, "GET", "/api/overtime?month=" + MONTH)
d1_rec = next((x for x in dr.get("records", []) if x["work_date"] == D1), None)
s, d = call(cashier, "DELETE", "/api/overtime/" + str(d1_rec["id"]))
check("已确认日不可删除单条记录", s == 400 and "已由管理员确认" in d.get("error", ""), str(d))
s, d = call(cashier, "POST", "/api/overtime/day-review", {"date": D1})
check("已确认日不可重复提交", s == 400 and "已由管理员确认" in d.get("error", ""), str(d))
s, d = call(admin, "POST", f"/api/overtime/day-review/{D1}/approve", {"note": "again"})
check("已确认日不可重复确认", s == 400 and "已确认" in d.get("error", ""), str(d))

s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
sm2 = d.get("summary", {})
check("月汇总：已确认 30 / 待确认 60", sm2.get("approved_amount") == 30 and sm2.get("pending_amount") == 60, str(sm2)[:140])

# 管理员撤销确认后可再修改（更正通道）
s, d = call(cashier, "POST", f"/api/overtime/day-review/{D1}/reopen", {})
check("结算员不能撤销确认", s == 403, str(s))
s, d = call(admin, "POST", f"/api/overtime/day-review/{D1}/reopen", {})
check("管理员撤销确认", s == 200 and d.get("review", {}).get("status") == "unsubmitted", str(d)[:140])
s, d = call(admin, "POST", f"/api/overtime/day-review/{D1}/reopen", {})
check("未确认日期不可撤销", s == 400, str(d))
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("撤销确认后已确认金额归零", d.get("summary", {}).get("approved_amount") == 0 and d.get("summary", {}).get("pending_amount") == 90, str(d.get("summary"))[:140])
s, d = call(cashier, "PUT", "/api/overtime/batch/" + b2, {"work_date": D1, "type": "值班", "persons": ["张补贴", "王补贴"], "note": "补充值班"})
check("撤销确认后可编辑当日记录", s == 200 and len(d.get("records", [])) == 2, str(d)[:120])
s, d = call(cashier, "DELETE", "/api/overtime/batch/" + b2)
check("撤销确认后可删除批次", s == 200 and d.get("deleted") == 2, str(d))

# 编辑未确认日记录会重置提交状态
s, d = call(cashier, "POST", "/api/overtime/day-review", {"date": D2})
check("提交 D2 汇总", s == 200 and d.get("review", {}).get("status") == "pending", str(d)[:120])
s, d = call(cashier, "PUT", "/api/overtime/batch/" + b3, {
    "work_date": D2, "type": "日加补贴", "start_time": "06:00", "end_time": "09:00",
    "persons": ["张补贴", "李补贴", "王补贴"], "note": "接待早班（改）",
})
check("待确认日仍可修改记录", s == 200, str(d)[:120])
s, d = call(cashier, "GET", "/api/overtime/day-summary?date=" + D2)
check("修改后 D2 提交状态重置为待提交", d.get("summary", {}).get("review", {}).get("status") == "unsubmitted", str(d.get("summary", {}).get("review")))

# ---------- 6. 餐饮结算单 日 / 周 / 月 汇总 ----------
RD1, RD2 = "2027-05-12", "2027-05-13"   # 周三 / 周四，同一周 2027-05-10 ~ 2027-05-16


def rep(op, period, date):
    s, d = call(op, "GET", "/api/reports/settlements?period=%s&date=%s" % (period, date))
    return s, d.get("report", {}) if isinstance(d, dict) else {}


_, b_day1 = rep(cashier, "day", RD1)
_, b_day2 = rep(cashier, "day", RD2)
_, b_week = rep(cashier, "week", RD1)
_, b_month = rep(cashier, "month", RD1)
_, b_month2 = rep(cashier, "month", "2027-06-15")

s, d = call(admin, "POST", "/api/items", {
    "name": "验证V6酒", "category": "酒水", "spec": "500ml", "unit": "瓶", "quantity": 20,
    "purchase_price": 50, "sale_price": 100, "low_stock_threshold": 2,
})
item_id = d["item"]["id"]
check("建立 V6 测试库存", s == 200 and bool(item_id))

# 单据 A：RD1，出库 4 瓶，退 1，实用 3 → 酒水 300；餐标 50×4=200；其他 20；合计 520
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": RD1, "room_name": "北戴河", "meal_unit": "验证V6单位", "note": "验证V6-A",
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
s, d = call(admin, "POST", "/api/temp-orders/%d/review" % a_id, {"action": "approve", "note": "A审核通过"})
check("单据 A 管理员审核通过转待扣库", s == 200 and d["order"]["status"] == "approved", str(d)[:120])
s, d = call(keeper, "POST", "/api/temp-orders/%d/deduct" % a_id, {"note": "A扣库"})
check("单据 A 库管员扣库完成", s == 200 and d["order"]["status"] == "settled", str(d)[:120])

# 单据 B：RD2，出库 2 瓶，不退，实用 2 → 酒水 200；餐标 50×2=100；合计 300
s, d = call(keeper, "POST", "/api/temp-orders", {
    "bill_date": RD2, "room_name": "山海关", "meal_unit": "验证V6单位二", "note": "验证V6-B",
    "signature": PNG, "items": [{"item_id": item_id, "out_qty": 2}],
})
b_id = d["order"]["id"]
s, b_items = call(cashier, "GET", "/api/temp-orders/%d" % b_id)
b_item_row = b_items["order"]["items"][0]["id"]
s, d = call(cashier, "POST", "/api/temp-orders/%d/settlement" % b_id, {
    "returns": [{"id": b_item_row, "return_qty": 0}], "meal_standard": 50, "headcount": 2, "billing_type": "现金",
})
ob = d.get("order", {})
check("单据 B 提交结算（现金）", s == 200 and ob.get("total_fee") == 300 and ob.get("billing_type") == "现金", str(d)[:160])
s, d = call(admin, "POST", "/api/temp-orders/%d/review" % b_id, {"action": "approve", "note": "B审核通过"})
check("单据 B 管理员审核通过转待扣库", s == 200 and d["order"]["status"] == "approved", str(d)[:120])
s, d = call(keeper, "POST", "/api/temp-orders/%d/deduct" % b_id, {"note": "B扣库"})
check("单据 B 库管员扣库完成", s == 200 and d["order"]["status"] == "settled", str(d)[:120])

# 日汇总 D1
s, rp = rep(cashier, "day", RD1)
s1 = rp.get("summary", {})
check("结算员可看日汇总", s == 200 and rp.get("period") == "day" and rp.get("start_date") == RD1 and rp.get("end_date") == RD1)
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
s, rp2 = rep(cashier, "day", RD2)
s2 = rp2.get("summary", {})
check("日汇总 D2：已完成单 +1、总费用 +300",
      s2.get("completed_count", 0) - b_day2.get("summary", {}).get("completed_count", 0) == 1 and
      round(s2.get("total_fee", 0) - b_day2.get("summary", {}).get("total_fee", 0), 2) == 300, str(s2))
check("日汇总按结算类型含现金",
      any(x["key"] == "现金" and x["total_fee"] >= 300 for x in rp2.get("by_billing_type", [])), str(rp2.get("by_billing_type")))

# 周汇总
s, rw = rep(cashier, "week", RD1)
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
      daily.get(RD1, {}).get("weekday") == "周三" and daily.get(RD1, {}).get("total_fee", 0) >= 520 and
      daily.get(RD2, {}).get("weekday") == "周四" and daily.get(RD2, {}).get("total_fee", 0) >= 300,
      str(daily.get(RD1)) + " | " + str(daily.get(RD2)))
s, rw2 = rep(cashier, "week", RD2)
check("周内任意日期锚点得到同一周", rw2.get("start_date") == "2027-05-10" and rw2.get("end_date") == "2027-05-16")

# 月汇总
s, rm = rep(cashier, "month", "2027-05-20")
sm_r = rm.get("summary", {})
check("月汇总范围为整月",
      s == 200 and rm.get("period") == "month" and rm.get("start_date") == "2027-05-01" and rm.get("end_date") == "2027-05-31" and
      rm.get("label") == "2027年5月", str(rm.get("label")))
check("月汇总：已完成单 +2、总费用 +820",
      sm_r.get("completed_count", 0) - b_month.get("summary", {}).get("completed_count", 0) == 2 and
      round(sm_r.get("total_fee", 0) - b_month.get("summary", {}).get("total_fee", 0), 2) == 820, str(sm_r)[:120])
s, rm2 = rep(cashier, "month", "2027-06-15")
sm2_r = rm2.get("summary", {})
check("月汇总不跨月（6 月不含 5 月单据）",
      round(sm2_r.get("total_fee", 0) - b_month2.get("summary", {}).get("total_fee", 0), 2) == 0 and
      sm2_r.get("completed_count", 0) - b_month2.get("summary", {}).get("completed_count", 0) == 0, str(sm2_r)[:120])

# 导出与权限
s, csv_text = call(cashier, "GET", "/api/reports/settlements/export?period=week&date=" + RD1)
check("周汇总导出 CSV 含单号与厅房",
      s == 200 and isinstance(csv_text, str) and oa.get("settle_no", "") in csv_text and ob.get("settle_no", "") in csv_text and
      "北戴河" in csv_text and "总费用" in csv_text, str(csv_text)[:80])
s, csv_day = call(admin, "GET", "/api/reports/settlements/export?period=day&date=" + RD1)
check("日汇总导出 CSV 仅含当日单据", s == 200 and oa.get("settle_no", "") in csv_day and ob.get("settle_no", "") not in csv_day)

s, rp = rep(keeper, "day", RD1)
check("库管员不能看结算汇总", s == 403, str(s))
s, rp = rep(viewer, "day", RD1)
check("只读成员不能看结算汇总", s == 403, str(s))
s, rp = rep(admin, "week", RD1)
check("管理员可看结算汇总", s == 200)
s, d = call(cashier, "GET", "/api/reports/settlements?period=year&date=" + RD1)
check("非法 period 被拒", s == 400, str(d))
s, d = call(cashier, "GET", "/api/reports/settlements?period=day&date=2027-13-01")
check("非法 date 被拒", s == 400, str(d))
s, d = call(cashier, "GET", "/api/reports/monthly?month=2027-05")
check("旧月报接口仍仅管理员可看（结算员 403）", s == 403, str(s))
s, d = call(keeper, "GET", "/api/reports/settlements/export?period=day&date=" + RD1)
check("库管员不能导出结算汇总", s == 403, str(s))

# ---------- 7. 清理 ----------
clean_ot()
s, d = call(cashier, "GET", "/api/overtime?month=" + MONTH)
check("补贴测试数据清理完成", len(d.get("records", [])) == 0 and len(d.get("days", [])) == 0, str(d.get("days"))[:100])
clean_persons()
s, d = call(cashier, "GET", "/api/overtime/persons")
check("人员名单清理完成", d.get("persons") == [])
s, r = call(admin, "GET", "/api/items")
for it in r.get("items", []):
    if it["name"].startswith("验证V6"):
        call(admin, "DELETE", "/api/items/" + str(it["id"]))
s, r = call(admin, "GET", "/api/users")
for u in r.get("users", []):
    if u["username"] in ("keeper_v6", "cashier_v6", "viewer_v6"):
        call(admin, "DELETE", "/api/users/" + str(u["id"]))
check("测试数据清理完成", True)

print("=== 通过 %d 项，失败 %d 项 ===" % (passed, failed))
sys.exit(1 if failed else 0)

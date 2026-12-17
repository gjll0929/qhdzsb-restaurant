# -*- coding: utf-8 -*-
"""为本地截图验收准备一组演示数据（仅本地开发库使用）。"""
import io, json, base64, struct, zlib, urllib.request, http.cookiejar
from datetime import date, timedelta

BASE = "http://127.0.0.1:5000"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
TODAY = date.today().strftime("%Y-%m-%d")


def make_png(rgb, size=64):
    """生成纯色小 PNG（兜底）。"""
    r, g, b = rgb
    raw = b"".join(b"\x00" + bytes([r, g, b]) * size for _ in range(size))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode()


def make_photo(rgb, kind="bottle"):
    """纯 Python 画一张演示用商品图（瓶子 / 餐具），仅本地演示。"""
    W = H = 256
    r, g, b = rgb
    dark = tuple(max(0, int(v * 0.5)) for v in (r, g, b))
    lite = tuple(min(255, int(v * 1.25)) for v in (r, g, b))
    cream = (250, 246, 235)

    def rr(x, y, x0, y0, x1, y1, rad):
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return False
        cx = min(max(x, x0 + rad), x1 - rad)
        cy = min(max(y, y0 + rad), y1 - rad)
        return (x - cx) ** 2 + (y - cy) ** 2 <= rad * rad

    raw = bytearray()
    for y in range(H):
        raw.append(0)
        t = y / (H - 1)
        bg = (int(249 - 12 * t), int(247 - 13 * t), int(241 - 15 * t))
        for x in range(W):
            c = bg
            if kind == "plate":
                d2 = (x - 128) ** 2 + (y - 128) ** 2
                if 58 ** 2 <= d2 <= 104 ** 2:
                    c = (255, 255, 255) if d2 < 98 ** 2 or (x + y) % 3 else (226, 228, 232)
                elif 30 ** 2 <= d2 <= 58 ** 2:
                    c = (r, g, b) if not (x < 110 and y < 110) else lite
                elif d2 < 30 ** 2:
                    c = (255, 255, 255)
            else:
                if 14 <= y <= 32 and 100 <= x <= 156:
                    c = dark
                elif 32 <= y <= 86 and 108 <= x <= 148:
                    c = lite if 112 <= x <= 120 else (r, g, b)
                elif rr(x, y, 76, 78, 180, 238, 20):
                    c = (r, g, b)
                    if 84 <= x <= 94:
                        c = lite
                    if 100 <= y <= 190 and 92 <= x <= 164:
                        c = cream
                        if 106 <= y <= 116 and 100 <= x <= 156:
                            c = dark
                        elif 132 <= y <= 137 and 106 <= x <= 150:
                            c = (175, 165, 145)
                        elif 150 <= y <= 155 and 112 <= x <= 144:
                            c = (175, 165, 145)
            raw.extend(bytes(c))
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode()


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
for rec in call("GET", "/api/overtime?month=" + date.today().strftime("%Y-%m"))["records"]:
    call("DELETE", f"/api/overtime/{rec['id']}")

call("POST", "/api/users", {"username": "keeper_demo", "password": "keeper123", "role": "keeper"})
call("POST", "/api/users", {"username": "cashier_demo", "password": "cashier123", "role": "cashier"})

items = {}
rows = [
    ("演示-飞天茅台", "酒水", "500ml", "瓶", 24, 1500, 2499, (168, 112, 58), (date.today() - timedelta(days=200)).strftime("%Y-%m-%d"), 3650, 180),
    ("演示-国窖1573", "酒水", "500ml", "瓶", 18, 700, 1099, (190, 40, 40), (date.today() - timedelta(days=140)).strftime("%Y-%m-%d"), 1825, 120),
    ("演示-青岛啤酒", "酒水", "330ml", "箱", 40, 40, 60, (40, 120, 190), (date.today() - timedelta(days=350)).strftime("%Y-%m-%d"), 360, 60),
    ("演示-农夫山泉", "水饮", "550ml", "瓶", 60, 1, 3, (60, 160, 210), "", 0, 0),
    ("演示-软中华", "烟", "条", "条", 10, 55, 70, (200, 50, 50), "", 0, 0),
    ("演示-张裕干红", "红酒", "750ml", "瓶", 12, 120, 268, (110, 24, 44), (date.today() - timedelta(days=700)).strftime("%Y-%m-%d"), 365, 30),
    ("演示-A4打印纸", "办公", "70g/箱", "箱", 8, 95, 130, (230, 230, 235), "", 0, 0),
]
for name, cat, spec, unit, qty, pp, sp, color, prod, shelf, warn in rows:
    r = call("POST", "/api/items", {
        "name": name, "category": cat, "spec": spec, "unit": unit, "quantity": qty,
        "purchase_price": pp, "sale_price": sp, "low_stock_threshold": 5,
        "photo": make_photo(color, "bottle"), "production_date": prod, "shelf_days": shelf, "warn_days": warn,
        "location": "A柜",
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

# 5) 本周另一天已完成（用于周汇总演示）
WEEK_START = (date.today() - timedelta(days=date.today().weekday())).strftime("%Y-%m-%d")
o5 = call("POST", "/api/temp-orders", {
    "bill_date": WEEK_START, "room_name": "青龙", "meal_unit": "市财政局", "note": "演示-已完成(周内)",
    "signature": PNG,
    "items": [{"item_id": items["演示-飞天茅台"], "out_qty": 2}],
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
submit(o5["id"], {0: 1}, 100, 8, [{"name": "服务费", "amount": 50}], "挂账")

# 库管员：驳回 3、通过 4
call("POST", "/api/login", {"username": "keeper_demo", "password": "keeper123"})
call("POST", f"/api/temp-orders/{o3['id']}/review", {"action": "reject", "note": "软中华退回数量与实物不符，请核对"})
call("POST", f"/api/temp-orders/{o4['id']}/review", {"action": "approve", "note": "实物核对无误"})
call("POST", f"/api/temp-orders/{o5['id']}/review", {"action": "approve", "note": "实物核对无误"})

# 餐具演示数据（结算员）
call("POST", "/api/login", {"username": "cashier_demo", "password": "cashier123"})

# 加班演示数据（结算员，当月）
for person, d_off, otype, hrs, rate, note in [
    ("王师傅", 0, "工作日", 2, 35, "接待晚宴加班"),
    ("李师傅", 0, "工作日", 1.5, 30, "后厨保障"),
    ("王师傅", 1, "休息日", 4, 35, "周末宴会保障"),
    ("张师傅", 2, "法定节假日", 3, 30, "节日值班"),
]:
    call("POST", "/api/overtime", {
        "person_name": person, "work_date": (date.today() - timedelta(days=d_off)).strftime("%Y-%m-%d"),
        "ot_type": otype, "hours": hrs, "base_rate": rate, "note": note,
    })
tw = {}
for name, cat, spec, unit, qty, loc, thr, color in [
    ("演示-骨碟", "瓷器", "10寸", "个", 86, "餐具柜A", 40, (235, 235, 240)),
    ("演示-红酒杯", "玻璃", "350ml", "个", 32, "餐具柜B", 40, (170, 200, 230)),
    ("演示-汤碗", "瓷器", "8寸", "个", 54, "餐具柜A", 30, (220, 225, 210)),
    ("演示-筷子", "木竹", "25cm", "双", 120, "消毒柜", 60, (180, 140, 90)),
]:
    r = call("POST", "/api/tableware", {
        "name": name, "category": cat, "spec": spec, "unit": unit, "quantity": qty,
        "location": loc, "low_stock_threshold": thr, "photo": make_photo(color, "plate"),
    })
    tw[name] = r["item"]["id"]
call("POST", f"/api/tableware/{tw['演示-红酒杯']}/stock", {"type": "in", "quantity": 12, "note": "新购补货"})
call("POST", f"/api/tableware/{tw['演示-骨碟']}/stock", {"type": "out", "quantity": 8, "note": "1号厅领用"})

# 餐具盘点（进行中草稿）
st_tw = call("POST", "/api/stocktakes", {"kind": "tableware", "scope": "all", "note": "月末餐具盘点"})["stocktake"]
call("PUT", f"/api/stocktakes/{st_tw['id']}", {"items": [{"id": st_tw["items"][0]["id"], "actual_qty": 80}]})

# 酒水盘点：已完成一张 + 进行中一张（管理员）
call("POST", "/api/login", {"username": "admin", "password": "admin123"})
for st in call("GET", "/api/stocktakes?kind=liquor")["stocktakes"]:
    if st["status"] == "draft":
        call("DELETE", f"/api/stocktakes/{st['id']}")
st_done = call("POST", "/api/stocktakes", {"kind": "liquor", "scope": "category", "category": "酒水", "note": "月中酒水盘点"})["stocktake"]
done_items = []
for it in st_done["items"]:
    if it["item_name"] == "演示-飞天茅台":
        done_items.append({"id": it["id"], "actual_qty": int(it["book_qty"]) - 1})
    elif it["item_name"] == "演示-青岛啤酒":
        done_items.append({"id": it["id"], "actual_qty": int(it["book_qty"]) + 2})
call("POST", f"/api/stocktakes/{st_done['id']}/confirm", {"items": done_items, "note": "实物盘点完成"})
st_draft = call("POST", "/api/stocktakes", {"kind": "liquor", "scope": "all", "note": "月末全量盘点"})["stocktake"]
call("PUT", f"/api/stocktakes/{st_draft['id']}", {
    "items": [{"id": st_draft["items"][0]["id"], "actual_qty": int(st_draft["items"][0]["book_qty"]) + 1}]
})
print("demo data ready", o1["id"], o2["id"], o3["id"], o4["id"], "st:", st_done["id"], st_draft["id"], st_tw["id"])

# -*- coding: utf-8 -*-
"""本地接口冒烟测试：登录、增删改、出入库、统计、权限。"""
import json
import urllib.request
import urllib.error
import http.cookiejar

BASE = "http://127.0.0.1:5000"

def make_client():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener

def call(opener, method, path, data=None):
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        resp = opener.open(req, timeout=10)
        return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))

def check(label, cond, extra=""):
    print(("  OK  " if cond else " FAIL ") + label + (" | " + extra if extra else ""))
    if not cond:
        raise AssertionError(label)

admin = make_client()
viewer = make_client()

# 1. 未登录访问库存
s, d = call(admin, "GET", "/api/items")
check("未登录访问被拒绝", s == 401, f"status={s}")

# 2. 错误密码
s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "wrong"})
check("错误密码被拒绝", s == 401 and not d["ok"])

# 3. 管理员登录
s, d = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录成功", s == 200 and d["ok"] and d["user"]["role"] == "admin")

# 4. 新增酒水
s, d = call(admin, "POST", "/api/items", {
    "name": "测试-飞天茅台", "category": "白酒", "spec": "500ml", "unit": "瓶",
    "quantity": 10, "purchase_price": 1500, "sale_price": 2499,
    "location": "A柜第2层", "low_stock_threshold": 5
})
check("新增酒水", s == 200 and d["ok"])
item_id = d["item"]["id"]

# 5. 再新增一个低库存项
s, d = call(admin, "POST", "/api/items", {
    "name": "测试-青岛啤酒", "category": "啤酒", "spec": "330ml", "unit": "箱",
    "quantity": 3, "purchase_price": 40, "sale_price": 60, "low_stock_threshold": 5
})
check("新增低库存酒水", s == 200 and d["ok"])
beer_id = d["item"]["id"]
check("低库存标记生效", d["item"]["low"] is True)

# 6. 列表
s, d = call(admin, "GET", "/api/items")
check("库存列表返回", s == 200 and len(d["items"]) >= 2)
first_is_low = d["items"][0]["low"]
check("低库存项排在前面", first_is_low is True)

# 7. 入库
s, d = call(admin, "POST", f"/api/items/{item_id}/stock", {"type": "in", "quantity": 5, "note": "供应商送货"})
check("入库成功", s == 200 and d["item"]["quantity"] == 15, f"qty={d['item']['quantity']}")

# 8. 出库接口已关闭，必须走出库单
s, d = call(admin, "POST", f"/api/items/{item_id}/stock", {"type": "out", "quantity": 3})
check("库存出库接口已禁用", s == 400 and not d["ok"], f"status={s}")

# 9. 超量出库（同样被禁用）
s, d = call(admin, "POST", f"/api/items/{beer_id}/stock", {"type": "out", "quantity": 999})
check("库存出库一律被拒绝", s == 400 and not d["ok"])

# 10. 统计
s, d = call(admin, "GET", "/api/stats")
st = d["stats"]
check("统计-种类数", st["total_sku"] >= 2)
check("统计-低库存数", st["low_count"] >= 1, f"low={st['low_count']}")
check("统计-货值计算", st["stock_value"] > 0, f"value={st['stock_value']}")

# 11. 出入库记录
s, d = call(admin, "GET", "/api/transactions")
check("出入库记录有数据", len(d["transactions"]) >= 1, f"count={len(d['transactions'])}")

# 12. 编辑
s, d = call(admin, "PUT", f"/api/items/{item_id}", {"sale_price": 2599, "location": "B柜"})
check("编辑成功", s == 200 and d["item"]["sale_price"] == 2599 and d["item"]["location"] == "B柜")

# 13. 创建只读成员（每次先清理旧测试账号）
s, d = call(admin, "GET", "/api/users")
for u in d.get("users", []):
    if u["username"] == "viewer1":
        call(admin, "DELETE", f"/api/users/{u['id']}")
s, d = call(admin, "POST", "/api/users", {"username": "viewer1", "password": "viewer123", "role": "viewer"})
check("创建只读成员", s == 200 and d["ok"])
# 若已存在则忽略

# 14. 只读成员登录
s, d = call(viewer, "POST", "/api/login", {"username": "viewer1", "password": "viewer123"})
check("只读成员登录成功", s == 200 and d["user"]["role"] == "viewer")

# 15. 只读成员可读
s, d = call(viewer, "GET", "/api/items")
check("只读成员可查看库存", s == 200)

# 16. 只读成员不可新增
s, d = call(viewer, "POST", "/api/items", {"name": "越权新增"})
check("只读成员新增被拒绝", s == 403, f"status={s}")

# 17. 只读成员不可出入库
s, d = call(viewer, "POST", f"/api/items/{item_id}/stock", {"type": "in", "quantity": 1})
check("只读成员出入库被拒绝", s == 403, f"status={s}")

# 18. 只读成员不可删用户
s, d = call(viewer, "GET", "/api/users")
check("只读成员不可查看用户列表", s == 403)

# 19. 删除测试项（清理）
call(admin, "DELETE", f"/api/items/{item_id}")
call(admin, "DELETE", f"/api/items/{beer_id}")
s, d = call(admin, "GET", "/api/items")
check("清理测试数据", all("测试-" not in i["name"] for i in d["items"]))

print("\n=== 全部测试通过 ===")

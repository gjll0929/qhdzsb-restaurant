# -*- coding: utf-8 -*-
"""V8 安全加固回归：反代真实 IP（ProxyFix）、登录失败限速锁定、成功登录清零、安全响应头。
用法: python test_v8.py [BASE_URL]
说明：限速用例只使用伪造的 X-Forwarded-For 测试 IP，不会锁定真实管理员。
"""
import sys, json, urllib.request, urllib.error, http.cookiejar

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
passed = failed = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("OK   " + name + ((" | " + extra) if extra else ""))
    else:
        failed += 1
        print("FAIL " + name + ((" | " + extra) if extra else ""))


def call(method, path, data=None, headers=None):
    body = json.dumps(data).encode() if data is not None else None
    h = {"Content-Type": "application/json"} if data is not None else {}
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=15)
        raw = r.read()
        try:
            return r.status, json.loads(raw.decode()), dict(r.headers)
        except Exception:
            return r.status, raw, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode()), dict(e.headers)
        except Exception:
            return e.code, raw, dict(e.headers)


# 1) 安全响应头
s, d, h = call("GET", "/login")
check("登录页可访问", s == 200)
low = {k.lower(): v for k, v in h.items()}
check("X-Content-Type-Options: nosniff", low.get("x-content-type-options") == "nosniff")
check("X-Frame-Options: SAMEORIGIN", low.get("x-frame-options") == "SAMEORIGIN")
check("Referrer-Policy: same-origin", low.get("referrer-policy") == "same-origin")

# 2) 同一 IP+账号 连续失败 8 次后被锁定（第 8 次直接 429）
ip1 = {"X-Forwarded-For": "203.0.113.10"}
statuses = []
for i in range(8):
    s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "wrong-%d" % i}, ip1)
    statuses.append(s)
check("前 7 次失败返回 401", statuses[:7] == [401] * 7, str(statuses))
check("第 8 次失败触发锁定 429", statuses[7] == 429 and "过多" in d.get("error", ""), str(statuses))

# 3) 锁定期间即使密码正确也拒绝，且提示剩余时间
s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "admin123"}, ip1)
check("锁定期间正确密码也拒绝", s == 429 and "分钟后再试" in d.get("error", ""), "%s %s" % (s, d))

# 4) 其他 IP 不受影响（真实 IP 从 X-Forwarded-For 取到）
ip2 = {"X-Forwarded-For": "203.0.113.20"}
s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "admin123"}, ip2)
check("其他 IP 正常登录不受影响", s == 200 and d.get("ok"))

# 5) 同 IP 换账号撞库：累计 30 次失败后整 IP 锁定
ip3 = {"X-Forwarded-For": "203.0.113.30"}
last = None
for i in range(30):
    s, d, _ = call("POST", "/api/login", {"username": "nobody_%d" % i, "password": "x"}, ip3)
    last = s
check("同 IP 换账号累计 30 次失败后整 IP 锁定", last == 429, str(last))
s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "admin123"}, ip3)
check("整 IP 锁定后正确账号也被拒", s == 429, "%s %s" % (s, d))

# 6) 成功登录会清零该账号的失败计数
ip4 = {"X-Forwarded-For": "203.0.113.40"}
for i in range(7):
    call("POST", "/api/login", {"username": "admin", "password": "bad"}, ip4)
s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "admin123"}, ip4)
check("7 次失败后正确密码仍可登录", s == 200)
for i in range(7):
    s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "bad"}, ip4)
check("清零后再失败 7 次仍未锁定（计数已重置）", s == 401, str(s))
s, d, _ = call("POST", "/api/login", {"username": "admin", "password": "admin123"}, ip4)
check("再次正确登录成功", s == 200)

# 7) 代理协议：经反代传 X-Forwarded-Proto: https 时，request.is_secure 正确（登录后首页可开）
s, d, _ = call("GET", "/login", headers={"X-Forwarded-Proto": "https"})
check("X-Forwarded-Proto 不影响页面访问", s == 200)

print("\n===== V8 结果: %d 通过, %d 失败 =====" % (passed, failed))
sys.exit(1 if failed else 0)

# -*- coding: utf-8 -*-
"""v1.0.5 回归：应用内软件更新（服务端 APK 托管 / 版本检查 / 下载）与设置页更新入口。
用法: python test_v105.py [BASE_URL]
"""
import sys, os, json, hashlib, tempfile, urllib.request, urllib.error, http.cookiejar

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


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(op, method, path, data=None, ua=None):
    body = json.dumps(data).encode() if data is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if ua:
        headers["User-Agent"] = ua
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        r = op.open(req, timeout=25)
        raw = r.read()
        ct = r.headers.get("Content-Type", "")
        try:
            return r.status, (json.loads(raw.decode()) if "json" in ct else raw.decode("utf-8", "ignore")), r.headers
        except Exception:
            return r.status, raw, r.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode()), e.headers
        except Exception:
            return e.code, raw, e.headers


root = os.path.dirname(os.path.abspath(__file__))
page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
js = open(os.path.join(root, "static", "app.js"), encoding="utf-8").read()
css = open(os.path.join(root, "static", "app.css"), encoding="utf-8").read()
rel_dir = os.path.join(root, "data", "releases")

# ---------- 1. 页面 / 前端结构 ----------
check("设置页含软件更新区块", 'id="appUpdateSection"' in page and 'id="updateCard"' in page
      and 'id="updateProgress"' in page and 'id="updateActions"' in page)
check("软件更新区块位于设置页顶部", page.find('id="appUpdateSection"') < page.find('id="userSection"'))
check("前端含版本检查与渲染函数", "function loadAppUpdate" in js and "function renderAppUpdate" in js
      and "if (tab === 'settings') loadAppUpdate();" in js)
check("前端含原生更新桥调用与进度回调", "QinShiBanApp.downloadAndInstall" in js
      and "window.QinShiBanUpdate" in js and "onProgress" in js and "onReady" in js and "onError" in js)
check("样式含更新卡片与进度条", ".update-card" in css and ".up-badge.new" in css and ".update-bar" in css)

# ---------- 2. 发布目录 ----------
meta_path = os.path.join(rel_dir, "version.json")
meta = json.load(open(meta_path, encoding="utf-8"))
apk_path = os.path.join(rel_dir, meta["file"])
check("发布目录含 version.json 与 APK", os.path.isfile(meta_path) and os.path.isfile(apk_path))
apk_bytes = open(apk_path, "rb").read()
check("APK 为有效 zip 包且大于 10KB", apk_bytes[:4] == b"PK\x03\x04" and len(apk_bytes) > 10000)
check("version.json 版本与包名一致", meta["version"] == "1.0.3" and meta["code"] == 4)

# ---------- 3. 接口鉴权 ----------
anon = client()
s, d, _ = call(anon, "GET", "/api/app/version")
check("未登录检查版本返回 401", s == 401 and d.get("ok") is False)
s, d, _ = call(anon, "GET", "/api/app/download")
check("未登录下载 APK 返回 401", s == 401)

admin = client()
s, d, _ = call(admin, "POST", "/api/login", {"username": "admin", "password": "admin123"})
check("管理员登录", s == 200 and d.get("ok"))

# ---------- 4. 版本检查（不同 UA） ----------
s, d, _ = call(admin, "GET", "/api/app/version", ua="Mozilla/5.0 (Windows NT 10.0) Chrome/120")
check("浏览器访问：has_update=true、返回安装包", s == 200 and d.get("has_update") is True
      and d.get("client_is_app") is False and d.get("latest_version") == "1.0.3", str(d)[:160])
rel = d.get("release") or {}
check("版本清单字段齐全且校验值正确", rel.get("download_url") == "/api/app/download"
      and rel.get("size") == len(apk_bytes) and rel.get("sha256") == hashlib.sha256(apk_bytes).hexdigest()
      and bool(rel.get("notes")) and rel.get("file_name") == "qinshiban-v1.0.3.apk")

s, d, _ = call(admin, "GET", "/api/app/version", ua="Mozilla/5.0 (Linux; Android 13) Qinshiban/1.0.2")
check("旧版 App 1.0.2：提示有更新", s == 200 and d.get("client_is_app") is True
      and d.get("client_version") == "1.0.2" and d.get("has_update") is True)
s, d, _ = call(admin, "GET", "/api/app/version?client_version=1.0.1", ua="Qinshiban/1.0.3")
check("查询参数 client_version 优先", s == 200 and d.get("client_version") == "1.0.1"
      and d.get("has_update") is True)
s, d, _ = call(admin, "GET", "/api/app/version", ua="Qinshiban/1.0.3")
check("最新版 App 1.0.3：无需更新", s == 200 and d.get("client_is_app") is True
      and d.get("has_update") is False)
s, d, _ = call(admin, "GET", "/api/app/version", ua="Qinshiban/1.0.4")
check("高于服务端版本：无需更新", s == 200 and d.get("has_update") is False)

# ---------- 5. APK 下载 ----------
req = urllib.request.Request(BASE + "/api/app/download")
r = admin.open(req, timeout=25)
downloaded = r.read()
hdr = r.headers
check("登录后可下载 APK", r.status == 200 and downloaded == apk_bytes,
      "status=%s len=%s" % (r.status, len(downloaded)))
check("下载响应为 APK 附件", "application/vnd.android.package-archive" in (hdr.get("Content-Type") or "")
      and "attachment" in (hdr.get("Content-Disposition") or "") and "1.0.3" in (hdr.get("Content-Disposition") or ""),
      str(hdr.get("Content-Disposition")))

# ---------- 6. 发布目录降级容错 ----------
import app as server_app
old_dir = server_app.RELEASE_DIR
old_cache = dict(server_app._RELEASE_CACHE)
try:
    with tempfile.TemporaryDirectory() as tmp:
        server_app.RELEASE_DIR = tmp
        server_app._RELEASE_CACHE = {"key": None, "info": None}
        tc = server_app.app.test_client()
        tc.post("/api/login", json={"username": "admin", "password": "admin123"})
        check("无 APK 时清单为空", server_app._current_release() is None)
        r = tc.get("/api/app/version")
        d = r.get_json()
        check("无 APK 时版本接口正常降级", r.status_code == 200 and d.get("has_update") is False and d.get("release") is None)
        r = tc.get("/api/app/download")
        check("无 APK 时下载返回 404", r.status_code == 404 and "暂未发布" in str(r.get_json().get("error", "")))
        # 仅放 APK、不放 version.json：按文件名自动识别最大版本
        open(os.path.join(tmp, "qinshiban-v1.0.2.apk"), "wb").write(b"PK\x03\x04" + b"x" * 20000)
        open(os.path.join(tmp, "qinshiban-v1.0.9.apk"), "wb").write(b"PK\x03\x04" + b"y" * 20000)
        r = server_app._current_release()
        check("无 version.json 时按文件名取最大版本", r is not None and r["version"] == "1.0.9"
              and r["file_name"] == "qinshiban-v1.0.9.apk", str(r)[:140])
        # version.json 指向不存在文件时回退
        open(os.path.join(tmp, "version.json"), "w", encoding="utf-8").write(
            json.dumps({"version": "2.0.0", "file": "not-exist.apk"}))
        r = server_app._current_release()
        check("version.json 指向缺失文件时回退到文件名识别", r is not None and r["version"] == "1.0.9")
        # 损坏的 version.json 不致命
        open(os.path.join(tmp, "version.json"), "w", encoding="utf-8").write("{bad json")
        r = server_app._current_release()
        check("损坏 version.json 不导致异常", r is not None and r["version"] == "1.0.9")
finally:
    server_app.RELEASE_DIR = old_dir
    server_app._RELEASE_CACHE = old_cache

print("\n通过 %d 项，失败 %d 项" % (passed, failed))
sys.exit(1 if failed else 0)

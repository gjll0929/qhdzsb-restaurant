# -*- coding: utf-8 -*-
"""生成静态演示快照（内联 CSS/JS + mock 接口数据），仅用于本地截图验收 UI。"""
import os, re, json, urllib.request, http.cookiejar

BASE = "http://127.0.0.1:5000"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(m, p, d=None):
    b = json.dumps(d).encode() if d is not None else None
    h = {"Content-Type": "application/json"} if d is not None else {}
    r = op.open(urllib.request.Request(BASE + p, data=b, headers=h, method=m), timeout=15)
    return r.read()


call("POST", "/api/login", {"username": "admin", "password": "admin123"})
page = call("GET", "/").decode("utf-8")
items_payload = json.loads(call("GET", "/api/items"))
orders_payload = json.loads(call("GET", "/api/temp-orders?status=all"))
tx_payload = json.loads(call("GET", "/api/transactions"))
users_payload = json.loads(call("GET", "/api/users"))

css = open(os.path.join(ROOT, "static", "style.css"), encoding="utf-8").read() + "\n" + \
      open(os.path.join(ROOT, "static", "app.css"), encoding="utf-8").read()
js = open(os.path.join(ROOT, "static", "app.js"), encoding="utf-8").read()

mock = """
<script>
(function(){
  var DB = { items: %s, orders: %s, tx: %s, users: %s };
  window.fetch = function (url, opts) {
    var body = { ok: true };
    if (/\\/api\\/temp-orders\\/\\d+$/.test(url)) {
      var oid = parseInt(url.split('/').pop(), 10);
      body = { ok: true, order: (DB.orders.orders || []).filter(function(o){ return o.id === oid; })[0] };
    }
    else if (url.indexOf('/api/items') === 0) body = DB.items;
    else if (url.indexOf('/api/temp-orders') === 0) body = DB.orders;
    else if (url.indexOf('/api/transactions') === 0) body = DB.tx;
    else if (url.indexOf('/api/users') === 0) body = DB.users;
    return Promise.resolve({ ok: true, json: function(){ return Promise.resolve(body); } });
  };
})();
</script>
""" % (json.dumps(items_payload, ensure_ascii=False), json.dumps(orders_payload, ensure_ascii=False),
       json.dumps(tx_payload, ensure_ascii=False), json.dumps(users_payload, ensure_ascii=False))

page = re.sub(r'<link rel="stylesheet"[^>]*>\s*', '', page)
page = page.replace("</head>", "<style>" + css + "</style>\n</head>")
page = re.sub(r'<script src="/static/app\.js[^"]*"></script>', lambda m: mock + "\n<script>\n" + js + "\n</script>", page)

outdir = os.path.join(ROOT, "preview")
os.makedirs(outdir, exist_ok=True)

def write(name, extra=""):
    html = page.replace("</body>", extra + "</body>") if extra else page
    open(os.path.join(outdir, name), "w", encoding="utf-8").write(html)

write("demo_stock.html")
write("demo_orders.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();},300);</script>')
write("demo_neworder.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){document.getElementById("newOrderBtn").click();setTimeout(function(){document.getElementById("oe_addRow").click();},200);},250);},300);</script>')
write("demo_settings.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="settings"]\').click();},300);</script>')
write("demo_detail.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){var c=document.querySelectorAll(".order-card");if(c.length){c[0].click();}},450);},300);</script>')
print("demo html written")

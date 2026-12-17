# -*- coding: utf-8 -*-
"""生成静态演示快照（内联 CSS/JS + mock 接口数据），仅用于本地截图验收 UI。"""
import os, re, json, base64, urllib.request, http.cookiejar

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
meta_payload = json.loads(call("GET", "/api/temp-orders/meta"))
report_payload = json.loads(call("GET", "/api/reports/monthly"))
st_liquor = json.loads(call("GET", "/api/stocktakes?kind=liquor"))
st_tableware = json.loads(call("GET", "/api/stocktakes?kind=tableware"))
tw_payload = json.loads(call("GET", "/api/tableware"))
twlogs_payload = json.loads(call("GET", "/api/tableware/logs"))
st_payload = {"liquor": st_liquor.get("stocktakes", []), "tableware": st_tableware.get("stocktakes", [])}
ot_payload = json.loads(call("GET", "/api/overtime"))
from datetime import date as _date
_today = _date.today().strftime("%Y-%m-%d")
report_periods = {}
for _p in ("day", "week", "month"):
    report_periods[_p] = json.loads(call("GET", "/api/reports/settlements?period=%s&date=%s" % (_p, _today)))


def inline_photos(obj):
    """把 /uploads/ 图片转成 dataURL，方便 file:// 静态快照显示缩略图。"""
    if isinstance(obj, dict):
        return {k: inline_photos(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [inline_photos(v) for v in obj]
    if isinstance(obj, str) and obj.startswith("/uploads/"):
        try:
            raw = call("GET", obj)
            ext = "png" if obj.lower().endswith(".png") else "jpeg"
            return "data:image/" + ext + ";base64," + base64.b64encode(raw).decode()
        except Exception:
            return obj
    return obj


items_payload = inline_photos(items_payload)
tw_payload = inline_photos(tw_payload)
orders_payload = inline_photos(orders_payload)
st_payload = inline_photos(st_payload)

css = open(os.path.join(ROOT, "static", "style.css"), encoding="utf-8").read() + "\n" + \
      open(os.path.join(ROOT, "static", "app.css"), encoding="utf-8").read()
js = open(os.path.join(ROOT, "static", "app.js"), encoding="utf-8").read()

mock = """
<script>
(function(){
  var DB = { items: %s, orders: %s, tx: %s, users: %s, meta: %s, report: %s, stocktakes: %s, tableware: %s, twlogs: %s, ot: %s, reports: %s };
  function parseQuery(url) {
    var q = {};
    var i = url.indexOf('?');
    if (i < 0) return q;
    url.slice(i + 1).split('&').forEach(function (kv) {
      var p = kv.split('=');
      if (p[0]) q[decodeURIComponent(p[0])] = decodeURIComponent(p[1] || '');
    });
    return q;
  }
  window.fetch = function (url, opts) {
    var body = { ok: true };
    var q = parseQuery(url);
    if (/\\/api\\/temp-orders\\/meta/.test(url)) body = DB.meta;
    else if (url.indexOf('/api/reports/settlements') === 0) body = DB.reports[q.period || 'day'];
    else if (/\\/api\\/reports\\/monthly/.test(url)) body = DB.report;
    else if (url.indexOf('/api/overtime') === 0) body = DB.ot;
    else if (url.indexOf('/api/tableware/logs') === 0) body = DB.twlogs;
    else if (url.indexOf('/api/tableware') === 0) body = DB.tableware;
    else if (/\\/api\\/stocktakes\\/\\d+$/.test(url)) {
      var sid = parseInt(url.split('/').pop(), 10);
      var all = (DB.stocktakes.liquor || []).concat(DB.stocktakes.tableware || []);
      body = { ok: true, stocktake: all.filter(function(s){ return s.id === sid; })[0] };
    }
    else if (url.indexOf('/api/stocktakes?') === 0) {
      body = { ok: true, stocktakes: DB.stocktakes[q.kind || 'liquor'] || [] };
    }
    else if (/\\/api\\/temp-orders\\/\\d+$/.test(url)) {
      var oid = parseInt(url.split('/').pop(), 10);
      body = { ok: true, order: (DB.orders.orders || []).filter(function(o){ return o.id === oid; })[0] };
    }
    else if (url.indexOf('/api/items') === 0) body = DB.items;
    else if (url.indexOf('/api/temp-orders') === 0) {
      var list = (DB.orders.orders || []).filter(function (o) {
        if (q.status && q.status !== 'all' && o.status !== q.status) return false;
        if (q.date && o.bill_date !== q.date) return false;
        if (q.room && o.room_name !== q.room) return false;
        return true;
      });
      body = { ok: true, orders: list };
    }
    else if (url.indexOf('/api/transactions') === 0) body = DB.tx;
    else if (url.indexOf('/api/users') === 0) body = DB.users;
    return Promise.resolve({ ok: true, json: function(){ return Promise.resolve(body); } });
  };
})();
</script>
""" % (json.dumps(items_payload, ensure_ascii=False), json.dumps(orders_payload, ensure_ascii=False),
       json.dumps(tx_payload, ensure_ascii=False), json.dumps(users_payload, ensure_ascii=False),
       json.dumps(meta_payload, ensure_ascii=False), json.dumps(report_payload, ensure_ascii=False),
       json.dumps(st_payload, ensure_ascii=False), json.dumps(tw_payload, ensure_ascii=False),
       json.dumps(twlogs_payload, ensure_ascii=False),
       json.dumps(ot_payload, ensure_ascii=False), json.dumps(report_periods, ensure_ascii=False))

page = re.sub(r'<link rel="stylesheet"[^>]*>\s*', '', page)
page = page.replace("</head>", "<style>" + css + "</style>\n</head>")
page = re.sub(r'<script src="/static/app\.js[^"]*"></script>', lambda m: mock + "\n<script>\n" + js + "\n</script>", page)

# 结算员视角页面
cashier_page = page.replace("window.IS_ADMIN = true;", "window.IS_ADMIN = false;")
cashier_page = re.sub(r'window\.CURRENT_USER = \{[^}]*\};',
                      'window.CURRENT_USER = {"id": 99, "username": "cashier", "role": "cashier"};', cashier_page)

outdir = os.path.join(ROOT, "preview")
os.makedirs(outdir, exist_ok=True)


def write(name, extra="", src=None):
    html = (src or page).replace("</body>", extra + "</body>") if extra else (src or page)
    open(os.path.join(outdir, name), "w", encoding="utf-8").write(html)


write("demo_stock.html")
write("demo_orders.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();},300);</script>')
write("demo_neworder.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){document.getElementById("newOrderBtn").click();setTimeout(function(){document.getElementById("oe_addRow").click();},600);},600);},500);</script>')
write("demo_settings.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="settings"]\').click();},300);</script>')
write("demo_detail.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){var c=document.querySelectorAll(".order-card");if(c.length){c[0].click();}},800);},500);</script>')
# 审核页（待审核单据）
write("demo_review.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){document.querySelector(\'[data-ostatus="pending"]\').click();setTimeout(function(){var c=document.querySelectorAll(".order-card");if(c.length){c[0].click();setTimeout(function(){var b=document.getElementById("odReview");if(b)b.click();},500);}},700);},500);},500);</script>')
# 日/周/月汇总
write("demo_report.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){var b=document.getElementById("reportBtn");if(b)b.click();setTimeout(function(){var w=document.querySelector(\'#reportPeriodBar [data-period="week"]\');if(w)w.click();},350);},300);},300);</script>')
write("demo_report_day.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="orders"]\').click();setTimeout(function(){var b=document.getElementById("reportBtn");if(b)b.click();},300);},300);</script>')
# v6：加班计算页 / 加班登记弹窗（结算员）
write("demo_overtime.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="overtime"]\').click();},300);</script>', src=cashier_page)
write("demo_ot_modal.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="overtime"]\').click();setTimeout(function(){document.getElementById("otAddBtn").click();setTimeout(function(){document.getElementById("otQuickHours").querySelector(\'[data-othours="2"]\').click();},250);},350);},300);</script>', src=cashier_page)
# 结算员：单据列表 + 费用结算
write("demo_cashier.html", '<script>setTimeout(function(){},400);</script>', src=cashier_page)
write("demo_fee.html", '<script>setTimeout(function(){setTimeout(function(){var c=document.querySelectorAll(".order-card");if(c.length){c[0].click();setTimeout(function(){var b=document.getElementById("odSettle");if(b)b.click();},500);}},700);},600);</script>', src=cashier_page)
# v5：盘点列表 / 盘点详情 / 餐具页 / 餐具盘点（结算员）
write("demo_stocktake.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="stocktake"]\').click();},300);</script>')
write("demo_st_detail.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="stocktake"]\').click();setTimeout(function(){var c=document.querySelectorAll(".st-card");if(c.length){c[0].click();}},1000);},500);</script>')
write("demo_tableware.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="tableware"]\').click();},300);</script>')
write("demo_tw_stocktake.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="stocktake"]\').click();},300);</script>', src=cashier_page)
write("demo_stockin.html", '<script>setTimeout(function(){var cs=document.querySelectorAll(".item-card");for(var i=0;i<cs.length;i++){if(cs[i].querySelector(".item-name").textContent.indexOf("飞天茅台")>=0){cs[i].querySelector(".act-in").click();break;}}},900);</script>')
write("demo_tw_stockin.html", '<script>setTimeout(function(){document.querySelector(\'[data-tab="tableware"]\').click();setTimeout(function(){var cs=document.querySelectorAll("#twList .item-card");for(var i=0;i<cs.length;i++){if(cs[i].querySelector(".item-name").textContent.indexOf("骨碟")>=0){cs[i].querySelector(".act-in").click();break;}}},900);},500);</script>')
print("demo html written")

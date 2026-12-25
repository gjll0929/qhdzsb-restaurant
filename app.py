# -*- coding: utf-8 -*-
"""酒水库存系统 - Flask + SQLite 后端。

局域网内多人使用，管理员可编辑，普通成员只读。
"""
import os
import re
import io
import csv
import json
import gzip
import time
import uuid
import base64
import sqlite3
import secrets
import threading
from datetime import datetime, timedelta
from functools import wraps

from flask import (
    Flask, request, session, jsonify, Response,
    render_template, redirect, url_for, g, send_from_directory, send_file,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "stock.db")
SECRET_PATH = os.path.join(DATA_DIR, "secret_key")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")   # 签字/照片留痕存放目录（随 data 卷持久化）
RELEASE_DIR = os.path.join(DATA_DIR, "releases")  # 安卓安装包发布目录（随 data 卷持久化，换包无需重建容器）

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(RELEASE_DIR, exist_ok=True)

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024   # 单次提交上限，防止图片过大
app.json.ensure_ascii = False                         # JSON 中文直出，响应更小更快
app.json.compact = True
# 会话 Cookie：禁止 JS 读取、跨站请求不携带（配合 HTTPS 反代暴露公网）
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# 跑在 Caddy/Nginx 反代之后时，信任一层代理传来的 X-Forwarded-For / Proto / Host，
# 这样登录限速能取到真实客户端 IP，request.is_secure 也正确。
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

# 静态资源版本号：文件一改自动变化，浏览器可放心长缓存
def asset_version():
    ver = 0
    static_dir = os.path.join(BASE_DIR, "static")
    try:
        for f in os.listdir(static_dir):
            try:
                ver = max(ver, int(os.path.getmtime(os.path.join(static_dir, f)) * 1000))
            except OSError:
                pass
    except OSError:
        pass
    return str(ver)


# 密码哈希用轻量但安全的 PBKDF2，比默认 scrypt 在 NAS 弱 CPU 上快很多；
# 旧哈希仍可正常登录，登录成功时自动升级为新格式。
PASSWORD_METHOD = "pbkdf2:sha256:120000"


def hash_password(pw):
    return generate_password_hash(pw, method=PASSWORD_METHOD)


@app.after_request
def optimize_response(resp):
    """静态长缓存 + 文本/JSON gzip 压缩，减少手机端加载时间；附带基础安全响应头。"""
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    path = request.path
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif path.startswith("/static/"):
        resp.headers["Cache-Control"] = "public, max-age=604800"
    elif path.startswith("/uploads/"):
        resp.headers["Cache-Control"] = "private, max-age=2592000"
    elif not path.startswith("/"):
        pass
    if "Accept-Encoding" in request.headers and "gzip" in request.headers.get("Accept-Encoding", ""):
        if resp.status_code == 200 and resp.mimetype in (
            "text/html", "text/css", "application/javascript", "text/javascript",
            "application/json", "image/svg+xml",
        ):
            if resp.direct_passthrough:
                resp.direct_passthrough = False
            data = resp.get_data()
            if len(data) > 600:
                resp.set_data(gzip.compress(data, 6))
                resp.headers["Content-Encoding"] = "gzip"
                resp.headers["Content-Length"] = str(len(resp.get_data()))
                resp.headers["Vary"] = "Accept-Encoding"
    return resp


@app.errorhandler(413)
def too_large(e):
    return jsonify({"ok": False, "error": "上传内容过大，请减少照片数量后重试"}), 413


def load_or_create_secret():
    """持久化 secret_key，保证重启后登录态不失效。"""
    if os.path.exists(SECRET_PATH):
        with open(SECRET_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(SECRET_PATH, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.secret_key = os.environ.get("APP_SECRET_KEY") or load_or_create_secret()

# 常见分类，供前端下拉框使用（也可自由输入）
# v5：白酒/洋酒/啤酒合并为「酒水」，饮料改名「水饮」，新增工程/办公
DEFAULT_CATEGORIES = ["酒水", "红酒", "水饮", "烟", "工程", "办公", "客存酒水", "其他"]
# v1.0.1：餐具分类固定三项；餐具盘点按厅房（分厅房录入实盘数）
TABLEWARE_CATEGORIES = ["餐厅", "客房", "其他"]
STOCKTAKE_ROOMS = ["北戴河", "山海关", "天马", "青龙", "夷齐", "15楼", "其他"]


# ----------------------------- 数据库 -----------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA synchronous = NORMAL")
        g.db.execute("PRAGMA busy_timeout = 5000")
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    try:
        db.execute("PRAGMA journal_mode = WAL")   # 并发读写更顺滑
    except sqlite3.DatabaseError:
        pass
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'viewer',   -- admin / viewer
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '其他',
            spec TEXT NOT NULL DEFAULT '',          -- 规格，如 500ml
            unit TEXT NOT NULL DEFAULT '瓶',        -- 单位，如 瓶/箱
            quantity REAL NOT NULL DEFAULT 0,       -- 当前数量
            purchase_price REAL NOT NULL DEFAULT 0, -- 进价
            sale_price REAL NOT NULL DEFAULT 0,     -- 售价
            location TEXT NOT NULL DEFAULT '',      -- 存放位置
            low_stock_threshold REAL NOT NULL DEFAULT 5, -- 低库存阈值
            photo TEXT NOT NULL DEFAULT '',         -- 商品照片地址
            production_date TEXT NOT NULL DEFAULT '', -- 生产日期 YYYY-MM-DD
            shelf_days INTEGER NOT NULL DEFAULT 0,  -- 保质期天数（0=不管理）
            warn_days INTEGER NOT NULL DEFAULT 0,   -- 临期提醒天数（0=默认30）
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            item_name TEXT NOT NULL,
            type TEXT NOT NULL,                     -- in / out
            quantity REAL NOT NULL,                 -- 变动数量（正数）
            before REAL NOT NULL,
            after REAL NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL,
            created_at TEXT NOT NULL,
            photos TEXT NOT NULL DEFAULT '[]',      -- 入库留痕照片（JSON 数组）
            FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS transaction_delete_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id INTEGER NOT NULL,        -- 申请删除的记录 id
            requester TEXT NOT NULL,                -- 提交申请的库管员
            requester_id INTEGER,
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending', -- pending / approved / rejected
            created_at TEXT NOT NULL,
            reviewed_by TEXT,
            reviewed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS temp_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bill_date TEXT NOT NULL,                -- 用餐日期
            user_name TEXT NOT NULL DEFAULT '',     -- 使用人（旧版文字字段，新版以签字为准）
            room_name TEXT NOT NULL,                -- 厅房名
            status TEXT NOT NULL DEFAULT 'open',    -- open 待结算 / settled 已结算
            note TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL,                 -- 开单人
            created_at TEXT NOT NULL,
            settled_at TEXT,
            signature TEXT NOT NULL DEFAULT '',     -- 使用人签字图片地址
            photos TEXT NOT NULL DEFAULT '[]',      -- 酒水照片（JSON 数组）
            settle_photos TEXT NOT NULL DEFAULT '[]' -- 结算现场照片（JSON 数组）
        );

        CREATE TABLE IF NOT EXISTS settlement_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            action TEXT NOT NULL,                   -- submit / resubmit / reject / approve
            operator TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(order_id) REFERENCES temp_orders(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS temp_order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            item_id INTEGER,
            item_name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT '瓶',
            out_qty REAL NOT NULL,                  -- 出库数量
            return_qty REAL NOT NULL DEFAULT 0,     -- 退回数量（结算时填）
            used_qty REAL NOT NULL DEFAULT 0,       -- 实际使用量 = 出库 - 退回
            photo TEXT NOT NULL DEFAULT '',         -- 商品照片快照（v7，用于出入库核对）
            FOREIGN KEY(order_id) REFERENCES temp_orders(id) ON DELETE CASCADE,
            FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE SET NULL
        );

        -- v1.0.3：待扣库单据追加酒水——每次追加独立留痕（经手人签字 + 追加明细快照）
        CREATE TABLE IF NOT EXISTS order_appends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            operator TEXT NOT NULL,                 -- 经手人（追加操作人）
            role TEXT NOT NULL DEFAULT '',
            signature TEXT NOT NULL DEFAULT '',     -- 追加经手人签字图片地址（独立于使用人签字）
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(order_id) REFERENCES temp_orders(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS order_append_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            append_id INTEGER NOT NULL,
            item_id INTEGER,
            item_name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT '瓶',
            out_qty REAL NOT NULL,
            photo TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(append_id) REFERENCES order_appends(id) ON DELETE CASCADE
        );

        -- v5：库存盘点（kind=liquor 酒水 / tableware 餐具）
        CREATE TABLE IF NOT EXISTS stocktakes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL DEFAULT 'liquor',
            scope TEXT NOT NULL DEFAULT 'all',      -- all 全量 / category 分类
            category TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',   -- draft 进行中 / done 已完成
            note TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL,
            created_at TEXT NOT NULL,
            finished_at TEXT,
            profit_qty REAL NOT NULL DEFAULT 0,
            loss_qty REAL NOT NULL DEFAULT 0,
            profit_value REAL NOT NULL DEFAULT 0,
            loss_value REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS stocktake_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            stocktake_id INTEGER NOT NULL,
            item_id INTEGER,
            item_name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            spec TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT '瓶',
            book_qty REAL NOT NULL DEFAULT 0,
            actual_qty REAL NOT NULL DEFAULT 0,
            diff REAL NOT NULL DEFAULT 0,
            price REAL NOT NULL DEFAULT 0,
            diff_value REAL NOT NULL DEFAULT 0,
            counted INTEGER NOT NULL DEFAULT 0,
            photo TEXT NOT NULL DEFAULT '',         -- 商品照片快照（v7，盘点核对用）
            FOREIGN KEY(stocktake_id) REFERENCES stocktakes(id) ON DELETE CASCADE
        );

        -- v5：餐具库存（结算员/管理员管理）
        CREATE TABLE IF NOT EXISTS tableware_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            spec TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT '个',
            quantity REAL NOT NULL DEFAULT 0,
            location TEXT NOT NULL DEFAULT '',
            low_stock_threshold REAL NOT NULL DEFAULT 0,
            photo TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tableware_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            item_name TEXT NOT NULL,
            action TEXT NOT NULL,                   -- in / out / adjust
            quantity REAL NOT NULL,
            before REAL NOT NULL,
            after REAL NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        -- v6：加班登记与计算（结算员/管理员）；v1.0.1 起改为「日加补贴」（每行 1 人，同批次用 batch_no 归组）
        CREATE TABLE IF NOT EXISTS overtime_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_name TEXT NOT NULL,
            work_date TEXT NOT NULL,                 -- 补贴日期 YYYY-MM-DD
            ot_type TEXT NOT NULL DEFAULT '日加补贴', -- 日加补贴 / 值班（旧版遗留：工作日/休息日/法定节假日）
            hours REAL NOT NULL DEFAULT 0,           -- 旧版字段：加班时长（小时），新版不再使用
            base_rate REAL NOT NULL DEFAULT 0,       -- 旧版字段：小时工资基数
            multiplier REAL NOT NULL DEFAULT 1.5,    -- 旧版字段：倍率
            amount REAL NOT NULL DEFAULT 0,          -- 每人补贴金额（日加补贴 10/20 元，值班 10 元）
            note TEXT NOT NULL DEFAULT '',
            operator TEXT NOT NULL DEFAULT '',       -- 登记人
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            batch_no TEXT NOT NULL DEFAULT '',       -- 同一次勾选多人登记的批次号
            start_time TEXT NOT NULL DEFAULT '',     -- 对客服务开始时间 HH:MM
            end_time TEXT NOT NULL DEFAULT '',       -- 对客服务结束时间 HH:MM
            tier INTEGER NOT NULL DEFAULT 0          -- 日加补贴档位：0 值班 / 1 一档+10 / 2 双档+20
        );
        -- v1.0.1：日加补贴人员名单（结算员提前录入，登记时直接勾选）
        CREATE TABLE IF NOT EXISTS ot_persons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        );
        -- v1.0.1：日加补贴每日汇总确认（结算员提交，管理员确认审核）
        CREATE TABLE IF NOT EXISTS ot_day_reviews (
            work_date TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'pending',  -- pending 待管理员确认 / approved 已确认（锁定） / rejected 已驳回
            submitted_by TEXT NOT NULL DEFAULT '',
            submitted_at TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT ''
        );
        """
    )
    # 旧库自动补列（升级不丢数据）—— v3 字段
    existing_cols = [r[1] for r in db.execute("PRAGMA table_info(temp_orders)").fetchall()]
    for col, ddl in (
        ("signature", "TEXT NOT NULL DEFAULT ''"),
        ("photos", "TEXT NOT NULL DEFAULT '[]'"),
        ("settle_photos", "TEXT NOT NULL DEFAULT '[]'"),
        # v4 字段：结算员 / 费用结算 / 审核 / 用餐单位
        ("meal_unit", "TEXT NOT NULL DEFAULT ''"),
        ("billing_type", "TEXT NOT NULL DEFAULT ''"),
        ("meal_standard", "REAL NOT NULL DEFAULT 0"),
        ("headcount", "INTEGER NOT NULL DEFAULT 0"),
        ("other_fees", "TEXT NOT NULL DEFAULT '[]'"),
        ("cashier_name", "TEXT NOT NULL DEFAULT ''"),
        ("submitted_at", "TEXT"),
        ("reviewed_by", "TEXT NOT NULL DEFAULT ''"),
        ("reviewed_at", "TEXT"),
        ("review_note", "TEXT NOT NULL DEFAULT ''"),
        ("settle_no", "TEXT NOT NULL DEFAULT ''"),
        ("wine_fee", "REAL NOT NULL DEFAULT 0"),
        ("meal_fee", "REAL NOT NULL DEFAULT 0"),
        ("other_fee", "REAL NOT NULL DEFAULT 0"),
        ("total_fee", "REAL NOT NULL DEFAULT 0"),
    ):
        if col not in existing_cols:
            db.execute(f"ALTER TABLE temp_orders ADD COLUMN {col} {ddl}")
    tx_cols = [r[1] for r in db.execute("PRAGMA table_info(transactions)").fetchall()]
    if "photos" not in tx_cols:
        db.execute("ALTER TABLE transactions ADD COLUMN photos TEXT NOT NULL DEFAULT '[]'")
    toi_cols = [r[1] for r in db.execute("PRAGMA table_info(temp_order_items)").fetchall()]
    if "sale_price" not in toi_cols:
        db.execute("ALTER TABLE temp_order_items ADD COLUMN sale_price REAL NOT NULL DEFAULT 0")
    # v7 商品照片快照（出入库 / 盘点核对）
    if "photo" not in toi_cols:
        db.execute("ALTER TABLE temp_order_items ADD COLUMN photo TEXT NOT NULL DEFAULT ''")
    sti_cols = [r[1] for r in db.execute("PRAGMA table_info(stocktake_items)").fetchall()]
    if "photo" not in sti_cols:
        db.execute("ALTER TABLE stocktake_items ADD COLUMN photo TEXT NOT NULL DEFAULT ''")
    # v1.0.1 字段迁移：日加补贴批次/起止时间/档位；餐具盘点分厅房数量；结算单扣库人
    if "room_counts" not in sti_cols:
        db.execute("ALTER TABLE stocktake_items ADD COLUMN room_counts TEXT NOT NULL DEFAULT '{}'")
    ot_cols = [r[1] for r in db.execute("PRAGMA table_info(overtime_records)").fetchall()]
    for col, ddl in (
        ("batch_no", "TEXT NOT NULL DEFAULT ''"),
        ("start_time", "TEXT NOT NULL DEFAULT ''"),
        ("end_time", "TEXT NOT NULL DEFAULT ''"),
        ("tier", "INTEGER NOT NULL DEFAULT 0"),
        ("photos", "TEXT NOT NULL DEFAULT '[]'"),   # v1.0.4：补贴现场照片（最多 4 张）
    ):
        if col not in ot_cols:
            db.execute(f"ALTER TABLE overtime_records ADD COLUMN {col} {ddl}")
    to_cols2 = [r[1] for r in db.execute("PRAGMA table_info(temp_orders)").fetchall()]
    if "deducted_by" not in to_cols2:
        db.execute("ALTER TABLE temp_orders ADD COLUMN deducted_by TEXT NOT NULL DEFAULT ''")
    # v1.0.1 餐具分类统一为 餐厅 / 客房 / 其他（旧分类与空值归入「其他」）
    db.execute("UPDATE tableware_items SET category = '其他' WHERE category NOT IN ('餐厅','客房','其他')")
    # v5 库存字段自动补列
    item_cols = [r[1] for r in db.execute("PRAGMA table_info(items)").fetchall()]
    for col, ddl in (
        ("photo", "TEXT NOT NULL DEFAULT ''"),
        ("production_date", "TEXT NOT NULL DEFAULT ''"),
        ("shelf_days", "INTEGER NOT NULL DEFAULT 0"),
        ("warn_days", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if col not in item_cols:
            db.execute(f"ALTER TABLE items ADD COLUMN {col} {ddl}")
    # v5 分类合并迁移（幂等）：白酒/洋酒/啤酒 → 酒水；饮料 → 水饮
    db.execute("UPDATE items SET category = '酒水' WHERE category IN ('白酒','洋酒','啤酒')")
    db.execute("UPDATE items SET category = '水饮' WHERE category = '饮料'")
    db.execute("UPDATE temp_order_items SET category = '酒水' WHERE category IN ('白酒','洋酒','啤酒')")
    db.execute("UPDATE temp_order_items SET category = '水饮' WHERE category = '饮料'")
    # 常用查询索引
    db.execute("CREATE INDEX IF NOT EXISTS idx_toi_order ON temp_order_items(order_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_tx_id_desc ON transactions(id DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_tdr_status ON transaction_delete_requests(status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_tdr_tx ON transaction_delete_requests(transaction_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_to_status_date ON temp_orders(status, bill_date)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_sl_order ON settlement_logs(order_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_sti_stocktake ON stocktake_items(stocktake_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_twlog_item ON tableware_logs(item_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_ot_date ON overtime_records(work_date)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_ot_batch ON overtime_records(batch_no)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_ot_person ON overtime_records(person_name)")
    # 历史已结算旧单据保持 settled 状态（前端显示为「已完成」），不重复扣库、数据不变
    # 默认管理员账号：admin / admin123（首次登录后请修改密码）
    row = db.execute("SELECT COUNT(*) FROM users").fetchone()
    if row[0] == 0:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            ("admin", hash_password("admin123"), "admin", now()),
        )
    db.commit()
    db.close()


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------- 鉴权 -----------------------------
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        if session.get("role") != "admin":
            return jsonify({"ok": False, "error": "仅管理员可执行此操作"}), 403
        return f(*args, **kwargs)
    return decorated


def staff_required(f):
    """管理员或库管员可执行（出入库、临时出库单管理、结算审核）。"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        if session.get("role") not in ("admin", "keeper"):
            return jsonify({"ok": False, "error": "仅管理员或库管员可执行此操作"}), 403
        return f(*args, **kwargs)
    return decorated


def non_cashier_required(f):
    """结算员仅可访问出库单/结算模块，禁止读取库存、记录、统计等模块。"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        if session.get("role") == "cashier":
            return jsonify({"ok": False, "error": "结算员无权访问该模块"}), 403
        return f(*args, **kwargs)
    return decorated


def settle_required(f):
    """费用结算录入：管理员或结算员。"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        if session.get("role") not in ("admin", "cashier"):
            return jsonify({"ok": False, "error": "仅管理员或结算员可录入费用结算"}), 403
        return f(*args, **kwargs)
    return decorated


def review_required(f):
    """结算审核（v1.0.1 起仅管理员可审核；通过后转库管员扣库）。"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        if session.get("role") != "admin":
            return jsonify({"ok": False, "error": "仅管理员可审核结算"}), 403
        return f(*args, **kwargs)
    return decorated


def cashier_admin_required(f):
    """餐具库存与餐具盘点：管理员或结算员。"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "未登录"}), 401
        if session.get("role") not in ("admin", "cashier"):
            return jsonify({"ok": False, "error": "仅管理员或结算员可管理餐具"}), 403
        return f(*args, **kwargs)
    return decorated


def current_user():
    return {"id": session.get("user_id"), "username": session.get("username"), "role": session.get("role")}


# ----------------------------- 页面 -----------------------------
@app.route("/")
def index():
    if "user_id" not in session:
        return redirect(url_for("login_page"))
    return render_template(
        "index.html",
        user=current_user(),
        categories=DEFAULT_CATEGORIES,
        asset_ver=asset_version(),
    )


@app.route("/login")
def login_page():
    if "user_id" in session:
        return redirect(url_for("index"))
    return render_template("login.html", asset_ver=asset_version())


# ----------------------------- 登录限速（公网暴露防护） -----------------------------
# 同一 IP+账号 10 分钟内连续失败 8 次 → 锁 5 分钟；
# 同一 IP 10 分钟内累计失败 30 次（防换着账号撞库）→ 锁 10 分钟。
LOGIN_MAX_FAILS = int(os.environ.get("LOGIN_MAX_FAILS", "8"))
LOGIN_IP_MAX_FAILS = int(os.environ.get("LOGIN_IP_MAX_FAILS", "30"))
LOGIN_WINDOW = 600
LOGIN_LOCK_SECONDS = 300
LOGIN_IP_LOCK_SECONDS = 600

_rl_lock = threading.Lock()
_rl_records = {}   # key -> {"fails": n, "first": ts, "until": ts}


def _rl_remaining(key, window):
    """返回该 key 还需等待的秒数（0 表示未锁定）。"""
    now = time.time()
    with _rl_lock:
        rec = _rl_records.get(key)
        if not rec:
            return 0
        if rec["until"] > now:
            return int(rec["until"] - now) + 1
        if now - rec["first"] > window:
            _rl_records.pop(key, None)
        return 0


def _rl_fail(key, max_fails, lock_seconds, window=LOGIN_WINDOW):
    now = time.time()
    with _rl_lock:
        if len(_rl_records) > 2000:   # 防止长期运行内存无限增长
            for k in [k for k, v in _rl_records.items() if v["until"] <= now and now - v["first"] > window]:
                _rl_records.pop(k, None)
        rec = _rl_records.get(key)
        if not rec or now - rec["first"] > window:
            rec = {"fails": 0, "first": now, "until": 0}
        rec["fails"] += 1
        if rec["fails"] >= max_fails:
            rec["until"] = now + lock_seconds
        _rl_records[key] = rec


def _rl_reset(key):
    with _rl_lock:
        _rl_records.pop(key, None)


# ----------------------------- 认证 API -----------------------------
@app.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    ip = request.remote_addr or "unknown"
    ukey = "u:%s:%s" % (ip, username.lower())
    ikey = "i:%s" % ip
    wait = _rl_remaining(ukey, LOGIN_WINDOW) or _rl_remaining(ikey, LOGIN_WINDOW)
    if wait:
        return jsonify({"ok": False, "error": "尝试次数过多，请 %d 分钟后再试" % max(1, (wait + 59) // 60)}), 429
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        _rl_fail(ukey, LOGIN_MAX_FAILS, LOGIN_LOCK_SECONDS)
        _rl_fail(ikey, LOGIN_IP_MAX_FAILS, LOGIN_IP_LOCK_SECONDS)
        wait = _rl_remaining(ukey, LOGIN_WINDOW) or _rl_remaining(ikey, LOGIN_WINDOW)
        if wait:
            return jsonify({"ok": False, "error": "尝试次数过多，请 %d 分钟后再试" % max(1, (wait + 59) // 60)}), 429
        return jsonify({"ok": False, "error": "用户名或密码错误"}), 401
    _rl_reset(ukey)
    # 旧密码哈希透明升级为更快的 PBKDF2，下次登录更快
    if not row["password_hash"].startswith(PASSWORD_METHOD):
        try:
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                       (hash_password(password), row["id"]))
            db.commit()
        except sqlite3.DatabaseError:
            db.rollback()
    session.clear()
    session["user_id"] = row["id"]
    session["username"] = row["username"]
    session["role"] = row["role"]
    return jsonify({"ok": True, "user": current_user()})


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/me")
@login_required
def api_me():
    return jsonify({"ok": True, "user": current_user()})


@app.post("/api/change-password")
@login_required
def api_change_password():
    data = request.get_json(silent=True) or {}
    old = data.get("old_password") or ""
    new = data.get("new_password") or ""
    if len(new) < 6:
        return jsonify({"ok": False, "error": "新密码至少 6 位"}), 400
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    if not row or not check_password_hash(row["password_hash"], old):
        return jsonify({"ok": False, "error": "原密码错误"}), 400
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (hash_password(new), session["user_id"]),
    )
    db.commit()
    return jsonify({"ok": True})


# ----------------------------- 库存 API -----------------------------
def item_expire_date(prod, shelf_days):
    """到期日 = 生产日期 + 保质期天数；未设置返回空串。"""
    prod = (prod or "").strip()
    try:
        days = int(shelf_days or 0)
    except (ValueError, TypeError):
        days = 0
    if not prod or days <= 0:
        return ""
    try:
        start = datetime.strptime(prod, "%Y-%m-%d")
    except ValueError:
        return ""
    return (start + timedelta(days=days)).strftime("%Y-%m-%d")


def row_to_item(r):
    d = dict(r)
    d["low"] = d["quantity"] <= d["low_stock_threshold"]
    d["stock_value"] = round(d["quantity"] * d["purchase_price"], 2)
    d["photo"] = d.get("photo") or ""
    d["production_date"] = d.get("production_date") or ""
    d["shelf_days"] = int(d.get("shelf_days") or 0)
    d["warn_days"] = int(d.get("warn_days") or 0)
    exp = item_expire_date(d["production_date"], d["shelf_days"])
    d["expire_date"] = exp
    d["days_left"] = None
    d["expired"] = False
    d["near_expire"] = False
    if exp:
        left = (datetime.strptime(exp, "%Y-%m-%d").date() - datetime.now().date()).days
        d["days_left"] = left
        limit = d["warn_days"] if d["warn_days"] > 0 else 30
        d["expired"] = left < 0
        d["near_expire"] = left < 0 or left <= limit
    return d


def compute_stats(db):
    rows = db.execute("SELECT * FROM items").fetchall()
    items = [row_to_item(r) for r in rows]
    total_qty = 0.0
    stock_value = 0.0
    low_count = 0
    expire_count = 0
    expired_count = 0
    categories = {}
    for it in items:
        q = it["quantity"]
        total_qty += q
        stock_value += q * it["purchase_price"]
        if it["low"]:
            low_count += 1
        if it["near_expire"]:
            expire_count += 1
        if it["expired"]:
            expired_count += 1
        categories[it["category"]] = categories.get(it["category"], 0) + 1
    return {
        "total_sku": len(items),
        "total_qty": round(total_qty, 2),
        "stock_value": round(stock_value, 2),
        "low_count": low_count,
        "expire_count": expire_count,
        "expired_count": expired_count,
        "category_count": len(categories),
        "categories": categories,
    }


@app.get("/api/items")
@non_cashier_required
def api_list_items():
    db = get_db()
    keyword = (request.args.get("keyword") or "").strip()
    category = (request.args.get("category") or "").strip()
    sql = "SELECT * FROM items WHERE 1=1"
    params = []
    if keyword:
        sql += " AND (name LIKE ? OR spec LIKE ? OR location LIKE ?)"
        like = f"%{keyword}%"
        params += [like, like, like]
    if category:
        sql += " AND category = ?"
        params.append(category)
    # 低库存项排在前面，便于优先关注
    sql += " ORDER BY (quantity <= low_stock_threshold) DESC, category, name"
    rows = db.execute(sql, params).fetchall()
    items = [row_to_item(r) for r in rows]
    # 顺带返回全量统计，前端首屏一次请求搞定
    return jsonify({"ok": True, "items": items, "stats": compute_stats(db)})


def parse_int_qty(raw, label="数量", minimum=1):
    """数量类字段统一要求整数（库存/入库/出库/退回数量）。"""
    if raw in (None, ""):
        v = 0.0
    else:
        try:
            v = float(raw)
        except (ValueError, TypeError):
            raise ValueError(f"{label}必须是数字")
    if v != int(v):
        raise ValueError(f"{label}必须为整数")
    v = int(v)
    if v < minimum:
        raise ValueError(f"{label}不能小于 {minimum}" if minimum > 0 else f"{label}不能为负数")
    return v


def validate_item_data(data, partial=False):
    """校验并返回字段字典，失败抛 ValueError。"""
    fields = {}
    text_fields = ["name", "category", "spec", "unit", "location"]
    for k in text_fields:
        if not partial or k in data:
            v = str(data.get(k, "") or "").strip()
            if k == "name" and not v:
                raise ValueError("名称不能为空")
            fields[k] = v
    # 数量、低库存阈值必须为整数
    int_labels = {"quantity": "当前数量", "low_stock_threshold": "低库存阈值"}
    for k, label in int_labels.items():
        if not partial or k in data:
            fields[k] = parse_int_qty(data.get(k, 0), label, minimum=0)
    # 价格允许小数
    for k, label in (("purchase_price", "进价"), ("sale_price", "售价")):
        if not partial or k in data:
            raw = data.get(k, 0)
            try:
                v = float(raw if raw not in (None, "") else 0)
            except (ValueError, TypeError):
                raise ValueError(f"{label} 必须是数字")
            if v < 0:
                raise ValueError(f"{label}不能为负数")
            fields[k] = v
    # v5 保质期字段
    if not partial or "production_date" in data:
        pdate = str(data.get("production_date") or "").strip()[:10]
        if pdate:
            try:
                datetime.strptime(pdate, "%Y-%m-%d")
            except ValueError:
                raise ValueError("生产日期格式应为 YYYY-MM-DD")
        fields["production_date"] = pdate
    for k, label in (("shelf_days", "保质期天数"), ("warn_days", "临期提醒天数")):
        if not partial or k in data:
            fields[k] = parse_int_qty(data.get(k, 0), label, minimum=0)
    return fields


def parse_optional_photo(raw, prefix="item"):
    """商品照片：空值=清除；dataURL=保存；已有 /uploads/ 路径=保留。"""
    if raw in (None, ""):
        return ""
    return save_image(raw, prefix)


@app.post("/api/items")
@staff_required
def api_create_item():
    data = request.get_json(silent=True) or {}
    try:
        f = validate_item_data(data)
        photo = parse_optional_photo(data.get("photo"), "item")
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    ts = now()
    cur = db.execute(
        """INSERT INTO items
           (name, category, spec, unit, quantity, purchase_price, sale_price, location, low_stock_threshold,
            photo, production_date, shelf_days, warn_days, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (f["name"], f["category"], f["spec"], f["unit"], f["quantity"],
         f["purchase_price"], f["sale_price"], f["location"], f["low_stock_threshold"],
         photo, f["production_date"], f["shelf_days"], f["warn_days"], ts, ts),
    )
    db.commit()
    row = db.execute("SELECT * FROM items WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify({"ok": True, "item": row_to_item(row)})


@app.put("/api/items/<int:item_id>")
@staff_required
def api_update_item(item_id):
    data = request.get_json(silent=True) or {}
    try:
        f = validate_item_data(data, partial=True)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "条目不存在"}), 404
    if "photo" in data:
        try:
            f["photo"] = parse_optional_photo(data.get("photo"), "item")
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
    merged = dict(row)
    merged.update(f)
    db.execute(
        """UPDATE items SET name=?, category=?, spec=?, unit=?, quantity=?, purchase_price=?,
           sale_price=?, location=?, low_stock_threshold=?, photo=?, production_date=?,
           shelf_days=?, warn_days=?, updated_at=? WHERE id=?""",
        (merged["name"], merged["category"], merged["spec"], merged["unit"], merged["quantity"],
         merged["purchase_price"], merged["sale_price"], merged["location"],
         merged["low_stock_threshold"], merged.get("photo") or "", merged.get("production_date") or "",
         int(merged.get("shelf_days") or 0), int(merged.get("warn_days") or 0), now(), item_id),
    )
    db.commit()
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return jsonify({"ok": True, "item": row_to_item(row)})


@app.delete("/api/items/<int:item_id>")
@admin_required
def api_delete_item(item_id):
    db = get_db()
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "条目不存在"}), 404
    db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return jsonify({"ok": True})


@app.post("/api/items/<int:item_id>/stock")
@staff_required
def api_stock_change(item_id):
    """入库（管理员/库管员）。出库一律走临时出库单，不在此接口开放。"""
    data = request.get_json(silent=True) or {}
    kind = data.get("type")
    if kind == "out":
        return jsonify({"ok": False, "error": "出库请通过「临时出库单」办理"}), 400
    if kind != "in":
        return jsonify({"ok": False, "error": "类型必须是 in"}), 400
    try:
        qty = parse_int_qty(data.get("quantity"), "入库数量", minimum=1)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    note = str(data.get("note") or "").strip()
    db = get_db()
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "条目不存在"}), 404
    try:
        photos = parse_image_list(data.get("photos"), "in", MAX_PHOTOS)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    before = row["quantity"]
    after = before + qty
    ts = now()
    db.execute("UPDATE items SET quantity = ?, updated_at = ? WHERE id = ?", (after, ts, item_id))
    db.execute(
        """INSERT INTO transactions (item_id, item_name, type, quantity, before, after, note, operator, created_at, photos)
           VALUES (?, ?, 'in', ?, ?, ?, ?, ?, ?, ?)""",
        (item_id, row["name"], qty, before, after, note, session.get("username"), ts, json.dumps(photos)),
    )
    db.commit()
    newrow = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return jsonify({"ok": True, "item": row_to_item(newrow)})


# ----------------------------- 记录 / 统计 -----------------------------
def tx_to_dict(row, pending_ids=None):
    d = dict(row)
    d["photos"] = parse_json_list(d.get("photos"))
    d["pending_delete"] = bool(pending_ids and d["id"] in pending_ids)
    return d


@app.get("/api/transactions")
@non_cashier_required
def api_transactions():
    db = get_db()
    limit = min(int(request.args.get("limit", 100)), 500)
    rows = db.execute("SELECT * FROM transactions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    pending = {r["transaction_id"] for r in db.execute(
        "SELECT DISTINCT transaction_id FROM transaction_delete_requests WHERE status = 'pending'"
    ).fetchall()}
    return jsonify({"ok": True, "transactions": [tx_to_dict(r, pending) for r in rows]})


@app.delete("/api/transactions/<int:tx_id>")
@admin_required
def api_delete_transaction(tx_id):
    """管理员直接删除单条记录（仅清记录，不回滚库存）。"""
    db = get_db()
    row = db.execute("SELECT id FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "记录不存在或已被清理"}), 404
    db.execute("DELETE FROM transaction_delete_requests WHERE transaction_id = ? AND status = 'pending'", (tx_id,))
    db.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
    db.commit()
    return jsonify({"ok": True})


@app.post("/api/transactions/clear")
@admin_required
def api_clear_transactions():
    """管理员清空全部出入库记录，必须再次输入本人密码确认。"""
    data = request.get_json(silent=True) or {}
    password = data.get("password") or ""
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify({"ok": False, "error": "密码错误，未执行清理"}), 400
    count = db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    db.execute("DELETE FROM transaction_delete_requests WHERE status = 'pending'")
    db.execute("DELETE FROM transactions")
    db.commit()
    return jsonify({"ok": True, "deleted": count})


# 库管员删除记录需提交管理员审批
@app.post("/api/transaction-delete-requests")
@login_required
def api_create_delete_request():
    if session.get("role") == "admin":
        return jsonify({"ok": False, "error": "管理员可直接删除记录，无需提交审批"}), 400
    if session.get("role") != "keeper":
        return jsonify({"ok": False, "error": "仅库管员可提交删除申请"}), 403
    data = request.get_json(silent=True) or {}
    try:
        tx_id = int(data.get("transaction_id"))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "记录参数错误"}), 400
    reason = str(data.get("reason") or "").strip()[:200]
    db = get_db()
    tx = db.execute("SELECT id FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    if not tx:
        return jsonify({"ok": False, "error": "记录不存在或已被清理"}), 404
    dup = db.execute(
        "SELECT id FROM transaction_delete_requests WHERE transaction_id = ? AND status = 'pending'",
        (tx_id,),
    ).fetchone()
    if dup:
        return jsonify({"ok": False, "error": "该记录已在审批中，请等待管理员处理"}), 400
    db.execute(
        """INSERT INTO transaction_delete_requests (transaction_id, requester, requester_id, reason, status, created_at)
           VALUES (?, ?, ?, ?, 'pending', ?)""",
        (tx_id, session.get("username"), session.get("user_id"), reason, now()),
    )
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/transaction-delete-requests")
@admin_required
def api_list_delete_requests():
    db = get_db()
    rows = db.execute(
        """SELECT r.*, t.item_name, t.type AS tx_type, t.quantity AS tx_quantity,
                  t.operator AS tx_operator, t.created_at AS tx_created_at, t.note AS tx_note
           FROM transaction_delete_requests r
           LEFT JOIN transactions t ON t.id = r.transaction_id
           WHERE r.status = 'pending' ORDER BY r.id DESC"""
    ).fetchall()
    return jsonify({"ok": True, "requests": [dict(r) for r in rows]})


@app.post("/api/transaction-delete-requests/<int:req_id>/approve")
@admin_required
def api_approve_delete_request(req_id):
    db = get_db()
    req = db.execute("SELECT * FROM transaction_delete_requests WHERE id = ?", (req_id,)).fetchone()
    if not req:
        return jsonify({"ok": False, "error": "申请不存在"}), 404
    if req["status"] != "pending":
        return jsonify({"ok": False, "error": "该申请已处理"}), 400
    db.execute("DELETE FROM transactions WHERE id = ?", (req["transaction_id"],))
    db.execute(
        "UPDATE transaction_delete_requests SET status = 'approved', reviewed_by = ?, reviewed_at = ? WHERE id = ?",
        (session.get("username"), now(), req_id),
    )
    db.commit()
    return jsonify({"ok": True})


@app.post("/api/transaction-delete-requests/<int:req_id>/reject")
@admin_required
def api_reject_delete_request(req_id):
    db = get_db()
    req = db.execute("SELECT * FROM transaction_delete_requests WHERE id = ?", (req_id,)).fetchone()
    if not req:
        return jsonify({"ok": False, "error": "申请不存在"}), 404
    if req["status"] != "pending":
        return jsonify({"ok": False, "error": "该申请已处理"}), 400
    db.execute(
        "UPDATE transaction_delete_requests SET status = 'rejected', reviewed_by = ?, reviewed_at = ? WHERE id = ?",
        (session.get("username"), now(), req_id),
    )
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/stats")
@non_cashier_required
def api_stats():
    db = get_db()
    return jsonify({"ok": True, "stats": compute_stats(db)})


# ----------------------------- 用户管理 -----------------------------
@app.get("/api/users")
@admin_required
def api_list_users():
    db = get_db()
    rows = db.execute("SELECT id, username, role, created_at FROM users ORDER BY id").fetchall()
    return jsonify({"ok": True, "users": [dict(r) for r in rows]})


@app.post("/api/users")
@admin_required
def api_create_user():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")
    role = data.get("role", "viewer")
    if not username:
        return jsonify({"ok": False, "error": "用户名不能为空"}), 400
    if len(password) < 6:
        return jsonify({"ok": False, "error": "密码至少 6 位"}), 400
    if role not in ("admin", "keeper", "cashier", "viewer"):
        role = "viewer"
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (username, hash_password(password), role, now()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"ok": False, "error": "用户名已存在"}), 400
    return jsonify({"ok": True})


@app.delete("/api/users/<int:user_id>")
@admin_required
def api_delete_user(user_id):
    if user_id == session.get("user_id"):
        return jsonify({"ok": False, "error": "不能删除当前登录账号"}), 400
    db = get_db()
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    return jsonify({"ok": True})


# ----------------------------- 临时出库单 API -----------------------------
DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", re.S)
MAX_PHOTOS = 6


def save_image(val, prefix):
    """保存一张图片（dataURL 或已保存的 /uploads/ 路径），返回可访问的相对地址。"""
    if not isinstance(val, str) or not val.strip():
        raise ValueError("图片数据为空")
    val = val.strip()
    if val.startswith("/uploads/"):
        name = val[len("/uploads/"):]
        if re.match(r"^[A-Za-z0-9_.-]+$", name) and os.path.exists(os.path.join(UPLOAD_DIR, name)):
            return val
        raise ValueError("图片不存在或已失效")
    m = DATA_URL_RE.match(val)
    if not m:
        raise ValueError("图片格式不支持")
    try:
        raw = base64.b64decode(m.group(2))
    except Exception:
        raise ValueError("图片解码失败")
    if not raw or len(raw) > 5 * 1024 * 1024:
        raise ValueError("单张图片不能超过 5MB")
    ext = "png" if m.group(1) == "png" else "jpg"
    name = f"{prefix}_{uuid.uuid4().hex}.{ext}"
    with open(os.path.join(UPLOAD_DIR, name), "wb") as f:
        f.write(raw)
    return "/uploads/" + name


def parse_image_list(raw, prefix, max_n):
    """把 dataURL / 旧路径列表保存为图片，返回地址列表。"""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise ValueError("图片数据格式错误")
    if len(raw) > max_n:
        raise ValueError(f"最多上传 {max_n} 张照片")
    return [save_image(v, prefix) for v in raw]


def parse_json_list(text):
    try:
        v = json.loads(text or "[]")
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def order_to_dict(order, db, with_items=True):
    d = dict(order)
    d["photos"] = parse_json_list(d.get("photos"))
    d["settle_photos"] = parse_json_list(d.get("settle_photos"))
    d["other_fees"] = parse_json_list(d.get("other_fees"))
    d["signature"] = d.get("signature") or ""
    for k in ("meal_unit", "billing_type", "cashier_name", "review_note", "settle_no", "deducted_by"):
        d[k] = d.get(k) or ""
    for k in ("meal_standard", "wine_fee", "meal_fee", "other_fee", "total_fee"):
        d[k] = round(float(d.get(k) or 0), 2)
    d["headcount"] = int(d.get("headcount") or 0)
    if with_items:
        rows = db.execute(
            """SELECT t.*, COALESCE(i.sale_price, 0) AS cur_sale_price, COALESCE(i.photo, '') AS cur_photo
               FROM temp_order_items t LEFT JOIN items i ON i.id = t.item_id
               WHERE t.order_id = ? ORDER BY t.id""",
            (order["id"],),
        ).fetchall()
        items = []
        for r in rows:
            it = dict(r)
            cur = it.pop("cur_sale_price", 0) or 0
            cur_photo = it.pop("cur_photo", "") or ""
            # 已提交结算的用结算时快照售价；未结算的显示当前售价（仅售价，绝不返回进价）
            if not it.get("sale_price"):
                it["sale_price"] = round(float(cur), 2)
            # 照片快照优先；旧单据未存快照时回退取商品当前照片
            if not it.get("photo"):
                it["photo"] = cur_photo
            items.append(it)
        d["items"] = items
        d["item_count"] = len(items)
        d["total_out"] = round(sum(r["out_qty"] for r in items), 2)
        d["total_used"] = round(sum(r["used_qty"] for r in items), 2)
        d["logs"] = [dict(r) for r in db.execute(
            "SELECT * FROM settlement_logs WHERE order_id = ? ORDER BY id", (order["id"],)
        ).fetchall()]
        appends = []
        for a in db.execute(
            "SELECT * FROM order_appends WHERE order_id = ? ORDER BY id", (order["id"],)
        ).fetchall():
            ad = dict(a)
            ad["signature"] = ad.get("signature") or ""
            ad["items"] = [dict(r) for r in db.execute(
                "SELECT * FROM order_append_items WHERE append_id = ? ORDER BY id", (a["id"],)
            ).fetchall()]
            appends.append(ad)
        d["appends"] = appends
    return d


def parse_out_items(raw_items, db):
    """校验并解析出库明细，返回 [(item_id, item_name, category, unit, out_qty), ...]。"""
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("请至少添加一项酒水")
    parsed = []
    for row in raw_items:
        try:
            item_id = int(row.get("item_id"))
        except (ValueError, TypeError):
            raise ValueError("明细数据格式错误")
        out_qty = parse_int_qty(row.get("out_qty"), "出库数量", minimum=1)
        it = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not it:
            raise ValueError(f"库存条目 {item_id} 不存在")
        parsed.append((item_id, it["name"], it["category"], it["unit"], out_qty, it["photo"] or ""))
    return parsed


@app.get("/api/temp-orders")
@login_required
def api_list_temp_orders():
    db = get_db()
    status = (request.args.get("status") or "").strip()
    date = (request.args.get("date") or "").strip()
    room = (request.args.get("room") or "").strip()
    unfinished = ("open", "pending", "rejected", "approved")
    sql = "SELECT * FROM temp_orders WHERE 1=1"
    params = []
    if status in ("open", "pending", "rejected", "settled", "approved"):
        sql += " AND status = ?"
        params.append(status)
    # 待结算 / 待审核 / 已驳回 / 待扣库：一律显示全部未完成任务，不受日期筛选影响
    if date and status not in unfinished:
        sql += " AND bill_date = ?"
        params.append(date)
    if room:
        sql += " AND room_name = ?"
        params.append(room)
    sql += " ORDER BY bill_date DESC, id DESC"
    rows = db.execute(sql, params).fetchall()
    return jsonify({"ok": True, "orders": [order_to_dict(r, db) for r in rows]})


@app.get("/api/temp-orders/meta")
@login_required
def api_temp_order_meta():
    """出库单快捷选项：历史用餐单位、历史厅房、上一单出库明细（新建单据自动复制）。"""
    db = get_db()
    units = [r["meal_unit"] for r in db.execute(
        """SELECT meal_unit, MAX(id) AS mid FROM temp_orders
           WHERE meal_unit != '' GROUP BY meal_unit ORDER BY mid DESC LIMIT 20"""
    ).fetchall()]
    # 已废弃的历史厅房不再作为候选项（历史单据本身保留，不影响查询与详情）
    retired_rooms = ("牡丹厅",)
    rooms = [r["room_name"] for r in db.execute(
        """SELECT room_name, MAX(id) AS mid FROM temp_orders
           WHERE room_name != '' GROUP BY room_name ORDER BY mid DESC LIMIT 60"""
    ).fetchall() if r["room_name"] not in retired_rooms][:30]
    # 上一单明细：取最近一张仍有有效库存条目的单据，供新建出库单自动复制
    last_items = []
    for ord_row in db.execute("SELECT id FROM temp_orders ORDER BY id DESC LIMIT 20").fetchall():
        rows = db.execute(
            """SELECT t.item_id, t.item_name, t.category, t.out_qty, t.unit
               FROM temp_order_items t JOIN items i ON i.id = t.item_id
               WHERE t.order_id = ? ORDER BY t.id""",
            (ord_row["id"],),
        ).fetchall()
        if rows:
            last_items = [dict(r) for r in rows]
            break
    return jsonify({"ok": True, "meal_units": units, "rooms": rooms, "last_items": last_items})


@app.get("/api/temp-orders/<int:order_id>")
@login_required
def api_get_temp_order(order_id):
    db = get_db()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


@app.post("/api/temp-orders")
@staff_required
def api_create_temp_order():
    data = request.get_json(silent=True) or {}
    bill_date = str(data.get("bill_date") or "").strip()
    room_name = str(data.get("room_name") or "").strip()
    meal_unit = str(data.get("meal_unit") or "").strip()[:40]
    note = str(data.get("note") or "").strip()
    if not bill_date or not room_name:
        return jsonify({"ok": False, "error": "用餐日期、厅房名为必填"}), 400
    if len(room_name) > 30:
        return jsonify({"ok": False, "error": "厅房名过长"}), 400
    if not data.get("signature"):
        return jsonify({"ok": False, "error": "请使用人签字"}), 400
    db = get_db()
    try:
        parsed = parse_out_items(data.get("items"), db)
        signature = save_image(data.get("signature"), "sig")
        photos = parse_image_list(data.get("photos"), "ph", MAX_PHOTOS)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    ts = now()
    cur = db.execute(
        """INSERT INTO temp_orders
           (bill_date, user_name, room_name, meal_unit, status, note, operator, created_at, signature, photos)
           VALUES (?, '', ?, ?, 'open', ?, ?, ?, ?, ?)""",
        (bill_date, room_name, meal_unit, note, session.get("username"), ts, signature, json.dumps(photos)),
    )
    oid = cur.lastrowid
    for item_id, name, category, unit, out_qty, photo in parsed:
        db.execute(
            """INSERT INTO temp_order_items (order_id, item_id, item_name, category, unit, out_qty, photo)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (oid, item_id, name, category, unit, out_qty, photo),
        )
    db.commit()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (oid,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


@app.put("/api/temp-orders/<int:order_id>")
@staff_required
def api_update_temp_order(order_id):
    """仅未结算单据可修改（日期/厅房/备注/明细/签字/照片）。"""
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] != "open":
        return jsonify({"ok": False, "error": "已结算单据不可修改"}), 400
    data = request.get_json(silent=True) or {}
    bill_date = str(data.get("bill_date") or order["bill_date"]).strip()
    room_name = str(data.get("room_name") or order["room_name"]).strip()
    meal_unit = str(data.get("meal_unit") if "meal_unit" in data else (order["meal_unit"] or "")).strip()[:40]
    note = str(data.get("note") if "note" in data else order["note"]).strip()
    if not bill_date or not room_name:
        return jsonify({"ok": False, "error": "用餐日期、厅房名为必填"}), 400
    if len(room_name) > 30:
        return jsonify({"ok": False, "error": "厅房名过长"}), 400
    sig_raw = data.get("signature") if "signature" in data else order["signature"]
    if not sig_raw:
        return jsonify({"ok": False, "error": "请使用人签字"}), 400
    try:
        signature = save_image(sig_raw, "sig")
        if "photos" in data:
            photos = parse_image_list(data.get("photos"), "ph", MAX_PHOTOS)
        else:
            photos = parse_json_list(order["photos"])
        if "items" in data:
            parsed = parse_out_items(data.get("items"), db)
        else:
            parsed = None
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    if parsed is not None:
        db.execute("DELETE FROM temp_order_items WHERE order_id = ?", (order_id,))
        for item_id, name, category, unit, out_qty, photo in parsed:
            db.execute(
                """INSERT INTO temp_order_items (order_id, item_id, item_name, category, unit, out_qty, photo)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (order_id, item_id, name, category, unit, out_qty, photo),
            )
    db.execute(
        "UPDATE temp_orders SET bill_date=?, room_name=?, meal_unit=?, note=?, signature=?, photos=? WHERE id=?",
        (bill_date, room_name, meal_unit, note, signature, json.dumps(photos), order_id),
    )
    db.commit()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


@app.post("/api/temp-orders/<int:order_id>/settle")
@staff_required
def api_settle_temp_order(order_id):
    """结算：按实际使用量（出库-退回）扣减库存，写入出入库记录。"""
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] != "open":
        return jsonify({"ok": False, "error": "该单据已结算"}), 400
    data = request.get_json(silent=True) or {}
    returns = data.get("returns") or []
    if not isinstance(returns, list):
        return jsonify({"ok": False, "error": "退回数据格式错误"}), 400
    # 明细 id -> (out_qty, item_id)
    detail = {}
    for r in db.execute("SELECT * FROM temp_order_items WHERE order_id = ?", (order_id,)).fetchall():
        detail[r["id"]] = r
    # 校验退回数量，并预计算使用量
    plans = []
    for ret in returns:
        try:
            rid = int(ret.get("id"))
        except (ValueError, TypeError):
            return jsonify({"ok": False, "error": "退回数据格式错误"}), 400
        if rid not in detail:
            continue
        try:
            return_qty = parse_int_qty(ret.get("return_qty", 0), "退回数量", minimum=0)
        except ValueError as e:
            msg = str(e)
            r = detail[rid]
            return jsonify({"ok": False, "error": f"{r['item_name']}：{msg}"}), 400
        r = detail[rid]
        if return_qty > r["out_qty"]:
            return jsonify({"ok": False, "error": f"{r['item_name']} 退回数量超过出库数量"}), 400
        used = int(round(r["out_qty"] - return_qty))
        plans.append((rid, r, return_qty, used))
    # 未提交退回的明细按 0 退回处理
    covered = {p[0] for p in plans}
    for rid, r in detail.items():
        if rid not in covered:
            plans.append((rid, r, 0.0, round(r["out_qty"], 2)))

    # 预校验库存是否足够扣减（同一酒水可能分多行出库，按合计需求校验）
    need = {}
    name_of = {}
    for rid, r, return_qty, used in plans:
        if used > 0 and r["item_id"] is not None:
            need[r["item_id"]] = round(need.get(r["item_id"], 0) + used, 2)
            name_of[r["item_id"]] = r["item_name"]
    for item_id, total_need in need.items():
        cur_item = db.execute("SELECT quantity FROM items WHERE id = ?", (item_id,)).fetchone()
        if cur_item and cur_item["quantity"] < total_need:
            return jsonify({
                "ok": False,
                "error": f"{name_of[item_id]} 当前库存 {cur_item['quantity']:g} 不足扣减使用量 {total_need:g}，请先核对"
            }), 400
    # 结算现场拍照留痕（可选）
    try:
        settle_photos = parse_image_list(data.get("photos"), "sp", MAX_PHOTOS)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    ts = now()
    for rid, r, return_qty, used in plans:
        db.execute(
            "UPDATE temp_order_items SET return_qty=?, used_qty=? WHERE id=?",
            (return_qty, used, rid),
        )
        if used > 0 and r["item_id"] is not None:
            cur_item = db.execute("SELECT quantity FROM items WHERE id = ?", (r["item_id"],)).fetchone()
            if cur_item:
                before = cur_item["quantity"]
                after = round(before - used, 2)
                db.execute("UPDATE items SET quantity=?, updated_at=? WHERE id=?", (after, ts, r["item_id"]))
                db.execute(
                    """INSERT INTO transactions (item_id, item_name, type, quantity, before, after, note, operator, created_at)
                       VALUES (?, ?, 'out', ?, ?, ?, ?, ?, ?)""",
                    (r["item_id"], r["item_name"], used, before, after,
                     f"临时出库单结算-{order['room_name']}-{order['bill_date']}",
                     session.get("username"), ts),
                )
    db.execute(
        "UPDATE temp_orders SET status='settled', settled_at=?, settle_photos=? WHERE id=?",
        (ts, json.dumps(settle_photos), order_id),
    )
    db.commit()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


BILLING_TYPES = ("挂账", "免单", "内部", "现金", "扫码")


def parse_money(raw, label):
    try:
        v = float(raw if raw not in (None, "") else 0)
    except (ValueError, TypeError):
        raise ValueError(f"{label}必须是数字")
    if v < 0:
        raise ValueError(f"{label}不能为负数")
    return round(v, 2)


@app.post("/api/temp-orders/<int:order_id>/settlement")
@settle_required
def api_submit_settlement(order_id):
    """结算员/管理员录入退回数量与费用，提交库管员审核（不扣库存）。"""
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] not in ("open", "rejected"):
        return jsonify({"ok": False, "error": "当前状态不可提交结算（仅待结算 / 已驳回单据可提交）"}), 400
    data = request.get_json(silent=True) or {}
    detail = {r["id"]: r for r in db.execute(
        "SELECT * FROM temp_order_items WHERE order_id = ?", (order_id,)
    ).fetchall()}
    returns = data.get("returns") or []
    if not isinstance(returns, list):
        return jsonify({"ok": False, "error": "退回数据格式错误"}), 400
    plans = []
    covered = set()
    for ret in returns:
        try:
            rid = int(ret.get("id"))
        except (ValueError, TypeError):
            return jsonify({"ok": False, "error": "退回数据格式错误"}), 400
        if rid not in detail:
            continue
        r = detail[rid]
        try:
            return_qty = parse_int_qty(ret.get("return_qty", 0), "退回数量", minimum=0)
        except ValueError as e:
            return jsonify({"ok": False, "error": f"{r['item_name']}：{e}"}), 400
        if return_qty > r["out_qty"]:
            return jsonify({"ok": False, "error": f"{r['item_name']} 退回数量超过出库数量"}), 400
        used = int(round(r["out_qty"] - return_qty))
        plans.append((r, return_qty, used))
        covered.add(rid)
    # 未提交退回的明细按 0 退回（全部使用）处理
    for rid, r in detail.items():
        if rid not in covered:
            plans.append((r, 0, int(round(r["out_qty"]))))

    try:
        meal_standard = parse_money(data.get("meal_standard"), "餐标")
        headcount = parse_int_qty(data.get("headcount", 0), "用餐人数", minimum=0)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    billing_type = str(data.get("billing_type") or "").strip()
    if billing_type not in BILLING_TYPES:
        return jsonify({"ok": False, "error": "请选择结算类型：挂账 / 免单 / 内部 / 现金 / 扫码"}), 400
    raw_other = data.get("other_fees") or []
    if not isinstance(raw_other, list) or len(raw_other) > 20:
        return jsonify({"ok": False, "error": "其他费用数据格式错误"}), 400
    other_fees = []
    for item in raw_other:
        if not isinstance(item, dict):
            return jsonify({"ok": False, "error": "其他费用数据格式错误"}), 400
        name = str(item.get("name") or "").strip()[:30]
        if not name:
            return jsonify({"ok": False, "error": "其他费用请填写名称"}), 400
        try:
            amount = parse_money(item.get("amount"), "其他费用金额")
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        other_fees.append({"name": name, "amount": amount})
    try:
        settle_photos = parse_image_list(data.get("photos"), "sp", MAX_PHOTOS)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    # 按售价核算酒水费用（仅读取售价，不读取进价）
    wine_fee = 0.0
    price_map = {}
    for r, return_qty, used in plans:
        price = 0.0
        if r["item_id"] is not None:
            it = db.execute("SELECT sale_price FROM items WHERE id = ?", (r["item_id"],)).fetchone()
            if it:
                price = float(it["sale_price"] or 0)
        price_map[r["id"]] = round(price, 2)
        wine_fee += used * price
    wine_fee = round(wine_fee, 2)
    meal_fee = round(meal_standard * headcount, 2)
    other_fee = round(sum(o["amount"] for o in other_fees), 2)
    total_fee = round(wine_fee + meal_fee + other_fee, 2)
    settle_no = order["settle_no"] or f"JS{order['bill_date'].replace('-', '')}-{order_id:04d}"
    ts = now()
    for r, return_qty, used in plans:
        db.execute(
            "UPDATE temp_order_items SET return_qty=?, used_qty=?, sale_price=? WHERE id=?",
            (return_qty, used, price_map.get(r["id"], 0), r["id"]),
        )
    db.execute(
        """UPDATE temp_orders SET status='pending', settle_no=?, billing_type=?, meal_standard=?, headcount=?,
               other_fees=?, cashier_name=?, submitted_at=?, reviewed_by='', reviewed_at=NULL, review_note='',
               wine_fee=?, meal_fee=?, other_fee=?, total_fee=?, settle_photos=? WHERE id=?""",
        (settle_no, billing_type, meal_standard, headcount,
         json.dumps(other_fees, ensure_ascii=False), session.get("username"), ts,
         wine_fee, meal_fee, other_fee, total_fee, json.dumps(settle_photos), order_id),
    )
    action = "resubmit" if order["status"] == "rejected" else "submit"
    db.execute(
        "INSERT INTO settlement_logs (order_id, action, operator, role, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (order_id, action, session.get("username"), session.get("role"),
         f"提交结算，总费用 ¥{total_fee:g}", ts),
    )
    db.commit()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


@app.post("/api/temp-orders/<int:order_id>/review")
@review_required
def api_review_settlement(order_id):
    """管理员审核结算：通过后转为正式出库单（待扣库），不直接扣库存；驳回退回结算员修改。"""
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] != "pending":
        return jsonify({"ok": False, "error": "该单据不在待审核状态"}), 400
    data = request.get_json(silent=True) or {}
    action = str(data.get("action") or "").strip()
    note = str(data.get("note") or "").strip()[:300]
    ts = now()
    if action == "reject":
        if not note:
            return jsonify({"ok": False, "error": "请填写驳回原因"}), 400
        db.execute(
            "UPDATE temp_orders SET status='rejected', reviewed_by=?, reviewed_at=?, review_note=? WHERE id=?",
            (session.get("username"), ts, note, order_id),
        )
        db.execute(
            "INSERT INTO settlement_logs (order_id, action, operator, role, note, created_at) VALUES (?, 'reject', ?, ?, ?, ?)",
            (order_id, session.get("username"), session.get("role"), note, ts),
        )
        db.commit()
        row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
        return jsonify({"ok": True, "order": order_to_dict(row, db)})
    if action != "approve":
        return jsonify({"ok": False, "error": "审核操作必须是 approve 或 reject"}), 400

    settle_no = order["settle_no"] or f"JS{order['bill_date'].replace('-', '')}-{order_id:04d}"
    db.execute(
        """UPDATE temp_orders SET status='approved', settle_no=?, reviewed_by=?,
               reviewed_at=?, review_note=? WHERE id=?""",
        (settle_no, session.get("username"), ts, note, order_id),
    )
    db.execute(
        "INSERT INTO settlement_logs (order_id, action, operator, role, note, created_at) VALUES (?, 'approve', ?, ?, ?, ?)",
        (order_id, session.get("username"), session.get("role"),
         note or "管理员审核通过，已转库管员扣库", ts),
    )
    db.commit()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


@app.post("/api/temp-orders/<int:order_id>/append")
@staff_required
def api_append_temp_order(order_id):
    """待扣库单据追加酒水：数量累加到原明细，经手人独立签字留痕，状态保持 approved。"""
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] != "approved":
        return jsonify({"ok": False, "error": "仅待扣库单据可追加酒水（当前状态不可追加）"}), 400
    data = request.get_json(silent=True) or {}
    if not data.get("signature"):
        return jsonify({"ok": False, "error": "请由追加经手人手写签字"}), 400
    note = str(data.get("note") or "").strip()[:300]
    try:
        parsed = parse_out_items(data.get("items"), db)  # [(item_id, name, category, unit, qty, photo)]
        signature = save_image(data.get("signature"), "sig")
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    # 同一酒水多条追加先合并，避免重复建行
    merged = {}
    for item_id, name, category, unit, out_qty, photo in parsed:
        if item_id in merged:
            merged[item_id]["qty"] += out_qty
        else:
            merged[item_id] = {"name": name, "category": category, "unit": unit,
                               "qty": out_qty, "photo": photo}

    try:
        ts = now()
        cur = db.execute(
            """INSERT INTO order_appends (order_id, operator, role, signature, note, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (order_id, session.get("username"), session.get("role"), signature, note, ts),
        )
        append_id = cur.lastrowid
        price_add = 0.0
        for item_id, m in merged.items():
            db.execute(
                """INSERT INTO order_append_items (append_id, item_id, item_name, category, unit, out_qty, photo)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (append_id, item_id, m["name"], m["category"], m["unit"], m["qty"], m["photo"]),
            )
            # 累加到原明细：同酒水合并到已有行；否则新增一行（追加视同全部使用，退回数 0）
            row = db.execute(
                "SELECT * FROM temp_order_items WHERE order_id=? AND item_id=? ORDER BY id LIMIT 1",
                (order_id, item_id),
            ).fetchone()
            price_row = db.execute("SELECT sale_price FROM items WHERE id=?", (item_id,)).fetchone()
            price = float(price_row["sale_price"] or 0) if price_row else 0.0
            price_add += m["qty"] * price
            if row:
                db.execute(
                    """UPDATE temp_order_items
                       SET out_qty=ROUND(out_qty+?, 2), used_qty=ROUND(used_qty+?, 2), sale_price=?
                       WHERE id=?""",
                    (m["qty"], m["qty"], price, row["id"]),
                )
            else:
                db.execute(
                    """INSERT INTO temp_order_items
                       (order_id, item_id, item_name, category, unit, out_qty, return_qty, used_qty, sale_price, photo)
                       VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)""",
                    (order_id, item_id, m["name"], m["category"], m["unit"],
                     m["qty"], m["qty"], price, m["photo"]),
                )
        # 追加酒水费用计入总额（餐费/其他费用不变）
        wine_fee = round(float(order["wine_fee"] or 0) + price_add, 2)
        total_fee = round(float(order["total_fee"] or 0) + price_add, 2)
        db.execute("UPDATE temp_orders SET wine_fee=?, total_fee=? WHERE id=?",
                   (wine_fee, total_fee, order_id))
        qty_total = round(sum(m["qty"] for m in merged.values()), 2)
        db.execute(
            """INSERT INTO settlement_logs (order_id, action, operator, role, note, created_at)
               VALUES (?, 'append', ?, ?, ?, ?)""",
            (order_id, session.get("username"), session.get("role"),
             note or f"追加经手人签字确认，追加酒水合计 {qty_total:g}，费用 ¥{price_add:g}", ts),
        )
        db.commit()
    except Exception as e:
        db.rollback()
        return jsonify({"ok": False, "error": "追加失败：" + str(e)}), 400
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


@app.post("/api/temp-orders/<int:order_id>/deduct")
@staff_required
def api_deduct_temp_order(order_id):
    """库管员（或管理员）依据管理员审核通过的结算单（正式出库单）扣减库存并生成出库流水。"""
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] == "settled":
        return jsonify({"ok": False, "error": "该单据已扣库完成"}), 400
    if order["status"] != "approved":
        return jsonify({"ok": False, "error": "仅管理员审核通过的结算单可扣库（当前状态不可扣库）"}), 400
    data = request.get_json(silent=True) or {}
    note = str(data.get("note") or "").strip()[:300]

    rows = db.execute("SELECT * FROM temp_order_items WHERE order_id = ? ORDER BY id", (order_id,)).fetchall()
    need = {}
    name_of = {}
    for r in rows:
        used = int(round(r["used_qty"] or 0))
        if used > 0 and r["item_id"] is not None:
            need[r["item_id"]] = need.get(r["item_id"], 0) + used
            name_of[r["item_id"]] = r["item_name"]
    for item_id, total_need in need.items():
        cur = db.execute("SELECT quantity FROM items WHERE id = ?", (item_id,)).fetchone()
        if cur and cur["quantity"] < total_need:
            return jsonify({
                "ok": False,
                "error": f"{name_of[item_id]} 当前库存 {cur['quantity']:g} 不足扣减使用量 {total_need:g}，无法扣库，请先核对",
            }), 400
    settle_no = order["settle_no"] or f"JS{order['bill_date'].replace('-', '')}-{order_id:04d}"
    tx_note = f"临时出库单结算-{order['room_name']}-{order['bill_date']}-{settle_no}"
    ts = now()
    for r in rows:
        used = int(round(r["used_qty"] or 0))
        if used > 0 and r["item_id"] is not None:
            cur = db.execute("SELECT quantity FROM items WHERE id = ?", (r["item_id"],)).fetchone()
            if cur:
                before = cur["quantity"]
                after = round(before - used, 2)
                db.execute("UPDATE items SET quantity=?, updated_at=? WHERE id=?", (after, ts, r["item_id"]))
                db.execute(
                    """INSERT INTO transactions (item_id, item_name, type, quantity, before, after, note, operator, created_at)
                       VALUES (?, ?, 'out', ?, ?, ?, ?, ?, ?)""",
                    (r["item_id"], r["item_name"], used, before, after, tx_note,
                     session.get("username"), ts),
                )
    db.execute(
        "UPDATE temp_orders SET status='settled', settled_at=?, settle_no=?, deducted_by=? WHERE id=?",
        (ts, settle_no, session.get("username"), order_id),
    )
    db.execute(
        "INSERT INTO settlement_logs (order_id, action, operator, role, note, created_at) VALUES (?, 'deduct', ?, ?, ?, ?)",
        (order_id, session.get("username"), session.get("role"),
         note or f"库管员扣库完成，已按实用量扣减库存（出库单 {settle_no}）", ts),
    )
    db.commit()
    row = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"ok": True, "order": order_to_dict(row, db)})


# ----------------------------- 结算单月报汇总（管理员） -----------------------------
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _month_orders(db, month):
    return db.execute(
        "SELECT * FROM temp_orders WHERE bill_date LIKE ? ORDER BY bill_date, id", (month + "%",)
    ).fetchall()


def _monthly_data(db, month):
    rows = _month_orders(db, month)
    counts = {"open": 0, "pending": 0, "approved": 0, "rejected": 0, "settled": 0}
    orders = []
    by_room, by_unit, by_billing, by_item, daily = {}, {}, {}, {}, {}
    summary = {"order_count": 0, "wine_fee": 0.0, "meal_fee": 0.0, "other_fee": 0.0,
               "total_fee": 0.0, "total_used": 0.0}

    def bump(bucket, key, wine, meal, other, total, used):
        b = bucket.setdefault(key, {"key": key, "order_count": 0, "wine_fee": 0.0,
                                    "meal_fee": 0.0, "other_fee": 0.0, "total_fee": 0.0, "total_used": 0.0})
        b["order_count"] += 1
        b["wine_fee"] = round(b["wine_fee"] + wine, 2)
        b["meal_fee"] = round(b["meal_fee"] + meal, 2)
        b["other_fee"] = round(b["other_fee"] + other, 2)
        b["total_fee"] = round(b["total_fee"] + total, 2)
        b["total_used"] = round(b["total_used"] + used, 2)

    for row in rows:
        st = row["status"]
        if st in counts:
            counts[st] += 1
        if st != "settled":
            continue
        o = order_to_dict(row, db)
        summary["order_count"] += 1
        summary["wine_fee"] = round(summary["wine_fee"] + o["wine_fee"], 2)
        summary["meal_fee"] = round(summary["meal_fee"] + o["meal_fee"], 2)
        summary["other_fee"] = round(summary["other_fee"] + o["other_fee"], 2)
        summary["total_fee"] = round(summary["total_fee"] + o["total_fee"], 2)
        summary["total_used"] = round(summary["total_used"] + o["total_used"], 2)
        bump(by_room, o["room_name"] or "未填写", o["wine_fee"], o["meal_fee"], o["other_fee"], o["total_fee"], o["total_used"])
        bump(by_unit, o["meal_unit"] or "未填写", o["wine_fee"], o["meal_fee"], o["other_fee"], o["total_fee"], o["total_used"])
        bump(by_billing, o["billing_type"] or "未填写", o["wine_fee"], o["meal_fee"], o["other_fee"], o["total_fee"], o["total_used"])
        d = daily.setdefault(o["bill_date"], {"key": o["bill_date"], "order_count": 0, "total_fee": 0.0, "wine_fee": 0.0, "total_used": 0.0})
        d["order_count"] += 1
        d["total_fee"] = round(d["total_fee"] + o["total_fee"], 2)
        d["wine_fee"] = round(d["wine_fee"] + o["wine_fee"], 2)
        d["total_used"] = round(d["total_used"] + o["total_used"], 2)
        for it in o["items"]:
            used = float(it.get("used_qty") or 0)
            if used <= 0:
                continue
            key = it["item_name"]
            b = by_item.setdefault(key, {"key": key, "category": it.get("category") or "",
                                         "unit": it.get("unit") or "", "qty": 0.0, "amount": 0.0})
            b["qty"] = round(b["qty"] + used, 2)
            b["amount"] = round(b["amount"] + used * float(it.get("sale_price") or 0), 2)
        orders.append({
            "id": o["id"], "bill_date": o["bill_date"], "room_name": o["room_name"],
            "meal_unit": o["meal_unit"], "settle_no": o["settle_no"],
            "billing_type": o["billing_type"], "wine_fee": o["wine_fee"],
            "meal_fee": o["meal_fee"], "other_fee": o["other_fee"], "total_fee": o["total_fee"],
            "total_used": o["total_used"], "cashier_name": o["cashier_name"],
            "reviewed_by": o["reviewed_by"], "settled_at": o["settled_at"],
        })

    def as_list(bucket, sort_key="total_fee"):
        return sorted(bucket.values(), key=lambda x: (-x[sort_key], str(x["key"])))

    return {
        "month": month,
        "summary": dict(summary, open_count=counts["open"], pending_count=counts["pending"],
                        approved_count=counts["approved"], rejected_count=counts["rejected"],
                        completed_count=counts["settled"]),
        "by_room": as_list(by_room),
        "by_meal_unit": as_list(by_unit),
        "by_billing_type": as_list(by_billing),
        "by_item": sorted(by_item.values(), key=lambda x: (-x["amount"], x["key"])),
        "daily": sorted(daily.values(), key=lambda x: x["key"]),
        "orders": orders,
    }


@app.get("/api/reports/monthly")
@admin_required
def api_monthly_report():
    month = (request.args.get("month") or datetime.now().strftime("%Y-%m")).strip()
    if not MONTH_RE.match(month):
        return jsonify({"ok": False, "error": "月份格式应为 YYYY-MM"}), 400
    return jsonify({"ok": True, "report": _monthly_data(get_db(), month)})


@app.get("/api/reports/monthly/export")
@admin_required
def api_monthly_report_export():
    month = (request.args.get("month") or datetime.now().strftime("%Y-%m")).strip()
    if not MONTH_RE.match(month):
        return jsonify({"ok": False, "error": "月份格式应为 YYYY-MM"}), 400
    db = get_db()
    rows = db.execute(
        "SELECT * FROM temp_orders WHERE bill_date LIKE ? AND status = 'settled' ORDER BY bill_date, id",
        (month + "%",),
    ).fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["日期", "结算单号", "厅房", "用餐单位", "结算类型", "酒水", "单位", "出库数", "退回数",
                "实用量", "售价", "酒水金额", "餐标(元/人)", "用餐人数", "餐费", "其他费用",
                "总费用", "结算员", "审核人", "审核时间"])
    for row in rows:
        o = order_to_dict(row, db)
        other_txt = "；".join(f"{x.get('name', '')} ¥{x.get('amount', 0):g}" for x in o["other_fees"])
        for it in o["items"]:
            used = float(it.get("used_qty") or 0)
            price = float(it.get("sale_price") or 0)
            w.writerow([o["bill_date"], o["settle_no"], o["room_name"], o["meal_unit"],
                        o["billing_type"], it["item_name"], it.get("unit") or "",
                        it["out_qty"], it["return_qty"], used, price, round(used * price, 2),
                        o["meal_standard"], o["headcount"], o["meal_fee"], other_txt,
                        o["total_fee"], o["cashier_name"], o["reviewed_by"], o["settled_at"] or ""])
    data = "\ufeff" + out.getvalue()
    return Response(
        data, mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="settlement-report-{month}.csv"'},
    )


# ----------------------------- 餐饮结算单 日 / 周 / 月 汇总（结算员 / 管理员） -----------------------------
DATE_STR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEK_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _parse_date_str(raw, label="日期"):
    s = str(raw or "").strip()
    if not DATE_STR_RE.match(s):
        raise ValueError(f"{label}格式应为 YYYY-MM-DD")
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{label}不是有效日期")


def _period_range(period, anchor):
    d = _parse_date_str(anchor, "日期")
    if period == "day":
        start = end = d
    elif period == "week":
        start = d - timedelta(days=d.weekday())       # 周一为一周开始
        end = start + timedelta(days=6)
    else:                                              # month
        start = d.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return start, end


def _settlement_summary(db, period, anchor):
    start, end = _period_range(period, anchor)
    start_s, end_s = start.isoformat(), end.isoformat()
    if period == "day":
        label = f"{start_s}（{WEEK_CN[start.weekday()]}）"
    elif period == "week":
        label = f"{start_s} ~ {end_s}"
    else:
        label = f"{start.year}年{start.month}月"
    rows = db.execute(
        "SELECT * FROM temp_orders WHERE bill_date >= ? AND bill_date <= ? ORDER BY bill_date, id",
        (start_s, end_s),
    ).fetchall()
    counts = {"open": 0, "pending": 0, "approved": 0, "rejected": 0, "settled": 0}
    summary = {"order_count": 0, "wine_fee": 0.0, "meal_fee": 0.0, "other_fee": 0.0,
               "total_fee": 0.0, "total_used": 0.0, "headcount": 0}
    by_room, by_unit, by_billing, by_item, daily = {}, {}, {}, {}, {}
    orders = []

    def bump(bucket, key, o):
        b = bucket.setdefault(key, {"key": key, "order_count": 0, "wine_fee": 0.0, "meal_fee": 0.0,
                                    "other_fee": 0.0, "total_fee": 0.0, "total_used": 0.0})
        b["order_count"] += 1
        b["wine_fee"] = round(b["wine_fee"] + o["wine_fee"], 2)
        b["meal_fee"] = round(b["meal_fee"] + o["meal_fee"], 2)
        b["other_fee"] = round(b["other_fee"] + o["other_fee"], 2)
        b["total_fee"] = round(b["total_fee"] + o["total_fee"], 2)
        b["total_used"] = round(b["total_used"] + o["total_used"], 2)

    for row in rows:
        st = row["status"]
        if st in counts:
            counts[st] += 1
        if st != "settled":
            continue
        o = order_to_dict(row, db)
        summary["order_count"] += 1
        summary["wine_fee"] = round(summary["wine_fee"] + o["wine_fee"], 2)
        summary["meal_fee"] = round(summary["meal_fee"] + o["meal_fee"], 2)
        summary["other_fee"] = round(summary["other_fee"] + o["other_fee"], 2)
        summary["total_fee"] = round(summary["total_fee"] + o["total_fee"], 2)
        summary["total_used"] = round(summary["total_used"] + o["total_used"], 2)
        summary["headcount"] += o["headcount"]
        bump(by_room, o["room_name"] or "未填写", o)
        bump(by_unit, o["meal_unit"] or "未填写", o)
        bump(by_billing, o["billing_type"] or "未填写", o)
        wd = WEEK_CN[datetime.strptime(o["bill_date"], "%Y-%m-%d").weekday()]
        d = daily.setdefault(o["bill_date"], {"key": o["bill_date"], "weekday": wd, "order_count": 0,
                                              "wine_fee": 0.0, "meal_fee": 0.0, "other_fee": 0.0,
                                              "total_fee": 0.0, "total_used": 0.0})
        d["order_count"] += 1
        d["wine_fee"] = round(d["wine_fee"] + o["wine_fee"], 2)
        d["meal_fee"] = round(d["meal_fee"] + o["meal_fee"], 2)
        d["other_fee"] = round(d["other_fee"] + o["other_fee"], 2)
        d["total_fee"] = round(d["total_fee"] + o["total_fee"], 2)
        d["total_used"] = round(d["total_used"] + o["total_used"], 2)
        for it in o["items"]:
            used = float(it.get("used_qty") or 0)
            if used <= 0:
                continue
            key = it["item_name"]
            b = by_item.setdefault(key, {"key": key, "category": it.get("category") or "",
                                         "unit": it.get("unit") or "", "qty": 0.0, "amount": 0.0})
            b["qty"] = round(b["qty"] + used, 2)
            b["amount"] = round(b["amount"] + used * float(it.get("sale_price") or 0), 2)
        orders.append({
            "id": o["id"], "bill_date": o["bill_date"], "room_name": o["room_name"],
            "meal_unit": o["meal_unit"], "settle_no": o["settle_no"],
            "billing_type": o["billing_type"], "wine_fee": o["wine_fee"],
            "meal_fee": o["meal_fee"], "other_fee": o["other_fee"], "total_fee": o["total_fee"],
            "total_used": o["total_used"], "headcount": o["headcount"],
            "cashier_name": o["cashier_name"], "reviewed_by": o["reviewed_by"],
            "settled_at": o["settled_at"],
        })

    def as_list(bucket, sort_key="total_fee"):
        return sorted(bucket.values(), key=lambda x: (-x[sort_key], str(x["key"])))

    return {
        "period": period,
        "anchor_date": anchor,
        "start_date": start_s,
        "end_date": end_s,
        "label": label,
        "summary": dict(summary, open_count=counts["open"], pending_count=counts["pending"],
                        approved_count=counts["approved"], rejected_count=counts["rejected"],
                        completed_count=counts["settled"]),
        "by_room": as_list(by_room),
        "by_meal_unit": as_list(by_unit),
        "by_billing_type": as_list(by_billing),
        "by_item": sorted(by_item.values(), key=lambda x: (-x["amount"], x["key"])),
        "daily": sorted(daily.values(), key=lambda x: x["key"]),
        "orders": orders,
    }


def _settlement_report_params():
    period = (request.args.get("period") or "day").strip()
    if period not in ("day", "week", "month"):
        raise ValueError("period 只能是 day / week / month")
    anchor = (request.args.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()
    _parse_date_str(anchor, "日期")
    return period, anchor


@app.get("/api/reports/settlements")
@settle_required
def api_settlement_report():
    try:
        period, anchor = _settlement_report_params()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "report": _settlement_summary(get_db(), period, anchor)})


@app.get("/api/reports/settlements/export")
@settle_required
def api_settlement_report_export():
    try:
        period, anchor = _settlement_report_params()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    start, end = _period_range(period, anchor)
    db = get_db()
    rows = db.execute(
        "SELECT * FROM temp_orders WHERE bill_date >= ? AND bill_date <= ? AND status = 'settled' ORDER BY bill_date, id",
        (start.isoformat(), end.isoformat()),
    ).fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["日期", "结算单号", "厅房", "用餐单位", "结算类型", "酒水", "单位", "出库数", "退回数",
                "实用量", "售价", "酒水金额", "餐标(元/人)", "用餐人数", "餐费", "其他费用",
                "总费用", "结算员", "审核人", "审核时间"])
    for row in rows:
        o = order_to_dict(row, db)
        other_txt = "；".join(f"{x.get('name', '')} ¥{x.get('amount', 0):g}" for x in o["other_fees"])
        for it in o["items"]:
            used = float(it.get("used_qty") or 0)
            price = float(it.get("sale_price") or 0)
            w.writerow([o["bill_date"], o["settle_no"], o["room_name"], o["meal_unit"],
                        o["billing_type"], it["item_name"], it.get("unit") or "",
                        it["out_qty"], it["return_qty"], used, price, round(used * price, 2),
                        o["meal_standard"], o["headcount"], o["meal_fee"], other_txt,
                        o["total_fee"], o["cashier_name"], o["reviewed_by"], o["settled_at"] or ""])
    data = "\ufeff" + out.getvalue()
    fname = f"settlement-{period}-{start.isoformat()}_{end.isoformat()}.csv"
    return Response(
        data, mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ----------------------------- v1.0.1：日加补贴（结算员登记 / 管理员确认审核） -----------------------------
SUBSIDY_TYPES = ("日加补贴", "值班")
SUBSIDY_UNIT = 10                                  # 每档 10 元/人·次
# v1.0.4：上午、下午各计一次（可叠加）；中午与服务时段有交集另加一档
SUBSIDY_AM_T2 = 6 * 60 + 55                        # 上午 6:55 前 → 2 档（20 元）
SUBSIDY_AM_T1 = 8 * 60 + 55                        # 上午 8:55 前 → 1 档（10 元）
SUBSIDY_PM_T1 = 21 * 60 + 5                        # 下午 21:05 后 → 1 档（10 元）
SUBSIDY_PM_T2 = 22 * 60 + 35                       # 下午 22:35 后 → 2 档（20 元）
SUBSIDY_NOON_START = 13 * 60 + 35                  # 中午时段起 13:35
SUBSIDY_NOON_END = 15 * 60 + 55                    # 中午时段止 15:55
OT_DAY_STATUS_TEXT = {"unsubmitted": "待提交", "pending": "待管理员确认", "approved": "已确认", "rejected": "已驳回"}
HM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _ot_parse_hm(raw, label):
    s = str(raw or "").strip()
    m = HM_RE.match(s)
    if not m:
        raise ValueError(f"{label}格式应为 HH:MM，如 08:29")
    return int(m.group(1)) * 60 + int(m.group(2)), f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def calc_subsidy(ot_type, start_raw="", end_raw=""):
    """计算每人每次补贴金额，返回 (amount, tier, start_txt, end_txt, desc)。

    规则（以对客服务起止时间为计算点，每档 10 元/人·次，各项可叠加）：
    - 值班：固定 1 档 10 元。
    - 日加补贴：
      上午（看开始时间）：6:55 前 2 档；6:55 后至 8:55 前 1 档；
      下午（看结束时间）：21:05 后 1 档；22:35 后 2 档；
      中午：服务时段与 13:35–15:55 有交集，另加 1 档。
    """
    if ot_type == "值班":
        return SUBSIDY_UNIT, 1, "", "", "值班 10 元/人·次"
    if ot_type != "日加补贴":
        raise ValueError("补贴类型只能是 日加补贴 / 值班")
    s_min, s_txt = _ot_parse_hm(start_raw, "开始时间")
    e_min, e_txt = _ot_parse_hm(end_raw, "结束时间")
    parts = []
    tier = 0
    if s_min <= SUBSIDY_AM_T2:
        tier += 2
        parts.append("上午6:55前 20元")
    elif s_min <= SUBSIDY_AM_T1:
        tier += 1
        parts.append("上午8:55前 10元")
    if e_min >= SUBSIDY_PM_T2:
        tier += 2
        parts.append("下午22:35后 20元")
    elif e_min >= SUBSIDY_PM_T1:
        tier += 1
        parts.append("下午21:05后 10元")
    if s_min <= e_min and s_min <= SUBSIDY_NOON_END and e_min >= SUBSIDY_NOON_START:
        tier += 1
        parts.append("中午13:35-15:55 10元")
    if tier == 0:
        raise ValueError("对客服务时间未达到补贴时段（上午8:55前 / 下午21:05后 / 中午13:35-15:55）")
    desc = " + ".join(parts) + f" = {tier * SUBSIDY_UNIT} 元/人·次"
    return tier * SUBSIDY_UNIT, tier, s_txt, e_txt, desc


def overtime_to_dict(row):
    d = dict(row)
    d["amount"] = round(float(d.get("amount") or 0), 2)
    d["tier"] = int(d.get("tier") or 0)
    for k in ("batch_no", "start_time", "end_time", "note", "operator"):
        d[k] = d.get(k) or ""
    # 旧版（v6）加班记录没有批次号，前端按只读旧记录展示
    d["legacy"] = not bool(d.get("batch_no"))
    try:
        d["photos"] = json.loads(d.get("photos") or "[]")
    except Exception:
        d["photos"] = []
    return d


def _ot_day_review(db, date):
    row = db.execute("SELECT * FROM ot_day_reviews WHERE work_date = ?", (date,)).fetchone()
    if row:
        d = dict(row)
    else:
        d = {"work_date": date, "status": "unsubmitted", "submitted_by": "", "submitted_at": "",
             "reviewed_by": "", "reviewed_at": "", "note": ""}
    d["status_text"] = OT_DAY_STATUS_TEXT.get(d["status"], d["status"])
    return d


def _ot_day_review_map(db, month):
    return {r["work_date"]: dict(r) for r in db.execute(
        "SELECT * FROM ot_day_reviews WHERE work_date LIKE ?", (month + "%",)).fetchall()}


def _ot_reset_day_review(db, date):
    """记录发生变动后重置当日提交状态：待确认/已驳回 → 待提交；已确认日期已在上层拦截。"""
    cnt = db.execute("SELECT COUNT(*) FROM overtime_records WHERE work_date = ?", (date,)).fetchone()[0]
    if cnt == 0:
        db.execute("DELETE FROM ot_day_reviews WHERE work_date = ? AND status != 'approved'", (date,))
    else:
        db.execute("DELETE FROM ot_day_reviews WHERE work_date = ? AND status != 'approved'", (date,))


def _ot_ensure_day_unlocked(db, date):
    rv = _ot_day_review(db, date)
    if rv["status"] == "approved":
        raise ValueError(f"{date} 的日加补贴汇总已由管理员确认，不能再修改")
    return rv


def _ot_roster_names(db):
    return {r["name"] for r in db.execute("SELECT name FROM ot_persons").fetchall()}


def _ot_validate_persons(db, data):
    raw = data.get("persons")
    if raw is None and data.get("person_name"):
        raw = [data.get("person_name")]
    if not isinstance(raw, list):
        raise ValueError("请选择补贴人员")
    names = []
    for x in raw:
        nm = str(x or "").strip()[:30]
        if nm and nm not in names:
            names.append(nm)
    if not names:
        raise ValueError("请至少勾选一名补贴人员")
    roster = _ot_roster_names(db)
    missing = [n for n in names if n not in roster]
    if missing:
        raise ValueError("以下人员不在人员名单中，请先在“人员名单”录入：" + "、".join(missing))
    return names


def _ot_parse_payload(db, data):
    work_date = _parse_date_str(data.get("work_date"), "补贴日期").isoformat()
    ot_type = str(data.get("type") or data.get("ot_type") or "日加补贴").strip()
    amount, tier, s_txt, e_txt, desc = calc_subsidy(ot_type, data.get("start_time"), data.get("end_time"))
    persons = _ot_validate_persons(db, data)
    note = str(data.get("note") or "").strip()[:120]
    photos = parse_image_list(data.get("photos"), "ot", 4)
    return {"work_date": work_date, "ot_type": ot_type, "amount": amount, "tier": tier,
            "start_time": s_txt, "end_time": e_txt, "desc": desc, "persons": persons,
            "note": note, "photos": photos}


def _overtime_rows(db, month, keyword="", date=None):
    sql = "SELECT * FROM overtime_records WHERE work_date LIKE ?"
    params = [month + "%"]
    if date:
        sql += " AND work_date = ?"
        params.append(date)
    if keyword:
        sql += " AND (person_name LIKE ? OR note LIKE ? OR ot_type LIKE ?)"
        like = "%" + keyword + "%"
        params += [like, like, like]
    sql += " ORDER BY work_date DESC, id DESC"
    return db.execute(sql, params).fetchall()


def _ot_summary(records, day_map):
    total_amount = round(sum(r["amount"] for r in records), 2)
    approved = round(sum(r["amount"] for r in records
                         if day_map.get(r["work_date"], {}).get("status") == "approved"), 2)
    by_person, by_type = {}, {}
    for r in records:
        b = by_person.setdefault(r["person_name"], {"key": r["person_name"], "count": 0, "amount": 0.0})
        b["count"] += 1
        b["amount"] = round(b["amount"] + r["amount"], 2)
        t = by_type.setdefault(r["ot_type"], {"key": r["ot_type"], "count": 0, "amount": 0.0})
        t["count"] += 1
        t["amount"] = round(t["amount"] + r["amount"], 2)
    return {
        "count": len(records),
        "total_amount": total_amount,
        "approved_amount": approved,
        "pending_amount": round(total_amount - approved, 2),
        "by_person": sorted(by_person.values(), key=lambda x: (-x["amount"], x["key"])),
        "by_type": sorted(by_type.values(), key=lambda x: (-x["amount"], x["key"])),
    }


def _ot_days(db, month, records):
    by_date = {}
    for r in records:
        b = by_date.setdefault(r["work_date"], {"count": 0, "total_amount": 0.0})
        b["count"] += 1
        b["total_amount"] = round(b["total_amount"] + r["amount"], 2)
    dates = set(by_date.keys())
    for rv in db.execute("SELECT work_date FROM ot_day_reviews WHERE work_date LIKE ?", (month + "%",)).fetchall():
        dates.add(rv["work_date"])
    days = []
    for date in sorted(dates, reverse=True):
        rv = _ot_day_review(db, date)
        rec = by_date.get(date, {"count": 0, "total_amount": 0.0})
        days.append({
            "date": date, "count": rec["count"], "total_amount": rec["total_amount"],
            "status": rv["status"], "status_text": rv["status_text"],
            "submitted_by": rv["submitted_by"], "submitted_at": rv["submitted_at"],
            "reviewed_by": rv["reviewed_by"], "reviewed_at": rv["reviewed_at"], "note": rv["note"],
        })
    return days


@app.get("/api/overtime")
@settle_required
def api_list_overtime():
    month = (request.args.get("month") or datetime.now().strftime("%Y-%m")).strip()
    if not MONTH_RE.match(month):
        return jsonify({"ok": False, "error": "月份格式应为 YYYY-MM"}), 400
    keyword = (request.args.get("keyword") or "").strip()
    db = get_db()
    records = [overtime_to_dict(r) for r in _overtime_rows(db, month, keyword)]
    day_map = _ot_day_review_map(db, month)
    for r in records:
        st = day_map.get(r["work_date"], {}).get("status", "unsubmitted")
        r["day_status"] = st
        r["day_status_text"] = OT_DAY_STATUS_TEXT.get(st, st)
    return jsonify({"ok": True, "month": month, "records": records,
                    "summary": _ot_summary(records, day_map), "days": _ot_days(db, month, records)})


@app.post("/api/overtime")
@settle_required
def api_create_overtime():
    data = request.get_json(silent=True) or {}
    db = get_db()
    try:
        f = _ot_parse_payload(db, data)
        _ot_ensure_day_unlocked(db, f["work_date"])
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    batch_no = uuid.uuid4().hex[:12]
    ts = now()
    ids = []
    for nm in f["persons"]:
        cur = db.execute(
            """INSERT INTO overtime_records
               (person_name, work_date, ot_type, hours, base_rate, multiplier, amount, note, operator,
                created_at, updated_at, batch_no, start_time, end_time, tier, photos)
               VALUES (?, ?, ?, 0, 0, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (nm, f["work_date"], f["ot_type"], f["amount"], f["note"], session.get("username", ""),
             ts, ts, batch_no, f["start_time"], f["end_time"], f["tier"], json.dumps(f["photos"], ensure_ascii=False)),
        )
        ids.append(cur.lastrowid)
    _ot_reset_day_review(db, f["work_date"])
    db.commit()
    rows = [overtime_to_dict(db.execute("SELECT * FROM overtime_records WHERE id = ?", (i,)).fetchone()) for i in ids]
    return jsonify({"ok": True, "batch_no": batch_no, "records": rows,
                    "amount_per_person": f["amount"],
                    "total_amount": round(f["amount"] * len(f["persons"]), 2),
                    "tier": f["tier"], "desc": f["desc"]})


@app.put("/api/overtime/batch/<batch_no>")
@settle_required
def api_update_overtime_batch(batch_no):
    db = get_db()
    old = db.execute("SELECT * FROM overtime_records WHERE batch_no = ? ORDER BY id", (batch_no,)).fetchall()
    if not old:
        return jsonify({"ok": False, "error": "补贴批次不存在"}), 404
    old_dates = {r["work_date"] for r in old}
    try:
        f = _ot_parse_payload(db, request.get_json(silent=True) or {})
        for d in old_dates | {f["work_date"]}:
            _ot_ensure_day_unlocked(db, d)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    created_at = old[0]["created_at"]
    db.execute("DELETE FROM overtime_records WHERE batch_no = ?", (batch_no,))
    ts = now()
    ids = []
    for nm in f["persons"]:
        cur = db.execute(
            """INSERT INTO overtime_records
               (person_name, work_date, ot_type, hours, base_rate, multiplier, amount, note, operator,
                created_at, updated_at, batch_no, start_time, end_time, tier, photos)
               VALUES (?, ?, ?, 0, 0, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (nm, f["work_date"], f["ot_type"], f["amount"], f["note"], old[0]["operator"],
             created_at, ts, batch_no, f["start_time"], f["end_time"], f["tier"], json.dumps(f["photos"], ensure_ascii=False)),
        )
        ids.append(cur.lastrowid)
    for d in old_dates | {f["work_date"]}:
        _ot_reset_day_review(db, d)
    db.commit()
    rows = [overtime_to_dict(db.execute("SELECT * FROM overtime_records WHERE id = ?", (i,)).fetchone()) for i in ids]
    return jsonify({"ok": True, "batch_no": batch_no, "records": rows,
                    "amount_per_person": f["amount"],
                    "total_amount": round(f["amount"] * len(f["persons"]), 2),
                    "tier": f["tier"], "desc": f["desc"]})


@app.put("/api/overtime/<int:rid>")
@settle_required
def api_update_overtime(rid):
    db = get_db()
    row = db.execute("SELECT * FROM overtime_records WHERE id = ?", (rid,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "补贴记录不存在"}), 404
    if not row["batch_no"]:
        return jsonify({"ok": False, "error": "旧版加班记录不支持修改，可删除后按日加补贴重新登记"}), 400
    data = request.get_json(silent=True) or {}
    try:
        old_photos = json.loads(row["photos"] or "[]")
    except Exception:
        old_photos = []
    merged = {
        "work_date": data.get("work_date", row["work_date"]),
        "type": data.get("type") or data.get("ot_type") or row["ot_type"],
        "start_time": data.get("start_time", row["start_time"]),
        "end_time": data.get("end_time", row["end_time"]),
        "persons": [data.get("person_name", row["person_name"])],
        "note": data.get("note", row["note"]),
        "photos": data.get("photos", old_photos),
    }
    try:
        f = _ot_parse_payload(db, merged)
        for d in (row["work_date"], f["work_date"]):
            _ot_ensure_day_unlocked(db, d)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db.execute(
        """UPDATE overtime_records SET person_name=?, work_date=?, ot_type=?, amount=?, note=?,
           start_time=?, end_time=?, tier=?, photos=?, updated_at=? WHERE id=?""",
        (f["persons"][0], f["work_date"], f["ot_type"], f["amount"], f["note"],
         f["start_time"], f["end_time"], f["tier"], json.dumps(f["photos"], ensure_ascii=False), now(), rid),
    )
    for d in (row["work_date"], f["work_date"]):
        _ot_reset_day_review(db, d)
    db.commit()
    row = db.execute("SELECT * FROM overtime_records WHERE id = ?", (rid,)).fetchone()
    return jsonify({"ok": True, "record": overtime_to_dict(row)})


@app.delete("/api/overtime/batch/<batch_no>")
@settle_required
def api_delete_overtime_batch(batch_no):
    db = get_db()
    rows = db.execute("SELECT * FROM overtime_records WHERE batch_no = ?", (batch_no,)).fetchall()
    if not rows:
        return jsonify({"ok": False, "error": "补贴批次不存在"}), 404
    dates = {r["work_date"] for r in rows}
    try:
        for d in dates:
            _ot_ensure_day_unlocked(db, d)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db.execute("DELETE FROM overtime_records WHERE batch_no = ?", (batch_no,))
    for d in dates:
        _ot_reset_day_review(db, d)
    db.commit()
    return jsonify({"ok": True, "deleted": len(rows)})


@app.delete("/api/overtime/<int:rid>")
@settle_required
def api_delete_overtime(rid):
    db = get_db()
    row = db.execute("SELECT * FROM overtime_records WHERE id = ?", (rid,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "补贴记录不存在"}), 404
    try:
        _ot_ensure_day_unlocked(db, row["work_date"])
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db.execute("DELETE FROM overtime_records WHERE id = ?", (rid,))
    _ot_reset_day_review(db, row["work_date"])
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/overtime/export")
@settle_required
def api_overtime_export():
    month = (request.args.get("month") or datetime.now().strftime("%Y-%m")).strip()
    if not MONTH_RE.match(month):
        return jsonify({"ok": False, "error": "月份格式应为 YYYY-MM"}), 400
    keyword = (request.args.get("keyword") or "").strip()
    date = (request.args.get("date") or "").strip()
    if date:
        try:
            date = _parse_date_str(date, "日期").isoformat()
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    records = [overtime_to_dict(r) for r in _overtime_rows(db, month, keyword, date or None)]
    status_map = {}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["日期", "姓名", "类型", "开始时间", "结束时间", "档位", "金额(元)", "备注", "登记人", "登记时间", "日汇总状态"])
    for r in records:
        d = r["work_date"]
        if d not in status_map:
            status_map[d] = _ot_day_review(db, d)["status_text"]
        tier_txt = {0: "值班", 1: "一档+10", 2: "双档+20"}.get(r["tier"], "")
        w.writerow([d, r["person_name"], r["ot_type"], r["start_time"], r["end_time"], tier_txt,
                    r["amount"], r["note"], r["operator"], r["created_at"], status_map[d]])
    data = "\ufeff" + out.getvalue()
    fname = f"subsidy-{date}.csv" if date else f"subsidy-{month}.csv"
    return Response(
        data, mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ---------- 日加补贴人员名单（结算员提前录入，登记时直接勾选） ----------
@app.get("/api/overtime/persons")
@settle_required
def api_list_ot_persons():
    rows = get_db().execute("SELECT * FROM ot_persons ORDER BY id").fetchall()
    return jsonify({"ok": True, "persons": [dict(r) for r in rows]})


@app.post("/api/overtime/persons")
@settle_required
def api_add_ot_person():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "请填写人员姓名"}), 400
    if len(name) > 30:
        return jsonify({"ok": False, "error": "姓名过长（最多 30 字）"}), 400
    db = get_db()
    if db.execute("SELECT id FROM ot_persons WHERE name = ?", (name,)).fetchone():
        return jsonify({"ok": False, "error": "该人员已在名单中"}), 400
    ts = now()
    cur = db.execute("INSERT INTO ot_persons (name, created_at) VALUES (?, ?)", (name, ts))
    db.commit()
    return jsonify({"ok": True, "person": {"id": cur.lastrowid, "name": name, "created_at": ts}})


@app.delete("/api/overtime/persons/<int:pid>")
@settle_required
def api_delete_ot_person(pid):
    db = get_db()
    row = db.execute("SELECT id FROM ot_persons WHERE id = ?", (pid,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "人员不存在"}), 404
    db.execute("DELETE FROM ot_persons WHERE id = ?", (pid,))
    db.commit()
    return jsonify({"ok": True})


# ---------- 每日汇总表：结算员提交 → 管理员确认审核 ----------
def _ot_day_summary(db, date):
    rows = [overtime_to_dict(r) for r in db.execute(
        "SELECT * FROM overtime_records WHERE work_date = ? ORDER BY id", (date,)).fetchall()]
    rv = _ot_day_review(db, date)
    by_person = {}
    for r in rows:
        b = by_person.setdefault(r["person_name"], {"name": r["person_name"], "count": 0, "amount": 0.0, "records": []})
        b["count"] += 1
        b["amount"] = round(b["amount"] + r["amount"], 2)
        b["records"].append(r)
    return {"date": date, "review": rv, "count": len(rows),
            "total_amount": round(sum(r["amount"] for r in rows), 2),
            "by_person": list(by_person.values()), "records": rows}


@app.get("/api/overtime/day-summary")
@settle_required
def api_ot_day_summary():
    try:
        date = _parse_date_str(request.args.get("date"), "日期").isoformat()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "summary": _ot_day_summary(get_db(), date)})


@app.get("/api/overtime/day-summary/export")
@settle_required
def api_ot_day_summary_export():
    try:
        date = _parse_date_str(request.args.get("date"), "日期").isoformat()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    s = _ot_day_summary(get_db(), date)
    rv = s["review"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["日加补贴每日汇总表", date])
    w.writerow(["汇总状态", rv["status_text"], "提交人", rv["submitted_by"], "提交时间", rv["submitted_at"],
                "确认人", rv["reviewed_by"], "确认时间", rv["reviewed_at"], "备注", rv["note"]])
    w.writerow([])
    w.writerow(["按人汇总"])
    w.writerow(["姓名", "人次", "金额(元)"])
    for p in s["by_person"]:
        w.writerow([p["name"], p["count"], p["amount"]])
    w.writerow(["合计", s["count"], s["total_amount"]])
    w.writerow([])
    w.writerow(["明细"])
    w.writerow(["日期", "姓名", "类型", "开始时间", "结束时间", "档位", "金额(元)", "备注", "登记人", "登记时间"])
    for r in s["records"]:
        tier_txt = {0: "值班", 1: "一档+10", 2: "双档+20"}.get(r["tier"], "")
        w.writerow([r["work_date"], r["person_name"], r["ot_type"], r["start_time"], r["end_time"], tier_txt,
                    r["amount"], r["note"], r["operator"], r["created_at"]])
    data = "\ufeff" + out.getvalue()
    return Response(
        data, mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="subsidy-day-{date}.csv"'},
    )


@app.post("/api/overtime/day-review")
@settle_required
def api_submit_ot_day():
    data = request.get_json(silent=True) or {}
    try:
        date = _parse_date_str(data.get("date"), "日期").isoformat()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    cnt = db.execute("SELECT COUNT(*) FROM overtime_records WHERE work_date = ?", (date,)).fetchone()[0]
    if cnt == 0:
        return jsonify({"ok": False, "error": "该日暂无补贴记录，无法提交"}), 400
    rv = _ot_day_review(db, date)
    if rv["status"] == "approved":
        return jsonify({"ok": False, "error": "该日汇总已由管理员确认，无需重复提交"}), 400
    ts = now()
    db.execute(
        """INSERT INTO ot_day_reviews (work_date, status, submitted_by, submitted_at, reviewed_by, reviewed_at, note)
           VALUES (?, 'pending', ?, ?, '', '', '')
           ON CONFLICT(work_date) DO UPDATE SET status='pending', submitted_by=excluded.submitted_by,
               submitted_at=excluded.submitted_at, reviewed_by='', reviewed_at='', note=''""",
        (date, session.get("username"), ts),
    )
    db.commit()
    return jsonify({"ok": True, "review": _ot_day_review(db, date)})


def _ot_review_day_action(date, action):
    try:
        date = _parse_date_str(date, "日期").isoformat()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    cnt = db.execute("SELECT COUNT(*) FROM overtime_records WHERE work_date = ?", (date,)).fetchone()[0]
    if cnt == 0:
        return jsonify({"ok": False, "error": "该日暂无补贴记录"}), 400
    rv = _ot_day_review(db, date)
    if rv["status"] == "approved":
        return jsonify({"ok": False, "error": "该日汇总已确认"}), 400
    if rv["status"] != "pending":
        return jsonify({"ok": False, "error": "该日汇总尚未提交，或已驳回待结算员修改"}), 400
    data = request.get_json(silent=True) or {}
    note = str(data.get("note") or "").strip()[:200]
    if action == "reject":
        if not note:
            return jsonify({"ok": False, "error": "请填写驳回原因"}), 400
        status = "rejected"
    else:
        status = "approved"
    ts = now()
    db.execute(
        "UPDATE ot_day_reviews SET status=?, reviewed_by=?, reviewed_at=?, note=? WHERE work_date=?",
        (status, session.get("username"), ts, note, date),
    )
    db.commit()
    return jsonify({"ok": True, "review": _ot_day_review(db, date)})


@app.post("/api/overtime/day-review/<date>/approve")
@admin_required
def api_approve_ot_day(date):
    return _ot_review_day_action(date, "approve")


@app.post("/api/overtime/day-review/<date>/reject")
@admin_required
def api_reject_ot_day(date):
    return _ot_review_day_action(date, "reject")


@app.post("/api/overtime/day-review/<date>/reopen")
@admin_required
def api_reopen_ot_day(date):
    """管理员撤销当日汇总确认（用于更正后重新修改/提交/审核）。"""
    try:
        date = _parse_date_str(date, "日期").isoformat()
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    rv = _ot_day_review(db, date)
    if rv["status"] != "approved":
        return jsonify({"ok": False, "error": "仅已确认的汇总可撤销确认"}), 400
    db.execute(
        "UPDATE ot_day_reviews SET status='unsubmitted', reviewed_by='', reviewed_at='', note=? WHERE work_date=?",
        (f"管理员撤销确认（{session.get('username')}）", date),
    )
    db.commit()
    return jsonify({"ok": True, "review": _ot_day_review(db, date)})


@app.delete("/api/temp-orders/<int:order_id>")
@admin_required
def api_delete_temp_order(order_id):
    db = get_db()
    order = db.execute("SELECT * FROM temp_orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"ok": False, "error": "单据不存在"}), 404
    if order["status"] != "open":
        return jsonify({"ok": False, "error": "已结算单据不可删除"}), 400
    db.execute("DELETE FROM temp_order_items WHERE order_id = ?", (order_id,))
    db.execute("DELETE FROM temp_orders WHERE id = ?", (order_id,))
    db.commit()
    return jsonify({"ok": True})


# ----------------------------- v5：库存盘点（酒水 / 餐具） -----------------------------
def stocktake_role_allowed(kind):
    role = session.get("role")
    if kind == "tableware":
        return role in ("admin", "cashier")
    return role in ("admin", "keeper")


def stocktake_to_dict(row, db, with_items=True):
    d = dict(row)
    for k in ("profit_qty", "loss_qty", "profit_value", "loss_value"):
        d[k] = round(float(d.get(k) or 0), 2)
    d["kind_label"] = "餐具" if d.get("kind") == "tableware" else "酒水"
    d["rooms"] = list(STOCKTAKE_ROOMS) if d.get("kind") == "tableware" else []
    if with_items:
        if d.get("kind") == "tableware":
            sql = """SELECT s.*, COALESCE(NULLIF(s.photo, ''), t.photo, '') AS cur_photo
                     FROM stocktake_items s LEFT JOIN tableware_items t ON t.id = s.item_id
                     WHERE s.stocktake_id = ? ORDER BY s.id"""
        else:
            sql = """SELECT s.*, COALESCE(NULLIF(s.photo, ''), i.photo, '') AS cur_photo
                     FROM stocktake_items s LEFT JOIN items i ON i.id = s.item_id
                     WHERE s.stocktake_id = ? ORDER BY s.id"""
        rows = db.execute(sql, (row["id"],)).fetchall()
        items = []
        for r in rows:
            it = dict(r)
            cur_photo = it.pop("cur_photo", "") or ""
            if not it.get("photo"):
                it["photo"] = cur_photo
            for k in ("book_qty", "actual_qty", "diff", "price", "diff_value"):
                it[k] = round(float(it.get(k) or 0), 2)
            it["counted"] = bool(it.get("counted"))
            # 餐具盘点：分厅房实盘数（JSON 对象 room -> qty）
            rc = {}
            try:
                raw_rc = json.loads(it.get("room_counts") or "{}")
                if isinstance(raw_rc, dict):
                    for room, q in raw_rc.items():
                        if room in STOCKTAKE_ROOMS:
                            rc[room] = int(round(float(q or 0)))
            except (ValueError, TypeError):
                rc = {}
            it["room_counts"] = rc
            it.pop("cur_photo", None)
            items.append(it)
        d["items"] = items
        d["item_count"] = len(items)
        d["counted_count"] = sum(1 for x in items if x["counted"])
        d["profit_qty"] = round(sum(x["diff"] for x in items if x["diff"] > 0), 2)
        d["loss_qty"] = round(-sum(x["diff"] for x in items if x["diff"] < 0), 2)
        d["profit_value"] = round(sum(x["diff_value"] for x in items if x["diff"] > 0), 2)
        d["loss_value"] = round(-sum(x["diff_value"] for x in items if x["diff"] < 0), 2)
    return d


def _apply_stocktake_actuals(db, st, data):
    """把实盘数量写入盘点明细（不修改库存）。餐具支持按厅房分别录入 room_counts，自动汇总合计。"""
    raw = data.get("items")
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise ValueError("盘点数据格式错误")
    is_tw = st["kind"] == "tableware"
    rows = db.execute("SELECT * FROM stocktake_items WHERE stocktake_id = ?", (st["id"],)).fetchall()
    detail = {r["id"]: r for r in rows}
    for it in raw:
        if not isinstance(it, dict):
            raise ValueError("盘点数据格式错误")
        try:
            rid = int(it.get("id"))
        except (ValueError, TypeError):
            raise ValueError("盘点数据格式错误")
        if rid not in detail:
            continue
        r = detail[rid]
        if is_tw and "room_counts" in it:
            # 分厅房盘点：各厅房实盘数之和 = 实盘合计；全部留空视为未盘
            rc_raw = it.get("room_counts")
            if rc_raw is None:
                rc_raw = {}
            if not isinstance(rc_raw, dict):
                raise ValueError(f"{r['item_name']}：分厅房数量格式错误")
            clean = {}
            for room, q in rc_raw.items():
                room = str(room or "").strip()
                if room not in STOCKTAKE_ROOMS:
                    raise ValueError(f"{r['item_name']}：未知厅房 {room}")
                if q is None or str(q).strip() == "":
                    continue
                try:
                    v = parse_int_qty(q, f"{room}实盘数量", minimum=0)
                except ValueError as e:
                    raise ValueError(f"{r['item_name']}：{e}")
                clean[room] = int(v)
            if not clean:
                db.execute(
                    """UPDATE stocktake_items SET room_counts='{}', actual_qty=?, diff=0, diff_value=0, counted=0
                       WHERE id=?""",
                    (r["book_qty"], rid),
                )
                continue
            actual = round(sum(clean.values()), 2)
            diff = round(actual - r["book_qty"], 2)
            price = float(r["price"] or 0)
            db.execute(
                "UPDATE stocktake_items SET room_counts=?, actual_qty=?, diff=?, diff_value=?, counted=1 WHERE id=?",
                (json.dumps(clean, ensure_ascii=False), actual, diff, round(diff * price, 2), rid),
            )
            continue
        try:
            actual = parse_int_qty(it.get("actual_qty", r["actual_qty"]), "实盘数量", minimum=0)
        except ValueError as e:
            raise ValueError(f"{r['item_name']}：{e}")
        diff = round(actual - r["book_qty"], 2)
        price = float(r["price"] or 0)
        db.execute(
            "UPDATE stocktake_items SET actual_qty=?, diff=?, diff_value=?, counted=1 WHERE id=?",
            (actual, diff, round(diff * price, 2), rid),
        )


@app.get("/api/stocktakes")
@login_required
def api_list_stocktakes():
    kind = (request.args.get("kind") or "liquor").strip()
    if kind not in ("liquor", "tableware"):
        return jsonify({"ok": False, "error": "盘点类型错误"}), 400
    if not stocktake_role_allowed(kind):
        return jsonify({"ok": False, "error": "无权访问该类盘点"}), 403
    db = get_db()
    rows = db.execute(
        "SELECT * FROM stocktakes WHERE kind = ? ORDER BY (status='draft') DESC, id DESC", (kind,)
    ).fetchall()
    return jsonify({"ok": True, "stocktakes": [stocktake_to_dict(r, db) for r in rows]})


@app.post("/api/stocktakes")
@login_required
def api_create_stocktake():
    data = request.get_json(silent=True) or {}
    kind = str(data.get("kind") or "liquor").strip()
    if kind not in ("liquor", "tableware"):
        return jsonify({"ok": False, "error": "盘点类型错误"}), 400
    if not stocktake_role_allowed(kind):
        return jsonify({"ok": False, "error": "无权创建该类盘点"}), 403
    scope = str(data.get("scope") or "all").strip()
    if scope not in ("all", "category"):
        return jsonify({"ok": False, "error": "盘点范围错误"}), 400
    category = str(data.get("category") or "").strip()
    note = str(data.get("note") or "").strip()[:200]
    if scope == "category" and not category:
        return jsonify({"ok": False, "error": "请选择盘点分类"}), 400
    db = get_db()
    table = "items" if kind == "liquor" else "tableware_items"
    sql = f"SELECT * FROM {table}"
    params = []
    if scope == "category":
        sql += " WHERE category = ?"
        params.append(category)
    sql += " ORDER BY category, name"
    rows = db.execute(sql, params).fetchall()
    if not rows:
        return jsonify({"ok": False, "error": "该范围内没有可盘点的条目"}), 400
    ts = now()
    cur = db.execute(
        """INSERT INTO stocktakes (kind, scope, category, status, note, operator, created_at)
           VALUES (?, ?, ?, 'draft', ?, ?, ?)""",
        (kind, scope, category, note, session.get("username"), ts),
    )
    sid = cur.lastrowid
    for r in rows:
        price = float(r["purchase_price"]) if kind == "liquor" else 0
        db.execute(
            """INSERT INTO stocktake_items
               (stocktake_id, item_id, item_name, category, spec, unit, book_qty, actual_qty, diff, price, diff_value, counted, photo)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 0, ?)""",
            (sid, r["id"], r["name"], r["category"], r["spec"], r["unit"], r["quantity"], r["quantity"],
             price, r["photo"] or ""),
        )
    db.commit()
    row = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    return jsonify({"ok": True, "stocktake": stocktake_to_dict(row, db)})


@app.get("/api/stocktakes/<int:sid>")
@login_required
def api_get_stocktake(sid):
    db = get_db()
    st = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    if not st:
        return jsonify({"ok": False, "error": "盘点单不存在"}), 404
    if not stocktake_role_allowed(st["kind"]):
        return jsonify({"ok": False, "error": "无权查看该类盘点"}), 403
    return jsonify({"ok": True, "stocktake": stocktake_to_dict(st, db)})


@app.put("/api/stocktakes/<int:sid>")
@login_required
def api_save_stocktake(sid):
    """保存盘点草稿（仅记录实盘数，不调整库存）。"""
    db = get_db()
    st = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    if not st:
        return jsonify({"ok": False, "error": "盘点单不存在"}), 404
    if not stocktake_role_allowed(st["kind"]):
        return jsonify({"ok": False, "error": "无权操作该类盘点"}), 403
    if st["status"] != "draft":
        return jsonify({"ok": False, "error": "该盘点单已完成，不可修改"}), 400
    data = request.get_json(silent=True) or {}
    try:
        _apply_stocktake_actuals(db, st, data)
    except ValueError as e:
        db.rollback()
        return jsonify({"ok": False, "error": str(e)}), 400
    note = str(data.get("note") if "note" in data else st["note"]).strip()[:200]
    db.execute("UPDATE stocktakes SET note=? WHERE id=?", (note, sid))
    db.commit()
    row = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    return jsonify({"ok": True, "stocktake": stocktake_to_dict(row, db)})


@app.post("/api/stocktakes/<int:sid>/confirm")
@login_required
def api_confirm_stocktake(sid):
    """完成盘点：按实盘数调整库存，盘盈盘亏写入流水/日志，单据永久留痕。"""
    db = get_db()
    st = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    if not st:
        return jsonify({"ok": False, "error": "盘点单不存在"}), 404
    if not stocktake_role_allowed(st["kind"]):
        return jsonify({"ok": False, "error": "无权操作该类盘点"}), 403
    if st["status"] != "draft":
        return jsonify({"ok": False, "error": "该盘点单已完成，不可重复提交"}), 400
    data = request.get_json(silent=True) or {}
    try:
        _apply_stocktake_actuals(db, st, data)
    except ValueError as e:
        db.rollback()
        return jsonify({"ok": False, "error": str(e)}), 400
    rows = db.execute("SELECT * FROM stocktake_items WHERE stocktake_id = ? ORDER BY id", (sid,)).fetchall()
    if not any(r["counted"] for r in rows):
        db.rollback()
        return jsonify({"ok": False, "error": "请至少录入一项实盘数量"}), 400
    note = str(data.get("note") if "note" in data else st["note"]).strip()[:200]
    ts = now()
    profit_qty = loss_qty = profit_value = loss_value = 0.0
    for r in rows:
        if not r["counted"]:
            continue
        diff = float(r["diff"] or 0)
        if abs(diff) < 1e-9:
            continue
        price = float(r["price"] or 0)
        dv = round(abs(diff) * price, 2)
        if diff > 0:
            profit_qty += diff
            profit_value += dv
        else:
            loss_qty += -diff
            loss_value += dv
        label = "盘盈" if diff > 0 else "盘亏"
        if st["kind"] == "liquor":
            cur = db.execute("SELECT quantity FROM items WHERE id = ?", (r["item_id"],)).fetchone()
            if not cur:
                continue
            before = cur["quantity"]
            after = max(0, round(before + diff, 2))
            db.execute("UPDATE items SET quantity=?, updated_at=? WHERE id=?", (after, ts, r["item_id"]))
            db.execute(
                """INSERT INTO transactions (item_id, item_name, type, quantity, before, after, note, operator, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (r["item_id"], r["item_name"], "in" if diff > 0 else "out", abs(diff), before, after,
                 f"库存盘点{label}-盘点单#{sid}" + (f"-{note}" if note else ""), session.get("username"), ts),
            )
        else:
            cur = db.execute("SELECT quantity FROM tableware_items WHERE id = ?", (r["item_id"],)).fetchone()
            if not cur:
                continue
            before = cur["quantity"]
            after = max(0, round(before + diff, 2))
            db.execute("UPDATE tableware_items SET quantity=?, updated_at=? WHERE id=?", (after, ts, r["item_id"]))
            db.execute(
                """INSERT INTO tableware_logs (item_id, item_name, action, quantity, before, after, note, operator, created_at)
                   VALUES (?, ?, 'adjust', ?, ?, ?, ?, ?, ?)""",
                (r["item_id"], r["item_name"], abs(diff), before, after,
                 f"盘点{label}-盘点单#{sid}", session.get("username"), ts),
            )
    db.execute(
        """UPDATE stocktakes SET status='done', note=?, finished_at=?, profit_qty=?, loss_qty=?,
               profit_value=?, loss_value=? WHERE id=?""",
        (note, ts, round(profit_qty, 2), round(loss_qty, 2), round(profit_value, 2), round(loss_value, 2), sid),
    )
    db.commit()
    row = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    return jsonify({"ok": True, "stocktake": stocktake_to_dict(row, db)})


@app.get("/api/stocktakes/<int:sid>/export")
@login_required
def api_export_stocktake(sid):
    db = get_db()
    st = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    if not st:
        return jsonify({"ok": False, "error": "盘点单不存在"}), 404
    if not stocktake_role_allowed(st["kind"]):
        return jsonify({"ok": False, "error": "无权导出该类盘点"}), 403
    d = stocktake_to_dict(st, db)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["盘点单号", "类型", "范围", "分类", "状态", "盘点人", "创建时间", "完成时间", "备注"])
    w.writerow([d["id"], d["kind_label"], "全量" if d["scope"] == "all" else "按分类", d["category"],
                "已完成" if d["status"] == "done" else "进行中", d["operator"], d["created_at"],
                d["finished_at"] or "", d["note"]])
    w.writerow([])
    if d["kind"] == "tableware":
        # 餐具：分厅房实盘明细 + 实盘合计 + 盈亏
        w.writerow(["名称", "分类", "规格", "单位", "账面数"] + list(STOCKTAKE_ROOMS) +
                   ["实盘合计", "盈亏数量", "是否已盘"])
        for it in d["items"]:
            rc = it.get("room_counts") or {}
            w.writerow([it["item_name"], it["category"], it["spec"], it["unit"], it["book_qty"]] +
                       [rc.get(rm, "") for rm in STOCKTAKE_ROOMS] +
                       [it["actual_qty"], it["diff"], "是" if it["counted"] else "否"])
    else:
        w.writerow(["名称", "分类", "规格", "单位", "账面数", "实盘数", "盈亏数量", "单价", "盈亏金额", "是否已盘"])
        for it in d["items"]:
            w.writerow([it["item_name"], it["category"], it["spec"], it["unit"], it["book_qty"],
                        it["actual_qty"], it["diff"], it["price"], it["diff_value"], "是" if it["counted"] else "否"])
    w.writerow([])
    w.writerow(["盘盈数量", d["profit_qty"], "盘盈金额", d["profit_value"],
                "盘亏数量", d["loss_qty"], "盘亏金额", d["loss_value"]])
    data = "\ufeff" + out.getvalue()
    return Response(
        data, mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="stocktake-{sid}.csv"'},
    )


@app.delete("/api/stocktakes/<int:sid>")
@admin_required
def api_delete_stocktake(sid):
    db = get_db()
    st = db.execute("SELECT * FROM stocktakes WHERE id = ?", (sid,)).fetchone()
    if not st:
        return jsonify({"ok": False, "error": "盘点单不存在"}), 404
    if st["status"] != "draft":
        return jsonify({"ok": False, "error": "已完成盘点单不可删除"}), 400
    db.execute("DELETE FROM stocktake_items WHERE stocktake_id = ?", (sid,))
    db.execute("DELETE FROM stocktakes WHERE id = ?", (sid,))
    db.commit()
    return jsonify({"ok": True})


# ----------------------------- v5：餐具库存（结算员 / 管理员） -----------------------------
def row_to_tableware(r):
    d = dict(r)
    thr = float(d.get("low_stock_threshold") or 0)
    d["low_stock_threshold"] = thr
    d["low"] = thr > 0 and d["quantity"] <= thr
    d["photo"] = d.get("photo") or ""
    return d


def validate_tableware_data(data, partial=False):
    fields = {}
    for k, default in (("name", ""), ("spec", ""), ("location", ""), ("note", "")):
        if not partial or k in data:
            v = str(data.get(k, default) or "").strip()
            if k == "name" and not v:
                raise ValueError("餐具名称不能为空")
            fields[k] = v[:120] if k == "name" else v[:80]
    # v1.0.1：分类固定为 餐厅 / 客房 / 其他（下拉选择）
    if not partial or "category" in data:
        cat = str(data.get("category") or "").strip() or "其他"
        if cat not in TABLEWARE_CATEGORIES:
            raise ValueError("餐具分类只能是 餐厅 / 客房 / 其他")
        fields["category"] = cat
    if not partial or "unit" in data:
        fields["unit"] = (str(data.get("unit", "个") or "").strip() or "个")[:10]
    for k, label in (("quantity", "数量"), ("low_stock_threshold", "低库存阈值")):
        if not partial or k in data:
            fields[k] = parse_int_qty(data.get(k, 0), label, minimum=0)
    return fields


@app.get("/api/tableware")
@cashier_admin_required
def api_list_tableware():
    db = get_db()
    rows = db.execute("SELECT * FROM tableware_items ORDER BY category, name").fetchall()
    items = [row_to_tableware(r) for r in rows]
    stats = {
        "total_sku": len(items),
        "total_qty": round(sum(it["quantity"] for it in items), 2),
        "low_count": sum(1 for it in items if it["low"]),
    }
    # 存放位置记忆：按最近使用排序的历史位置，供录入时下拉选择
    locations = [r["location"] for r in db.execute(
        """SELECT location, MAX(id) AS mid FROM tableware_items
           WHERE location != '' GROUP BY location ORDER BY mid DESC LIMIT 40"""
    ).fetchall()]
    return jsonify({"ok": True, "items": items, "stats": stats,
                    "meta": {"categories": TABLEWARE_CATEGORIES, "locations": locations}})


@app.post("/api/tableware")
@cashier_admin_required
def api_create_tableware():
    data = request.get_json(silent=True) or {}
    try:
        f = validate_tableware_data(data)
        photo = parse_optional_photo(data.get("photo"), "tw")
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    ts = now()
    cur = db.execute(
        """INSERT INTO tableware_items (name, category, spec, unit, quantity, location, low_stock_threshold, photo, note, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (f["name"], f["category"], f["spec"], f["unit"], f["quantity"], f["location"],
         f["low_stock_threshold"], photo, f["note"], ts, ts),
    )
    db.commit()
    row = db.execute("SELECT * FROM tableware_items WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify({"ok": True, "item": row_to_tableware(row)})


@app.put("/api/tableware/<int:item_id>")
@cashier_admin_required
def api_update_tableware(item_id):
    data = request.get_json(silent=True) or {}
    try:
        f = validate_tableware_data(data, partial=True)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    db = get_db()
    row = db.execute("SELECT * FROM tableware_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "餐具条目不存在"}), 404
    if "photo" in data:
        try:
            f["photo"] = parse_optional_photo(data.get("photo"), "tw")
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
    merged = dict(row)
    merged.update(f)
    db.execute(
        """UPDATE tableware_items SET name=?, category=?, spec=?, unit=?, quantity=?, location=?,
           low_stock_threshold=?, photo=?, note=?, updated_at=? WHERE id=?""",
        (merged["name"], merged["category"], merged["spec"], merged["unit"], merged["quantity"],
         merged["location"], merged["low_stock_threshold"], merged.get("photo") or "",
         merged.get("note") or "", now(), item_id),
    )
    db.commit()
    row = db.execute("SELECT * FROM tableware_items WHERE id = ?", (item_id,)).fetchone()
    return jsonify({"ok": True, "item": row_to_tableware(row)})


@app.delete("/api/tableware/<int:item_id>")
@cashier_admin_required
def api_delete_tableware(item_id):
    db = get_db()
    row = db.execute("SELECT * FROM tableware_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "餐具条目不存在"}), 404
    db.execute("DELETE FROM tableware_items WHERE id = ?", (item_id,))
    db.commit()
    return jsonify({"ok": True})


@app.post("/api/tableware/<int:item_id>/stock")
@cashier_admin_required
def api_tableware_stock(item_id):
    """餐具入库 / 领用出库。"""
    data = request.get_json(silent=True) or {}
    kind = str(data.get("type") or "").strip()
    if kind not in ("in", "out"):
        return jsonify({"ok": False, "error": "类型必须是 in 或 out"}), 400
    try:
        qty = parse_int_qty(data.get("quantity"), "数量", minimum=1)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    note = str(data.get("note") or "").strip()[:120]
    db = get_db()
    row = db.execute("SELECT * FROM tableware_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "餐具条目不存在"}), 404
    before = row["quantity"]
    after = before + qty if kind == "in" else before - qty
    if after < 0:
        return jsonify({"ok": False, "error": f"领用数量超过现有库存（现有 {before:g}）"}), 400
    ts = now()
    db.execute("UPDATE tableware_items SET quantity=?, updated_at=? WHERE id=?", (after, ts, item_id))
    db.execute(
        """INSERT INTO tableware_logs (item_id, item_name, action, quantity, before, after, note, operator, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (item_id, row["name"], kind, qty, before, after, note, session.get("username"), ts),
    )
    db.commit()
    row = db.execute("SELECT * FROM tableware_items WHERE id = ?", (item_id,)).fetchone()
    return jsonify({"ok": True, "item": row_to_tableware(row)})


@app.get("/api/tableware/logs")
@cashier_admin_required
def api_tableware_logs():
    db = get_db()
    limit = min(int(request.args.get("limit", 50)), 200)
    rows = db.execute("SELECT * FROM tableware_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return jsonify({"ok": True, "logs": [dict(r) for r in rows]})


# ----------------------------- 图片留痕访问 -----------------------------
@app.get("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


# ----------------------------- 应用内更新（APK 托管 / 版本检查） -----------------------------
_RELEASE_CACHE = {"key": None, "info": None}
_APK_MIME = "application/vnd.android.package-archive"
_UA_VER_RE = re.compile(r"Qinshiban/(\d+(?:\.\d+){1,3})", re.I)
_APK_NAME_RE = re.compile(r"(?:qinshiban|秦石办)-v?(\d+(?:\.\d+){1,3})\.apk$", re.I)


def _ver_tuple(s):
    try:
        return tuple(int(x) for x in str(s or "").strip().split("."))
    except Exception:
        return (0,)


def _cmp_ver(a, b):
    x, y = _ver_tuple(a), _ver_tuple(b)
    n = max(len(x), len(y))
    x += (0,) * (n - len(x))
    y += (0,) * (n - len(y))
    return (x > y) - (x < y)


def _current_release():
    """读取 RELEASE_DIR 中最新发布的 APK 清单；返回 None 表示尚未发布。

    发布规则：把 APK 放进 data/releases/，可选附 version.json 写版本说明。
    有 version.json 时以其 version/file/notes/published_at 为准；否则按文件名版本号自动取最大。
    文件大小与 SHA-256 按 (路径, mtime, 大小) 缓存，避免每次请求重复读全文件。
    """
    try:
        entries = [e for e in os.listdir(RELEASE_DIR)
                   if os.path.isfile(os.path.join(RELEASE_DIR, e)) and e.lower().endswith(".apk")]
    except OSError:
        return None
    meta = {}
    meta_path = os.path.join(RELEASE_DIR, "version.json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                m = json.load(f)
            if isinstance(m, dict):
                meta = m
        except Exception:
            meta = {}

    chosen = None
    fname = str(meta.get("file") or "").strip()
    if fname and os.path.basename(fname) == fname and fname in entries:
        chosen = fname
    if chosen is None:
        cands = []
        for e in entries:
            m = _APK_NAME_RE.match(e)
            if m:
                cands.append((_ver_tuple(m.group(1)), e))
        if cands:
            cands.sort(key=lambda x: x[0])
            chosen = cands[-1][1]
    if chosen is None:
        return None

    path = os.path.join(RELEASE_DIR, chosen)
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if _RELEASE_CACHE["key"] != key:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        name_ver = _APK_NAME_RE.match(chosen)
        ver = str(meta.get("version") or (name_ver.group(1) if name_ver else "0.0.0")).strip()
        try:
            code = int(meta.get("code") or 0)
        except Exception:
            code = 0
        _RELEASE_CACHE["info"] = {
            "version": ver,
            "code": code,
            "file_name": chosen,
            "size": st.st_size,
            "sha256": h.hexdigest(),
            "notes": str(meta.get("notes") or "体验优化与问题修复，建议更新。")[:500],
            "published_at": str(meta.get("published_at") or "")[:40],
            "download_url": "/api/app/download",
        }
        _RELEASE_CACHE["key"] = key
    return dict(_RELEASE_CACHE["info"])


@app.get("/api/app/version")
@login_required
def api_app_version():
    """检查安卓客户端是否存在新版本。UA 形如 ... Qinshiban/1.0.2。"""
    ua = request.headers.get("User-Agent", "")
    m = _UA_VER_RE.search(ua)
    client_is_app = bool(m)
    client_ver = (request.args.get("client_version") or "").strip() or (m.group(1) if m else "")
    rel = _current_release()
    latest = rel["version"] if rel else ""
    has_update = bool(rel and (not client_is_app or (client_ver and _cmp_ver(latest, client_ver) > 0)))
    return jsonify({
        "ok": True,
        "client_is_app": client_is_app,
        "client_version": client_ver,
        "latest_version": latest,
        "latest_code": rel["code"] if rel else 0,
        "has_update": has_update,
        "release": rel,
    })


@app.get("/api/app/download")
@login_required
def api_app_download():
    """下载最新安卓安装包（需登录；APK 放在 data/releases/，换包无需重建容器）。"""
    rel = _current_release()
    if not rel:
        return jsonify({"ok": False, "error": "服务端暂未发布安装包"}), 404
    path = os.path.join(RELEASE_DIR, rel["file_name"])
    return send_file(path, mimetype=_APK_MIME, as_attachment=True,
                     download_name="秦石办-v%s.apk" % rel["version"],
                     conditional=True, max_age=0)


# ----------------------------- 静态 / 启动 -----------------------------
@app.route("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(os.path.join(BASE_DIR, "static"), filename)


# 模块加载时确保表结构就绪（幂等），供 waitress 等 WSGI 服务器启动使用
init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    # host 0.0.0.0 以便局域网内其他设备访问
    try:
        from waitress import serve
        print(f" * 酒水库存服务已启动（多线程生产模式）: http://0.0.0.0:{port}", flush=True)
        # clear_untrusted_proxy_headers=False：保留反代传来的 X-Forwarded-*，交给上面的 ProxyFix 解析，
        # 这样经 Caddy HTTPS 反代进来的请求能拿到真实客户端 IP（登录限速按真实 IP 计数）。
        serve(app, host="0.0.0.0", port=port, threads=16, channel_timeout=60,
              clear_untrusted_proxy_headers=False)
    except ImportError:
        app.run(host="0.0.0.0", port=port, debug=False, threaded=True)

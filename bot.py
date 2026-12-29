import os
import io
import time
import base64
import sqlite3
import threading
import requests
from flask import Flask, request
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID", "6273066670"))

BANK_ID = os.environ.get("BANK_ID", "STB")
BANK_ACC = os.environ.get("BANK_ACC", "071020259999")

USDT_BEP20 = os.environ.get("USDT_BEP20", "0x8b96f87c970bdecct5d3fff70ceb3ae1fd72454dc")
USDT_TRC20 = os.environ.get("USDT_TRC20", "TPeCDtF52x1S6yErw8rdSWNvhdFhKtzinh")
BSCSCAN_API_KEY = os.environ.get("BSCSCAN_API_KEY", "")
TRONGRID_API_KEY = os.environ.get("TRONGRID_API_KEY", "")
USDT_RATE = int(os.environ.get("USDT_RATE", "25500"))

SUPPLIER_BASE = os.environ.get("SUPPLIER_BASE", "https://muabanvia.org").rstrip("/")
SUPPLIER_API_KEY = os.environ.get("SUPPLIER_API_KEY", "").strip()
MARKUP_MODE = os.environ.get("MARKUP_MODE", "fixed").strip().lower()
MARKUP_VALUE = float(os.environ.get("MARKUP_VALUE", "20000"))

SUPPORT_URL = "https://" + "t.me/" + "linhhcc"
VIETQR_BASE = "https://" + "img.vietqr.io" + "/image/"
BSCSCAN_BASE = "https://" + "bscscan.com" + "/api"
TRONGRID_BASE = "https://" + "api.trongrid.io" + "/v1/accounts/"

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)
db_lock = threading.Lock()
ADMIN_UPLOAD_MODE = ""

import re as _sql_re

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

class _PgCursorWrapper:
    def __init__(self, cur):
        self._cur = cur

    def _translate(self, sql):
        s = sql.strip()
        # 1. Xử lý PRAGMA table_info(...) cho SePay & smm_bot.py
        m_pragma = _sql_re.match(r"PRAGMA\s+table_info\s*\(\s*(\w+)\s*\)", s, _sql_re.IGNORECASE)
        if m_pragma:
            tbl = m_pragma.group(1).lower()
            return (
                f"SELECT ordinal_position - 1, column_name, data_type, 0, column_default, 0 "
                f"FROM information_schema.columns WHERE table_name = '{tbl}' ORDER BY ordinal_position"
            )
        # 2. Chuyển cú pháp tạo bảng SQLite sang PostgreSQL (dùng BIGINT cho Telegram ID)
        s = _sql_re.sub(r"id\s+INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "id SERIAL PRIMARY KEY", s, flags=_sql_re.IGNORECASE)
        s = _sql_re.sub(r"user_id\s+INTEGER\s+PRIMARY\s+KEY", "user_id BIGINT PRIMARY KEY", s, flags=_sql_re.IGNORECASE)
        s = _sql_re.sub(r"\b(uid|buyer_id|added_at|sold_at|time|balance|price|amount)\s+INTEGER\b", r"\1 BIGINT", s, flags=_sql_re.IGNORECASE)
        # 3. Chuyển INSERT OR IGNORE -> ON CONFLICT DO NOTHING
        if _sql_re.search(r"INSERT\s+OR\s+IGNORE\s+INTO", s, _sql_re.IGNORECASE):
            s = _sql_re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", s, flags=_sql_re.IGNORECASE)
            if "ON CONFLICT" not in s.upper():
                s = s.rstrip(";") + " ON CONFLICT DO NOTHING"
        # 4. Đổi placeholder ? sang %s
        s = s.replace("?", "%s")
        return s

    def execute(self, sql, params=None):
        pg_sql = self._translate(sql)
        if params is not None:
            self._cur.execute(pg_sql, params)
        else:
            self._cur.execute(pg_sql)
        return self

    def executemany(self, sql, seq_of_params):
        pg_sql = self._translate(sql)
        self._cur.executemany(pg_sql, seq_of_params)
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    @property
    def lastrowid(self):
        return getattr(self._cur, "lastrowid", None)

    @property
    def rowcount(self):
        return self._cur.rowcount

class _PgConnWrapper:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return _PgCursorWrapper(self._conn.cursor())

    def execute(self, sql, params=None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()

def get_db():
    if DATABASE_URL:
        import psycopg2
        conn = psycopg2.connect(DATABASE_URL)
        return _PgConnWrapper(conn)
    conn = sqlite3.connect("bot.db", check_same_thread=False)
    return conn
class _HybridRow(dict):
    def __init__(self, mapping):
        super().__init__(mapping)
        self._vals = list(mapping.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return super().__getitem__(key)

class _HybridCursorWrapper(_PgCursorWrapper):
    def fetchone(self):
        r = self._cur.fetchone()
        return _HybridRow(r) if isinstance(r, dict) else r

    def fetchall(self):
        return [_HybridRow(r) if isinstance(r, dict) else r for r in self._cur.fetchall()]

class _HybridConnWrapper(_PgConnWrapper):
    def cursor(self):
        return _HybridCursorWrapper(self._conn.cursor())

def get_db():
    if DATABASE_URL:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
        return _HybridConnWrapper(conn)
    conn = sqlite3.connect("shop_bot.db", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db_lock:
        conn = get_db()
        c = conn.cursor()
        c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, balance INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS categories (code TEXT PRIMARY KEY, name TEXT, price INTEGER)")
        c.execute(
            "CREATE TABLE IF NOT EXISTS inventory ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "type TEXT, data TEXT, is_file INTEGER DEFAULT 0, "
            "status TEXT, buyer_id INTEGER, added_at INTEGER, sold_at INTEGER)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS transactions ("
            "tx_id TEXT PRIMARY KEY, type TEXT, amount REAL, uid INTEGER, time INTEGER)"
        )
        if c.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            defaults = [
                ("tele", "Tài khoản Telegram", 15000),
                ("session", "Session", 12000),
                ("proxy", "Proxy", 5000),
                ("tool_tele", "Tool Telegram", 50000),
                ("nhom_tele", "Nhóm Telegram", 30000),
                ("kenh_tele", "Kênh Telegram", 30000),
                ("vip_tele", "Nâng VIP & Tele VIP Sẵn 1 Tháng", 99000),
                ("ai_vpn", "AI - Chat Gpt - Capcut - Vpn", 45000),
            ]
            c.executemany("INSERT INTO categories (code, name, price) VALUES (?, ?, ?)", defaults)
        conn.commit()
        conn.close()

init_db()
def get_categories():
    with db_lock:
        conn = get_db()
        rows = conn.execute("SELECT code, name, price FROM categories").fetchall()
        conn.close()
        return [dict(r) for r in rows]

def get_category(code):
    with db_lock:
        conn = get_db()
        row = conn.execute("SELECT code, name, price FROM categories WHERE code = ?", (code,)).fetchone()
        conn.close()
        return dict(row) if row else None

def get_user(user_id):
    with db_lock:
        conn = get_db()
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            conn.execute("INSERT INTO users (user_id, balance) VALUES (?, 0)", (user_id,))
            conn.commit()
            conn.close()
            return {"user_id": user_id, "balance": 0}
        conn.close()
        return dict(row)

def calc_sell_price(base_price):
    base_price = int(round(float(base_price)))
    if MARKUP_MODE == "fixed":
        return base_price + int(MARKUP_VALUE)
    raw = base_price * (1.0 + MARKUP_VALUE / 100.0)
    return int(round(raw / 500.0) * 500)

def _supplier_api_url():
    base = SUPPLIER_BASE.rstrip("/")
    if not base.endswith("/api"):
        base = base + "/api"
    return base
_SUPPLIER_CACHE = {"ts": 0, "items": [], "updating": False}
_BALANCE_CACHE = {"ts": 0, "val": None}
SUPPLIER_CACHE_TTL = 180
_HTTP_SESSION = requests.Session()

def _fetch_supplier_items_now():
    if _SUPPLIER_CACHE["updating"] or not (SUPPLIER_BASE and SUPPLIER_API_KEY):
        return False
    _SUPPLIER_CACHE["updating"] = True
    try:
        res = _HTTP_SESSION.get(
            f"{_supplier_api_url()}/products.php",
            params={"api_key": SUPPLIER_API_KEY},
            timeout=10,
        ).json()
        if not isinstance(res, dict) or str(res.get("status", "")).lower() != "success":
            return False
        parsed = []
        for cat in res.get("categories", []):
            cat_name = str(cat.get("name", "")).strip()
            for p in cat.get("products") or []:
                pid = str(p.get("id", "")).strip()
                if not pid:
                    continue
                try:
                    base_price = int(round(float(str(p.get("price", 0)).replace(",", ""))))
                    stock = int(float(str(p.get("amount", 0)).replace(",", "")))
                except Exception:
                    continue
                parsed.append({
                    "id": pid,
                    "category": cat_name,
                    "name": str(p.get("name", f"SP #{pid}")).strip(),
                    "base_price": base_price,
                    "sell_price": calc_sell_price(base_price),
                    "stock": stock,
                })
        _SUPPLIER_CACHE["ts"] = time.time()
        _SUPPLIER_CACHE["items"] = parsed
        return True
    except Exception as e:
        print("Supplier products error:", e)
        return False
    finally:
        _SUPPLIER_CACHE["updating"] = False

def supplier_get_balance(force_refresh=False):
    if not (SUPPLIER_BASE and SUPPLIER_API_KEY):
        return None
    now = time.time()
    if not force_refresh and _BALANCE_CACHE["val"] is not None and (now - _BALANCE_CACHE["ts"] < 60):
        return _BALANCE_CACHE["val"]
    try:
        res = _HTTP_SESSION.get(
            f"{_supplier_api_url()}/profile.php",
            params={"api_key": SUPPLIER_API_KEY},
            timeout=6,
        ).json()
        data = res.get("data", res) if isinstance(res, dict) else {}
        for key in ("money", "balance", "coin", "amount"):
            if key in data:
                val = int(round(float(str(data[key]).replace(",", ""))))
                _BALANCE_CACHE["ts"] = now
                _BALANCE_CACHE["val"] = val
                return val
    except Exception as e:
        print("Supplier balance error:", e)
    return _BALANCE_CACHE["val"]

def supplier_get_products(only_in_stock=False, force_refresh=False):
    now = time.time()
    if force_refresh or not _SUPPLIER_CACHE["items"]:
        _fetch_supplier_items_now()
    elif (now - _SUPPLIER_CACHE["ts"] > SUPPLIER_CACHE_TTL) and not _SUPPLIER_CACHE["updating"]:
        threading.Thread(target=_fetch_supplier_items_now, daemon=True).start()
    items = _SUPPLIER_CACHE["items"]
    if only_in_stock:
        return [p for p in items if p["stock"] > 0]
    return items

def supplier_buy(product_id, qty):
    try:
        res = requests.post(
            f"{_supplier_api_url()}/buy_product",
            data={
                "action": "buyProduct",
                "id": str(product_id),
                "amount": int(qty),
                "api_key": SUPPLIER_API_KEY,
            },
            timeout=20,
        ).json()
    except Exception as e:
        return False, [], f"Loi ket noi API: {e}"

    status = str(res.get("status", "")).lower()
    if status not in ("success", "true", "1", "ok"):
        return False, [], str(res.get("msg") or res.get("message") or "Kho nguon tu choi don")

    data = res.get("data") or res.get("accounts") or []
    if isinstance(data, str):
        items = [x.strip() for x in data.splitlines() if x.strip()]
    elif isinstance(data, list):
        items = [str(x).strip() for x in data if str(x).strip()]
    else:
        items = []
    return (len(items) > 0), items, ""
_BOLD_MAP = str.maketrans(
    {c: chr(0x1D400 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
    | {c: chr(0x1D7CE + i) for i, c in enumerate("0123456789")}
)

def make_btn(label, callback_data=None, url=None, style=None):
    label = str(label).upper().translate(_BOLD_MAP)
    kwargs = {}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if style is not None:
        kwargs["style"] = style
    try:
        return InlineKeyboardButton(label, **kwargs)
    except TypeError:
        kwargs.pop("style", None)
        return InlineKeyboardButton(label, **kwargs)

def _rename_cat(raw_name):
    return str(raw_name).replace("&amp;", "&").strip().upper()

def build_customer_menu(user_id):
    user = get_user(user_id)
    cats = {c["code"]: c for c in get_categories()}

    with db_lock:
        conn = get_db()
        stocks = {}
        for code in cats:
            stocks[code] = conn.execute(
                "SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'",
                (code,),
            ).fetchone()[0]
        conn.close()

    def cat_btn(code, fallback_label):
        c = cats.get(code)
        title = str(c["name"] if c else fallback_label).upper()
        stock = int(stocks.get(code, 0))
        icon = "⚡" if stock > 300 else "🔥"
        return make_btn(f"/// {title} ({stock}) {icon}", callback_data=f"sel|{code}")

    markup = InlineKeyboardMarkup()
    markup.row(cat_btn("tele", "Tài khoản Telegram"))
    markup.row(
        cat_btn("session", "Session"),
        cat_btn("proxy", "Proxy"),
    )
    markup.row(
        cat_btn("tool_tele", "Tool Telegram"),
        make_btn("/// TÊN MIỀN", url=SUPPORT_URL),
    )
    markup.row(
        cat_btn("nhom_tele", "Nhóm Telegram"),
        cat_btn("kenh_tele", "Kênh Telegram"),
    )
    markup.row(cat_btn("vip_tele", "Nâng VIP & Tele VIP Sẵn 1 Tháng"))
    markup.row(cat_btn("ai_vpn", "AI - Chat Gpt - Capcut - Vpn"))
    markup.row(
        make_btn("/// NẠP TIỀN", callback_data="dep_menu"),
        make_btn("GỬI TIN NHẮN ADMIN", url=SUPPORT_URL),
    )
    markup.row(make_btn("QUAY LẠI", callback_data="back_main_menu", style="danger"))

    text = (
        f"<b>TÀI NGUYÊN CÓ SẴN (1 TRANG)</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"ID: <code>{user['user_id']}</code>\n"
        f"SỐ DƯ: <b>{user['balance']:,}đ</b>"
    )
    return text, markup
def build_api_catalog_view(page=0, is_admin=False, user_balance=None):
    items = supplier_get_products(only_in_stock=True)
    if not items:
        return None, None

    cat_stocks = {}
    for p in items:
        cname = p.get("category") or "Khác"
        cat_stocks[cname] = cat_stocks.get(cname, 0) + int(p.get("stock", 0))

    cat_names = list(cat_stocks.keys())
    per_page = 9
    total_pages = max(1, (len(cat_names) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    page_cats = cat_names[page * per_page : (page + 1) * per_page]

    btns = []
    for i, cname in enumerate(page_cats):
        real_idx = page * per_page + i
        title_clean = _rename_cat(cname)
        short_cat = title_clean[:20] + ("…" if len(title_clean) > 20 else "")
        stock_icon = "⚡" if cat_stocks[cname] > 300 else "🔥"
        btns.append(
            make_btn(
                f"{short_cat} {stock_icon}",
                callback_data=f"apicat|{real_idx}|0",
            )
        )

    markup = InlineKeyboardMarkup()
    layout = [1, 2, 2, 2, 1, 1]
    pos = 0
    for row_size in layout:
        if pos >= len(btns):
            break
        markup.row(*btns[pos : pos + row_size])
        pos += row_size

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(make_btn(f"TRANG {page}", callback_data=f"apipage|{page - 1}"))
        if page + 1 < total_pages:
            nav.append(make_btn(f"TRANG {page + 2}", callback_data=f"apipage|{page + 1}"))
        if nav:
            markup.row(*nav)
    markup.row(make_btn("QUAY LẠI", callback_data="back_main_menu", style="danger"))

    text = f"<b>TÀI NGUYÊN CÓ SẴN ({total_pages} TRANG)</b>"
    if user_balance is not None:
        text += f"\n💳 Số dư của bạn: <b>{int(user_balance):,}đ</b>"
    return text, markup

def build_kenh_tiktok_view(page=0):
    items = supplier_get_products(only_in_stock=True)
    matched = [
        p for p in items
        if any(k in (p.get("category", "") + " " + p.get("name", "")).lower() for k in ("tiktok", "tik tok"))
    ]
    if not matched:
        return "<b>KÊNH TIKTOK</b>\n\nHiện tạm hết hàng.", None

    per_page = 8
    total_pages = max(1, (len(matched) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    chunk = matched[page * per_page : (page + 1) * per_page]

    markup = InlineKeyboardMarkup()
    for p in chunk:
        icon = "⚡" if int(p.get("stock", 0)) > 300 else "🔥"
        clean_name = (
            str(p["name"]).replace("&amp;", "&").strip().upper()
            .replace("ACC TIKTOK ", "").replace("ACC TITKOK ", "").strip()
        )
        short_name = clean_name[:18] + ("…" if len(clean_name) > 18 else "")
        markup.row(
            make_btn(
                f"{short_name} - {p['sell_price']:,}Đ ({p['stock']}) {icon}",
                callback_data=f"apibuy|{p['id']}|1",
            )
        )

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(make_btn(f"TRANG {page}", callback_data=f"ttgroup|{page - 1}"))
        if page + 1 < total_pages:
            nav.append(make_btn(f"TRANG {page + 2}", callback_data=f"ttgroup|{page + 1}"))
        if nav:
            markup.row(*nav)

    text = f"<b>KÊNH TIKTOK ({total_pages} TRANG)</b>"
    return text, markup
@bot.message_handler(commands=['bufftuongtac'])
def direct_buff_tuong_tac(message):
    from smm_bot import send_tiktok_category_menu
    send_tiktok_category_menu(bot, message.chat.id)

from smm_bot import register_buff_live_handlers
register_buff_live_handlers(bot, get_db, db_lock)


@bot.message_handler(commands=['loai_api'])
def admin_count_api_groups(message):
    if message.from_user.id != ADMIN_ID:
        return
    items = supplier_get_products(only_in_stock=True, force_refresh=True)
    if not items:
        bot.reply_to(message, "Kho API hiện chưa trả về sản phẩm còn hàng.")
        return

    rules = [
        ("TikTok", ("tiktok", "tik tok")),
        ("Telegram", ("telegram", "tele ", "tdata", "session")),
        ("Instagram", ("instagram", "insta", "ig ")),
        ("Facebook / Via", ("facebook", "via ", "clone fb", "bm ")),
        ("Gmail / Google", ("gmail", "google", "gg ")),
        ("Hotmail / Outlook", ("hotmail", "outlook", "live mail")),
        ("Shopee / Sàn TMĐT", ("shopee", "lazada", "tiki")),
        ("AI / VPN / Giải trí", ("chatgpt", "openai", "capcut", "canva", "netflix", "youtube", "vpn")),
    ]

    grouped = {}
    for p in items:
        haystack = (p.get("category", "") + " " + p.get("name", "")).lower()
        matched_group = None
        for label, kws in rules:
            if any(k in haystack for k in kws):
                matched_group = label
                break
        if not matched_group:
            matched_group = f"Khác ({p.get('category') or 'Chưa phân loại'})"
        grouped[matched_group] = grouped.get(matched_group, 0) + 1

    lines = [f"<b>TỔNG HỢP {len(grouped)} LOẠI TÀI NGUYÊN ({len(items)} MÓN CÒN HÀNG)</b>"]
    for idx, (label, count) in enumerate(sorted(grouped.items(), key=lambda x: -x[1]), start=1):
        lines.append(f"{idx}. <b>{label.upper()}</b>: {count} mặt hàng")
    bot.reply_to(message, "\n".join(lines), parse_mode="HTML")

@bot.message_handler(commands=['khotainguyen', 'kho_api'])
def cmd_menu_full_stock(message):
    u = get_user(message.from_user.id)
    text, markup = build_api_catalog_view(0, is_admin=(message.from_user.id == ADMIN_ID), user_balance=u["balance"])
    if not text:
        text, markup = build_customer_menu(message.from_user.id)
    bot.send_message(message.chat.id, text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(commands=['naptien', 'napngansach'])
def cmd_menu_naptien(message):
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        make_btn("QR", callback_data="dep_vnd"),
        make_btn("USDT", callback_data="dep_usdt"),
    )
    bot.send_message(
        message.chat.id,
        "<b>HÌNH THỨC THANH TOÁN</b>\n⬇️",
        reply_markup=markup,
        parse_mode="HTML",
    )

@bot.message_handler(commands=['linhhcc'])
def cmd_menu_admin(message):
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        make_btn("GỬI TIN NHẮN ADMIN", url=SUPPORT_URL),
    )
    bot.send_message(
        message.chat.id,
        "Telegram— @linhhcc\nZalo— 0787789195",
        reply_markup=markup,
        parse_mode="HTML",
    )
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    uid = call.from_user.id
    user = get_user(uid)
    if call.data == "open_kho_now":
        bot.answer_callback_query(call.id)
        text, markup = build_api_catalog_view(0, is_admin=(uid == ADMIN_ID), user_balance=user["balance"])
        if text:
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
        return

    if call.data == "back_main_menu":
        bot.answer_callback_query(call.id)
        markup = InlineKeyboardMarkup()
        markup.row(
            make_btn("📦 KHO TÀI NGUYÊN", callback_data="open_kho_now"),
            make_btn("🔥 BUFF TƯƠNG TÁC", callback_data="smm_back_cats"),
        )
        markup.row(
            make_btn("/// NẠP TIỀN", callback_data="dep_menu"),
            make_btn("GỬI TIN NHẮN ADMIN", url="https://t.me/linhhcc"),
        )
        text = (
            f"👋 <b>CHÀO MỪNG ĐẾN VỚI HỆ THỐNG TỰ ĐỘNG 24/7</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🆔 ID của bạn: <code>{uid}</code>\n"
            f"💳 Số dư ví chung: <b>{int(user['balance']):,}đ</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👇 <i>Chọn dịch vụ bạn muốn sử dụng bên dưới:</i>"
        )
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
        return

    if call.data == "refresh_menu":
        text, markup = build_customer_menu(uid)
        try:
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=markup,
                parse_mode="HTML",
            )
        except Exception:
            pass
        bot.answer_callback_query(call.id, "Da cap nhat ton kho moi nhat.")
        return

    if call.data == "dep_menu":
        markup = InlineKeyboardMarkup(row_width=1)
        markup.add(
            make_btn("QR", callback_data="dep_vnd"),
            make_btn("USDT", callback_data="dep_usdt"),
        )
        bot.send_message(
            call.message.chat.id,
            "<b>HÌNH THỨC THANH TOÁN</b>\n⬇️",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return

    if call.data == "dep_vnd":
        memo = f"NAP{uid}"
        caption = (
            "<b>THANH TOÁN TỰ ĐỘNG</b>\n"
            "nhập chính xác nội dung nhé!\n\n"
            '"chạm STK hoặc nội dung để copy"\n'
            "Số tài khoản● <code>071020259999</code>\n"
            f"Nội dung bắt buộc● <code>{memo}</code>\n"
            'Ngân hàng● STB " sacombank"'
        )
        try:
            api_host = "api" + "." + "vietqr" + "." + "io"
            resp = requests.post(
                f"https://{api_host}/v2/generate",
                json={
                    "accountNo": str(BANK_ACC).strip(),
                    "accountName": "NAP TIEN",
                    "acqId": 970403 if str(BANK_ID).strip().upper() == "STB" else str(BANK_ID).strip(),
                    "addInfo": memo,
                    "format": "text",
                    "template": "qr_only",
                },
                timeout=12,
            ).json()
            data_url = (resp.get("data") or {}).get("qrDataURL", "")
            if data_url and "," in data_url:
                raw_img = base64.b64decode(data_url.split(",", 1)[1])
                img = io.BytesIO(raw_img)
                img.name = f"vietqr_{uid}.png"
                bot.send_photo(call.message.chat.id, img, caption=caption, parse_mode="HTML")
            else:
                bot.send_message(
                    call.message.chat.id,
                    f"{caption}\n\n<i>(VietQR báo: {resp.get('code')} - {resp.get('desc')})</i>",
                    parse_mode="HTML",
                )
        except Exception as e:
            bot.send_message(call.message.chat.id, f"{caption}\n\n<i>(Lỗi tải QR: {e})</i>", parse_mode="HTML")
        return

    if call.data == "dep_usdt":
        try:
            unique_dec = str(uid)[-3:].zfill(3)
            text = (
                f"<b>NAP USDT TU DONG (1 USDT = {USDT_RATE:,}d)</b>\n"
                f"----------------------\n"
                f"<b>Mang BEP20 (BSC):</b>\n<code>{USDT_BEP20}</code>\n\n"
                f"<b>Mang TRC20 (TRON):</b>\n<code>{USDT_TRC20}</code>\n"
                f"----------------------\n"
                f"Vui long chuyen so tien co duoi thap phan la <b>.{unique_dec}</b>\n"
                f"Vi du nap 10 USDT hay chuyen: <b>10.{unique_dec} USDT</b>"
            )
            bot.send_message(call.message.chat.id, text, parse_mode="HTML")
        except Exception as e:
            bot.send_message(call.message.chat.id, f"Loi hien vi USDT: {e}")
        return
    if call.data.startswith("sel|"):
        code = call.data.split("|")[1]
        cat = get_category(code)
        if not cat:
            bot.answer_callback_query(call.id, "Danh muc khong ton tai!", show_alert=True)
            return
        with db_lock:
            conn = get_db()
            stock = conn.execute(
                "SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'",
                (code,),
            ).fetchone()[0]
            conn.close()
        if stock == 0:
            bot.answer_callback_query(call.id, "San pham nay hien dang het hang!", show_alert=True)
            return
        markup = InlineKeyboardMarkup(row_width=3)
        markup.add(
            make_btn("MUA 1", callback_data=f"buy|{code}|1"),
            make_btn("MUA 5", callback_data=f"buy|{code}|5"),
            make_btn("MUA 10", callback_data=f"buy|{code}|10"),
            make_btn("MUA 20", callback_data=f"buy|{code}|20"),
            make_btn("MUA 50", callback_data=f"buy|{code}|50"),
        )
        bot.send_message(
            call.message.chat.id,
            f"<b>{str(cat['name']).upper()}</b> (Ton kho: <code>{stock}</code>)\n"
            f"Don gia: <code>{cat['price']:,}d</code>\nChon so luong muon mua:",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return

    if call.data.startswith("apipage|"):
        page = int(call.data.split("|")[1])
        u = get_user(uid)
        text, markup = build_api_catalog_view(page, is_admin=(uid == ADMIN_ID), user_balance=u["balance"])
        if not text:
            bot.answer_callback_query(call.id, "Kho API hiện tạm trống!", show_alert=True)
            return
        try:
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=markup,
                parse_mode="HTML",
            )
        except Exception as e:
            print("apipage edit error:", e)
        bot.answer_callback_query(call.id)
        return

    if call.data.startswith("ttgroup|"):
        page = int(call.data.split("|")[1])
        text, markup = build_kenh_tiktok_view(page)
        try:
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=markup,
                parse_mode="HTML",
            )
        except Exception:
            pass
        bot.answer_callback_query(call.id)
        return

    if call.data.startswith("apicat|"):
        bot.answer_callback_query(call.id, "Đang tải sản phẩm...")
        try:
            _, cat_idx_str, sub_page_str = call.data.split("|")
            cat_idx = int(cat_idx_str)
            sub_page = int(sub_page_str)
            per_page = 8
            items = supplier_get_products(only_in_stock=True)
            cat_names = list(dict.fromkeys([p.get("category") or "Khác" for p in items]))
            if cat_idx >= len(cat_names):
                bot.send_message(call.message.chat.id, "Danh mục vừa thay đổi, vui lòng gõ lại /kho_api.")
                return
            chosen = cat_names[cat_idx]
            filtered = [p for p in items if (p.get("category") or "Khác") == chosen]
            total_pages = max(1, (len(filtered) + per_page - 1) // per_page)
            sub_page = max(0, min(sub_page, total_pages - 1))
            chunk = filtered[sub_page * per_page : (sub_page + 1) * per_page]

            markup = InlineKeyboardMarkup()
            for p in chunk:
                icon = "⚡" if int(p.get("stock", 0)) > 300 else "🔥"
                clean_name = (
                    str(p["name"]).replace("&amp;", "&").strip().upper()
                    .replace("ACC TIKTOK ", "").replace("ACC TITKOK ", "").strip()
                )
                label = clean_name[:18] + ("…" if len(clean_name) > 18 else "")
                markup.row(
                    make_btn(
                        f"{label} - {p['sell_price']:,}Đ ({p['stock']}) {icon}",
                        callback_data=f"apibuy|{p['id']}|1",
                    )
                )
            if total_pages > 1:
                nav = []
                if sub_page > 0:
                    nav.append(make_btn(f"TRANG {sub_page}", callback_data=f"apicat|{cat_idx}|{sub_page - 1}"))
                if sub_page + 1 < total_pages:
                    nav.append(make_btn(f"TRANG {sub_page + 2}", callback_data=f"apicat|{cat_idx}|{sub_page + 1}"))
                if nav:
                    markup.row(*nav)
            markup.row(make_btn("QUAY LẠI", callback_data="apipage|0", style="danger"))

            text = f"<b>{_rename_cat(chosen)} ({total_pages} TRANG)</b>"
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=markup,
                parse_mode="HTML",
            )
        except Exception as e:
            print("apicat error:", e)
            bot.send_message(call.message.chat.id, f"Lỗi mở danh mục: {e}")
        return
    if call.data.startswith("apibuy|"):
        _, pid, qty_str = call.data.split("|")
        qty = int(qty_str)
        target = next((x for x in supplier_get_products() if x["id"] == pid), None)
        if not target or target["stock"] < qty:
            bot.answer_callback_query(call.id, "San pham tam het hang o kho nguon!", show_alert=True)
            return

        total_sell = target["sell_price"] * qty
        if user["balance"] < total_sell:
            bot.answer_callback_query(
                call.id,
                f"Thieu {total_sell - user['balance']:,}d! Vui long nap them.",
                show_alert=True,
            )
            return

        src_bal = supplier_get_balance()
        need_cost = target["base_price"] * qty
        if src_bal is not None and src_bal < need_cost:
            bot.answer_callback_query(call.id, "Kho tam bao tri, vui long thu lai sau!", show_alert=True)
            bot.send_message(
                ADMIN_ID,
                f"⚠️ KHÁCH ĐỦ TIỀN ĐẶT ĐƠN NHƯNG VÍ NGUỒN THIẾU:\n"
                f"• Khách ID: <code>{uid}</code>\n"
                f"• SP #{pid} (SL: {qty}) | Cần vốn: {need_cost:,}đ | Ví nguồn còn: {src_bal:,}đ",
                parse_mode="HTML",
            )
            return
        src_bal = supplier_get_balance()
        need_cost = target["base_price"] * qty
        if src_bal is not None and src_bal < need_cost:
            bot.answer_callback_query(call.id, "Kho tam bao tri, vui long thu lai sau!", show_alert=True)
            bot.send_message(
                ADMIN_ID,
                f"Canh bao: Vi nguon con {src_bal:,}d, khong du mua don {need_cost:,}d (SP #{pid}).",
            )
            return
        total_sell = target["sell_price"] * qty
        if user["balance"] < total_sell:
            bot.answer_callback_query(
                call.id,
                f"Thieu {total_sell - user['balance']:,}d! Vui long nap them.",
                show_alert=True,
            )
            return
        with db_lock:
            conn = get_db()
            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (total_sell, uid))
            conn.commit()
            conn.close()
        ok, delivered, err = supplier_buy(pid, qty)
        if not ok:
            with db_lock:
                conn = get_db()
                conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (total_sell, uid))
                conn.commit()
                conn.close()
            bot.send_message(call.message.chat.id, "Don hang khong thanh cong, da hoan 100% so du.")
            bot.send_message(ADMIN_ID, f"Loi mua API SP #{pid}: {err}")
            return
        raw_text = "\n".join(delivered)
        bot.send_message(
            call.message.chat.id,
            f"<b>GIAO HANG THANH CONG ({len(delivered)}):</b>\n<pre>{raw_text}</pre>",
            parse_mode="HTML",
        )
        return

    if call.data.startswith("buy|"):
        _, code, qty_str = call.data.split("|")
        qty = int(qty_str)
        cat = get_category(code)
        if not cat:
            return
        total_cost = cat["price"] * qty
        if user["balance"] < total_cost:
            bot.answer_callback_query(
                call.id,
                f"Thieu {total_cost - user['balance']:,}d! Vui long nap them.",
                show_alert=True,
            )
            return
        with db_lock:
            conn = get_db()
            items = conn.execute(
                "SELECT id, data, is_file FROM inventory WHERE type=? AND status='available' LIMIT ?",
                (code, qty),
            ).fetchall()
            if len(items) < qty:
                conn.close()
                bot.answer_callback_query(call.id, f"Kho chi con {len(items)} cai!", show_alert=True)
                return
            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (total_cost, uid))
            ids = [str(x["id"]) for x in items]
            placeholders = ",".join(["?"] * len(ids))
            conn.execute(
                f"UPDATE inventory SET status='sold', buyer_id=?, sold_at=? WHERE id IN ({placeholders})",
                [uid, int(time.time())] + ids,
            )
            conn.commit()
            conn.close()
        bot.send_message(
            call.message.chat.id,
            f"Mua thanh cong <b>{qty} {cat['name']}</b> (-{total_cost:,}d). Dang xuat hang...",
            parse_mode="HTML",
        )
        file_items = [x for x in items if x["is_file"] == 1]
        text_items = [x for x in items if x["is_file"] == 0]
        for item in file_items:
                bot.send_document(
                    call.message.chat.id,
                    file_obj,
                    caption=f"File chua {len(text_items)} {cat['name']} cua ban.",
                )

@bot.message_handler(commands=['admin'])
def admin_help(message):
    if message.from_user.id != ADMIN_ID:
        return
    cats = get_categories()
    cat_list = "\n".join(
        [f"- <code>{c['code']}</code> : {c['name']} ({c['price']:,}d)" for c in cats]
    ) or "- <i>Chua co phan loai nao</i>"
    text = (
        f"<b>BANG LENH QUAN TRI</b>\n"
        f"----------------------\n"
        f"<b>Ma phan loai hien co:</b>\n{cat_list}\n\n"
        f"- Them loai: /them_sp tele Telegram 15000\n"
        f"- Xoa loai: /xoa_sp tele\n"
        f"- Doi gia: /setgia tele 18000\n"
        f"- Nap chu: /nap proxy (xuong dong dan danh sach)\n"
        f"- Nap file: gui file .zip/.rar kem ghi chu #tele\n"
        f"- Nap loat file: /chedo tele (xong go /chedo off)\n"
        f"- Xem kho API: /kho_api\n"
        f"- Cong/tru tien: /cong 123456789 50000\n"
        f"- Thong ke: /thongke"
    )
    bot.reply_to(message, text, parse_mode="HTML")

@bot.message_handler(commands=['them_sp'])
def admin_add_cat(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        parts = message.text.split()
        code = parts[1].lower()
        price = int(parts[-1])
        name = " ".join(parts[2:-1])
        if not name:
            raise ValueError()
        with db_lock:
            conn = get_db()
            conn.execute("INSERT OR REPLACE INTO categories (code, name, price) VALUES (?, ?, ?)", (code, name, price))
            conn.commit()
            conn.close()
        bot.reply_to(message, f"Da luu: <b>{name}</b> | Ma: <code>#{code}</code> | Gia: <b>{price:,}d</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cu phap: /them_sp tele Telegram 15000", parse_mode="HTML")

@bot.message_handler(commands=['xoa_sp'])
def admin_del_cat(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        code = message.text.split()[1].lower()
        with db_lock:
            conn = get_db()
            conn.execute("DELETE FROM categories WHERE code = ?", (code,))
            conn.commit()
            conn.close()
        bot.reply_to(message, f"Da xoa phan loai <code>{code}</code>.", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cu phap: /xoa_sp tele", parse_mode="HTML")

@bot.message_handler(commands=['chedo'])
def admin_set_upload_mode(message):
    global ADMIN_UPLOAD_MODE
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split()
    if len(parts) < 2 or parts[1].lower() == "off":
        ADMIN_UPLOAD_MODE = ""
        bot.reply_to(message, "Da tat che do nap hang loat.")
        return
    code = parts[1].lower().replace("#", "")
    cat = get_category(code)
    if not cat:
        bot.reply_to(message, f"Khong tim thay ma <code>{code}</code>.", parse_mode="HTML")
        return
    ADMIN_UPLOAD_MODE = code
    bot.reply_to(message, f"Dang bat nap hang loat cho <b>{cat['name']}</b>. Xong go /chedo off.", parse_mode="HTML")

@bot.message_handler(content_types=['document'])
def admin_upload_doc(message):
    if message.from_user.id != ADMIN_ID:
        return
    code = ""
    if message.caption and message.caption.strip().startswith("#"):
        code = message.caption.strip().lower().split()[0].replace("#", "")
    elif ADMIN_UPLOAD_MODE:
        code = ADMIN_UPLOAD_MODE
    if not code:
        return
    cat = get_category(code)
    if not cat:
        bot.reply_to(message, f"Chua co ma <code>{code}</code>.", parse_mode="HTML")
        return
    with db_lock:
        conn = get_db()
        conn.execute(
            "INSERT INTO inventory (type, data, is_file, status, added_at) VALUES (?, ?, 1, 'available', ?)",
            (code, message.document.file_id, int(time.time())),
        )
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (code,)).fetchone()[0]
        conn.close()
    bot.reply_to(message, f"Da nap 1 file vao <b>{cat['name']}</b> (Tong ton: <b>{count}</b>)", parse_mode="HTML")

@bot.message_handler(commands=['nap'])
def admin_upload_text(message):
    if message.from_user.id != ADMIN_ID:
        return
    lines = message.text.split("\n")
    header = lines[0].split()
    if len(header) < 2:
        bot.reply_to(message, "Cu phap: /nap proxy roi xuong dong dan danh sach.", parse_mode="HTML")
        return
    code = header[1].lower()
    cat = get_category(code)
    if not cat:
        bot.reply_to(message, f"Ma <code>{code}</code> khong ton tai.", parse_mode="HTML")
        return
    items = [line.strip() for line in lines[1:] if line.strip()]
    if items:
        with db_lock:
            conn = get_db()
            now = int(time.time())
            conn.executemany(
                "INSERT INTO inventory (type, data, is_file, status, added_at) VALUES (?, ?, 0, 'available', ?)",
                [(code, x, now) for x in items],
            )
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (code,)).fetchone()[0]
            conn.close()
        bot.reply_to(message, f"Da nap <b>{len(items)}</b> muc vao <b>{cat['name']}</b> (Tong ton: <b>{count}</b>)", parse_mode="HTML")
    else:
        bot.reply_to(message, "Chua co du lieu ben duoi lenh /nap.", parse_mode="HTML")

@bot.message_handler(commands=['setgia', 'set_gia'])
def admin_set_price(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, code, new_price = message.text.split()
        code = code.lower()
        new_price = int(new_price)
        cat = get_category(code)
        if cat:
            with db_lock:
                conn = get_db()
                conn.execute("UPDATE categories SET price = ? WHERE code = ?", (new_price, code))
                conn.commit()
                conn.close()
            bot.reply_to(message, f"Da doi gia <b>{cat['name']}</b> thanh <b>{new_price:,}d</b>", parse_mode="HTML")
        else:
            bot.reply_to(message, f"Khong tim thay ma <code>{code}</code>.", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cu phap: /setgia tele 15000", parse_mode="HTML")

@bot.message_handler(commands=['cong'])
def admin_add_balance(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, target_id, amount = message.text.split()
        target_id = int(target_id)
        amount = int(amount)
        get_user(target_id)
        with db_lock:
            conn = get_db()
            conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, target_id))
            conn.commit()
            conn.close()
        bot.reply_to(message, f"Da cong <b>{amount:,}d</b> cho ID <code>{target_id}</code>", parse_mode="HTML")
        bot.send_message(target_id, f"Admin da dieu chinh so du cua ban: <b>{amount:+,}d</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cu phap: /cong 123456789 50000", parse_mode="HTML")

@bot.message_handler(commands=['thongke'])
def admin_stats(message):
    if message.from_user.id != ADMIN_ID:
        return
    cats = get_categories()
    with db_lock:
        conn = get_db()
        total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        stat_lines = []
        for c in cats:
            avail = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (c["code"],)).fetchone()[0]
            sold = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='sold'", (c["code"],)).fetchone()[0]
            stat_lines.append(f"- {c['name']}: Con <b>{avail}</b> | Da ban <b>{sold}</b>")
        conn.close()
    text = f"<b>THONG KE HE THONG</b>\nTong thanh vien: <code>{total_users}</code>\n----------------------\n" + "\n".join(stat_lines)
    bot.reply_to(message, text, parse_mode="HTML")
@bot.message_handler(commands=['khach', 'users'])
def admin_list_users(message):
    if message.from_user.id != ADMIN_ID:
        return
    with db_lock:
        conn = get_db()
        rows = conn.execute("SELECT user_id, balance FROM users ORDER BY rowid DESC").fetchall()
        conn.close()

    if not rows:
        bot.reply_to(message, "📭 Chưa có khách hàng nào ghé qua Bot.")
        return

    header = f"👥 <b>DANH SÁCH KHÁCH ĐÃ GHÉ BOT ({len(rows)} người):</b>\n━━━━━━━━━━━━━━━━━━\n"
    chunk = header
    for idx, r in enumerate(rows, 1):
        uid_val = r[0] if not isinstance(r, dict) else r.get("user_id")
        bal_val = r[1] if not isinstance(r, dict) else r.get("balance", 0)
        line = f"{idx}. ID: <code>{uid_val}</code> | Số dư: <b>{int(bal_val or 0):,}đ</b>\n"
        if len(chunk) + len(line) > 3800:
            bot.send_message(message.chat.id, chunk, parse_mode="HTML")
            chunk = ""
        chunk += line
    if chunk:
        bot.send_message(message.chat.id, chunk, parse_mode="HTML")
from smm_bot import register_buff_live_handlers
register_buff_live_handlers(bot, get_db, db_lock)

@bot.callback_query_handler(func=lambda call: call.data == "open_kho_now")
def cb_open_kho_now(call):
       bot.answer_callback_query(call.id)
       uid = call.from_user.id
       u = get_user(uid)
       text, markup = build_api_catalog_view(0, is_admin=(uid == ADMIN_ID), user_balance=u["balance"])
       if text:
           bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == "back_main_menu")
def cb_back_main_menu(call):
    bot.answer_callback_query(call.id)
    uid = call.from_user.id
    user = get_user(uid)

    markup = InlineKeyboardMarkup()
    markup.row(
        make_btn("📦 KHO TÀI NGUYÊN", callback_data="open_kho_now"),
        make_btn("🔥 BUFF TƯƠNG TÁC", callback_data="smm_back_cats"),
    )
    markup.row(
        make_btn("/// NẠP TIỀN", callback_data="dep_menu"),
        make_btn("GỬI TIN NHẮN ADMIN", url="https://t.me/linhhcc"),
    )

    text = (
        f"👋 <b>CHÀO MỪNG ĐẾN VỚI HỆ THỐNG TỰ ĐỘNG 24/7</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🆔 ID của bạn: <code>{uid}</code>\n"
        f"💳 Số dư ví chung: <b>{int(user['balance']):,}đ</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👇 <i>Chọn dịch vụ bạn muốn sử dụng bên dưới:</i>"
    )
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)

@bot.message_handler(commands=['start', 'menu', 'help'])
def cmd_start_welcome(message):
    uid = message.from_user.id
    user = get_user(uid)

    markup = InlineKeyboardMarkup()
    markup.row(
        make_btn("📦 KHO TÀI NGUYÊN", callback_data="open_kho_now"),
        make_btn("🔥 BUFF TƯƠNG TÁC", callback_data="smm_back_cats"),
    )
    markup.row(
        make_btn("/// NẠP TIỀN", callback_data="dep_menu"),
        make_btn("GỬI TIN NHẮN ADMIN", url="https://t.me/linhhcc"),
    )

    text = (
        f"👋 <b>CHÀO MỪNG ĐẾN VỚI HỆ THỐNG TỰ ĐỘNG 24/7</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🆔 ID của bạn: <code>{uid}</code>\n"
        f"💳 Số dư ví chung: <b>{int(user['balance']):,}đ</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👇 <i>Chọn dịch vụ bạn muốn sử dụng bên dưới:</i>"
    )
    bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)


@bot.message_handler(func=lambda message: True, content_types=['text'])
def auto_reply_fallback(message):
    if message.text and message.text.startswith("/"):
        return
    uid = message.from_user.id
    user = get_user(uid)
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        make_btn("/// KHO TÀI NGUYÊN", callback_data="apipage|0"),
        make_btn("/// NẠP TIỀN TỰ ĐỘNG", callback_data="dep_menu"),
        make_btn("GỬI TIN NHẮN ADMIN", url=SUPPORT_URL),
    )
    bot.reply_to(
        message,
        f"✅ <b>Hệ thống đã nhận tin nhắn của bạn!</b>\n"
        f"• ID: <code>{uid}</code> | Số dư: <b>{user['balance']:,}đ</b>\n\n"
        f"Vui lòng chọn nhanh chức năng bên dưới hoặc bấm <b>GỬI TIN NHẮN ADMIN</b> để được hỗ trợ trực tiếp:",
        reply_markup=markup,
        parse_mode="HTML",
    )

@app.route("/webhook/sepay", methods=["POST"])
def sepay_webhook():
    import re
    expected_key = os.environ.get("SEPAY_API_KEY", "").strip()
    auth = (
        request.headers.get("Authorization", "")
        + " "
        + request.headers.get("X-API-Key", "")
        + " "
        + request.headers.get("Apikey", "")
    ).strip()
    data = request.get_json(silent=True) or {}
    print("SEPAY HIT:", {"auth_ok": (not expected_key or expected_key in auth), "data": data}, flush=True)
    if str(data.get("transferType", "in")).lower() != "in":
        return {"ok": True, "ignored": True}, 200
    amount = int(round(float(str(data.get("transferAmount", 0)).replace(",", ""))))
    content = " ".join([
        str(data.get("content", "")),
        str(data.get("description", "")),
        str(data.get("code", "")),
    ])
    m = re.search(r"NAP[\s\-_]*(\d{5,})", content, re.IGNORECASE)
    if not m or amount <= 0:
        print("SEPAY SKIP:", {"content": content, "amount": amount}, flush=True)
        return {"ok": True, "matched": False}, 200
    uid = int(m.group(1))
    tx_id = f"VND_{data.get('id', f'{uid}_{amount}_{int(time.time())}')}"
    try:
        get_user(uid)
        with db_lock:
            conn = get_db()
            user_cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
            id_col = "user_id" if "user_id" in user_cols else ("uid" if "uid" in user_cols else user_cols[0])
            bal_col = "balance" if "balance" in user_cols else ("coin" if "coin" in user_cols else "money")
            conn.execute(f"INSERT OR IGNORE INTO users ({id_col}, {bal_col}) VALUES (?, 0)", (uid,))
            exists = None
            try:
                exists = conn.execute("SELECT 1 FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
            except Exception as tx_err:
                print("SEPAY TX CHECK WARN:", tx_err, flush=True)
            if not exists:
                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO transactions (tx_id, type, amount, uid, time) VALUES (?, 'VND', ?, ?, ?)",
                        (tx_id, amount, uid, int(time.time())),
                    )
                except Exception as tx_err:
                    print("SEPAY TX INSERT WARN:", tx_err, flush=True)
                conn.execute(
                    f"UPDATE users SET {bal_col} = COALESCE({bal_col}, 0) + ? WHERE {id_col} = ?",
                    (amount, uid),
                )
            row = conn.execute(f"SELECT {bal_col} FROM users WHERE {id_col} = ?", (uid,)).fetchone()
            new_bal = row[0] if row else amount
            conn.commit()
            conn.close()
        if exists:
            return {"ok": True, "duplicate": True, "balance": new_bal}, 200
        try:
            bot.send_message(
                uid,
                f"Đã cộng tự động <b>+{amount:,}đ</b>.\nSố dư hiện tại: <b>{new_bal:,}đ</b>",
                parse_mode="HTML",
            )
        except Exception as msg_err:
            print("SEPAY TG SEND WARN:", msg_err, flush=True)
        return {"ok": True, "uid": uid, "amount": amount, "balance": new_bal}, 200
    except Exception as e:
        print("SEPAY DB ERROR:", e, flush=True)
        return {"ok": False, "error": str(e)}, 500

def run_bot_forever():
    try:
        bot.remove_webhook()
    except Exception as e:
        print("Remove webhook error:", e)
    while True:
        try:
            bot.infinity_polling(skip_pending=False, timeout=20, long_polling_timeout=20)
        except Exception as e:
            print("Polling error, retrying in 5s:", e)
            time.sleep(5)

if __name__ == "__main__":
    threading.Thread(target=run_bot_forever, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

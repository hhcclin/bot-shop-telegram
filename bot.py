import os
import io
import time
import sqlite3
import threading
import requests
from flask import Flask, request
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# ================= 1. CẤU HÌNH HỆ THỐNG =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID", "6273066670"))

BANK_ID = os.environ.get("BANK_ID", "STB")
BANK_ACC = os.environ.get("BANK_ACC", "911995")

USDT_BEP20 = os.environ.get("USDT_BEP20", "0x8b96f87c970bdecct5d3fff70ceb3ae1fd72454dc")
USDT_TRC20 = os.environ.get("USDT_TRC20", "TPeCDtF52x1S6yErw8rdSWNvhdFhKtzinh")
BSCSCAN_API_KEY = os.environ.get("BSCSCAN_API_KEY", "")
TRONGRID_API_KEY = os.environ.get("TRONGRID_API_KEY", "")
USDT_RATE = int(os.environ.get("USDT_RATE", "25500"))

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)
db_lock = threading.Lock()

# ================= 2. CƠ SỞ DỮ LIỆU SQLITE =================
def get_db():
    conn = sqlite3.connect("shop_bot.db", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db_lock:
        conn = get_db()
        c = conn.cursor()
        c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, balance INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS inventory (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, data TEXT, is_file INTEGER DEFAULT 0, status TEXT, buyer_id INTEGER, added_at INTEGER, sold_at INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS transactions (tx_id TEXT PRIMARY KEY, type TEXT, amount REAL, uid INTEGER, time INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value INTEGER)")
        c.execute("INSERT OR IGNORE INTO config (key, value) VALUES ('tdata', 15000), ('session', 12000), ('proxy', 5000), ('account', 20000)")
        conn.commit()
        conn.close()

init_db()

def get_prices():
    with db_lock:
        conn = get_db()
        rows = conn.execute("SELECT key, value FROM config").fetchall()
        conn.close()
        return {r["key"]: r["value"] for r in rows}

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

# ================= 3. MENU KHÁCH HÀNG =================
@bot.message_handler(commands=['start'])
def start_cmd(message):
    user = get_user(message.from_user.id)
    prices = get_prices()
    with db_lock:
        conn = get_db()
        c_tdata = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='tdata' AND status='available'").fetchone()[0]
        c_session = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='session' AND status='available'").fetchone()[0]
        c_proxy = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='proxy' AND status='available'").fetchone()[0]
        c_account = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='account' AND status='available'").fetchone()[0]
        conn.close()

    text = (
        f"🛒 <b>HỆ THỐNG BÁN TÀI NGUYÊN TỰ ĐỘNG</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 ID: <code>{user['user_id']}</code>\n"
        f"💰 Số dư: <b>{user['balance']:,}đ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 <b>BẢNG GIÁ & TỒN KHO:</b>\n"
        f"• 📱 <b>Tài khoản Tele:</b> <code>{prices.get('account', 20000):,}đ</code> <i>(Còn: {c_account})</i>\n"
        f"• 📁 <b>Tdata:</b> <code>{prices.get('tdata', 15000):,}đ</code> <i>(Còn: {c_tdata})</i>\n"
        f"• 📄 <b>Session:</b> <code>{prices.get('session', 12000):,}đ</code> <i>(Còn: {c_session})</i>\n"
        f"• 🌐 <b>Proxy:</b> <code>{prices.get('proxy', 5000):,}đ</code> <i>(Còn: {c_proxy})</i>\n"
    )

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📱 Mua TK Telegram", callback_data="sel_account"),
        InlineKeyboardButton("📁 Mua Tdata", callback_data="sel_tdata"),
        InlineKeyboardButton("📄 Mua Session", callback_data="sel_session"),
        InlineKeyboardButton("🌐 Mua Proxy", callback_data="sel_proxy")
    )
    markup.add(InlineKeyboardButton("💳 Nạp VNĐ / USDT", callback_data="dep_menu"))
    bot.send_message(message.chat.id, text, reply_markup=markup, parse_mode="HTML")

# ================= 4. XỬ LÝ NÚT BẤM =================
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    uid = call.from_user.id
    user = get_user(uid)
    prices = get_prices()

    if call.data == "dep_menu":
        markup = InlineKeyboardMarkup(row_width=1)
        markup.add(
            InlineKeyboardButton("🏦 Chuyển khoản Ngân hàng (VietQR 24/7)", callback_data="dep_vnd"),
            InlineKeyboardButton("₮ Nạp USDT (Mạng BEP20 / TRC20)", callback_data="dep_usdt")
        )
        bot.send_message(call.message.chat.id, "💳 <b>Chọn phương thức nạp tiền tự động:</b>", reply_markup=markup, parse_mode="HTML")

    elif call.data == "dep_vnd":
        memo = f"NAP{uid}"
        qr_url = f"https://vietqr.io{BANK_ID}-{BANK_ACC}-compact2.png?addInfo={memo}"
        caption = (
            f"🏦 <b>NẠP TIỀN NGÂN HÀNG TỰ ĐỘNG</b>\n"
            f"• Ngân hàng: <code>{BANK_ID}</code>\n"
            f"• Số tài khoản: <code>{BANK_ACC}</code>\n"
            f"• Nội dung bắt buộc: <code>{memo}</code>\n\n"
            f"⚡ <i>Hệ thống tự động cộng tiền sau 10 giây khi chuyển đúng nội dung.</i>"
        )
        bot.send_photo(call.message.chat.id, qr_url, caption=caption, parse_mode="HTML")

    elif call.data == "dep_usdt":
        unique_dec = str(uid)[-3:].zfill(3)
        text = (
            f"₮ <b>NẠP USDT TỰ ĐỘNG (1 USDT = {USDT_RATE:,}đ)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔸 <b>Mạng BEP20 (BSC):</b>\n<code>{USDT_BEP20}</code>\n\n"
            f"🔸 <b>Mạng TRC20 (TRON):</b>\n<code>{USDT_TRC20}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ <b>QUY TẮC NHẬN DIỆN TỰ ĐỘNG:</b>\n"
            f"Vui lòng chuyển số tiền có đuôi thập phân là <b>.{unique_dec}</b>\n"
            f"👉 Ví dụ nạp 10 USDT hãy chuyển: <b>10.{unique_dec} USDT</b>\n"
            f"⚡ <i>Tự động cộng tiền sau 30 - 60 giây.</i>"
        )
        bot.send_message(call.message.chat.id, text, parse_mode="HTML")

    elif call.data.startswith("sel_"):
        itype = call.data.split("_")[1]
        with db_lock:
            conn = get_db()
            stock = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (itype,)).fetchone()[0]
            conn.close()
        if stock == 0:
            bot.answer_callback_query(call.id, "❌ Sản phẩm này hiện đang hết hàng!", show_alert=True)
            return

        label = "TÀI KHOẢN TELEGRAM" if itype == "account" else itype.upper()
        markup = InlineKeyboardMarkup(row_width=3)
        markup.add(
            InlineKeyboardButton("Mua 1", callback_data=f"buy_{itype}_1"),
            InlineKeyboardButton("Mua 5", callback_data=f"buy_{itype}_5"),
            InlineKeyboardButton("Mua 10", callback_data=f"buy_{itype}_10"),
            InlineKeyboardButton("Mua 20", callback_data=f"buy_{itype}_20"),
            InlineKeyboardButton("Mua 50", callback_data=f"buy_{itype}_50")
        )
        bot.send_message(
            call.message.chat.id,
            f"📦 Sản phẩm: <b>{label}</b> (Tồn kho: <code>{stock}</code>)\nĐơn giá: <code>{prices[itype]:,}đ</code>\nChọn số lượng muốn mua:",
            reply_markup=markup,
            parse_mode="HTML"
        )

    elif call.data.startswith("buy_"):
        _, itype, qty_str = call.data.split("_")
        qty = int(qty_str)
        total_cost = prices[itype] * qty

        if user["balance"] < total_cost:
            bot.answer_callback_query(call.id, f"❌ Thiếu {total_cost - user['balance']:,}đ! Vui lòng nạp thêm.", show_alert=True)
            return

        with db_lock:
            conn = get_db()
            items = conn.execute("SELECT id, data, is_file FROM inventory WHERE type=? AND status='available' LIMIT ?", (itype, qty)).fetchall()
            if len(items) < qty:
                conn.close()
                bot.answer_callback_query(call.id, f"❌ Kho chỉ còn {len(items)} cái!", show_alert=True)
                return

            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (total_cost, uid))
            ids = [str(x["id"]) for x in items]
            conn.execute(f"UPDATE inventory SET status='sold', buyer_id=?, sold_at=? WHERE id IN ({','.join(['?']*len(ids))})", [uid, int(time.time())] + ids)
            conn.commit()
            conn.close()

        label = "TÀI KHOẢN TELEGRAM" if itype == "account" else itype.upper()
        bot.send_message(call.message.chat.id, f"✅ Mua thành công <b>{qty} {label}</b> (-{total_cost:,}đ). Đang xuất hàng...", parse_mode="HTML")

        file_items = [x for x in items if x["is_file"] == 1]
        text_items = [x for x in items if x["is_file"] == 0]

        for item in file_items:
            bot.send_document(call.message.chat.id, item["data"])
            time.sleep(0.3)

        if text_items:
            raw_text = "\n".join([x["data"] for x in text_items])
            if len(text_items) <= 15:
                bot.send_message(call.message.chat.id, f"📋 <b>DANH SÁCH {label} ({len(text_items)}):</b>\n<pre>{raw_text}</pre>", parse_mode="HTML")
            else:
                file_obj = io.BytesIO(raw_text.encode('utf-8'))
                file_obj.name = f"{itype}_{len(text_items)}pcs_{uid}.txt"
                bot.send_document(call.message.chat.id, file_obj, caption=f"📋 File chứa {len(text_items)} {label} của bạn.")

# ================= 5. BẢNG ĐIỀU KHIỂN ADMIN =================

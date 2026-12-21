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
@bot.message_handler(commands=['admin'])
def admin_help(message):
    if message.from_user.id != ADMIN_ID:
        return
    text = (
        "🛠 <b>LỆNH QUẢN TRỊ VIÊN (ADMIN):</b>\n\n"
        "1️⃣ <b>Nạp hàng dạng File (.zip/.rar):</b>\n"
        "Gửi file kèm ghi chú là <code>#account</code>, <code>#tdata</code> hoặc <code>#session</code>\n\n"
        "2️⃣ <b>Nạp Tài khoản Tele dạng chữ (SĐT|Pass|2FA):</b>\n"
        "<code>/nap_acc</code>\n<code>+84912345678|pass|2fa</code>\n\n"
        "3️⃣ <b>Nạp Proxy hàng loạt:</b>\n"
        "<code>/nap_proxy</code>\n<code>ip:port:user:pass</code>\n\n"
        "4️⃣ <b>Đổi giá sản phẩm:</b>\n"
        "<code>/setgia account 20000</code> (hoặc tdata, session, proxy)\n\n"
        "5️⃣ <b>Cộng/trừ tiền khách:</b>\n"
        "<code>/cong 123456789 50000</code>\n\n"
        "6️⃣ <b>Thống kê doanh thu & kho:</b>\n"
        "<code>/thongke</code>"
    )
    bot.reply_to(message, text, parse_mode="HTML")

@bot.message_handler(content_types=['document'])
def admin_upload_doc(message):
    if message.from_user.id != ADMIN_ID or not message.caption:
        return
    cap = message.caption.lower()
    for tag in ["#account", "#tdata", "#session"]:
        if tag in cap:
            itype = tag.replace("#", "")
            with db_lock:
                conn = get_db()
                conn.execute("INSERT INTO inventory (type, data, is_file, status, added_at) VALUES (?, ?, 1, 'available', ?)", (itype, message.document.file_id, int(time.time())))
                conn.commit()
                count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (itype,)).fetchone()[0]
                conn.close()
            bot.reply_to(message, f"✅ Đã nạp 1 file <code>{itype}</code>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")
            return

@bot.message_handler(commands=['nap_acc'])
def admin_upload_acc(message):
    if message.from_user.id != ADMIN_ID:
        return
    lines = [line.strip() for line in message.text.split('\n')[1:] if line.strip()]
    if lines:
        with db_lock:
            conn = get_db()
            now = int(time.time())
            conn.executemany("INSERT INTO inventory (type, data, is_file, status, added_at) VALUES ('account', ?, 0, 'available', ?)", [(x, now) for x in lines])
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='account' AND status='available'").fetchone()[0]
            conn.close()
        bot.reply_to(message, f"✅ Đã nạp <b>{len(lines)} Tài khoản Telegram</b>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")
    else:
        bot.reply_to(message, "❌ Vui lòng nhập danh sách tài khoản bên dưới lệnh <code>/nap_acc</code>.", parse_mode="HTML")

@bot.message_handler(commands=['nap_proxy'])
def admin_upload_proxy(message):
    if message.from_user.id != ADMIN_ID:
        return
    lines = [line.strip() for line in message.text.split('\n')[1:] if line.strip()]
    if lines:
        with db_lock:
            conn = get_db()
            now = int(time.time())
            conn.executemany("INSERT INTO inventory (type, data, is_file, status, added_at) VALUES ('proxy', ?, 0, 'available', ?)", [(x, now) for x in lines])
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='proxy' AND status='available'").fetchone()[0]
            conn.close()
        bot.reply_to(message, f"✅ Đã nạp <b>{len(lines)} Proxy</b>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")
    else:
        bot.reply_to(message, "❌ Không tìm thấy danh sách proxy bên dưới lệnh <code>/nap_proxy</code>.", parse_mode="HTML")

@bot.message_handler(commands=['setgia'])
def admin_set_price(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, itype, new_price = message.text.split()
        itype = itype.lower()
        new_price = int(new_price)
        if itype in ["account", "tdata", "session", "proxy"]:
            with db_lock:
                conn = get_db()
                conn.execute("INSERT OR REPLACE INTO config (key, value) VALUES (?, ?)", (itype, new_price))
                conn.commit()
                conn.close()
            bot.reply_to(message, f"✅ Đã cập nhật giá <b>{itype.upper()}</b> thành <b>{new_price:,}đ</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cú pháp: <code>/setgia account 20000</code>", parse_mode="HTML")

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
        bot.reply_to(message, f"✅ Đã cộng <b>{amount:,}đ</b> cho ID <code>{target_id}</code>", parse_mode="HTML")
        bot.send_message(target_id, f"💰 Admin đã điều chỉnh số dư của bạn: <b>{amount:+,}đ</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cú pháp: <code>/cong 123456789 50000</code>", parse_mode="HTML")

@bot.message_handler(commands=['thongke'])
def admin_stats(message):
    if message.from_user.id != ADMIN_ID:
        return
    with db_lock:
        conn = get_db()
        total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        sold_acc = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='account' AND status='sold'").fetchone()[0]
        sold_tdata = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='tdata' AND status='sold'").fetchone()[0]
        sold_session = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='session' AND status='sold'").fetchone()[0]
        sold_proxy = conn.execute("SELECT COUNT(*) FROM inventory WHERE type='proxy' AND status='sold'").fetchone()[0]
        conn.close()
    text = (
        f"📊 <b>THỐNG KÊ HỆ THỐNG</b>\n"
        f"• Tổng thành viên: <code>{total_users}</code>\n"
        f"• Đã bán TK Telegram: <code>{sold_acc}</code>\n"
        f"• Đã bán Tdata: <code>{sold_tdata}</code>\n"
        f"• Đã bán Session: <code>{sold_session}</code>\n"
        f"• Đã bán Proxy: <code>{sold_proxy}</code>"
    )
    bot.reply_to(message, text, parse_mode="HTML")

# ================= 6. WEBHOOK SEPAY & QUÉT USDT TỰ ĐỘNG =================
@app.route('/webhook/sepay', methods=['POST'])
def sepay_webhook():
    data = request.json
    if not data:
        return {"status": "ignored"}, 400

    amount = int(data.get("transferAmount", 0))
    content = str(data.get("content", "")).upper()
    tx_id = f"VND_{data.get('id')}"

    if "NAP" in content and amount > 0:
        try:
            uid_part = content.split("NAP")[1].split()[0]
            uid = int(''.join(filter(str.isdigit, uid_part)))
            get_user(uid)
            with db_lock:
                conn = get_db()
                exists = conn.execute("SELECT 1 FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
                if not exists:
                    conn.execute("INSERT INTO transactions (tx_id, type, amount, uid, time) VALUES (?, 'VND', ?, ?, ?)", (tx_id, amount, uid, int(time.time())))
                    conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, uid))
                    conn.commit()
                    conn.close()
                    bot.send_message(uid, f"🎉 Nạp thành công <b>{amount:,}đ</b> qua Ngân hàng!", parse_mode="HTML")
                    bot.send_message(ADMIN_ID, f"🔔 Khách <code>{uid}</code> vừa nạp <b>{amount:,}đ</b> (Bank).", parse_mode="HTML")
                else:
                    conn.close()
        except Exception as e:
            print("SePay Parse Error:", e)

    return {"status": "ok"}, 200

def process_usdt_deposit(tx_hash, usdt_amount, network):
    dec_part = f"{usdt_amount:.3f}".split(".")[1]
    with db_lock:
        conn = get_db()
        if conn.execute("SELECT 1 FROM transactions WHERE tx_id = ?", (tx_hash,)).fetchone():
            conn.close()
            return
        users = conn.execute("SELECT user_id FROM users").fetchall()
        for u in users:
            uid = u["user_id"]
            if str(uid).endswith(dec_part):
                vnd_add = int(usdt_amount * USDT_RATE)
                conn.execute("INSERT INTO transactions (tx_id, type, amount, uid, time) VALUES (?, ?, ?, ?, ?)", (tx_hash, f"USDT_{network}", usdt_amount, uid, int(time.time())))
                conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (vnd_add, uid))
                conn.commit()
                conn.close()
                bot.send_message(uid, f"🎉 Nhận <b>{usdt_amount} USDT</b> ({network}) -> Cộng <b>{vnd_add:,}đ</b>!", parse_mode="HTML")
                bot.send_message(ADMIN_ID, f"🔔 Khách <code>{uid}</code> vừa nạp <b>{usdt_amount} USDT</b> ({network}).", parse_mode="HTML")
                return
        conn.close()

def scan_usdt_worker():
    bep20_contract = "0x55d398326f99059fF775485246999027B3197955"
    trc20_contract = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"

    while True:
        if BSCSCAN_API_KEY and USDT_BEP20.startswith("0x"):
            try:
                url = f"https://bscscan.com{bep20_contract}&address={USDT_BEP20}&page=1&offset=10&sort=desc&apikey={BSCSCAN_API_KEY}"
                res = requests.get(url, timeout=10).json()
                if res.get("status") == "1":
                    for tx in res["result"]:
                        if tx["to"].lower() == USDT_BEP20.lower():
                            amt = int(tx["value"]) / (10 ** 18)
                            process_usdt_deposit(tx["hash"], amt, "BEP20")
            except Exception as e:
                print("BEP20 Scan Error:", e)

        if USDT_TRC20.startswith("T"):
            try:
                url = f"https://trongrid.io{USDT_TRC20}/transactions/trc20?limit=10&contract_address={trc20_contract}"
                headers = {"TRON-PRO-API-KEY": TRONGRID_API_KEY} if TRONGRID_API_KEY else {}
                res = requests.get(url, headers=headers, timeout=10).json()
                for tx in res.get("data", []):
                    if tx.get("to") == USDT_TRC20:
                        amt = int(tx["value"]) / (10 ** 6)
                        process_usdt_deposit(tx["transaction_id"], amt, "TRC20")
            except Exception as e:
                print("TRC20 Scan Error:", e)

        time.sleep(25)

@app.route('/')
def keep_alive():
    return "Shop Bot is running 24/7!", 200

if __name__ == "__main__":
    threading.Thread(target=scan_usdt_worker, daemon=True).start()
    threading.Thread(target=lambda: bot.infinity_polling(skip_pending=True), daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

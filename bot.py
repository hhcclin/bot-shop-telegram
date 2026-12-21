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
        ADMIN_UPLOAD_MODE = ""
        conn = get_db()
        c = conn.cursor()
        c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, balance INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS categories (code TEXT PRIMARY KEY, name TEXT, price INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS inventory (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, data TEXT, is_file INTEGER DEFAULT 0, status TEXT, buyer_id INTEGER, added_at INTEGER, sold_at INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS transactions (tx_id TEXT PRIMARY KEY, type TEXT, amount REAL, uid INTEGER, time INTEGER)")
        
        if c.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            defaults = [
                ("tdata_vn", "📁 Tdata Việt Nam", 15000),
                ("tdata_us", "📁 Tdata Ngoại", 12000),
                ("session", "📄 Session Tele", 12000),
                ("proxy", "🌐 Proxy IPv4", 5000)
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

# ================= 3. MENU KHÁCH HÀNG =================
@bot.message_handler(commands=['chedo'])
def admin_set_upload_mode(message):
    global ADMIN_UPLOAD_MODE
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split()
    if len(parts) < 2 or parts[1].lower() == "off":
        ADMIN_UPLOAD_MODE = ""
        bot.reply_to(message, "⏹ Đã tắt chế độ nạp hàng loạt.")
        return
    code = parts[1].lower().replace("#", "")
    cat = get_category(code)
    if not cat:
        bot.reply_to(message, f"❌ Không tìm thấy mã phân loại <code>{code}</code>.", parse_mode="HTML")
        return
    ADMIN_UPLOAD_MODE = code
    bot.reply_to(message, f"📥 <b>ĐANG BẬT NẠP HÀNG LOẠT: {cat['name']}</b>\nBây giờ bạn có thể kéo thả cả trăm file cùng lúc mà không cần gõ ghi chú. Nạp xong hãy gõ <code>/chedo off</code>.", parse_mode="HTML")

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
        bot.reply_to(message, f"❌ Chưa có mã phân loại <code>{code}</code>.", parse_mode="HTML")
        return
    with db_lock:
        conn = get_db()
        conn.execute("INSERT INTO inventory (type, data, is_file, status, added_at) VALUES (?, ?, 1, 'available', ?)", (code, message.document.file_id, int(time.time())))
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (code,)).fetchone()[0]
        conn.close()
    bot.reply_to(message, f"✅ Đã nạp 1 file vào <b>{cat['name']}</b> (Tổng tồn: <b>{count}</b>)", parse_mode="HTML")

# ================= 4. XỬ LÝ NÚT BẤM =================
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    uid = call.from_user.id
    user = get_user(uid)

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

    elif call.data.startswith("sel|"):
        code = call.data.split("|")[1]
        cat = get_category(code)
        if not cat:
            bot.answer_callback_query(call.id, "❌ Danh mục không tồn tại!", show_alert=True)
            return

        with db_lock:
            conn = get_db()
            stock = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (code,)).fetchone()[0]
            conn.close()
        if stock == 0:
            bot.answer_callback_query(call.id, "❌ Sản phẩm này hiện đang hết hàng!", show_alert=True)
            return

        markup = InlineKeyboardMarkup(row_width=3)
        markup.add(
            InlineKeyboardButton("Mua 1", callback_data=f"buy|{code}|1"),
            InlineKeyboardButton("Mua 5", callback_data=f"buy|{code}|5"),
            InlineKeyboardButton("Mua 10", callback_data=f"buy|{code}|10"),
            InlineKeyboardButton("Mua 20", callback_data=f"buy|{code}|20"),
            InlineKeyboardButton("Mua 50", callback_data=f"buy|{code}|50")
        )
        bot.send_message(
            call.message.chat.id,
            f"📦 Sản phẩm: <b>{cat['name']}</b> (Tồn kho: <code>{stock}</code>)\nĐơn giá: <code>{cat['price']:,}đ</code>\nChọn số lượng muốn mua:",
            reply_markup=markup,
            parse_mode="HTML"
        )

    elif call.data.startswith("buy|"):
        _, code, qty_str = call.data.split("|")
        qty = int(qty_str)
        cat = get_category(code)
        if not cat:
            return

        total_cost = cat["price"] * qty
        if user["balance"] < total_cost:
            bot.answer_callback_query(call.id, f"❌ Thiếu {total_cost - user['balance']:,}đ! Vui lòng nạp thêm.", show_alert=True)
            return

        with db_lock:
            conn = get_db()
            items = conn.execute("SELECT id, data, is_file FROM inventory WHERE type=? AND status='available' LIMIT ?", (code, qty)).fetchall()
            if len(items) < qty:
                conn.close()
                bot.answer_callback_query(call.id, f"❌ Kho chỉ còn {len(items)} cái!", show_alert=True)
                return

            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (total_cost, uid))
            ids = [str(x["id"]) for x in items]
            conn.execute(f"UPDATE inventory SET status='sold', buyer_id=?, sold_at=? WHERE id IN ({','.join(['?']*len(ids))})", [uid, int(time.time())] + ids)
            conn.commit()
            conn.close()

        bot.send_message(call.message.chat.id, f"✅ Mua thành công <b>{qty} {cat['name']}</b> (-{total_cost:,}đ). Đang xuất hàng...", parse_mode="HTML")

        file_items = [x for x in items if x["is_file"] == 1]
        text_items = [x for x in items if x["is_file"] == 0]

        for item in file_items:
            bot.send_document(call.message.chat.id, item["data"])
            time.sleep(0.3)

        if text_items:
            raw_text = "\n".join([x["data"] for x in text_items])
            if len(text_items) <= 15:
                bot.send_message(call.message.chat.id, f"📋 <b>DANH SÁCH {cat['name']} ({len(text_items)}):</b>\n<pre>{raw_text}</pre>", parse_mode="HTML")
            else:
                file_obj = io.BytesIO(raw_text.encode('utf-8'))
                file_obj.name = f"{code}_{len(text_items)}pcs_{uid}.txt"
                bot.send_document(call.message.chat.id, file_obj, caption=f"📋 File chứa {len(text_items)} {cat['name']} của bạn.")

# ================= 5. BẢNG ĐIỀU KHIỂN ADMIN =================
@bot.message_handler(commands=['admin'])
def admin_help(message):
    if message.from_user.id != ADMIN_ID:
        return
    cats = get_categories()
    cat_list = "\n".join([f"• <code>{c['code']}</code> : {c['name']} ({c['price']:,}đ)" for c in cats])
    text = (
        f"🛠 <b>QUẢN LÝ KHO & PHÂN LOẠI SẢN PHẨM:</b>\n\n"
        f"📌 <b>Danh sách mã phân loại hiện có:</b>\n{cat_list}\n\n"
        f"1️⃣ <b>Thêm phân loại mới:</b>\n"
        f"<code>/them_sp tdata_us Tdata Mỹ 18000</code>\n\n"
        f"2️⃣ <b>Xóa phân loại:</b>\n"
        f"<code>/xoa_sp tdata_us</code>\n\n"
        f"3️⃣ <b>Nạp hàng dạng File (.zip/.rar):</b>\n"
        f"Gửi file kèm ghi chú là <code>#mã_phân_loại</code> (VD: <code>#tdata_vn</code>)\n\n"
        f"4️⃣ <b>Nạp hàng dạng chữ (Proxy, SĐT|Pass|2FA):</b>\n"
        f"<code>/nap proxy</code>\n<code>ip:port:user:pass</code>\n\n"
        f"5️⃣ <b>Đổi giá / Cộng tiền / Thống kê:</b>\n"
        f"• <code>/setgia tdata_vn 16000</code>\n"
        f"• <code>/cong 123456789 50000</code>\n"
        f"• <code>/thongke</code>"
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
        bot.reply_to(message, f"✅ Đã lưu phân loại: <b>{name}</b>\n• Mã nạp: <code>#{code}</code>\n• Giá bán: <b>{price:,}đ</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "❌ Cú pháp: <code>/them_sp mã_ngắn Tên Hiển Thị Giá</code>\nVí dụ: <code>/them_sp tdata_vn 📁 Tdata Việt 15000</code>", parse_mode="HTML")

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
        bot.reply_to(message, f"🗑 Đã xóa phân loại <code>{code}</code>.", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "❌ Cú pháp: <code>/xoa_sp mã_ngắn</code>", parse_mode="HTML")

@bot.message_handler(content_types=['document'])
def admin_upload_doc(message):
    if message.from_user.id != ADMIN_ID or not message.caption:
        return
    cap = message.caption.strip().lower()
    if cap.startswith("#"):
        code = cap.split()[0].replace("#", "")
        cat = get_category(code)
        if not cat:
            bot.reply_to(message, f"❌ Chưa có mã phân loại <code>{code}</code>. Hãy gõ /admin để xem danh sách mã.", parse_mode="HTML")
            return
        with db_lock:
            conn = get_db()
            conn.execute("INSERT INTO inventory (type, data, is_file, status, added_at) VALUES (?, ?, 1, 'available', ?)", (code, message.document.file_id, int(time.time())))
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (code,)).fetchone()[0]
            conn.close()
        bot.reply_to(message, f"✅ Đã nạp 1 file vào mục <b>{cat['name']}</b>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")

@bot.message_handler(commands=['nap'])
def admin_upload_text(message):
    if message.from_user.id != ADMIN_ID:
        return
    lines = message.text.split('\n')
    header = lines[0].split()
    if len(header) < 2:
        bot.reply_to(message, "❌ Cú pháp: <code>/nap mã_phân_loại</code> rồi xuống dòng dán dữ liệu.", parse_mode="HTML")
        return
    code = header[1].lower()
    cat = get_category(code)
    if not cat:
        bot.reply_to(message, f"❌ Mã phân loại <code>{code}</code> không tồn tại.", parse_mode="HTML")
        return
    items = [line.strip() for line in lines[1:] if line.strip()]
    if items:
        with db_lock:
            conn = get_db()
            now = int(time.time())
            conn.executemany("INSERT INTO inventory (type, data, is_file, status, added_at) VALUES (?, ?, 0, 'available', ?)", [(code, x, now) for x in items])
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (code,)).fetchone()[0]
            conn.close()
        bot.reply_to(message, f"✅ Đã nạp <b>{len(items)}</b> mục vào <b>{cat['name']}</b>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")
    else:
        bot.reply_to(message, "❌ Chưa có danh sách dữ liệu bên dưới lệnh <code>/nap</code>.", parse_mode="HTML")
@bot.message_handler(commands=['setgia'])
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
            bot.reply_to(message, f"✅ Đã cập nhật giá <b>{cat['name']}</b> thành <b>{new_price:,}đ</b>", parse_mode="HTML")
        else:
            bot.reply_to(message, f"❌ Không tìm thấy mã <code>{code}</code>.", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cú pháp: <code>/setgia tdata_vn 15000</code>", parse_mode="HTML")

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
    cats = get_categories()
    with db_lock:
        conn = get_db()
        total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        stat_lines = []
        for c in cats:
            avail = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='available'", (c["code"],)).fetchone()[0]
            sold = conn.execute("SELECT COUNT(*) FROM inventory WHERE type=? AND status='sold'", (c["code"],)).fetchone()[0]
            stat_lines.append(f"• {c['name']}: Còn <b>{avail}</b> | Đã bán <b>{sold}</b>")
        conn.close()
    text = (
        f"📊 <b>THỐNG KÊ HỆ THỐNG</b>\n"
        f"👤 Tổng thành viên: <code>{total_users}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        + "\n".join(stat_lines)
    )
    bot.reply_to(message, text, parse_mode="HTML")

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

def run_bot_forever():
    try:
        bot.remove_webhook()
    except Exception as e:
        print("Remove webhook error:", e)
    while True:
        try:
            bot.infinity_polling(
                skip_pending=False,
                timeout=20,
                long_polling_timeout=20
            )
        except Exception as e:
            print("Polling error, retrying in 5s:", e)
            time.sleep(5)

if __name__ == "__main__":
    threading.Thread(target=scan_usdt_worker, daemon=True).start()
    threading.Thread(target=run_bot_forever, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)


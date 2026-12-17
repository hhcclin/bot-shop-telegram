import os
import io
import time
import threading
import requests
from flask import Flask, request
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from pymongo import MongoClient

# ================= 1. CẤU HÌNH HỆ THỐNG (LẤY TỪ RENDER ENV) =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "7853424419:AAG4K8hnKo8Bpp3hRaQ4HxXtcmsKpUtlDq8")
MONGO_URI = os.environ.get("MONGO_URI", "DIEN_LINK_MONGODB_ATLAS")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "linhhcc"))  # Thay bằng ID Telegram của bạn

# Cấu hình Ngân hàng VN (VietQR + SePay)
BANK_ID = os.environ.get("BANK_ID", "STB")              # VD: MB, VCB, TCB, ACB, VPB
BANK_ACC = os.environ.get("BANK_ACC", "911995")    # Số tài khoản nhận tiền

# Cấu hình Ví Crypto (USDT)
USDT_BEP20 = os.environ.get("USDT_BEP20", "0xDiaChiViBEP20CuaBan")
USDT_TRC20 = os.environ.get("USDT_TRC20", "TDiaChiViTRC20CuaBan")
BSCSCAN_API_KEY = os.environ.get("BSCSCAN_API_KEY", "")
TRONGRID_API_KEY = os.environ.get("TRONGRID_API_KEY", "")
USDT_RATE = int(os.environ.get("USDT_RATE", "25500"))  # 1 USDT = 25,500 VNĐ

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)

# Kết nối MongoDB Atlas
client = MongoClient(MONGO_URI)
db = client["telegram_shop_db"]
users_col = db["users"]
inv_col = db["inventory"]
tx_col = db["transactions"]
config_col = db["config"]

# Khởi tạo giá mặc định nếu chưa có trong DB
def init_prices():
    if not config_col.find_one({"_id": "prices"}):
        config_col.insert_one({
            "_id": "prices",
            "tdata": 15000,
            "session": 12000,
            "proxy": 5000
        })

init_prices()

def get_prices():
    return config_col.find_one({"_id": "prices"})

def get_user(user_id):
    user = users_col.find_one({"user_id": user_id})
    if not user:
        user = {"user_id": user_id, "balance": 0}
        users_col.insert_one(user)
    return user

# ================= 2. MENU KHÁCH HÀNG =================
@bot.message_handler(commands=['start'])
def start_cmd(message):
    user = get_user(message.from_user.id)
    prices = get_prices()

    c_tdata = inv_col.count_documents({"type": "tdata", "status": "available"})
    c_session = inv_col.count_documents({"type": "session", "status": "available"})
    c_proxy = inv_col.count_documents({"type": "proxy", "status": "available"})

    text = (
        f"🛒 **HỆ THỐNG BÁN TÀI NGUYÊN TỰ ĐỘNG**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 ID: `{user['user_id']}`\n"
        f"💰 Số dư: **{user['balance']:,}đ**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 **BẢNG GIÁ & TỒN KHO:**\n"
        f"• 📁 **Tdata:** `{prices['tdata']:,}đ` _(Còn: {c_tdata})_\n"
        f"• 📄 **Session:** `{prices['session']:,}đ` _(Còn: {c_session})_\n"
        f"• 🌐 **Proxy:** `{prices['proxy']:,}đ` _(Còn: {c_proxy})_\n"
    )

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📁 Mua Tdata", callback_data="sel_tdata"),
        InlineKeyboardButton("📄 Mua Session", callback_data="sel_session"),
        InlineKeyboardButton("🌐 Mua Proxy", callback_data="sel_proxy"),
        InlineKeyboardButton("💳 Nạp VNĐ / USDT", callback_data="dep_menu")
    )
    bot.send_message(message.chat.id, text, reply_markup=markup, parse_mode="Markdown")

# ================= 3. XỬ LÝ NÚT BẤM (MUA HÀNG & NẠP TIỀN) =================
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    uid = call.from_user.id
    user = get_user(uid)
    prices = get_prices()

    # Menu chọn cổng nạp
    if call.data == "dep_menu":
        markup = InlineKeyboardMarkup(row_width=1)
        markup.add(
            InlineKeyboardButton("🏦 Chuyển khoản Ngân hàng (VietQR 24/7)", callback_data="dep_vnd"),
            InlineKeyboardButton("₮ Nạp USDT (Mạng BEP20 / TRC20)", callback_data="dep_usdt")
        )
        bot.send_message(call.message.chat.id, "💳 **Chọn phương thức nạp tiền tự động:**", reply_markup=markup, parse_mode="Markdown")

    # Nạp VNĐ qua VietQR
    elif call.data == "dep_vnd":
        memo = f"NAP{uid}"
        qr_url = f"https://vietqr.io{BANK_ID}-{BANK_ACC}-compact2.png?addInfo={memo}"
        caption = (
            f"🏦 **NẠP TIỀN NGÂN HÀNG TỰ ĐỘNG**\n"
            f"• Ngân hàng: `{BANK_ID}`\n"
            f"• Số tài khoản: `{BANK_ACC}`\n"
            f"• Nội dung bắt buộc: `{memo}`\n\n"
            f"⚡ _Hệ thống tự động cộng tiền sau 10 giây khi chuyển đúng nội dung._"
        )
        bot.send_photo(call.message.chat.id, qr_url, caption=caption, parse_mode="Markdown")

    # Nạp USDT BEP20 / TRC20
    elif call.data == "dep_usdt":
        # Lấy 3 số cuối của User ID làm mã lẻ định danh
        unique_dec = str(uid)[-3:].zfill(3)
        text = (
            f"₮ **NẠP USDT TỰ ĐỘNG (1 USDT = {USDT_RATE:,}đ)**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔸 **Mạng BEP20 (BSC):**\n`{USDT_BEP20}`\n\n"
            f"🔸 **Mạng TRC20 (TRON):**\n`{USDT_TRC20}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ **QUY TẮC NHẬN DIỆN TỰ ĐỘNG:**\n"
            f"Vui lòng chuyển số tiền có đuôi thập phân là **`.{unique_dec}`**\n"
            f"👉 Ví dụ nạp 10 USDT hãy chuyển: **`10.{unique_dec}` USDT**\n"
            f"⚡ _Tự động cộng tiền sau 30 - 60 giây._"
        )
        bot.send_message(call.message.chat.id, text, parse_mode="Markdown")

    # Chọn số lượng mua
    elif call.data.startswith("sel_"):
        itype = call.data.split("_")[1]
        stock = inv_col.count_documents({"type": itype, "status": "available"})
        if stock == 0:
            bot.answer_callback_query(call.id, "❌ Sản phẩm này hiện đang hết hàng!", show_alert=True)
            return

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
            f"📦 Sản phẩm: **{itype.upper()}** (Tồn kho: `{stock}`)\nĐơn giá: `{prices[itype]:,}đ`\nChọn số lượng muốn mua:",
            reply_markup=markup,
            parse_mode="Markdown"
        )

    # Thực hiện giao dịch mua hàng
    elif call.data.startswith("buy_"):
        _, itype, qty_str = call.data.split("_")
        qty = int(qty_str)
        unit_price = prices[itype]
        total_cost = unit_price * qty

        if user["balance"] < total_cost:
            bot.answer_callback_query(call.id, f"❌ Thiếu {total_cost - user['balance']:,}đ! Vui lòng nạp thêm.", show_alert=True)
            return

        items = list(inv_col.find({"type": itype, "status": "available"}).limit(qty))
        if len(items) < qty:
            bot.answer_callback_query(call.id, f"❌ Kho chỉ còn {len(items)} cái!", show_alert=True)
            return

        # Trừ tiền và đánh dấu đã bán
        users_col.update_one({"user_id": uid}, {"$inc": {"balance": -total_cost}})
        item_ids = [x["_id"] for x in items]
        inv_col.update_many(
            {"_id": {"$in": item_ids}},
            {"$set": {"status": "sold", "buyer_id": uid, "sold_at": int(time.time())}}
        )

        bot.send_message(call.message.chat.id, f"✅ Mua thành công **{qty} {itype.upper()}** (-{total_cost:,}đ). Đang xuất hàng...", parse_mode="Markdown")

        if itype in ["tdata", "session"]:
            for item in items:
                bot.send_document(call.message.chat.id, item["data"])
                time.sleep(0.3)
        elif itype == "proxy":
            proxy_text = "\n".join([x["data"] for x in items])
            if qty <= 15:
                bot.send_message(call.message.chat.id, f"🌐 **DANH SÁCH PROXY ({qty} cái):**\n```\n{proxy_text}\n```", parse_mode="Markdown")
            else:
                # Nếu mua > 15 proxy, xuất ra file .txt cho gọn
                file_obj = io.BytesIO(proxy_text.encode('utf-8'))
                file_obj.name = f"Proxy_{qty}pcs_{uid}.txt"
                bot.send_document(call.message.chat.id, file_obj, caption=f"🌐 File chứa {qty} Proxy của bạn.")

# ================= 4. BẢNG ĐIỀU KHIỂN ADMIN =================
@bot.message_handler(commands=['admin'])
def admin_help(message):
    if message.from_user.id != ADMIN_ID:
        return
    text = (
        "🛠 **LỆNH QUẢN TRỊ VIÊN (ADMIN):**\n\n"
        "1️⃣ **Nạp Tdata / Session:**\n"
        "Gửi file `.zip`/`.rar` cho bot kèm mô tả (caption) là `#tdata` hoặc `#session`\n\n"
        "2️⃣ **Nạp Proxy hàng loạt:**\n"
        "`/nap_proxy`\n`ip:port:user:pass`\n`ip:port:user:pass`\n\n"
        "3️⃣ **Đổi giá sản phẩm:**\n"
        "`/setgia tdata 15000` (hoặc `session`, `proxy`)\n\n"
        "4️⃣ **Cộng/trừ tiền khách:**\n"
        "`/cong 123456789 50000` (dùng số âm để trừ)\n\n"
        "5️⃣ **Thống kê doanh thu & kho:**\n"
        "`/thongke`"
    )
    bot.reply_to(message, text, parse_mode="Markdown")

@bot.message_handler(content_types=['document'])
def admin_upload_doc(message):
    if message.from_user.id != ADMIN_ID or not message.caption:
        return
    cap = message.caption.lower()
    if "#tdata" in cap or "#session" in cap:
        itype = "tdata" if "#tdata" in cap else "session"
        inv_col.insert_one({
            "type": itype,
            "data": message.document.file_id,
            "status": "available",
            "added_at": int(time.time())
        })
        count = inv_col.count_documents({"type": itype, "status": "available"})
        bot.reply_to(message, f"✅ Đã nạp 1 `{itype}`. Tồn kho hiện tại: **{count}**", parse_mode="Markdown")

@bot.message_handler(commands=['nap_proxy'])
def admin_upload_proxy(message):
    if message.from_user.id != ADMIN_ID:
        return
    lines = message.text.split('\n')[1:]
    docs = [{"type": "proxy", "data": line.strip(), "status": "available", "added_at": int(time.time())} for line in lines if line.strip()]
    if docs:
        inv_col.insert_many(docs)
        count = inv_col.count_documents({"type": "proxy", "status": "available"})
        bot.reply_to(message, f"✅ Đã nạp <b>{len(docs)} Proxy</b>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")
    else:
        bot.reply_to(message, "❌ Không tìm thấy danh sách proxy bên dưới lệnh /nap_proxy.", parse_mode="HTML")


@bot.message_handler(commands=['setgia'])
def admin_set_price(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, itype, new_price = message.text.split()
        itype = itype.lower()
        new_price = int(new_price)
        if itype in ["tdata", "session", "proxy"]:
            config_col.update_one({"_id": "prices"}, {"$set": {itype: new_price}})
            bot.reply_to(message, f"✅ Đã cập nhật giá <b>{itype.upper()}</b> thành <b>{new_price:,}đ</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cú pháp: /setgia tdata 15000", parse_mode="HTML")


@bot.message_handler(commands=['cong'])
def admin_add_balance(message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, target_id, amount = message.text.split()
        target_id = int(target_id)
        amount = int(amount)
        users_col.update_one({"user_id": target_id}, {"$inc": {"balance": amount}}, upsert=True)
        bot.reply_to(message, f"✅ Đã cộng <b>{amount:,}đ</b> cho ID <code>{target_id}</code>", parse_mode="HTML")
        bot.send_message(target_id, f"💰 Admin đã điều chỉnh số dư của bạn: <b>{amount:+,}đ</b>", parse_mode="HTML")
    except Exception:
        bot.reply_to(message, "Cú pháp: /cong 123456789 50000", parse_mode="HTML")


@bot.message_handler(commands=['thongke'])
def admin_stats(message):
    if message.from_user.id != ADMIN_ID:
        return
    total_users = users_col.count_documents({})
    sold_tdata = inv_col.count_documents({"type": "tdata", "status": "sold"})
    sold_session = inv_col.count_documents({"type": "session", "status": "sold"})
    sold_proxy = inv_col.count_documents({"type": "proxy", "status": "sold"})
    text = (
        f"📊 <b>THỐNG KÊ HỆ THỐNG</b>\n"
        f"• Tổng thành viên: <code>{total_users}</code>\n"
        f"• Đã bán Tdata: <code>{sold_tdata}</code>\n"
        f"• Đã bán Session: <code>{sold_session}</code>\n"
        f"• Đã bán Proxy: <code>{sold_proxy}</code>"
    )
    bot.reply_to(message, text, parse_mode="HTML")


# ================= 5. WEBHOOK SEPAY & QUÉT USDT TỰ ĐỘNG =================
@app.route('/webhook/sepay', methods=['POST'])
def sepay_webhook():
    data = request.json
    if not data:
        return {"status": "ignored"}, 400

    amount = int(data.get("transferAmount", 0))
    content = str(data.get("content", "")).upper()
    tx_id = f"VND_{data.get('id')}"

    if "NAP" in content and amount > 0 and not tx_col.find_one({"tx_id": tx_id}):
        try:
            uid_part = content.split("NAP")[1].split()[0]
            uid = int(''.join(filter(str.isdigit, uid_part)))

            tx_col.insert_one({"tx_id": tx_id, "type": "VND", "amount": amount, "uid": uid, "time": int(time.time())})
            users_col.update_one({"user_id": uid}, {"$inc": {"balance": amount}}, upsert=True)
            bot.send_message(uid, f"🎉 Nạp thành công <b>{amount:,}đ</b> qua Ngân hàng!", parse_mode="HTML")
            bot.send_message(ADMIN_ID, f"🔔 Khách <code>{uid}</code> vừa nạp <b>{amount:,}đ</b> (Bank).", parse_mode="HTML")
        except Exception as e:
            print("SePay Parse Error:", e)

    return {"status": "ok"}, 200


def process_usdt_deposit(tx_hash, usdt_amount, network):
    if tx_col.find_one({"tx_id": tx_hash}):
        return
    dec_part = f"{usdt_amount:.3f}".split(".")[1]
    for u in users_col.find({}):
        if str(u["user_id"]).endswith(dec_part):
            vnd_add = int(usdt_amount * USDT_RATE)
            tx_col.insert_one({"tx_id": tx_hash, "type": f"USDT_{network}", "amount": usdt_amount, "uid": u["user_id"], "time": int(time.time())})
            users_col.update_one({"user_id": u["user_id"]}, {"$inc": {"balance": vnd_add}})
            bot.send_message(u["user_id"], f"🎉 Nhận <b>{usdt_amount} USDT</b> ({network}) -> Cộng <b>{vnd_add:,}đ</b>!", parse_mode="HTML")
            bot.send_message(ADMIN_ID, f"🔔 Khách <code>{u['user_id']}</code> vừa nạp <b>{usdt_amount} USDT</b> ({network}).", parse_mode="HTML")
            break


def scan_usdt_worker():
    bep20_contract = "0x55d398326f99059fF775485246999027B3197955"
    trc20_contract = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"

    while True:
        # 1. Quét BEP20 (BSC)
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

        # 2. Quét TRC20 (TRON)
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

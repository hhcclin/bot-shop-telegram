import os
import io
import time
import threading
import requests
from flask import Flask, request
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from pymongo import MongoClient

# ================= 1. CẤU HÌNH HỆ THỐNG =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8962985336:AAFAzlc3-5BMnb9CLMd7dK_KWBserQbbs2Q")
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://hhcclin_db_user:Newpass88@ac-9dkmvui-shard-00-00.0fx2ycd.mongodb.net:27017,ac-9dkmvui-shard-00-01.0fx2ycd.mongodb.net:27017,ac-9dkmvui-shard-00-02.0fx2ycd.mongodb.net:27017/?ssl=true&replicaSet=atlas-upsof4-shard-0&authSource=admin")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "6273066670"))

BANK_ID = os.environ.get("BANK_ID", "STB")
BANK_ACC = os.environ.get("BANK_ACC", "911995")

USDT_ERC20 = os.environ.get("USDT_ERC20", "0xb96f87c978bdeccf5d3fff78ceb3ae3fd72454dc")
USDT_TRC20 = os.environ.get("USDT_TRC20", "TPcCDtF52x1S6yKrw8zdSWNxHdfHKFziMh")
BSCSCAN_API_KEY = os.environ.get("BSCSCAN_API_KEY", "")
TRONGRID_API_KEY = os.environ.get("TRONGRID_API_KEY", "")
USDT_RATE = int(os.environ.get("USDT_RATE", "25500"))

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)

# Kết nối MongoDB Atlas
client = MongoClient(MONGO_URI)
db = client["telegram_shop_db"]
users_col = db["users"]
inv_col = db["inventory"]
tx_col = db["transactions"]
config_col = db["config"]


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
        f"🛒 <b>HỆ THỐNG BÁN TÀI NGUYÊN TỰ ĐỘNG</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 ID: <code>{user['user_id']}</code>\n"
        f"💰 Số dư: <b>{user['balance']:,}đ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 <b>BẢNG GIÁ & TỒN KHO:</b>\n"
        f"• 📁 <b>Tdata:</b> <code>{prices['tdata']:,}đ</code> <i>(Còn: {c_tdata})</i>\n"
        f"• 📄 <b>Session:</b> <code>{prices['session']:,}đ</code> <i>(Còn: {c_session})</i>\n"
        f"• 🌐 <b>Proxy:</b> <code>{prices['proxy']:,}đ</code> <i>(Còn: {c_proxy})</i>\n"
    )

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📁 Mua Tdata", callback_data="sel_tdata"),
        InlineKeyboardButton("📄 Mua Session", callback_data="sel_session"),
        InlineKeyboardButton("🌐 Mua Proxy", callback_data="sel_proxy"),
        InlineKeyboardButton("💳 Nạp VNĐ / USDT", callback_data="dep_menu")
    )
    bot.send_message(message.chat.id, text, reply_markup=markup, parse_mode="HTML")


# ================= 3. XỬ LÝ NÚT BẤM =================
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
            f"📦 Sản phẩm: <b>{itype.upper()}</b> (Tồn kho: <code>{stock}</code>)\nĐơn giá: <code>{prices[itype]:,}đ</code>\nChọn số lượng muốn mua:",
            reply_markup=markup,
            parse_mode="HTML"
        )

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

        users_col.update_one({"user_id": uid}, {"$inc": {"balance": -total_cost}})
        item_ids = [x["_id"] for x in items]
        inv_col.update_many(
            {"_id": {"$in": item_ids}},
            {"$set": {"status": "sold", "buyer_id": uid, "sold_at": int(time.time())}}
        )

        bot.send_message(call.message.chat.id, f"✅ Mua thành công <b>{qty} {itype.upper()}</b> (-{total_cost:,}đ). Đang xuất hàng...", parse_mode="HTML")

        if itype in ["tdata", "session"]:
            for item in items:
                bot.send_document(call.message.chat.id, item["data"])
                time.sleep(0.3)
        elif itype == "proxy":
            proxy_text = "\n".join([x["data"] for x in items])
            if qty <= 15:
                bot.send_message(call.message.chat.id, f"🌐 <b>DANH SÁCH PROXY ({qty} cái):</b>\n<pre>{proxy_text}</pre>", parse_mode="HTML")
            else:
                file_obj = io.BytesIO(proxy_text.encode('utf-8'))
                file_obj.name = f"Proxy_{qty}pcs_{uid}.txt"
                bot.send_document(call.message.chat.id, file_obj, caption=f"🌐 File chứa {qty} Proxy của bạn.")


# ================= 4. BẢNG ĐIỀU KHIỂN ADMIN =================
@bot.message_handler(commands=['admin'])
def admin_help(message):
    if message.from_user.id != ADMIN_ID:
        return
    text = (
        "🛠 <b>LỆNH QUẢN TRỊ VIÊN (ADMIN):</b>\n\n"
        "1️⃣ <b>Nạp Tdata / Session:</b>\n"
        "Gửi file .zip/.rar cho bot kèm mô tả (caption) là <code>#tdata</code> hoặc <code>#session</code>\n\n"
        "2️⃣ <b>Nạp Proxy hàng loạt:</b>\n"
        "<code>/nap_proxy</code>\n<code>ip:port:user:pass</code>\n<code>ip:port:user:pass</code>\n\n"
        "3️⃣ <b>Đổi giá sản phẩm:</b>\n"
        "<code>/setgia tdata 15000</code> (hoặc session, proxy)\n\n"
        "4️⃣ <b>Cộng/trừ tiền khách:</b>\n"
        "<code>/cong 123456789 50000</code> (dùng số âm để trừ)\n\n"
        "5️⃣ <b>Thống kê doanh thu & kho:</b>\n"
        "<code>/thongke</code>"
    )
    bot.reply_to(message, text, parse_mode="HTML")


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
        bot.reply_to(message, f"✅ Đã nạp 1 <code>{itype}</code>. Tồn kho hiện tại: <b>{count}</b>", parse_mode="HTML")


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


@app.route('/' + BOT_TOKEN, methods=['POST'])
def getMessage():
    json_string = request.get_data().decode('utf-8')
    update = telebot.types.Update.de_json(json_string)
    bot.process_new_updates([update])
    return "!", 200

if __name__ == "__main__":
    threading.Thread(target=scan_usdt_worker, daemon=True).start()
    bot.remove_webhook()
    time.sleep(1)
    bot.set_webhook(url="https://onrender.com" + BOT_TOKEN)
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

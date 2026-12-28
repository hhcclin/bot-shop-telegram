import os
import math
import time
import requests
import telebot
from telebot import types

SMM_API_URL = os.getenv("SMM_API_URL", "https://tangmatlive.org")
SMM_API_KEY = os.getenv("SMM_API_KEY")
MARKUP_MODE = os.getenv("MARKUP_MODE", "percent")
MARKUP_VALUE = float(os.getenv("MARKUP_VALUE", "20"))

user_orders = {}

# ==========================================================
# 1. CÁC HÀM GỌI API TANGMATLIVE.ORG
# ==========================================================
def fetch_tiktok_live_services():
    payload = {
        "key": SMM_API_KEY,
        "action": "services",
        "lang": "vi"
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    try:
        r = requests.post(SMM_API_URL, data=payload, headers=headers, timeout=15)
        res = r.json()
        if not isinstance(res, list):
            print("SMM API RAW RESPONSE:", res, flush=True)
            return []
        
        # Ưu tiên lọc các gói có từ khóa live / mắt / follow / tiktok
        filtered = []
        for s in res:
            text = (str(s.get("name", "")) + " " + str(s.get("category", ""))).lower()
            if any(k in text for k in ["tiktok", "live", "mắt", "follow", "fl", "theo dõi"]):
                filtered.append(s)
        
        # Nếu bộ lọc không khớp từ khóa nào, trả về luôn danh sách gốc của web
        return filtered if filtered else res
    except Exception as e:
        print("SMM SERVICES ERR:", e, flush=True)
        return []

def send_smm_order(service_id, link, quantity):
    payload = {
        "key": SMM_API_KEY,
        "action": "add",
        "service": service_id,
        "link": link,
        "quantity": quantity
    }
    try:
        return requests.post(SMM_API_URL, data=payload, timeout=15).json()
    except Exception as e:
        return {"error": str(e)}

def calculate_sell_price(rate_per_1000, quantity):
    base_cost = (float(rate_per_1000) / 1000.0) * int(quantity)
    if str(MARKUP_MODE).lower() == "percent":
        sell_price = base_cost * (1 + MARKUP_VALUE / 100.0)
    else:
        sell_price = base_cost + MARKUP_VALUE
    return math.ceil(sell_price)

# ==========================================================
# 2. HÀM ĐỒNG BỘ VÍ TIỀN SQLITE VỚI BOT.PY
# ==========================================================
def _get_cols(conn):
    user_cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
    id_col = "user_id" if "user_id" in user_cols else ("uid" if "uid" in user_cols else user_cols[0])
    bal_col = "balance" if "balance" in user_cols else ("coin" if "coin" in user_cols else "money")
    return id_col, bal_col

def get_user_balance(uid: int, get_db, db_lock) -> int:
    with db_lock:
        conn = get_db()
        id_col, bal_col = _get_cols(conn)
        conn.execute(f"INSERT OR IGNORE INTO users ({id_col}, {bal_col}) VALUES (?, 0)", (uid,))
        row = conn.execute(f"SELECT {bal_col} FROM users WHERE {id_col} = ?", (uid,)).fetchone()
        conn.commit()
        conn.close()
        return int(row[0]) if row and row[0] is not None else 0

def deduct_user_balance(uid: int, amount: int, get_db, db_lock) -> bool:
    with db_lock:
        conn = get_db()
        id_col, bal_col = _get_cols(conn)
        row = conn.execute(f"SELECT {bal_col} FROM users WHERE {id_col} = ?", (uid,)).fetchone()
        cur_bal = int(row[0]) if row and row[0] is not None else 0
        if cur_bal < amount:
            conn.close()
            return False
        conn.execute(
            f"UPDATE users SET {bal_col} = COALESCE({bal_col}, 0) - ? WHERE {id_col} = ?",
            (amount, uid),
        )
        conn.commit()
        conn.close()
        return True

def refund_user_balance(uid: int, amount: int, get_db, db_lock):
    with db_lock:
        conn = get_db()
        id_col, bal_col = _get_cols(conn)
        conn.execute(
            f"UPDATE users SET {bal_col} = COALESCE({bal_col}, 0) + ? WHERE {id_col} = ?",
            (amount, uid),
        )
        conn.commit()
        conn.close()

# ==========================================================
# 3. LUỒNG XỬ LÝ GIAO DIỆN & ĐẶT ĐƠN TRÊN TELEGRAM
# ==========================================================
def register_buff_live_handlers(bot: telebot.TeleBot, get_db, db_lock):

    @bot.message_handler(commands=["bufftuongtac"])
    def cmd_buff_tuong_tac(message):
        chat_id = message.chat.id
        wait_msg = bot.send_message(chat_id, "⏳ Đang tải danh sách gói Buff Live & Follow TikTok...")
        services = fetch_tiktok_live_services()
        try:
            bot.delete_message(chat_id, wait_msg.message_id)
        except Exception:
            pass

        if not services:
            bot.send_message(chat_id, "❌ Hiện tại chưa có gói dịch vụ nào khả dụng. Vui lòng thử lại sau!")
            return

        markup = types.InlineKeyboardMarkup(row_width=1)
        for s in services[:20]:
            sample_price = calculate_sell_price(s["rate"], 100)
            btn_text = f"⚡ {s['name']} (~{sample_price:,}đ / 100)"
            cb_data = f"buylive|{s['service']}|{s['rate']}|{s['min']}|{s['max']}"
            markup.add(types.InlineKeyboardButton(btn_text, callback_data=cb_data))

        bot.send_message(
            chat_id,
            "🔥 <b>DỊCH VỤ BUFF MẮT LIVE & FOLLOW TIKTOK</b>\n"
            "Vui lòng chọn gói dịch vụ bên dưới để lên đơn tự động:",
            parse_mode="HTML",
            reply_markup=markup
        )

    @bot.callback_query_handler(func=lambda call: call.data.startswith("buylive|"))
    def ask_live_link(call):
        _, service_id, rate, min_qty, max_qty = call.data.split("|")
        uid = call.from_user.id

        user_orders[uid] = {
            "service_id": int(service_id),
            "rate": float(rate),
            "min": int(min_qty),
            "max": int(max_qty)
        }

        bot.answer_callback_query(call.id)
        msg = bot.send_message(
            call.message.chat.id,
            "🔗 <b>Nhập Link phiên Live TikTok của bạn:</b>\n"
            "<i>(Ví dụ: https://tiktok.com)</i>\n\n"
            "Gõ <code>huy</code> để hủy thao tác.",
            parse_mode="HTML"
        )
        bot.register_next_step_handler(msg, process_live_link)

    def process_live_link(message):
        uid = message.from_user.id
        text = (message.text or "").strip()

        if text.lower() == "huy" or uid not in user_orders:
            user_orders.pop(uid, None)
            bot.send_message(message.chat.id, "❌ Đã hủy thao tác đặt đơn.")
            return

        if "tiktok.com" not in text:
            msg = bot.send_message(
                message.chat.id,
                "⚠️ Link không hợp lệ! Vui lòng gửi lại đúng link Live TikTok (hoặc gõ <code>huy</code>):",
                parse_mode="HTML"
            )
            bot.register_next_step_handler(msg, process_live_link)
            return

        user_orders[uid]["link"] = text
        info = user_orders[uid]
        price_100 = calculate_sell_price(info["rate"], 100)

        msg = bot.send_message(
            message.chat.id,
            f"🔢 <b>Nhập số lượng mắt cần tăng:</b>\n"
            f"• Tối thiểu: <code>{info['min']}</code> mắt\n"
            f"• Tối đa: <code>{info['max']}</code> mắt\n"
            f"• Đơn giá: <code>{price_100:,}đ</code> / 100 mắt\n\n"
            f"Gõ số lượng (VD: <code>100</code>) hoặc gõ <code>huy</code>:",
            parse_mode="HTML"
        )
        bot.register_next_step_handler(msg, process_live_quantity)

    def process_live_quantity(message):
        uid = message.from_user.id
        text = (message.text or "").strip()

        if text.lower() == "huy" or uid not in user_orders:
            user_orders.pop(uid, None)
            bot.send_message(message.chat.id, "❌ Đã hủy thao tác đặt đơn.")
            return

        if not text.isdigit():
            msg = bot.send_message(message.chat.id, "⚠️ Vui lòng chỉ nhập số nguyên (VD: 50, 100, 500):")
            bot.register_next_step_handler(msg, process_live_quantity)
            return

        qty = int(text)
        info = user_orders[uid]

        if qty < info["min"] or qty > info["max"]:
            msg = bot.send_message(
                message.chat.id,
                f"⚠️ Số lượng phải nằm trong khoảng từ <code>{info['min']}</code> đến <code>{info['max']}</code>. Vui lòng nhập lại:",
                parse_mode="HTML"
            )
            bot.register_next_step_handler(msg, process_live_quantity)
            return

        total_price = calculate_sell_price(info["rate"], qty)
        user_orders[uid]["quantity"] = qty
        user_orders[uid]["total_price"] = total_price

        balance = get_user_balance(uid, get_db, db_lock)
        markup = types.InlineKeyboardMarkup()
        markup.add(
            types.InlineKeyboardButton("✅ XÁC NHẬN THANH TOÁN", callback_data="confirm_live_order"),
            types.InlineKeyboardButton("❌ HỦY", callback_data="cancel_live_order")
        )

        bot.send_message(
            message.chat.id,
            f"📋 <b>XÁC NHẬN ĐƠN HÀNG BUFF LIVE</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🔗 Link: <code>{info['link']}</code>\n"
            f"👁 Số lượng: <code>{qty}</code> mắt\n"
            f"💰 Tổng thanh toán: <code>{total_price:,}đ</code>\n"
            f"💳 Số dư của bạn: <code>{balance:,}đ</code>\n"
            f"━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML",
            reply_markup=markup
        )

    @bot.callback_query_handler(func=lambda call: call.data in ["confirm_live_order", "cancel_live_order"])
    def execute_live_order(call):
        uid = call.from_user.id
        bot.answer_callback_query(call.id)

        if call.data == "cancel_live_order" or uid not in user_orders:
            user_orders.pop(uid, None)
            bot.edit_message_text("❌ Đã hủy đơn hàng.", call.message.chat.id, call.message.message_id)
            return

        order = user_orders.pop(uid)
        total_price = order["total_price"]
        balance = get_user_balance(uid, get_db, db_lock)

        if balance < total_price:
            bot.edit_message_text(
                f"❌ <b>Số dư không đủ!</b>\nBạn cần <code>{total_price:,}đ</code> nhưng ví chỉ còn <code>{balance:,}đ</code>.\nVui lòng bấm <b>/// NẠP TIỀN</b> để tiếp tục.",
                call.message.chat.id,
                call.message.message_id,
                parse_mode="HTML"
            )
            return

        if not deduct_user_balance(uid, total_price, get_db, db_lock):
            bot.edit_message_text("⚠️ Lỗi trừ tiền hệ thống, vui lòng thử lại!", call.message.chat.id, call.message.message_id)
            return

        bot.edit_message_text("⏳ Đang đẩy đơn sang hệ thống chạy mắt Live...", call.message.chat.id, call.message.message_id)

        api_res = send_smm_order(order["service_id"], order["link"], order["quantity"])

        if "order" in api_res:
            new_bal = get_user_balance(uid, get_db, db_lock)
            bot.send_message(
                call.message.chat.id,
                f"🎉 <b>LÊN ĐƠN BUFF LIVE THÀNH CÔNG!</b>\n"
                f"• Mã đơn hàng: <code>#{api_res['order']}</code>\n"
                f"• Số lượng: <code>{order['quantity']}</code> mắt\n"
                f"• Đã thanh toán: <code>{total_price:,}đ</code>\n"
                f"• Số dư còn lại: <code>{new_bal:,}đ</code>\n"
                f"• Trạng thái: <i>Đang xử lý (mắt sẽ lên sau 1-3 phút)</i>",
                parse_mode="HTML"
            )
        else:
            refund_user_balance(uid, total_price, get_db, db_lock)
            err_msg = api_res.get("error", "Lỗi không xác định")
            bot.send_message(
                call.message.chat.id,
                f"❌ <b>Lên đơn thất bại!</b> Hệ thống đã hoàn lại <code>{total_price:,}đ</code> vào ví của bạn.\n"
                f"Lý do: <code>{err_msg}</code>",
                parse_mode="HTML"
            )

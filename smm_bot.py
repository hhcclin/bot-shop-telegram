import os
import math
import requests
import telebot
from telebot import types

SMM_API_URL = os.getenv("SMM_API_URL", "https://tangmatlive.org")
SMM_API_KEY = os.getenv("SMM_API_KEY")

user_orders = {}

# 5 danh mục chính theo menu web của bạn
TIKTOK_CATEGORIES = {
    "like": ("❤️ Tim / Like TikTok", ["like", "tim"]),
    "view": ("👁 Tăng lượt xem video", ["view", "lượt xem"]),
    "follow": ("➕ Tăng người theo dõi", ["follow", "người theo dõi", "fl"]),
    "comment": ("💬 Tăng bình luận video", ["comment", "bình luận"]),
    "live": ("🔴 Tăng mắt livestream", ["live", "livestream", "mắt"])
}

def _get_api_url():
    url = (SMM_API_URL or "https://tangmatlive.org").strip().rstrip("/")
    if not url.endswith("/api/v2"):
        url += "/api/v2"
    return url

# ==========================================================
# 1. CÁC HÀM GỌI API TANGMATLIVE.ORG
# ==========================================================
def fetch_all_tiktok_services():
    payload = {
        "key": (SMM_API_KEY or "").strip(),
        "action": "services",
        "lang": "vi"
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    try:
        r = requests.post(_get_api_url(), data=payload, headers=headers, timeout=15)
        res = r.json()
        if not isinstance(res, list):
            return []
        
        tiktok_services = []
        for s in res:
            if str(s.get("status", "active")).lower() != "active":
                continue
            plat = str(s.get("platform", "")).lower()
            text = (str(s.get("name", "")) + " " + str(s.get("category", ""))).lower()
            if "tiktok" in plat or "tiktok" in text:
                tiktok_services.append(s)
        return tiktok_services
    except Exception as e:
        print("SMM SERVICES ERR:", e, flush=True)
        return []

def get_services_by_cat(cat_key):
    all_sv = fetch_all_tiktok_services()
    _, keywords = TIKTOK_CATEGORIES.get(cat_key, ("", []))
    matched = []
    for s in all_sv:
        text = (str(s.get("name", "")) + " " + str(s.get("category", ""))).lower()
        has_minutes = bool(s.get("minutes"))
        is_live_item = (
            has_minutes
            or str(s.get("type", "")).lower() == "livestream"
            or any(k in text for k in ["live", "livestream", "mắt", "trực tiếp"])
        )
        if cat_key == "live":
            if is_live_item:
                matched.append(s)
        else:
            if not is_live_item and any(k in text for k in keywords):
                matched.append(s)
    return matched

def send_smm_order(service_id, link, quantity, minutes=None):
    payload = {
        "key": (SMM_API_KEY or "").strip(),
        "action": "add",
        "service": service_id,
        "link": link,
        "quantity": quantity
    }
    if minutes:
        payload["minutes"] = int(minutes)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    try:
        return requests.post(_get_api_url(), data=payload, headers=headers, timeout=15).json()
    except Exception as e:
        return {"error": str(e)}

def calculate_sell_price(rate_per_unit, quantity, minutes=1):
    multiplier = int(minutes) if minutes else 1
    WEB_SCALE = 26.0
    rate_vnd = float(rate_per_unit) * WEB_SCALE
    base_cost = rate_vnd * int(quantity) * multiplier
    sell_price = base_cost * 1.25  # Cộng 25% lời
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
# 3. MENU 5 DANH MỤC & LUỒNG ĐẶT ĐƠN
# ==========================================================
def send_tiktok_category_menu(bot: telebot.TeleBot, chat_id: int, edit_msg_id: int = None, user_balance: int = None):
    markup = types.InlineKeyboardMarkup(row_width=1)
    for key, (label, _) in TIKTOK_CATEGORIES.items():
        markup.add(types.InlineKeyboardButton(label, callback_data=f"smmcat|{key}"))
    markup.add(types.InlineKeyboardButton("📜 LỊCH SỬ ĐƠN HÀNG", callback_data="smm_history"))
    markup.add(types.InlineKeyboardButton("🔙 QUAY LẠI MENU TRANG CHỦ", callback_data="back_main_menu"))

    bal_line = f"\n💳 Số dư ví chung: <b>{int(user_balance):,}đ</b>" if user_balance is not None else ""
    text = (
        f"🎵 <b>DỊCH VỤ TĂNG TƯƠNG TÁC TIKTOK</b>"
        f"{bal_line}\n"
        f"Vui lòng chọn loại dịch vụ bạn cần bên dưới:"
    )
    if edit_msg_id:
        bot.edit_message_text(text, chat_id, edit_msg_id, parse_mode="HTML", reply_markup=markup)
    else:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

def register_buff_live_handlers(bot: telebot.TeleBot, get_db, db_lock):

    # Bước 1: Khách bấm vào 1 trong 5 danh mục -> Hiện danh sách gói của mục đó
    @bot.callback_query_handler(func=lambda call: call.data.startswith("smmcat|"))
    def show_category_services(call):
        bot.answer_callback_query(call.id)
        cat_key = call.data.split("|")[1]
        cat_title = TIKTOK_CATEGORIES.get(cat_key, ("Dịch vụ TikTok", []))[0]
        chat_id = call.message.chat.id
        msg_id = call.message.message_id

        bot.edit_message_text(f"⏳ Đang tải danh sách gói <b>{cat_title}</b>...", chat_id, msg_id, parse_mode="HTML")
        services = get_services_by_cat(cat_key)

        if not services:
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("🔙 QUAY LẠI DANH MỤC", callback_data="smm_back_cats"))
            bot.edit_message_text(
                f"❌ Hiện chưa có gói nào khả dụng cho mục <b>{cat_title}</b>.",
                chat_id, msg_id, parse_mode="HTML", reply_markup=markup
            )
            return

        markup = types.InlineKeyboardMarkup(row_width=1)
        for s in services[:20]:
            min_order = max(500, int(s["min"]))
            sample_price = calculate_sell_price(s["rate"], min_order)
            btn_text = f"[{sample_price:,}đ/{min_order}] {s['name']}"
            cb_data = f"buylive|{s['service']}|{s['rate']}|{min_order}|{s['max']}"
            markup.add(types.InlineKeyboardButton(btn_text, callback_data=cb_data))

        markup.add(types.InlineKeyboardButton("🔙 QUAY LẠI DANH MỤC", callback_data="smm_back_cats"))

        bot.edit_message_text(
            f"<b>{cat_title}</b>\n"
            f"Chọn gói server phù hợp bên dưới (Tối thiểu 500):",
            chat_id, msg_id, parse_mode="HTML", reply_markup=markup
        )

    @bot.callback_query_handler(func=lambda call: call.data == "smm_back_cats")
    def back_to_categories(call):
        bot.answer_callback_query(call.id)
        bal = get_user_balance(call.from_user.id, get_db, db_lock)
        send_tiktok_category_menu(bot, call.message.chat.id, call.message.message_id, user_balance=bal)

    # Bước 2: Khách chọn 1 gói cụ thể
    @bot.callback_query_handler(func=lambda call: call.data.startswith("buylive|"))
    def select_service_package(call):
        _, service_id, rate, min_qty, max_qty = call.data.split("|")
        uid = call.from_user.id
        service_id = int(service_id)

        services = fetch_all_tiktok_services()
        selected = next((s for s in services if int(s["service"]) == service_id), None)

        user_orders[uid] = {
            "service_id": service_id,
            "name": selected.get("name", "Dịch vụ TikTok") if selected else "Dịch vụ TikTok",
            "type": selected.get("type", "Default") if selected else "Default",
            "rate": float(rate),
            "min": max(500, int(min_qty)),
            "max": int(max_qty),
            "minutes": None
        }

        bot.answer_callback_query(call.id)

        minutes_list = selected.get("minutes") if selected else None
        if minutes_list and isinstance(minutes_list, list):
            markup = types.InlineKeyboardMarkup(row_width=3)
            btns = [
                types.InlineKeyboardButton(f"⏱ {m} phút", callback_data=f"livemin|{m}")
                for m in minutes_list
            ]
            markup.add(*btns)
            bot.send_message(
                call.message.chat.id,
                f"⏱ <b>Chọn thời gian duy trì mắt Live ({user_orders[uid]['name']}):</b>",
                parse_mode="HTML",
                reply_markup=markup
            )
        else:
            _prompt_link(bot, call.message.chat.id, uid)

    @bot.callback_query_handler(func=lambda call: call.data.startswith("livemin|"))
    def select_live_minutes(call):
        uid = call.from_user.id
        bot.answer_callback_query(call.id)
        if uid not in user_orders:
            bot.send_message(call.message.chat.id, "⚠️ Phiên đặt đơn đã hết hạn, vui lòng bấm /bufftuongtac lại.")
            return
        mins = int(call.data.split("|")[1])
        user_orders[uid]["minutes"] = mins
        _prompt_link(bot, call.message.chat.id, uid)

    def _prompt_link(bot_inst, chat_id, uid):
        is_live = user_orders[uid].get("minutes") is not None
        example = "https://tiktok.com" if is_live else "https://tiktok.com"
        msg = bot_inst.send_message(
            chat_id,
            f"🔗 <b>Nhập Link TikTok cần tăng:</b>\n"
            f"<i>(Ví dụ: {example})</i>\n\n"
            f"Gõ <code>huy</code> để hủy thao tác.",
            parse_mode="HTML"
        )
        bot_inst.register_next_step_handler(msg, process_live_link)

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
                "⚠️ Link không hợp lệ! Vui lòng gửi lại đúng link TikTok (hoặc gõ <code>huy</code>):",
                parse_mode="HTML"
            )
            bot.register_next_step_handler(msg, process_live_link)
            return

        user_orders[uid]["link"] = text
        info = user_orders[uid]
        mins = info.get("minutes") or 1
        min_qty = info["min"]
        price_min = calculate_sell_price(info["rate"], min_qty, mins)
        min_note = f" ({info['minutes']} phút)" if info.get("minutes") else ""

        msg = bot.send_message(
            message.chat.id,
            f"🔢 <b>Nhập số lượng cần tăng{min_note}:</b>\n"
            f"• Tối thiểu: <code>{min_qty}</code>\n"
            f"• Tối đa: <code>{info['max']}</code>\n"
            f"• Giá gói tối thiểu ({min_qty}): <code>{price_min:,}đ</code>\n\n"
            f"Gõ số lượng (VD: <code>{min_qty}</code>) hoặc gõ <code>huy</code>:",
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
            msg = bot.send_message(message.chat.id, "⚠️ Vui lòng chỉ nhập số nguyên (VD: 500, 1000):")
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

        mins = info.get("minutes")
        total_price = calculate_sell_price(info["rate"], qty, mins or 1)
        user_orders[uid]["quantity"] = qty
        user_orders[uid]["total_price"] = total_price

        balance = get_user_balance(uid, get_db, db_lock)
        markup = types.InlineKeyboardMarkup()
        markup.add(
            types.InlineKeyboardButton("✅ XÁC NHẬN THANH TOÁN", callback_data="confirm_live_order"),
            types.InlineKeyboardButton("❌ HỦY", callback_data="cancel_live_order")
        )

        time_line = f"⏱ Thời gian: <code>{mins} phút</code>\n" if mins else ""

        bot.send_message(
            message.chat.id,
            f"📋 <b>XÁC NHẬN ĐƠN HÀNG</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📦 Dịch vụ: <b>{info['name']}</b>\n"
            f"🔗 Link: <code>{info['link']}</code>\n"
            f"{time_line}"
            f"🔢 Số lượng: <code>{qty}</code>\n"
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
                f"❌ <b>Số dư không đủ!</b>\nBạn cần <code>{total_price:,}đ</code> nhưng ví chỉ còn <code>{balance:,}đ</code>.\nVui lòng nạp thêm tiền để tiếp tục.",
                call.message.chat.id,
                call.message.message_id,
                parse_mode="HTML"
            )
            return

        if not deduct_user_balance(uid, total_price, get_db, db_lock):
            bot.edit_message_text("⚠️ Lỗi trừ tiền hệ thống, vui lòng thử lại!", call.message.chat.id, call.message.message_id)
            return

        bot.edit_message_text("⏳ Đang đẩy đơn sang hệ thống xử lý...", call.message.chat.id, call.message.message_id)

        api_res = send_smm_order(order["service_id"], order["link"], order["quantity"], order.get("minutes"))

        if "order" in api_res:
            order_id = str(api_res["order"])
            new_bal = get_user_balance(uid, get_db, db_lock)

            # Lưu đơn hàng vào database để xem lại lịch sử
            try:
                import time as _t
                with db_lock:
                    conn = get_db()
                    c = conn.cursor()
                    c.execute(
                        "CREATE TABLE IF NOT EXISTS smm_orders ("
                        "order_id TEXT PRIMARY KEY, uid BIGINT, service_name TEXT, "
                        "link TEXT, quantity INTEGER, price BIGINT, created_at BIGINT)"
                    )
                    c.execute(
                        "INSERT INTO smm_orders (order_id, uid, service_name, link, quantity, price, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (order_id, uid, order["name"], order["link"], order["quantity"], total_price, int(_t.time()))
                    )
                    conn.commit()
                    conn.close()
            except Exception as e:
                print(f"[SMM] Lỗi lưu lịch sử đơn: {e}")

            status_markup = types.InlineKeyboardMarkup()
            status_markup.add(
                types.InlineKeyboardButton("🔄 KIỂM TRA TRẠNG THÁI", callback_data=f"smm_status|{order_id}")
            )

            bot.send_message(
                call.message.chat.id,
                f"🎉 <b>LÊN ĐƠN THÀNH CÔNG!</b>\n"
                f"• Mã đơn hàng: <code>#{order_id}</code>\n"
                f"• Số lượng: <code>{order['quantity']}</code>\n"
                f"• Đã thanh toán: <code>{total_price:,}đ</code>\n"
                f"• Số dư còn lại: <code>{new_bal:,}đ</code>\n"
                f"• Trạng thái: <i>Đang chạy tự động</i>",
                parse_mode="HTML",
                reply_markup=status_markup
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

    @bot.callback_query_handler(func=lambda call: call.data == "smm_history")
    def show_smm_order_history(call):
        uid = call.from_user.id
        bot.answer_callback_query(call.id, "⏳ Đang tải lịch sử và trạng thái đơn...")

        rows = []
        try:
            with db_lock:
                conn = get_db()
                c = conn.cursor()
                c.execute(
                    "CREATE TABLE IF NOT EXISTS smm_orders ("
                    "order_id TEXT PRIMARY KEY, uid BIGINT, service_name TEXT, "
                    "link TEXT, quantity INTEGER, price BIGINT, created_at BIGINT)"
                )
                conn.commit()
                c.execute(
                    "SELECT order_id, service_name, quantity, price FROM smm_orders "
                    "WHERE uid = ? ORDER BY created_at DESC LIMIT 10",
                    (uid,)
                )
                rows = c.fetchall()
                conn.close()
        except Exception as e:
            print(f"[SMM] Lỗi đọc lịch sử đơn: {e}")

        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("🔄 LÀM MỚI TRẠNG THÁI", callback_data="smm_history"),
            types.InlineKeyboardButton("🔙 QUAY LẠI DỊCH VỤ", callback_data="smm_back_cats")
        )

        if not rows:
            bot.edit_message_text(
                "📜 <b>LỊCH SỬ ĐƠN HÀNG CỦA BẠN</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "<i>Bạn chưa có đơn hàng nào gần đây.</i>",
                call.message.chat.id,
                call.message.message_id,
                parse_mode="HTML",
                reply_markup=markup
            )
            return

        # Gọi API kiểm tra trạng thái nhiều đơn cùng lúc
        order_ids = [str(r[0] if not isinstance(r, dict) else r["order_id"]) for r in rows]
        statuses_info = {}
        try:
            payload = {
                "key": (SMM_API_KEY or "").strip(),
                "action": "status",
                "orders": ",".join(order_ids)
            }
            headers = {"User-Agent": "Mozilla/5.0"}
            res = requests.post(_get_api_url(), data=payload, headers=headers, timeout=15).json()
            if isinstance(res, dict):
                statuses_info = res
        except Exception:
            pass

        status_map = {
            "Pending": "⏳ Chờ xử lý",
            "In progress": "🚀 Đang chạy",
            "Processing": "⚙️ Đang xử lý",
            "Completed": "✅ Hoàn thành",
            "Partial": "⚠️ Hoàn thành 1 phần",
            "Canceled": "❌ Đã hủy"
        }

        lines = ["📜 <b>10 ĐƠN HÀNG GẦN NHẤT CỦA BẠN</b>\n━━━━━━━━━━━━━━━━━━"]
        for r in rows:
            oid = str(r[0] if not isinstance(r, dict) else r["order_id"])
            sname = r[1] if not isinstance(r, dict) else r["service_name"]
            qty = r[2] if not isinstance(r, dict) else r["quantity"]
            price = r[3] if not isinstance(r, dict) else r["price"]

            st_obj = statuses_info.get(oid, {})
            raw_st = str(st_obj.get("status", "Đang đồng bộ")) if isinstance(st_obj, dict) else "Đang đồng bộ"
            vi_st = status_map.get(raw_st, raw_st)
            remains = st_obj.get("remains", "") if isinstance(st_obj, dict) else ""
            rem_txt = f" (Còn: {remains})" if remains != "" else ""

            lines.append(
                f"🔹 Đơn <code>#{oid}</code> • <b>{vi_st}</b>{rem_txt}\n"
                f"   📦 {sname[:35]}... | SL: <code>{qty}</code> | <code>{int(price):,}đ</code>"
            )

        bot.edit_message_text(
            "\n".join(lines),
            call.message.chat.id,
            call.message.message_id,
            parse_mode="HTML",
            reply_markup=markup
        )

    @bot.callback_query_handler(func=lambda call: call.data.startswith("smm_status|"))
    def check_smm_order_status_btn(call):
        order_id = call.data.split("|")[1]
        bot.answer_callback_query(call.id, "⏳ Đang kiểm tra tiến độ đơn hàng...")

        payload = {
            "key": (SMM_API_KEY or "").strip(),
            "action": "status",
            "order": order_id
        }
        headers = {"User-Agent": "Mozilla/5.0"}
        try:
            res = requests.post(_get_api_url(), data=payload, headers=headers, timeout=15).json()
            if "error" in res:
                bot.send_message(call.message.chat.id, f"⚠️ Không kiểm tra được đơn <code>#{order_id}</code>: {res['error']}", parse_mode="HTML")
                return

            status_map = {
                "Pending": "⏳ Đang chờ xử lý",
                "In progress": "🚀 Đang chạy",
                "Processing": "⚙️ Đang xử lý",
                "Completed": "✅ Đã hoàn thành",
                "Partial": "⚠️ Hoàn thành một phần",
                "Canceled": "❌ Đã hủy"
            }
            raw_status = str(res.get("status", "Unknown"))
            vi_status = status_map.get(raw_status, raw_status)
            remains = res.get("remains", "0")
            start_count = res.get("start_count", "0")

            status_markup = types.InlineKeyboardMarkup()
            status_markup.add(
                types.InlineKeyboardButton("🔄 CẬP NHẬT LẠI TRẠNG THÁI", callback_data=f"smm_status|{order_id}")
            )

            bot.send_message(
                call.message.chat.id,
                f"📊 <b>TRẠNG THÁI ĐƠN HÀNG #{order_id}</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"• Trạng thái: <b>{vi_status}</b>\n"
                f"• Số lượng ban đầu: <code>{start_count}</code>\n"
                f"• Số lượng còn lại: <code>{remains}</code>",
                parse_mode="HTML",
                reply_markup=status_markup
            )
        except Exception:
            bot.send_message(call.message.chat.id, f"⚠️ Lỗi kết nối khi kiểm tra đơn <code>#{order_id}</code>.", parse_mode="HTML")

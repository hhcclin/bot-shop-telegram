    tx_id = f"VND_{data.get('id', f'{uid}_{amount}_{int(time.time())}')}"
    try:
        get_user(uid)
        with db_lock:
            conn = get_db()
            user_cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
            id_col = "user_id" if "user_id" in user_cols else ("uid" if "uid" in user_cols else user_cols[0])
            bal_col = "balance" if "balance" in user_cols else ("coin" if "coin" in user_cols else "money")
            conn.execute(f"INSERT OR IGNORE INTO users ({id_col}, {bal_col}) VALUES (?, 0)", (uid,))
            exists = conn.execute("SELECT 1 FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT OR IGNORE INTO transactions (tx_id, type, amount, uid, time) VALUES (?, 'VND', ?, ?, ?)",
                    (tx_id, amount, uid, int(time.time())),
                )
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
        bot.send_message(
            uid,
            f"Đã cộng tự động <b>+{amount:,}đ</b>.\nSố dư hiện tại: <b>{new_bal:,}đ</b>",
            parse_mode="HTML",
        )
        return {"ok": True, "uid": uid, "amount": amount, "balance": new_bal}, 200
    except Exception as e:
        print("SEPAY DB ERROR:", e, flush=True)
        return {"ok": False, "error": str(e)}, 500

#!/usr/bin/env python3
"""
Бот, который использует SQLite (shop.db) для хранения всех данных (товары, медиа, пользователи, корзины, состояния админов).

Изменения в этой версии:
- Фото отправляются в первую очередь, видео — последними.
- Добавлена функция sort_media_photos_first() и применена в местах отправки/отображения медиа.
- Сохранены ранее добавленные команды удаления медиа и админские потоки.
"""
import sqlite3
import telebot
from telebot import types
import time
from threading import Thread
import urllib.parse
import os

from amo import send_order_to_amo  # <-- ваша функция интеграции с amo

# ================== НАСТРОЙКИ ==================

TOKEN = "token"
ADMIN_IDS = [8443230558, 1944059403, 532911365, 5701793999]

DB_PATH = "shop.db"

MANAGER_USERNAME = "Kessak_podarok"
PHONE_NUMBER = "+74951917052"  # показывается только в разделе "Контакты / О нас"

ADMIN_BACK = "↩️ Назад в админку"

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# =============== ГЛОБАЛЫ ===============
user_last_product = {}  # {user_id: product_id}

# ================== DB HELPERS ==================

_conn = None


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        need_init = not os.path.exists(DB_PATH)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        if need_init:
            ensure_db(_conn)
    return _conn


def ensure_db(conn: sqlite3.Connection):
    cur = conn.cursor()
    cur.execute(
        """
    CREATE TABLE IF NOT EXISTS products (
        id TEXT PRIMARY KEY,
        name TEXT,
        short_name TEXT,
        price INTEGER,
        currency TEXT,
        description TEXT,
        promo_text TEXT,
        main_photo TEXT,
        delay_description INTEGER DEFAULT 2,
        delay_price INTEGER DEFAULT 2,
        top_button_label TEXT
    )
    """
    )
    cur.execute(
        """
    CREATE TABLE IF NOT EXISTS extra_media (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id TEXT,
        type TEXT,
        file_id TEXT,
        FOREIGN KEY(product_id) REFERENCES products(id)
    )
    """
    )
    cur.execute(
        """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY
    )
    """
    )
    cur.execute(
        """
    CREATE TABLE IF NOT EXISTS carts (
        user_id INTEGER,
        product_id TEXT,
        qty INTEGER,
        PRIMARY KEY(user_id, product_id)
    )
    """
    )
    cur.execute(
        """
    CREATE TABLE IF NOT EXISTS admin_state (
        admin_id INTEGER PRIMARY KEY,
        action TEXT,
        product_id TEXT
    )
    """
    )
    conn.commit()


# ================== УТИЛИТЫ ==================

def text_of(message):
    if message is None:
        return ""
    if getattr(message, "text", None):
        return message.text.strip()
    if getattr(message, "caption", None):
        return message.caption.strip()
    return ""


def sort_media_photos_first(media_list):
    """
    Возвращает новый список: сначала все элементы с type=='photo', затем остальные (video и т.д.),
    сохраняя относительный порядок внутри групп.
    media_list — список dict с ключами 'type','file_id', и опционально 'id'.
    """
    photos = [m for m in media_list if (m.get("type") or "photo") == "photo"]
    others = [m for m in media_list if (m.get("type") or "photo") != "photo"]
    return photos + others


# ========== DB CRUD ==========

def add_user_if_not_exists_db(user_id: int):
    cur = get_conn().cursor()
    cur.execute("INSERT OR IGNORE INTO users (id) VALUES (?)", (user_id,))
    get_conn().commit()


def get_product_by_id_db(pid: str):
    cur = get_conn().cursor()
    cur.execute("SELECT * FROM products WHERE id = ?", (pid,))
    row = cur.fetchone()
    return dict(row) if row else None


def list_products_db():
    cur = get_conn().cursor()
    cur.execute("SELECT * FROM products")
    return [dict(r) for r in cur.fetchall()]


def insert_or_update_product_db(p: dict):
    cur = get_conn().cursor()
    cur.execute(
        "INSERT OR REPLACE INTO products (id,name,short_name,price,currency,description,promo_text,main_photo,delay_description,delay_price,top_button_label) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            p.get("id"),
            p.get("name"),
            p.get("short_name"),
            p.get("price"),
            p.get("currency", "₽"),
            p.get("description"),
            p.get("promo_text"),
            p.get("main_photo"),
            p.get("delay_description", 2),
            p.get("delay_price", 2),
            p.get("top_button_label"),
        ),
    )
    get_conn().commit()


def add_extra_media_db(product_id: str, media_type: str, file_id: str):
    cur = get_conn().cursor()
    cur.execute(
        "INSERT INTO extra_media (product_id, type, file_id) VALUES (?, ?, ?)",
        (product_id, media_type, file_id),
    )
    get_conn().commit()


def get_extra_media_db(product_id: str):
    cur = get_conn().cursor()
    cur.execute("SELECT id, type, file_id FROM extra_media WHERE product_id = ?", (product_id,))
    return [dict(r) for r in cur.fetchall()]


def delete_extra_media_db_by_id(media_id: int):
    cur = get_conn().cursor()
    cur.execute("DELETE FROM extra_media WHERE id = ?", (media_id,))
    get_conn().commit()


def clear_main_photo_db(product_id: str):
    cur = get_conn().cursor()
    cur.execute("UPDATE products SET main_photo = NULL WHERE id = ?", (product_id,))
    get_conn().commit()


# Carts
def get_cart_db(user_id: int):
    cur = get_conn().cursor()
    cur.execute("SELECT product_id, qty FROM carts WHERE user_id = ?", (user_id,))
    return [dict(r) for r in cur.fetchall()]


def add_to_cart_db(user_id: int, product_id: str, qty: int = 1):
    cur = get_conn().cursor()
    cur.execute("SELECT qty FROM carts WHERE user_id = ? AND product_id = ?", (user_id, product_id))
    row = cur.fetchone()
    if row:
        newq = row["qty"] + qty
        cur.execute("UPDATE carts SET qty = ? WHERE user_id = ? AND product_id = ?", (newq, user_id, product_id))
    else:
        cur.execute("INSERT INTO carts (user_id, product_id, qty) VALUES (?, ?, ?)", (user_id, product_id, qty))
    get_conn().commit()


def clear_cart_db(user_id: int):
    cur = get_conn().cursor()
    cur.execute("DELETE FROM carts WHERE user_id = ?", (user_id,))
    get_conn().commit()


# admin_state
def set_admin_state_db(admin_id: int, action: str, product_id: str = None):
    cur = get_conn().cursor()
    cur.execute("INSERT OR REPLACE INTO admin_state (admin_id, action, product_id) VALUES (?, ?, ?)", (admin_id, action, product_id))
    get_conn().commit()


def get_admin_state_db(admin_id: int):
    cur = get_conn().cursor()
    cur.execute("SELECT action, product_id FROM admin_state WHERE admin_id = ?", (admin_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def clear_admin_state_db(admin_id: int):
    cur = get_conn().cursor()
    cur.execute("DELETE FROM admin_state WHERE admin_id = ?", (admin_id,))
    get_conn().commit()


# ================== BOT LOGIC ==================

def format_price(p):
    return f"{p:,.0f}".replace(",", " ")


def make_promo_url(product_name: str):
    text = f'Добрый день! Интересует персональный промокод на обувную ложку «{product_name}».'
    encoded = urllib.parse.quote_plus(text)
    return f"https://t.me/{MANAGER_USERNAME}?text={encoded}"


def main_menu_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("Топ товары 🔥"))
    kb.row(types.KeyboardButton("Моя корзина 🛒"))
    kb.row(types.KeyboardButton("Контакты / О нас"))
    return kb


def top_products_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("⚔️ Обувная ложка “Самурай”"))
    kb.row(types.KeyboardButton("🛡 Обувная ложка “Беовульф”"))
    kb.row(types.KeyboardButton("🗡 Обувная ложка “Норман”"))
    kb.row(types.KeyboardButton("↩️ Главное меню"))
    return kb


def product_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("🎟 Персональный промокод"))
    kb.row(types.KeyboardButton("📸 Ещё фото / видео"))
    kb.row(types.KeyboardButton("🛒 Добавить в корзину"))
    kb.row(types.KeyboardButton("❓ Задать вопросы"))
    kb.row(types.KeyboardButton("↩️ Назад к каталогу"))
    return kb


def back_from_photos_keyboard(product_id):
    product = get_product_by_id_db(product_id)
    short = (product["short_name"] if product else "товару").lower()
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton(f"↩️ Назад к {short}"))
    kb.row(types.KeyboardButton("❓ Задать вопросы"))
    kb.row(types.KeyboardButton("↩️ Назад к каталогу"))
    return kb


def cart_keyboard(has_items=True):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    if has_items:
        kb.row(types.KeyboardButton("✅ Оформить заказ"))
        kb.row(types.KeyboardButton("🗑 Очистить корзину"))
    kb.row(types.KeyboardButton("↩️ Вернуться к каталогу"))
    return kb


def admin_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("/list_products"))
    kb.row(types.KeyboardButton("/add_product"))
    kb.row(types.KeyboardButton("/set_main_photo"))
    kb.row(types.KeyboardButton("/add_extra_photo"))
    kb.row(types.KeyboardButton("/clear_extra_photos"))
    kb.row(types.KeyboardButton("/remove_media"))
    kb.row(types.KeyboardButton("/remove_main_photo"))
    kb.row(types.KeyboardButton("/broadcast"))
    kb.row(types.KeyboardButton("/start"))
    return kb


def admin_back_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton(ADMIN_BACK))
    return kb


# ----------------- SEND PRODUCT -----------------
def send_product_card(chat_id, user_id, product_id):
    product = get_product_by_id_db(product_id)
    if not product:
        bot.send_message(chat_id, "Товар не найден.")
        return

    add_user_if_not_exists_db(user_id)
    user_last_product[user_id] = product_id

    title_emoji = "🛍"
    if product_id == "samurai":
        title_emoji = "⚔️"
    elif product_id == "beowulf":
        title_emoji = "🛡"
    elif product_id == "norman":
        title_emoji = "🗡"

    title = f"{title_emoji} {product['name']}"
    card_text = f"<b>{title}</b>\n{product['description']}"

    main_photo = product.get("main_photo")
    if main_photo:
        try:
            bot.send_photo(chat_id, main_photo)
        except Exception:
            bot.send_message(chat_id, "Фото товара временно недоступно.")

    def send_desc_and_price():
        time.sleep(product.get("delay_description", 2))
        bot.send_message(chat_id, card_text)

        time.sleep(product.get("delay_price", 2))
        price_text = (
            f"<b>Цена:</b> {format_price(product['price'])} {product.get('currency', '₽')}\n\n"
            "Выберите действие ниже:"
        )
        bot.send_message(chat_id, price_text, reply_markup=product_keyboard())

    Thread(target=send_desc_and_price).start()


# ================== HANDLERS: ADMIN ==================

def send_admin_panel(chat_id):
    bot.send_message(
        chat_id,
        "Админ-панель:\n"
        "/list_products – список товаров\n"
        "/add_product – добавить/обновить товар\n"
        "/set_main_photo – установить главное фото\n"
        "/add_extra_photo – добавить доп. фото/видео\n"
        "/clear_extra_photos – удалить доп. медиа\n"
        "/remove_media – удалить отдельные фото/видео\n"
        "/remove_main_photo – удалить главное фото\n"
        "/broadcast – рассылка по базе",
        reply_markup=admin_keyboard(),
    )


@bot.message_handler(commands=["admin"])
def handle_admin(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    send_admin_panel(message.chat.id)


@bot.message_handler(commands=["list_products"])
def handle_list_products(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    products = list_products_db()
    if not products:
        bot.send_message(message.chat.id, "Список товаров пуст.", reply_markup=admin_back_keyboard())
        return
    lines = []
    for p in products:
        cur = get_conn().cursor()
        cur.execute("SELECT COUNT(*) AS cnt FROM extra_media WHERE product_id = ?", (p["id"],))
        r = cur.fetchone()
        extra_media_count = r["cnt"] if r else 0
        lines.append(
            f"ID: <code>{p['id']}</code>\n"
            f"Название: {p['name']}\n"
            f"Короткое название: {p['short_name']}\n"
            f"Цена: {format_price(p['price'])} {p.get('currency', '₽')}\n"
            f"Главное фото: {'есть' if p.get('main_photo') else 'нет'}\n"
            f"Доп. медиа: {extra_media_count}"
        )
    bot.send_message(message.chat.id, "\n\n".join(lines), reply_markup=admin_back_keyboard())


# ---------- add_product (same as before) ----------
@bot.message_handler(commands=["add_product"])
def handle_add_product(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    prompt = (
        "Отправь данные товара в формате:\n\n"
        "id|short_name|name|price|promo_text|delay_description|delay_price|top_button_label\n\n"
        "Пример:\n"
        "samurai|Самурай|Обувная ложка «Танто»|14900|Текст промо|2|2|⚔️ Обувная ложка “Самурай”"
    )
    msg = bot.send_message(message.chat.id, prompt, reply_markup=admin_back_keyboard())
    bot.register_next_step_handler(msg, process_add_product_step)


def process_add_product_step(message):
    text = text_of(message)
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = text.split("|")
    if len(parts) < 8:
        bot.send_message(message.chat.id, "Неверный формат. Попробуй ещё раз /add_product.", reply_markup=admin_back_keyboard())
        return
    pid, short_name, name, price, promo_text, d_desc, d_price, top_label = [p.strip() for p in parts]
    try:
        price = int(price)
        d_desc = int(d_desc)
        d_price = int(d_price)
    except ValueError:
        bot.send_message(message.chat.id, "Цена и задержки должны быть числами.", reply_markup=admin_back_keyboard())
        return
    product = {
        "id": pid,
        "name": name,
        "short_name": short_name,
        "price": price,
        "currency": "₽",
        "description": f"Описание товара «{name}».",
        "promo_text": promo_text,
        "main_photo": None,
        "delay_description": d_desc,
        "delay_price": d_price,
        "top_button_label": top_label,
    }
    insert_or_update_product_db(product)
    bot.send_message(message.chat.id, f"Товар «{name}» сохранён.", reply_markup=admin_back_keyboard())


# ---------- set_main_photo / add_extra_photo / clear_extra_photos (same flows as before) ----------
@bot.message_handler(commands=["set_main_photo"])
def handle_set_main_photo(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    msg = bot.send_message(message.chat.id, "Введи ID товара, для которого нужно установить главное фото.", reply_markup=admin_back_keyboard())
    bot.register_next_step_handler(msg, process_set_main_photo_product_id)


def process_set_main_photo_product_id(message):
    text = text_of(message)
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return
    if message.from_user.id not in ADMIN_IDS:
        return
    pid = text
    product = get_product_by_id_db(pid)
    if not product:
        bot.send_message(message.chat.id, "Товар не найден.", reply_markup=admin_back_keyboard())
        return
    set_admin_state_db(message.from_user.id, "set_main_photo", pid)
    bot.send_message(message.chat.id, f"Теперь пришлите главное фото для товара ID <code>{pid}</code> (только фото).", reply_markup=admin_back_keyboard())


@bot.message_handler(commands=["add_extra_photo"])
def handle_add_extra_photo(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    msg = bot.send_message(message.chat.id, "Введи ID товара, для которого нужно добавить доп. фото/видео.", reply_markup=admin_back_keyboard())
    bot.register_next_step_handler(msg, process_add_extra_photo_product_id)


def process_add_extra_photo_product_id(message):
    text = text_of(message)
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return
    if message.from_user.id not in ADMIN_IDS:
        return
    pid = text
    product = get_product_by_id_db(pid)
    if not product:
        bot.send_message(message.chat.id, "Товар не найден.", reply_markup=admin_back_keyboard())
        return
    set_admin_state_db(message.from_user.id, "add_extra_photo", pid)
    bot.send_message(message.chat.id, f"Теперь пришлите доп. фото или видео для товара ID <code>{pid}</code>.", reply_markup=admin_back_keyboard())


@bot.message_handler(commands=["clear_extra_photos"])
def handle_clear_extra_photos(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    msg = bot.send_message(message.chat.id, "Введи ID товара, у которого нужно удалить все доп. фото/видео.", reply_markup=admin_back_keyboard())
    bot.register_next_step_handler(msg, process_clear_extra_photos)


def process_clear_extra_photos(message):
    text = text_of(message)
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return
    if message.from_user.id not in ADMIN_IDS:
        return
    pid = text
    product = get_product_by_id_db(pid)
    if not product:
        bot.send_message(message.chat.id, "Товар не найден.", reply_markup=admin_back_keyboard())
        return
    cur = get_conn().cursor()
    cur.execute("DELETE FROM extra_media WHERE product_id = ?", (pid,))
    get_conn().commit()
    bot.send_message(message.chat.id, f"Доп. медиа для товара ID <code>{pid}</code> удалены.", reply_markup=admin_back_keyboard())


# ---------- Новые команды: удалить отдельные медиа и удалить главное фото ----------
@bot.message_handler(commands=["remove_media"])
def handle_remove_media(message):
    """Шаг 1: попросить ID товара"""
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    msg = bot.send_message(message.chat.id, "Введи ID товара, у которого нужно удалить отдельные фото/видео.", reply_markup=admin_back_keyboard())
    bot.register_next_step_handler(msg, process_remove_media_product_id)


def process_remove_media_product_id(message):
    text = text_of(message)
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return
    if message.from_user.id not in ADMIN_IDS:
        return
    pid = text
    product = get_product_by_id_db(pid)
    if not product:
        bot.send_message(message.chat.id, "Товар не найден.", reply_markup=admin_back_keyboard())
        return

    media = get_extra_media_db(pid)
    if not media:
        bot.send_message(message.chat.id, "У товара нет дополнительных фото/видео.", reply_markup=admin_back_keyboard())
        return

    # сортируем: фото первыми, видео последними
    media = sort_media_photos_first(media)

    # строим сообщение со списком медиа и кнопками "Удалить"
    text_lines = [f"Доп. медиа для товара <b>{product['name']}</b> (ID: <code>{pid}</code>):\n"]
    inline_kb = types.InlineKeyboardMarkup()
    for idx, m in enumerate(media, start=1):
        t = m["type"]
        fid = m["file_id"]
        mid = m["id"]
        text_lines.append(f"{idx}. {t} — <code>{fid}</code>")
        btn = types.InlineKeyboardButton(f"Удалить {idx}", callback_data=f"delmedia:{pid}:{mid}")
        inline_kb.add(btn)
    # добавим кнопку отмены
    inline_kb.add(types.InlineKeyboardButton("Отмена", callback_data=f"cancel_del:{pid}"))

    bot.send_message(message.chat.id, "\n".join(text_lines), reply_markup=inline_kb, parse_mode="HTML")


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("delmedia:"))
def callback_delete_media(call: types.CallbackQuery):
    """
    Callback data format: delmedia:<product_id>:<media_id>
    После удаления обновляем список кнопок в том же сообщении.
    """
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Доступ запрещён")
        return

    try:
        _, pid, mid_str = call.data.split(":")
        mid = int(mid_str)
    except Exception:
        bot.answer_callback_query(call.id, "Неправильные данные")
        return

    # удаляем медиа
    delete_extra_media_db_by_id(mid)
    bot.answer_callback_query(call.id, "Медиа удалено")

    # обновляем список медиа для товара
    media = get_extra_media_db(pid)
    if not media:
        # редактируем сообщение: всё удалено
        try:
            bot.edit_message_text(f"Все дополнительные медиа для товара <code>{pid}</code> удалены.", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="HTML")
        except Exception:
            pass
        bot.send_message(call.message.chat.id, "Готово.", reply_markup=admin_back_keyboard())
        return

    # сортируем фото первыми
    media = sort_media_photos_first(media)

    # иначе пересоберём inline-кнопки
    text_lines = [f"Доп. медиа для товара (ID: <code>{pid}</code>):\n"]
    inline_kb = types.InlineKeyboardMarkup()
    for idx, m in enumerate(media, start=1):
        t = m["type"]
        fid = m["file_id"]
        mid = m["id"]
        text_lines.append(f"{idx}. {t} — <code>{fid}</code>")
        btn = types.InlineKeyboardButton(f"Удалить {idx}", callback_data=f"delmedia:{pid}:{mid}")
        inline_kb.add(btn)
    inline_kb.add(types.InlineKeyboardButton("Отмена", callback_data=f"cancel_del:{pid}"))
    try:
        bot.edit_message_text("\n".join(text_lines), chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="HTML", reply_markup=inline_kb)
    except Exception:
        # fallback: отправим новое сообщение
        bot.send_message(call.message.chat.id, "\n".join(text_lines), reply_markup=inline_kb, parse_mode="HTML")


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("cancel_del:"))
def callback_cancel_delete(call: types.CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Доступ запрещён")
        return
    # просто убираем клавиатуру и показываем админку
    try:
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=None)
    except Exception:
        pass
    bot.answer_callback_query(call.id, "Отменено")
    send_admin_panel(call.message.chat.id)


@bot.message_handler(commands=["remove_main_photo"])
def handle_remove_main_photo(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "Доступ запрещён.")
        return
    msg = bot.send_message(message.chat.id, "Введи ID товара, у которого нужно удалить главное фото.", reply_markup=admin_back_keyboard())
    bot.register_next_step_handler(msg, process_remove_main_photo_product_id)


def process_remove_main_photo_product_id(message):
    text = text_of(message)
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return
    if message.from_user.id not in ADMIN_IDS:
        return
    pid = text
    product = get_product_by_id_db(pid)
    if not product:
        bot.send_message(message.chat.id, "Товар не найден.", reply_markup=admin_back_keyboard())
        return
    if not product.get("main_photo"):
        bot.send_message(message.chat.id, "У товара нет главного фото.", reply_markup=admin_back_keyboard())
        return
    clear_main_photo_db(pid)
    bot.send_message(message.chat.id, f"Главное фото для товара ID <code>{pid}</code> удалено.", reply_markup=admin_back_keyboard())


# ---------- media handler for admins (save new media) ----------
@bot.message_handler(content_types=["photo", "video"])
def handle_media(message):
    admin = message.from_user.id
    if admin in ADMIN_IDS:
        state = get_admin_state_db(admin)
        if state:
            action = state.get("action")
            pid = state.get("product_id")
            if action == "set_main_photo":
                if message.content_type == "photo":
                    file_id = message.photo[-1].file_id
                    cur = get_conn().cursor()
                    cur.execute("UPDATE products SET main_photo = ? WHERE id = ?", (file_id, pid))
                    get_conn().commit()
                    bot.send_message(message.chat.id, f"Главное фото для товара ID <code>{pid}</code> установлено.", reply_markup=admin_back_keyboard())
                else:
                    bot.send_message(message.chat.id, "Для главного фото используйте фото.", reply_markup=admin_back_keyboard())
                clear_admin_state_db(admin)
                return
            if action == "add_extra_photo":
                if message.content_type == "photo":
                    file_id = message.photo[-1].file_id
                    add_extra_media_db(pid, "photo", file_id)
                    bot.send_message(message.chat.id, f"Доп. фото для товара ID <code>{pid}</code> добавлено.", reply_markup=admin_back_keyboard())
                elif message.content_type == "video":
                    file_id = message.video.file_id
                    add_extra_media_db(pid, "video", file_id)
                    bot.send_message(message.chat.id, f"Доп. видео для товара ID <code>{pid}</code> добавлено.", reply_markup=admin_back_keyboard())
                else:
                    bot.send_message(message.chat.id, "Неподдерживаемый тип медиа.", reply_markup=admin_back_keyboard())
                clear_admin_state_db(admin)
                return
    # не админ или просто нет состояния — ничего не делаем
    return


# ================== USER LOGIC (cart, browse) ==================

@bot.message_handler(func=lambda m: True, content_types=["text"])
def handle_text(message):
    user_id = message.from_user.id
    text = text_of(message)
    add_user_if_not_exists_db(user_id)

    # admin back handling
    if text == ADMIN_BACK and message.from_user.id in ADMIN_IDS:
        send_admin_panel(message.chat.id)
        return

    if text == "Топ товары 🔥":
        bot.send_message(message.chat.id, "Выберите модель:", reply_markup=top_products_keyboard())
        return
    if text == "Моя корзина 🛒":
        show_cart(message)
        return
    if text == "Контакты / О нас":
        send_contacts(message.chat.id)
        return
    if text == "↩️ Главное меню":
        bot.send_message(message.chat.id, "Главное меню:", reply_markup=main_menu_keyboard())
        return
    if text in ("↩️ Вернуться к каталогу", "↩️ Назад к каталогу"):
        bot.send_message(message.chat.id, "Каталог:", reply_markup=top_products_keyboard())
        return
    if text == "🗑 Очистить корзину":
        clear_cart_db(user_id)
        bot.send_message(message.chat.id, "Корзина очищена.", reply_markup=cart_keyboard(has_items=False))
        return
    if text == "✅ Оформить заказ":
        ask_phone(message)
        return

    if text == "⚔️ Обувная ложка “Самурай”":
        send_product_card(message.chat.id, user_id, "samurai")
        return
    if text == "🛡 Обувная ложка “Беовульф”":
        send_product_card(message.chat.id, user_id, "beowulf")
        return
    if text == "🗡 Обувная ложка “Норман”":
        send_product_card(message.chat.id, user_id, "norman")
        return

    if text == "↩️ Назад к самураю":
        send_product_card(message.chat.id, user_id, "samurai")
        return
    if text == "↩️ Назад к беовульф":
        send_product_card(message.chat.id, user_id, "beowulf")
        return
    if text == "↩️ Назад к норману":
        send_product_card(message.chat.id, user_id, "norman")
        return

    if text == "🎟 Персональный промокод":
        pid = user_last_product.get(user_id)
        product = get_product_by_id_db(pid) if pid else None
        if not product:
            bot.send_message(message.chat.id, "Сначала выберите товар.")
            return
        promo_url = make_promo_url(product["name"])
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("Получить персональный промокод", url=promo_url))
        kb.add(types.InlineKeyboardButton("Написать менеджеру", url=f"https://t.me/{MANAGER_USERNAME}"))
        bot.send_message(message.chat.id, "Нажмите кнопку для получения промокода или напишите менеджеру:", reply_markup=kb)
        return

    if text == "📸 Ещё фото / видео":
        pid = user_last_product.get(user_id)
        if not pid:
            bot.send_message(message.chat.id, "Сначала выберите товар.")
            return
        media = get_extra_media_db(pid)
        if not media:
            bot.send_message(message.chat.id, "Дополнительных фото/видео пока нет.", reply_markup=back_from_photos_keyboard(pid))
            return

        # сортируем: фото первыми, видео — последними
        media = sort_media_photos_first(media)

        def send_sequence():
            for item in media:
                try:
                    if item["type"] == "photo":
                        bot.send_photo(message.chat.id, item["file_id"])
                    elif item["type"] == "video":
                        bot.send_video(message.chat.id, item["file_id"])
                    else:
                        bot.send_photo(message.chat.id, item["file_id"])
                except Exception:
                    pass
                time.sleep(1.2)
            bot.send_message(message.chat.id, "Вы можете вернуться к товару или в каталог.", reply_markup=back_from_photos_keyboard(pid))

        Thread(target=send_sequence).start()
        return

    if text == "🛒 Добавить в корзину":
        pid = user_last_product.get(user_id)
        if not pid:
            bot.send_message(message.chat.id, "Сначала выберите товар.")
            return
        add_to_cart_db(user_id, pid, qty=1)
        product = get_product_by_id_db(pid)
        bot.send_message(message.chat.id, f"{product['short_name']}-ложка добавлена. В корзине: 1 позиция / {format_price(product['price'])} {product.get('currency', '₽')}", reply_markup=cart_keyboard(has_items=True))
        return

    if text == "❓ Задать вопросы":
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("Написать менеджеру", url=f"https://t.me/{MANAGER_USERNAME}"))
        bot.send_message(message.chat.id, "Нажмите кнопку:", reply_markup=kb)
        return

    if text.startswith("+") or text.replace(" ", "").isdigit():
        handle_phone_number(message)
        return

    bot.send_message(message.chat.id, "Пожалуйста, воспользуйтесь кнопками меню ниже.", reply_markup=main_menu_keyboard())


def build_cart_text_and_total(user_id):
    cart_items = get_cart_db(user_id)
    if not cart_items:
        return "", 0
    lines = []
    total = 0
    for item in cart_items:
        pid = item["product_id"]
        qty = item["qty"]
        p = get_product_by_id_db(pid)
        if not p:
            continue
        price = p["price"] * qty
        total += price
        lines.append(f"{p['name']} — {qty} шт. × {format_price(p['price'])} {p.get('currency','₽')} = {format_price(price)} {p.get('currency','₽')}")
    return "\n".join(lines), total


def show_cart(message):
    user_id = message.from_user.id
    cart_items = get_cart_db(user_id)
    if not cart_items:
        bot.send_message(message.chat.id, "Ваша корзина пуста.", reply_markup=cart_keyboard(has_items=False))
        return
    lines = []
    total = 0
    for item in cart_items:
        pid = item["product_id"]
        qty = item["qty"]
        p = get_product_by_id_db(pid)
        if not p:
            continue
        price = p["price"] * qty
        total += price
        lines.append(f"{p['name']} — {qty} шт. × {format_price(p['price'])} {p.get('currency','₽')} = {format_price(price)} {p.get('currency','₽')}")
    lines.append("")
    lines.append(f"<b>Итого:</b> {format_price(total)} ₽")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=cart_keyboard(has_items=True))


def ask_phone(message):
    bot.send_message(
        message.chat.id,
        "Чтобы оформить заказ, нужен ваш номер телефона для связи.\n\n"
        "Отправляя номер, вы соглашаетесь с обработкой персональных данных "
        f"в соответствии с <a href=\"https://kessak.ru/privacy\">Политикой конфиденциальности</a>.\n\n"
        "Пожалуйста, введите номер в формате <b>+7XXXXXXXXXX</b>.",
        parse_mode="HTML",
    )


def handle_phone_number(message):
    user_id = message.from_user.id
    phone = text_of(message)
    cart_text, total = build_cart_text_and_total(user_id)
    if not cart_text:
        bot.send_message(message.chat.id, "В вашей корзине нет товаров.")
        return

    tg_username = getattr(message.from_user, "username", "") or ""
    tg_fullname = f"{(getattr(message.from_user, 'first_name', '') or '').strip()} {(getattr(message.from_user, 'last_name', '') or '').strip()}".strip()
    try:
        lead_id = send_order_to_amo(phone=phone, cart_text=cart_text, total_price=total, tg_fullname=tg_fullname, tg_username=tg_username)
        amo_ok = True
    except Exception as e:
        print("AMO ERROR:", e)
        amo_ok = False

    if amo_ok:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("Написать менеджеру", url=f"https://t.me/{MANAGER_USERNAME}"))
        kb.add(types.InlineKeyboardButton("Перейти на сайт", url="https://kessak.ru"))
        bot.send_message(message.chat.id, "Заявка успешно зарегистрирована, наш менеджер свяжется с вами в ближайшее время для уточнения деталей и подтверждения заказа.", reply_markup=kb)
        bot.send_message(message.chat.id, "Главное меню:", reply_markup=main_menu_keyboard())
        clear_cart_db(user_id)
    else:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("Написать менеджеру", url=f"https://t.me/{MANAGER_USERNAME}"))
        kb.add(types.InlineKeyboardButton("Перейти на сайт", url="https://kessak.ru"))
        bot.send_message(message.chat.id, "Произошла техническая ошибка при регистрации заявки в CRM. Пожалуйста, повторите попытку позже или напишите менеджеру:", reply_markup=kb)


def send_contacts(chat_id):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("Написать менеджеру", url=f"https://t.me/{MANAGER_USERNAME}"))
    kb.add(types.InlineKeyboardButton("Перейти на сайт", url="https://kessak.ru"))
    text = (
        "<b>Контакты Kessak</b>\n\n"
        f"📞 <a href=\"tel:{PHONE_NUMBER}\">{PHONE_NUMBER}</a>\n"
        "🌐 Сайт: <a href=\"https://kessak.ru\">kessak.ru</a>\n"
        "📸 VK: <a href=\"https://vk.com/kessak\">vk.com/kessak</a>\n\n"
    )
    bot.send_message(chat_id, text, disable_web_page_preview=True, reply_markup=kb)


if __name__ == "__main__":
    get_conn()
    print("Bot (DB) started...")
    bot.infinity_polling()
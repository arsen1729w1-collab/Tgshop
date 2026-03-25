#!/usr/bin/env python3
# Telegram Accounts Shop Bot
# by Solomka

import telebot
from telebot import types
import sqlite3
import json
import os
import time
import asyncio
from datetime import datetime, timedelta
import logging

from pyrogram import Client
from pyrogram.errors import SessionPasswordNeeded, PhoneNumberInvalid, FloodWait

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

BOT_TOKEN = "8647534268:AAGaQhbN0gY4vwy3Azox9UeGHr3BTnnB0ZI"
ADMIN_PASSWORD = "42304230aA"
API_ID = 36859542
API_HASH = "a394ea51596ad185c0caad25cf668c6d"

WEB_APP_URL = "https://aegisboostchiron-wq.github.io/Telegram-seller/"

os.makedirs("sessions", exist_ok=True)

bot = telebot.TeleBot(BOT_TOKEN)

auth_sessions = {}
pending_price = {}

# ========== КОНФИГ ==========
CONFIG_FILE = "shop_config.json"

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            return json.load(f)
    return {
        "card_number": "2202208183140145",
        "card_bank": "СБП",
        "admin_ids": [],
        "next_account_id": 1,
        "custom_buttons": [],
        "unban_price": 350,
        "photos": {"welcome": None, "profile": None, "thanks": None},
        "version": 1
    }

def save_config(config):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)

config = load_config()

# ========== БАЗА ДАННЫХ ==========
def init_db():
    conn = sqlite3.connect('shop.db', timeout=10)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (user_id INTEGER PRIMARY KEY, username TEXT, balance INTEGER DEFAULT 0, 
                  banned INTEGER DEFAULT 0, ban_reason TEXT, ban_until TEXT, created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS accounts
                 (id INTEGER PRIMARY KEY, country TEXT, phone TEXT, session_data TEXT, price INTEGER, is_sold INTEGER DEFAULT 0)''')
    c.execute('''CREATE TABLE IF NOT EXISTS purchases
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, account_id INTEGER, amount INTEGER, purchased_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS deposits
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount INTEGER, name TEXT, status TEXT DEFAULT 'pending', created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS unban_requests
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount INTEGER, status TEXT DEFAULT 'pending', created_at TEXT)''')
    conn.commit()
    conn.close()
    logger.info("База данных инициализирована")

init_db()

# ========== ФУНКЦИИ БАНА ==========
def is_banned(user_id):
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("SELECT banned, ban_until FROM users WHERE user_id = ?", (user_id,))
    result = c.fetchone()
    conn.close()
    if result and result[0] == 1:
        if result[1]:
            ban_until = datetime.fromisoformat(result[1])
            if datetime.now() > ban_until:
                unban_user(user_id)
                return False
        return True
    return False

def ban_user(user_id, reason="Нарушение правил", days=0):
    ban_until = None
    if days > 0:
        ban_until = (datetime.now() + timedelta(days=days)).isoformat()
    
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("UPDATE users SET banned = 1, ban_reason = ?, ban_until = ? WHERE user_id = ?", 
              (reason, ban_until, user_id))
    conn.commit()
    conn.close()
    
    try:
        text = f"🚫 <b>Ваша учетная запись заблокирована!</b>\n\n"
        text += f"📋 Причина: {reason}\n"
        if days > 0:
            text += f"⏰ До: {(datetime.now() + timedelta(days=days)).strftime('%d.%m.%Y')}\n"
        text += f"💸 Снять блокировку досрочно: {config['unban_price']}₽\n\n"
        text += f"🆘 Для обжалования: @solomka_legends"
        
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("💰 Снять блокировку", callback_data=f"unban_{user_id}"))
        markup.add(types.InlineKeyboardButton("📱 Администратор", url="https://t.me/solomka_legends"))
        
        bot.send_message(user_id, text, parse_mode="HTML", reply_markup=markup)
    except:
        pass

def unban_user(user_id):
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("UPDATE users SET banned = 0, ban_reason = NULL, ban_until = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    
    try:
        bot.send_message(user_id, "✅ <b>Ваша учетная запись разблокирована!</b>", parse_mode="HTML")
    except:
        pass

def create_unban_request(user_id):
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("INSERT INTO unban_requests (user_id, amount, created_at) VALUES (?, ?, ?)",
              (user_id, config['unban_price'], datetime.now().isoformat()))
    request_id = c.lastrowid
    conn.commit()
    conn.close()
    return request_id

# ========== КЛАВИАТУРЫ ==========
def main_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    buttons = [
        types.KeyboardButton("🛍️ Открыть магазин"),
        types.KeyboardButton("👑 Админ панель"),
        types.KeyboardButton("🔄 Обновить меню")
    ]
    for btn in config.get("custom_buttons", []):
        buttons.append(types.KeyboardButton(btn["text"]))
    markup.add(*buttons)
    return markup

def admin_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("➕ Добавить аккаунт (вручную)", callback_data="admin_add_manual"),
        types.InlineKeyboardButton("📱 Добавить аккаунт (авто-сессия)", callback_data="admin_add_auto"),
        types.InlineKeyboardButton("📦 Аккаунты", callback_data="admin_accounts"),
        types.InlineKeyboardButton("⏳ Заявки на пополнение", callback_data="admin_deposits"),
        types.InlineKeyboardButton("💰 Проверить баланс", callback_data="admin_check_balance"),
        types.InlineKeyboardButton("👥 Пользователи", callback_data="admin_users"),
        types.InlineKeyboardButton("🚫 Заблокированные", callback_data="admin_banned"),
        types.InlineKeyboardButton("📊 Статистика", callback_data="admin_stats"),
        types.InlineKeyboardButton("💳 Реквизиты", callback_data="admin_requisites"),
        types.InlineKeyboardButton("🖼️ Фото", callback_data="admin_photos"),
        types.InlineKeyboardButton("🔘 Кнопки меню", callback_data="admin_buttons"),
        types.InlineKeyboardButton("📢 Рассылка", callback_data="admin_broadcast"),
        types.InlineKeyboardButton("🔄 Обновить меню всем", callback_data="admin_force_update"),
        types.InlineKeyboardButton("❌ Выход", callback_data="admin_exit")
    )
    return markup

# ========== КОМАНДЫ ==========
@bot.message_handler(commands=['start'])
def start(message):
    user_id = message.from_user.id
    
    if is_banned(user_id):
        text = f"🚫 <b>Вы заблокированы!</b>\n💸 Снять: {config['unban_price']}₽\n🆘 @solomka_legends"
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("💰 Снять блокировку", callback_data=f"unban_{user_id}"))
        markup.add(types.InlineKeyboardButton("📱 Админ", url="https://t.me/solomka_legends"))
        bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)
        return
    
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
    if not c.fetchone():
        c.execute("INSERT INTO users (user_id, username, balance, banned, created_at) VALUES (?, ?, 0, 0, ?)",
                  (user_id, message.from_user.username, datetime.now().isoformat()))
        conn.commit()
    conn.close()
    
    text = "🛡️ <b>Telegram Accounts Shop</b>\n\n"
    text += "📱 Готовые аккаунты Telegram\n• Моментальная выдача\n• Пополнение от 70₽\n• Гарантия 7 дней\n\n"
    text += f"💳 <b>Реквизиты:</b>\n• {config['card_number']} ({config['card_bank']})"
    
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🛍️ Открыть магазин", web_app=types.WebAppInfo(url=WEB_APP_URL)))
    
    bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)
    bot.send_message(message.chat.id, "🔝 Меню:", reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "🛍️ Открыть магазин")
def open_shop(message):
    if is_banned(message.from_user.id):
        bot.send_message(message.chat.id, "🚫 Вы заблокированы")
        return
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🛍️ Открыть магазин", web_app=types.WebAppInfo(url=WEB_APP_URL)))
    bot.send_message(message.chat.id, "🛍️ Нажми кнопку:", reply_markup=markup)

@bot.message_handler(func=lambda m: m.text == "🔄 Обновить меню")
def refresh_menu(message):
    if is_banned(message.from_user.id):
        bot.send_message(message.chat.id, "🚫 Вы заблокированы")
        return
    bot.send_message(message.chat.id, "🔄 Меню обновлено!", reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "👑 Админ панель")
def admin_panel(message):
    if message.from_user.id in config.get("admin_ids", []):
        bot.send_message(message.chat.id, "👑 Админ-панель", reply_markup=admin_menu())
    else:
        msg = bot.send_message(message.chat.id, "🔐 Пароль:")
        bot.register_next_step_handler(msg, admin_login)

def admin_login(message):
    if message.text != ADMIN_PASSWORD:
        bot.send_message(message.chat.id, "❌ Неверный пароль")
        return
    if message.from_user.id not in config["admin_ids"]:
        config["admin_ids"].append(message.from_user.id)
        save_config(config)
    bot.send_message(message.chat.id, "✅ Добро пожаловать!", reply_markup=admin_menu())
    bot.send_message(message.chat.id, "🔝 Меню:", reply_markup=main_menu())

# ========== АВТО-ДОБАВЛЕНИЕ АККАУНТА (ИСПРАВЛЕНО) ==========
@bot.callback_query_handler(func=lambda call: call.data == "admin_add_auto")
def admin_add_auto(call):
    bot.edit_message_text("📱 <b>Авто-добавление аккаунта</b>\n\nВведите номер телефона в формате:\n<code>+79123456789</code>", 
                          call.message.chat.id, call.message.message_id, parse_mode="HTML")
    msg = bot.send_message(call.message.chat.id, "Введите номер:")
    bot.register_next_step_handler(msg, auto_add_phone)

def auto_add_phone(message):
    phone = message.text.strip()
    admin_id = message.from_user.id
    
    async def run():
        return await create_account_session(phone, admin_id)
    
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        result = loop.run_until_complete(run())
        
        if result["status"] == "need_code":
            msg = bot.send_message(admin_id, result["message"])
            bot.register_next_step_handler(msg, lambda m: auto_add_code(m, admin_id))
        else:
            bot.send_message(admin_id, result["message"], reply_markup=admin_menu())
    except Exception as e:
        bot.send_message(admin_id, f"❌ Ошибка: {e}", reply_markup=admin_menu())

def auto_add_code(message, admin_id):
    code = message.text.strip()
    
    async def run():
        return await complete_account_session(admin_id, code)
    
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        result = loop.run_until_complete(run())
        
        if result["status"] == "need_password":
            msg = bot.send_message(admin_id, result["message"])
            bot.register_next_step_handler(msg, lambda m: auto_add_password(m, admin_id))
        elif result["status"] == "success":
            pending_price[admin_id] = result["account_id"]
            msg = bot.send_message(admin_id, f"{result['message']}\n\n💰 Введите цену для аккаунта (в рублях):")
            bot.register_next_step_handler(msg, auto_add_price)
        else:
            bot.send_message(admin_id, result["message"], reply_markup=admin_menu())
    except Exception as e:
        bot.send_message(admin_id, f"❌ Ошибка: {e}", reply_markup=admin_menu())

def auto_add_password(message, admin_id):
    password = message.text.strip()
    
    async def run():
        return await complete_account_session(admin_id, "", password)
    
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        result = loop.run_until_complete(run())
        
        if result["status"] == "success":
            pending_price[admin_id] = result["account_id"]
            msg = bot.send_message(admin_id, f"{result['message']}\n\n💰 Введите цену для аккаунта (в рублях):")
            bot.register_next_step_handler(msg, auto_add_price)
        else:
            bot.send_message(admin_id, result["message"], reply_markup=admin_menu())
    except Exception as e:
        bot.send_message(admin_id, f"❌ Ошибка: {e}", reply_markup=admin_menu())

def auto_add_price(message):
    admin_id = message.from_user.id
    try:
        price = int(message.text.strip())
        if price <= 0:
            raise ValueError
        
        account_id = pending_price.get(admin_id)
        if account_id:
            conn = sqlite3.connect('shop.db')
            c = conn.cursor()
            c.execute("UPDATE accounts SET price = ? WHERE id = ?", (price, account_id))
            conn.commit()
            conn.close()
            
            update_accounts_json()
            
            bot.send_message(admin_id, f"✅ Аккаунт #{account_id} готов!\n💰 Цена: {price}₽\n📱 Теперь он появится на сайте", reply_markup=admin_menu())
            del pending_price[admin_id]
        else:
            bot.send_message(admin_id, "❌ Ошибка: аккаунт не найден", reply_markup=admin_menu())
    except:
        bot.send_message(admin_id, "❌ Введите корректную сумму (число)", reply_markup=admin_menu())

def update_accounts_json():
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("SELECT id, country, phone, price FROM accounts WHERE is_sold = 0")
    accounts = c.fetchall()
    conn.close()
    
    accounts_list = []
    for acc in accounts:
        accounts_list.append({
            "id": acc[0],
            "country": acc[1],
            "phone": acc[2],
            "price": acc[3]
        })
    
    with open("accounts.json", "w", encoding="utf-8") as f:
        json.dump(accounts_list, f, ensure_ascii=False, indent=2)

# ========== ФУНКЦИИ PYROGRAM (ИСПРАВЛЕНЫ) ==========
async def create_account_session(phone, admin_id):
    try:
        session_name = f"sessions/{phone.replace('+', '').replace(' ', '')}"
        client = Client(session_name, API_ID, API_HASH)
        await client.connect()
        
        await client.send_code(phone)
        
        auth_sessions[admin_id] = {
            "phone": phone,
            "client": client,
            "session_name": session_name
        }
        return {"status": "need_code", "message": f"✅ Код отправлен на {phone}\n\nВведите код:"}
    except PhoneNumberInvalid:
        return {"status": "error", "message": "❌ Неверный номер телефона"}
    except FloodWait as e:
        return {"status": "error", "message": f"⏳ Подождите {e.value} секунд"}
    except Exception as e:
        return {"status": "error", "message": f"❌ Ошибка: {str(e)}"}

async def complete_account_session(admin_id, code, password=None):
    try:
        session_data = auth_sessions.get(admin_id)
        if not session_data:
            return {"status": "error", "message": "❌ Сессия не найдена"}
        
        client = session_data["client"]
        phone = session_data["phone"]
        
        try:
            # ИСПРАВЛЕНО: только номер и код
            await client.sign_in(phone, code)
        except SessionPasswordNeeded:
            if password:
                await client.check_password(password)
            else:
                return {"status": "need_password", "message": "🔐 Введите пароль 2FA:"}
        
        me = await client.get_me()
        session_string = await client.export_session_string()
        await client.disconnect()
        
        country_code = me.phone[:3] if me.phone else "Unknown"
        country_names = {
            "+7": "🇷🇺 Россия",
            "+380": "🇺🇦 Украина",
            "+375": "🇧🇾 Беларусь",
            "+77": "🇰🇿 Казахстан",
            "+1": "🇺🇸 США",
            "+44": "🇬🇧 Великобритания"
        }
        country = country_names.get(country_code, f"🌍 {country_code}")
        
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        account_id = config['next_account_id']
        c.execute("INSERT INTO accounts (id, country, phone, session_data, price, is_sold) VALUES (?, ?, ?, ?, ?, 0)",
                  (account_id, country, me.phone, session_string, 0))
        config['next_account_id'] += 1
        save_config(config)
        conn.commit()
        conn.close()
        
        del auth_sessions[admin_id]
        
        return {"status": "success", "message": f"✅ Аккаунт добавлен!\n\n🌍 {country}\n📱 {me.phone}\n🆔 ID: {account_id}", "account_id": account_id}
        
    except Exception as e:
        return {"status": "error", "message": f"❌ Ошибка: {str(e)}"}

# ========== РУЧНОЕ ДОБАВЛЕНИЕ ==========
@bot.callback_query_handler(func=lambda call: call.data == "admin_add_manual")
def admin_add_manual(call):
    bot.edit_message_text("➕ <b>Добавить аккаунт (вручную)</b>\n\nФормат:\n<code>страна|телефон|сессия|цена</code>\n\nПример:\n<code>🇷🇺 Россия|+79123456789|session_string_тут|300</code>", 
                          call.message.chat.id, call.message.message_id, parse_mode="HTML")
    msg = bot.send_message(call.message.chat.id, "Введите данные:")
    bot.register_next_step_handler(msg, add_account_manual)

def add_account_manual(message):
    try:
        country, phone, session, price = message.text.split("|")
        price = int(price.strip())
        
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("INSERT INTO accounts (id, country, phone, session_data, price) VALUES (?, ?, ?, ?, ?)",
                  (config['next_account_id'], country.strip(), phone.strip(), session.strip(), price))
        config['next_account_id'] += 1
        save_config(config)
        conn.commit()
        conn.close()
        
        update_accounts_json()
        
        bot.send_message(message.chat.id, f"✅ Аккаунт {country} | {phone} добавлен!", reply_markup=admin_menu())
    except Exception as e:
        bot.send_message(message.chat.id, f"❌ Ошибка: {e}\nФормат: страна|телефон|сессия|цена", reply_markup=admin_menu())

# ========== ОБРАБОТКА WEB APP (ПОПОЛНЕНИЕ) ==========
@bot.message_handler(func=lambda m: m.text and m.text.startswith('{'))
def handle_webapp_request(message):
    try:
        data = json.loads(message.text)
        user_id = data.get('user_id', message.from_user.id)
        
        # Новый формат от сайта
        if data.get('action') == 'deposit':
            amount = data.get('amount', 0)
            name = data.get('name', '')
            
            if amount < 70:
                bot.send_message(user_id, "❌ Минимальная сумма пополнения: 70₽")
                return
            
            conn = sqlite3.connect('shop.db')
            c = conn.cursor()
            c.execute("INSERT INTO deposits (user_id, amount, name, created_at) VALUES (?, ?, ?, ?)",
                      (user_id, amount, name, datetime.now().isoformat()))
            deposit_id = c.lastrowid
            conn.commit()
            conn.close()
            
            for admin_id in config["admin_ids"]:
                text = f"💰 <b>ЗАЯВКА НА ПОПОЛНЕНИЕ</b>\n\n"
                text += f"🆔 Заявка: #{deposit_id}\n"
                text += f"👤 Пользователь: {user_id}\n"
                text += f"📝 Имя: {name}\n"
                text += f"💰 Сумма: {amount}₽"
                
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton("✅ Подтвердить", callback_data=f"confirm_{deposit_id}"))
                
                try:
                    bot.send_message(admin_id, text, parse_mode="HTML", reply_markup=markup)
                except:
                    pass
            
            bot.send_message(user_id, f"✅ Заявка отправлена!\n💰 Сумма: {amount}₽\n📝 Имя: {name}\n\nОжидайте подтверждения.")
            return
        
        # Старый формат для совместимости
        action = data.get('text', '')
        
        if action.startswith('deposit_'):
            parts = action.split('_')
            amount = int(parts[1])
            name = parts[2] if len(parts) > 2 else "Пользователь"
            
            conn = sqlite3.connect('shop.db')
            c = conn.cursor()
            c.execute("INSERT INTO deposits (user_id, amount, name, created_at) VALUES (?, ?, ?, ?)",
                      (user_id, amount, name, datetime.now().isoformat()))
            deposit_id = c.lastrowid
            conn.commit()
            conn.close()
            
            for admin_id in config["admin_ids"]:
                text = f"💰 <b>ЗАЯВКА НА ПОПОЛНЕНИЕ</b>\n\n🆔 #{deposit_id}\n👤 {user_id}\n📝 {name}\n💰 {amount}₽"
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton("✅ Подтвердить", callback_data=f"confirm_{deposit_id}"))
                try:
                    bot.send_message(admin_id, text, parse_mode="HTML", reply_markup=markup)
                except:
                    pass
            
            bot.send_message(user_id, f"✅ Заявка отправлена!\n💰 Сумма: {amount}₽\n📝 Имя: {name}")
            
        elif action == 'balance':
            # НЕ ОТПРАВЛЯЕМ СООБЩЕНИЕ В ЧАТ
            pass
            
        elif action.startswith('buy_'):
            account_id = int(action.split('_')[1])
            conn = sqlite3.connect('shop.db')
            c = conn.cursor()
            c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
            balance = c.fetchone()[0] or 0
            c.execute("SELECT country, phone, session_data, price FROM accounts WHERE id = ? AND is_sold = 0", (account_id,))
            account = c.fetchone()
            
            if not account:
                bot.send_message(user_id, "❌ Аккаунт уже продан")
                conn.close()
                return
            
            price = account[3]
            if balance < price:
                bot.send_message(user_id, f"❌ Недостаточно средств! Нужно {price}₽, у вас {balance}₽")
                conn.close()
                return
            
            c.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (price, user_id))
            c.execute("UPDATE accounts SET is_sold = 1 WHERE id = ?", (account_id,))
            c.execute("INSERT INTO purchases (user_id, account_id, amount, purchased_at) VALUES (?, ?, ?, ?)",
                      (user_id, account_id, price, datetime.now().isoformat()))
            conn.commit()
            conn.close()
            
            text = f"✅ <b>Аккаунт куплен!</b>\n\n🌍 {account[0]}\n📱 <code>{account[1]}</code>\n🔑 <b>Сессия:</b>\n<code>{account[2]}</code>\n💰 {price}₽"
            bot.send_message(user_id, text, parse_mode="HTML")
            
    except Exception as e:
        logger.error(f"WebApp error: {e}")

# ========== АДМИН КОЛБЭКИ ==========
@bot.callback_query_handler(func=lambda call: True)
def admin_callback(call):
    user_id = call.from_user.id
    data = call.data
    
    # Разблокировка
    if data.startswith("unban_") and "_" in data:
        target_id = int(data.split("_")[1])
        if user_id == target_id:
            request_id = create_unban_request(user_id)
            text = f"💰 <b>СНЯТИЕ БАНА</b>\n\n👤 {user_id}\n💰 {config['unban_price']}₽\n\n💳 {config['card_number']} ({config['card_bank']})"
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("✅ Я оплатил", callback_data=f"unban_paid_{request_id}"))
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
        elif user_id in config.get("admin_ids", []):
            unban_user(target_id)
            bot.answer_callback_query(call.id, f"✅ Разблокирован")
            bot.edit_message_text(f"✅ Пользователь разблокирован", call.message.chat.id, call.message.message_id)
        else:
            bot.answer_callback_query(call.id, "❌ Нет доступа")
        return
    
    elif data.startswith("unban_paid_"):
        request_id = int(data.split("_")[2])
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT user_id FROM unban_requests WHERE id = ? AND status = 'pending'", (request_id,))
        req = c.fetchone()
        if req:
            c.execute("UPDATE unban_requests SET status = 'paid' WHERE id = ?", (request_id,))
            conn.commit()
            for admin_id in config["admin_ids"]:
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton("✅ Разблокировать", callback_data=f"unban_{req[0]}"))
                bot.send_message(admin_id, f"💰 Заявка на разблокировку\n👤 {req[0]}\n💰 {config['unban_price']}₽", reply_markup=markup)
            bot.answer_callback_query(call.id, "✅ Заявка отправлена")
            bot.edit_message_text("✅ Ожидайте разблокировки", call.message.chat.id, call.message.message_id)
        conn.close()
        return
    
    # Админ-панель
    if user_id not in config.get("admin_ids", []):
        bot.answer_callback_query(call.id, "❌ Нет доступа")
        return
    
    if data == "admin_exit":
        bot.edit_message_text("👑 Админ-панель закрыта", call.message.chat.id, call.message.message_id)
    
    elif data == "admin_accounts":
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT id, country, phone, price, is_sold FROM accounts")
        accounts = c.fetchall()
        conn.close()
        text = "📦 <b>Аккаунты</b>\n\n" if accounts else "📭 Аккаунтов нет\n"
        for acc in accounts:
            status = "✅" if acc[4] == 0 else "❌"
            text += f"{status} #{acc[0]} | {acc[1]} | {acc[2]} | {acc[3]}₽\n"
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("◀️ Назад", callback_data="admin_back"))
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    
    elif data == "admin_deposits":
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT id, user_id, amount, name FROM deposits WHERE status = 'pending'")
        deposits = c.fetchall()
        conn.close()
        if not deposits:
            bot.edit_message_text("⏳ Нет заявок", call.message.chat.id, call.message.message_id)
            return
        text = "⏳ <b>ЗАЯВКИ НА ПОПОЛНЕНИЕ</b>\n\n"
        markup = types.InlineKeyboardMarkup(row_width=1)
        for d in deposits:
            text += f"🆔 #{d[0]} | 👤 {d[1]} | {d[2]}₽ | 📝 {d[3]}\n"
            markup.add(types.InlineKeyboardButton(f"✅ #{d[0]} - {d[2]}₽", callback_data=f"confirm_{d[0]}"))
        markup.add(types.InlineKeyboardButton("◀️ Назад", callback_data="admin_back"))
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    
    elif data.startswith("confirm_"):
        deposit_id = int(data.split("_")[1])
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT user_id, amount FROM deposits WHERE id = ? AND status = 'pending'", (deposit_id,))
        deposit = c.fetchone()
        if deposit:
            user_id, amount = deposit
            c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
            c.execute("UPDATE deposits SET status = 'completed' WHERE id = ?", (deposit_id,))
            conn.commit()
            c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
            new_balance = c.fetchone()[0]
            bot.send_message(user_id, f"✅ Баланс пополнен на {amount}₽\n💰 Новый баланс: {new_balance}₽")
            bot.answer_callback_query(call.id, "✅ Подтверждено")
            bot.edit_message_text(f"✅ Заявка #{deposit_id} подтверждена", call.message.chat.id, call.message.message_id)
        conn.close()
    
    elif data == "admin_stats":
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        users = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM users WHERE banned = 1")
        banned = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM purchases")
        purchases = c.fetchone()[0]
        c.execute("SELECT SUM(amount) FROM purchases")
        total = c.fetchone()[0] or 0
        conn.close()
        text = f"📊 <b>СТАТИСТИКА</b>\n\n👥 Пользователей: {users}\n🚫 Заблокировано: {banned}\n🛒 Продаж: {purchases}\n💰 Выручка: {total}₽"
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("◀️ Назад", callback_data="admin_back"))
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    
    elif data == "admin_requisites":
        text = f"💳 <b>РЕКВИЗИТЫ</b>\n\n💳 {config['card_number']}\n🏦 {config['card_bank']}\n\n📝 Формат: номер|банк"
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML")
        msg = bot.send_message(call.message.chat.id, "Введите новые:")
        bot.register_next_step_handler(msg, update_requisites)
    
    elif data == "admin_back":
        bot.edit_message_text("👑 Админ-панель", call.message.chat.id, call.message.message_id, reply_markup=admin_menu())
    
    elif data == "admin_users":
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT user_id, username, balance, banned FROM users ORDER BY created_at DESC")
        users = c.fetchall()
        conn.close()
        if not users:
            bot.edit_message_text("👥 Нет пользователей", call.message.chat.id, call.message.message_id)
            return
        text = "👥 <b>ПОЛЬЗОВАТЕЛИ</b>\n\n"
        markup = types.InlineKeyboardMarkup(row_width=1)
        for u in users[:20]:
            status = "🚫" if u[3] == 1 else "✅"
            text += f"{status} {u[0]} | {u[1] or '-'} | {u[2]}₽\n"
            markup.add(types.InlineKeyboardButton(f"{status} {u[1] or u[0]} | {u[2]}₽", callback_data=f"user_{u[0]}"))
        markup.add(types.InlineKeyboardButton("◀️ Назад", callback_data="admin_back"))
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    
    elif data.startswith("user_"):
        target_id = int(data.split("_")[1])
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT user_id, username, balance, banned FROM users WHERE user_id = ?", (target_id,))
        user = c.fetchone()
        conn.close()
        if user:
            text = f"👤 <b>ПОЛЬЗОВАТЕЛЬ</b>\n\n🆔 {user[0]}\n📱 @{user[1] or '-'}\n💰 {user[2]}₽\n🚫 {'Заблокирован' if user[3] else 'Активен'}"
            markup = types.InlineKeyboardMarkup(row_width=2)
            if user[3]:
                markup.add(types.InlineKeyboardButton("✅ Разбанить", callback_data=f"unban_{user[0]}"))
            else:
                markup.add(types.InlineKeyboardButton("🚫 Забанить", callback_data=f"ban_{user[0]}"))
            markup.add(types.InlineKeyboardButton("💰 Пополнить", callback_data=f"add_balance_{user[0]}"))
            markup.add(types.InlineKeyboardButton("◀️ Назад", callback_data="admin_users"))
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    
    elif data.startswith("ban_"):
        target_id = int(data.split("_")[1])
        msg = bot.send_message(call.message.chat.id, "📝 Причина бана (или '-'):")
        bot.register_next_step_handler(msg, lambda m: process_ban_reason(m, target_id, call))
    
    elif data.startswith("add_balance_"):
        target_id = int(data.split("_")[2])
        msg = bot.send_message(call.message.chat.id, f"💰 Введите сумму для {target_id}:")
        bot.register_next_step_handler(msg, lambda m: add_balance(m, target_id, call))
    
    elif data == "admin_banned":
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT user_id, username, balance, ban_reason FROM users WHERE banned = 1")
        banned = c.fetchall()
        conn.close()
        if not banned:
            bot.edit_message_text("🚫 Нет заблокированных", call.message.chat.id, call.message.message_id)
            return
        text = "🚫 <b>ЗАБЛОКИРОВАННЫЕ</b>\n\n"
        markup = types.InlineKeyboardMarkup(row_width=1)
        for u in banned:
            text += f"🆔 {u[0]} | {u[1] or '-'} | {u[2]}₽\n"
            if u[3]:
                text += f"   Причина: {u[3]}\n"
            markup.add(types.InlineKeyboardButton(f"✅ Разблокировать {u[0]}", callback_data=f"unban_{u[0]}"))
        markup.add(types.InlineKeyboardButton("◀️ Назад", callback_data="admin_back"))
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    
    elif data == "admin_photos":
        bot.edit_message_text("🖼️ <b>Управление фото</b>\n\nОтправьте фото для:\n• Приветствия — /set_welcome\n• Профиля — /set_profile\n• Благодарности — /set_thanks", 
                              call.message.chat.id, call.message.message_id, parse_mode="HTML")
    
    elif data == "admin_buttons":
        text = "🔘 <b>Управление кнопками меню</b>\n\n"
        if config.get("custom_buttons"):
            text += "Текущие кнопки:\n"
            for btn in config["custom_buttons"]:
                text += f"• {btn['text']}\n"
        else:
            text += "Нет дополнительных кнопок\n\n"
        text += "\n➕ Добавить: /add_button [текст]\n🗑️ Удалить: /del_button [номер]"
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML")
    
    elif data == "admin_broadcast":
        msg = bot.send_message(call.message.chat.id, "📢 Введите текст рассылки:")
        bot.register_next_step_handler(msg, broadcast)
    
    elif data == "admin_check_balance":
        msg = bot.send_message(call.message.chat.id, "💰 Введите ID пользователя:")
        bot.register_next_step_handler(msg, check_balance)
    
    elif data == "admin_force_update":
        sent = force_update_all_users()
        bot.answer_callback_query(call.id, f"✅ Обновление отправлено {sent} пользователям")
        bot.edit_message_text(f"✅ Обновление отправлено {sent} пользователям", call.message.chat.id, call.message.message_id, reply_markup=admin_menu())

def process_ban_reason(message, target_id, call):
    reason = message.text.strip()
    if reason == "-":
        reason = "Нарушение правил"
    msg = bot.send_message(message.chat.id, "⏰ Срок бана в днях (0 = навсегда):")
    bot.register_next_step_handler(msg, lambda m: process_ban_days(m, target_id, reason, call))

def process_ban_days(message, target_id, reason, call):
    try:
        days = int(message.text.strip())
    except:
        days = 0
    ban_user(target_id, reason, days)
    bot.send_message(message.chat.id, f"✅ Пользователь {target_id} заблокирован\nПричина: {reason}\nСрок: {'навсегда' if days == 0 else f'{days} дн.'}", reply_markup=admin_menu())
    bot.edit_message_text(f"✅ Заблокирован", call.message.chat.id, call.message.message_id)

def add_balance(message, target_id, call):
    try:
        amount = int(message.text.strip())
        if amount <= 0:
            raise ValueError
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, target_id))
        conn.commit()
        c.execute("SELECT balance FROM users WHERE user_id = ?", (target_id,))
        new_balance = c.fetchone()[0]
        conn.close()
        bot.send_message(target_id, f"💰 Баланс пополнен на {amount}₽!\n💰 Новый баланс: {new_balance}₽")
        bot.send_message(message.chat.id, f"✅ Пополнено {amount}₽", reply_markup=admin_menu())
        bot.edit_message_text(f"✅ Пополнено", call.message.chat.id, call.message.message_id)
    except:
        bot.send_message(message.chat.id, "❌ Неверная сумма", reply_markup=admin_menu())

def check_balance(message):
    try:
        user_id = int(message.text.strip())
        conn = sqlite3.connect('shop.db')
        c = conn.cursor()
        c.execute("SELECT balance, username FROM users WHERE user_id = ?", (user_id,))
        user = c.fetchone()
        conn.close()
        if user:
            bot.send_message(message.chat.id, f"💰 <b>Баланс</b>\n\n🆔 {user_id}\n👤 @{user[1] or '-'}\n💰 {user[0]}₽", parse_mode="HTML")
        else:
            bot.send_message(message.chat.id, "❌ Пользователь не найден")
    except:
        bot.send_message(message.chat.id, "❌ Введите ID")
    bot.send_message(message.chat.id, "👑 Админ-панель", reply_markup=admin_menu())

def update_requisites(message):
    try:
        card, bank = message.text.split("|")
        config["card_number"] = card.strip()
        config["card_bank"] = bank.strip()
        save_config(config)
        bot.send_message(message.chat.id, "✅ Реквизиты обновлены!", reply_markup=admin_menu())
    except:
        bot.send_message(message.chat.id, "❌ Формат: номер|банк", reply_markup=admin_menu())

def broadcast(message):
    text = message.text
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM users")
    users = c.fetchall()
    conn.close()
    sent = 0
    for u in users:
        try:
            bot.send_message(u[0], text, parse_mode="HTML")
            sent += 1
        except:
            pass
        time.sleep(0.05)
    bot.send_message(message.chat.id, f"✅ Рассылка отправлена {sent} пользователям", reply_markup=admin_menu())

def force_update_all_users():
    conn = sqlite3.connect('shop.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM users")
    users = c.fetchall()
    conn.close()
    config["version"] += 1
    save_config(config)
    sent = 0
    for u in users:
        try:
            bot.send_message(u[0], "🔄 <b>Меню обновлено!</b>", parse_mode="HTML", reply_markup=main_menu())
            sent += 1
        except:
            pass
        time.sleep(0.05)
    return sent

# ========== ЗАПУСК ==========
if __name__ == "__main__":
    print("🛡️ Бот запущен")
    print(f"✅ Пароль: {ADMIN_PASSWORD}")
    print(f"✅ Web App: {WEB_APP_URL}")
    try:
        bot.remove_webhook()
    except:
        pass
    bot.infinity_polling(timeout=60, long_polling_timeout=60)
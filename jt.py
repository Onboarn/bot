import asyncio
import sqlite3
import tempfile
import os
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
    BufferedInputFile
)

BOT_TOKEN = "8041492926:AAEyq59FqJFN7ivEesY4qP6NAarnYyzzAfo"
ADMIN_CHAT_ID = 5291575309  # ID админ-чата для логов
ADMIN_IDS = [5291575309]  # ID администраторов (ваш ID)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)


# Состояния
class UserStates(StatesGroup):
    waiting_for_phone = State()


class AdminStates(StatesGroup):
    waiting_for_reply = State()
    waiting_for_broadcast = State()
    waiting_for_user_search = State()
    waiting_for_ban = State()


# База данных
def init_db():
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()

    # Таблица пользователей
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (user_id INTEGER PRIMARY KEY,
                  phone_number TEXT,
                  username TEXT,
                  first_name TEXT,
                  last_name TEXT,
                  is_banned BOOLEAN DEFAULT 0,
                  ban_reason TEXT,
                  messages_count INTEGER DEFAULT 0,
                  last_message_date DATETIME,
                  registered_at DATETIME DEFAULT CURRENT_TIMESTAMP)''')

    # Таблица сообщений для статистики
    c.execute('''CREATE TABLE IF NOT EXISTS messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  user_id INTEGER,
                  message_type TEXT,
                  message_text TEXT,
                  timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')

    conn.commit()
    conn.close()


init_db()


# Функции базы данных
def save_user(user_id, username="", first_name="", last_name="", phone_number=None):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()

    c.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    if not c.fetchone():
        c.execute('''INSERT INTO users 
                    (user_id, phone_number, username, first_name, last_name, registered_at)
                    VALUES (?, ?, ?, ?, ?, ?)''',
                  (user_id, phone_number, username, first_name, last_name, datetime.now()))
    else:
        if phone_number:
            c.execute('''UPDATE users SET 
                        phone_number = ?,
                        username = ?,
                        first_name = ?,
                        last_name = ?
                        WHERE user_id = ?''',
                      (phone_number, username, first_name, last_name, user_id))
        else:
            c.execute('''UPDATE users SET 
                        username = ?,
                        first_name = ?,
                        last_name = ?
                        WHERE user_id = ?''',
                      (username, first_name, last_name, user_id))

    conn.commit()
    conn.close()


def save_message(user_id, message_type, message_text=""):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()

    c.execute('''INSERT INTO messages (user_id, message_type, message_text)
                 VALUES (?, ?, ?)''',
              (user_id, message_type, message_text))

    c.execute('''UPDATE users 
                 SET messages_count = messages_count + 1,
                     last_message_date = ?
                 WHERE user_id = ?''',
              (datetime.now(), user_id))

    conn.commit()
    conn.close()


def get_user_info(user_id):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    result = c.fetchone()
    conn.close()
    return result


def get_all_users():
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute(
        'SELECT user_id, first_name, last_name, phone_number, messages_count, is_banned FROM users ORDER BY registered_at DESC')
    result = c.fetchall()
    conn.close()
    return result


def get_statistics():
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()

    c.execute('SELECT COUNT(*) FROM users')
    total_users = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM users WHERE is_banned = 1')
    banned_users = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM users WHERE phone_number IS NOT NULL')
    users_with_phone = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM messages')
    total_messages = c.fetchone()[0]

    yesterday = datetime.now() - timedelta(days=1)
    c.execute('SELECT COUNT(*) FROM users WHERE registered_at > ?', (yesterday,))
    new_users_24h = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM messages WHERE timestamp > ?', (yesterday,))
    messages_24h = c.fetchone()[0]

    conn.close()

    return {
        'total_users': total_users,
        'banned_users': banned_users,
        'users_with_phone': users_with_phone,
        'total_messages': total_messages,
        'new_users_24h': new_users_24h,
        'messages_24h': messages_24h
    }


def ban_user(user_id, reason=""):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('UPDATE users SET is_banned = 1, ban_reason = ? WHERE user_id = ?', (reason, user_id))
    conn.commit()
    conn.close()


def unban_user(user_id):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('UPDATE users SET is_banned = 0, ban_reason = NULL WHERE user_id = ?', (user_id,))
    conn.commit()
    conn.close()


def is_user_banned(user_id):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('SELECT is_banned FROM users WHERE user_id = ?', (user_id,))
    result = c.fetchone()
    conn.close()
    return result and result[0] == 1


# ==================== ФУНКЦИИ ПЕРЕСЫЛКИ ====================

async def forward_user_message_to_admin(message: types.Message):
    """Пересылает сообщение ОТ пользователя админу"""
    try:
        user = message.from_user

        save_user(user.id, user.username, user.first_name, user.last_name)

        message_type = message.content_type
        message_text = message.text or message.caption or ""
        save_message(user.id, message_type, message_text)

        user_info = get_user_info(user.id)
        phone = user_info[1] if user_info else None

        admin_message = (
            f"👤 *Сообщение ОТ пользователя*\n\n"
            f"👤 Имя: {user.first_name} {user.last_name or ''}\n"
            f"🆔 ID: {user.id}\n"
            f"📱 Номер: {phone or 'не указан'}\n"
            f"👤 Username: @{user.username if user.username else 'нет'}\n"
            f"💬 Тип: {message.content_type}"
        )

        if message.text:
            admin_message += f"\n📝 Текст: {message.text}"
        elif message.caption:
            admin_message += f"\n📝 Подпись: {message.caption}"

        reply_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="💬 Ответить", callback_data=f"admin_write_{user.id}"),
                 InlineKeyboardButton(text="👁️ Профиль", callback_data=f"admin_profile_{user.id}")]
            ]
        )

        if message.content_type == "text":
            await bot.send_message(ADMIN_CHAT_ID, admin_message,
                                   reply_markup=reply_keyboard, parse_mode="Markdown")
        elif message.content_type == "photo":
            await bot.send_photo(
                ADMIN_CHAT_ID,
                message.photo[-1].file_id,
                caption=admin_message[:1024],
                reply_markup=reply_keyboard
            )
        elif message.content_type == "document":
            await bot.send_document(
                ADMIN_CHAT_ID,
                message.document.file_id,
                caption=admin_message[:1024],
                reply_markup=reply_keyboard
            )
        elif message.content_type == "contact":
            contact_info = (
                f"👤 *Получен контакт от пользователя*\n\n"
                f"👤 Имя: {user.first_name} {user.last_name or ''}\n"
                f"🆔 ID: {user.id}\n"
                f"📱 Номер контакта: {message.contact.phone_number}\n"
                f"👤 Имя в контакте: {message.contact.first_name}"
            )
            await bot.send_message(ADMIN_CHAT_ID, contact_info,
                                   reply_markup=reply_keyboard, parse_mode="Markdown")

    except Exception as e:
        print(f"⚠️ Ошибка пересылки от пользователя: {e}")


async def forward_bot_message_to_admin(original_user_id: int, bot_message: types.Message):
    """Пересылает сообщение ОТ бота админу"""
    try:
        user_info = get_user_info(original_user_id)

        if not user_info:
            return

        user_id, phone, username, first_name, last_name, *_ = user_info

        admin_message = (
            f"🤖 *Сообщение ОТ бота пользователю*\n\n"
            f"👤 Пользователь: {first_name} {last_name or ''}\n"
            f"🆔 ID: {user_id}\n"
            f"📱 Номер: {phone or 'не указан'}\n"
            f"💬 Тип: {bot_message.content_type}"
        )

        if bot_message.text:
            admin_message += f"\n📝 Текст бота: {bot_message.text}"
        elif bot_message.caption:
            admin_message += f"\n📝 Подпись бота: {bot_message.caption}"

        reply_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="💬 Ответить", callback_data=f"admin_write_{user_id}"),
                 InlineKeyboardButton(text="👁️ Профиль", callback_data=f"admin_profile_{user_id}")]
            ]
        )

        if bot_message.content_type == "text":
            await bot.send_message(ADMIN_CHAT_ID, admin_message,
                                   reply_markup=reply_keyboard, parse_mode="Markdown")
        elif bot_message.content_type == "photo":
            await bot.send_photo(
                ADMIN_CHAT_ID,
                bot_message.photo[-1].file_id,
                caption=admin_message[:1024],
                reply_markup=reply_keyboard
            )
        elif bot_message.content_type == "document":
            await bot.send_document(
                ADMIN_CHAT_ID,
                bot_message.document.file_id,
                caption=admin_message[:1024],
                reply_markup=reply_keyboard
            )

    except Exception as e:
        print(f"⚠️ Ошибка пересылки от бота: {e}")


# ==================== АДМИН ПАНЕЛЬ ====================

def get_admin_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats"),
                InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users")
            ],
            [
                InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast"),
                InlineKeyboardButton(text="🔍 Поиск", callback_data="admin_search")
            ],
            [
                InlineKeyboardButton(text="🚫 Забаненные", callback_data="admin_banned_list"),
                InlineKeyboardButton(text="📝 Логи действий", callback_data="admin_action_logs")
            ],
            [
                InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_refresh"),
                InlineKeyboardButton(text="❌ Выход", callback_data="admin_exit")
            ]
        ]
    )


def get_user_actions_keyboard(user_id):
    user_info = get_user_info(user_id)
    is_banned = user_info[5] if user_info else False

    keyboard_buttons = [
        [
            InlineKeyboardButton(text="💬 Написать", callback_data=f"admin_write_{user_id}"),
            InlineKeyboardButton(text="👁️ Профиль", callback_data=f"admin_profile_{user_id}")
        ]
    ]

    if is_banned:
        keyboard_buttons.append([
            InlineKeyboardButton(text="✅ Разбанить", callback_data=f"admin_unban_{user_id}"),
            InlineKeyboardButton(text="📊 Статистика", callback_data=f"admin_user_stats_{user_id}")
        ])
    else:
        keyboard_buttons.append([
            InlineKeyboardButton(text="🚫 Забанить", callback_data=f"admin_ban_{user_id}"),
            InlineKeyboardButton(text="📊 Статистика", callback_data=f"admin_user_stats_{user_id}")
        ])

    keyboard_buttons.append([
        InlineKeyboardButton(text="🔙 К списку", callback_data="admin_users")
    ])

    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)


# Команда /admin - вход в админ-панель
@dp.message(Command("admin"))
async def admin_panel(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("❌ Доступ запрещен")
        return

    admin_text = (
        "👑 *Админ-панель*\n\n"
        "Выберите действие:"
    )

    await message.answer(admin_text, reply_markup=get_admin_keyboard(), parse_mode="Markdown")


# Обработчик кнопки "Статистика"
@dp.callback_query(F.data == "admin_stats")
async def show_statistics(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    stats = get_statistics()

    stats_text = (
        "📊 *Статистика бота*\n\n"
        f"👥 Всего пользователей: *{stats['total_users']}*\n"
        f"🚫 Забанено: *{stats['banned_users']}*\n"
        f"📱 С номерами: *{stats['users_with_phone']}*\n"
        f"💬 Всего сообщений: *{stats['total_messages']}*\n\n"
        f"📈 *За последние 24 часа:*\n"
        f"🆕 Новых пользователей: *{stats['new_users_24h']}*\n"
        f"💬 Сообщений: *{stats['messages_24h']}*"
    )

    await callback.message.edit_text(stats_text, reply_markup=get_admin_keyboard(), parse_mode="Markdown")
    await callback.answer()


# Обработчик кнопки "Пользователи"
@dp.callback_query(F.data == "admin_users")
async def show_users_list(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    users = get_all_users()[:15]

    if not users:
        await callback.message.edit_text(
            "📭 *Пользователей нет*",
            reply_markup=get_admin_keyboard(),
            parse_mode="Markdown"
        )
        await callback.answer()
        return

    users_text = "👥 *Последние 15 пользователей:*\n\n"

    for i, user in enumerate(users, 1):
        user_id, first_name, last_name, phone, messages, banned = user
        status = "🚫" if banned else "✅"
        users_text += f"{i}. {status} {first_name} {last_name or ''}\n"
        users_text += f"   🆔: {user_id} | 📱: {phone or 'нет'} | 💬: {messages}\n\n"

    users_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🚫 Забаненные", callback_data="admin_banned_list"),
                InlineKeyboardButton(text="🔍 Быстрый поиск", callback_data="admin_quick_search")
            ],
            [
                InlineKeyboardButton(text="📊 Экспорт", callback_data="admin_export_users"),
                InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_users")
            ],
            [
                InlineKeyboardButton(text="🔙 Назад", callback_data="admin_back")
            ]
        ]
    )

    await callback.message.edit_text(users_text, reply_markup=users_keyboard, parse_mode="Markdown")
    await callback.answer()


# Обработчик кнопки "Рассылка"
@dp.callback_query(F.data == "admin_broadcast")
async def start_broadcast(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    await state.set_state(AdminStates.waiting_for_broadcast)

    await callback.message.edit_text(
        "📢 *Создание рассылки*\n\n"
        "Отправьте сообщение для рассылки всем пользователям.\n"
        "Можно отправлять текст, фото, видео и другие типы сообщений.\n\n"
        "❌ Для отмены отправьте /cancel",
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик сообщения для рассылки
@dp.message(AdminStates.waiting_for_broadcast)
async def process_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Рассылка отменена", reply_markup=get_admin_keyboard())
        return

    users = get_all_users()
    active_users = [u for u in users if not u[5]]

    await message.answer(f"🔄 Начинаю рассылку для {len(active_users)} пользователей...")

    success = 0
    failed = 0

    for user in active_users:
        user_id = user[0]
        try:
            await message.send_copy(user_id)
            success += 1
        except:
            failed += 1

        await asyncio.sleep(0.05)

    await message.answer(
        f"✅ Рассылка завершена!\n\n"
        f"✅ Успешно: {success}\n"
        f"❌ Не удалось: {failed}",
        reply_markup=get_admin_keyboard()
    )

    await bot.send_message(
        ADMIN_CHAT_ID,
        f"📢 Админ {message.from_user.id} выполнил рассылку\n"
        f"✅ Успешно: {success}\n"
        f"❌ Не удалось: {failed}"
    )

    await state.clear()


# Обработчик кнопки "Поиск"
@dp.callback_query(F.data == "admin_search")
async def search_users(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    await state.set_state(AdminStates.waiting_for_user_search)

    await callback.message.edit_text(
        "🔍 *Поиск пользователей*\n\n"
        "Отправьте ID, имя, фамилию или номер телефона для поиска.\n"
        "❌ Для отмены отправьте /cancel",
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик сообщения для поиска
@dp.message(AdminStates.waiting_for_user_search)
async def process_search(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Поиск отменен", reply_markup=get_admin_keyboard())
        return

    search_query = message.text.lower()
    users = get_all_users()

    found_users = []
    for user in users:
        user_id, first_name, last_name, phone, messages, banned = user

        if (search_query in str(user_id) or
                search_query in (first_name or "").lower() or
                search_query in (last_name or "").lower() or
                (phone and search_query in phone)):
            found_users.append(user)

    if not found_users:
        await message.answer("❌ Пользователи не найдены", reply_markup=get_admin_keyboard())
        await state.clear()
        return

    result_text = f"🔍 *Найдено пользователей: {len(found_users)}*\n\n"

    for i, user in enumerate(found_users[:10], 1):
        user_id, first_name, last_name, phone, messages, banned = user
        status = "🚫" if banned else "✅"
        result_text += f"{i}. {status} {first_name} {last_name or ''}\n"
        result_text += f"   🆔: {user_id} | 📱: {phone or 'нет'} | 💬: {messages}\n\n"

    if len(found_users) > 10:
        result_text += f"... и еще {len(found_users) - 10} пользователей"

    await message.answer(result_text, reply_markup=get_admin_keyboard(), parse_mode="Markdown")
    await state.clear()


# Обработчик кнопки "Забаненные"
@dp.callback_query(F.data == "admin_banned_list")
async def show_banned_users(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('''SELECT user_id, first_name, last_name, phone_number, ban_reason, registered_at 
                 FROM users WHERE is_banned = 1 ORDER BY registered_at DESC''')
    banned_users = c.fetchall()
    conn.close()

    if not banned_users:
        await callback.message.edit_text(
            "🚫 *Список забаненных пользователей пуст*",
            reply_markup=get_admin_keyboard(),
            parse_mode="Markdown"
        )
        await callback.answer()
        return

    banned_text = "🚫 *Забаненные пользователи:*\n\n"

    for i, user in enumerate(banned_users[:15], 1):
        user_id, first_name, last_name, phone, ban_reason, registered = user
        banned_text += f"{i}. {first_name} {last_name or ''}\n"
        banned_text += f"   🆔: {user_id} | 📱: {phone or 'нет'}\n"
        banned_text += f"   📅 Зарегистрирован: {registered}\n"
        banned_text += f"   📝 Причина: {ban_reason or 'не указана'}\n\n"

    if len(banned_users) > 15:
        banned_text += f"... и еще {len(banned_users) - 15} пользователей"

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Разбанить всех", callback_data="admin_unban_all"),
                InlineKeyboardButton(text="🔙 Назад", callback_data="admin_back")
            ]
        ]
    )

    await callback.message.edit_text(banned_text, reply_markup=keyboard, parse_mode="Markdown")
    await callback.answer()


# Обработчик кнопки "Разбанить всех"
@dp.callback_query(F.data == "admin_unban_all")
async def unban_all_users(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('SELECT user_id FROM users WHERE is_banned = 1')
    banned_users = c.fetchall()

    count = 0
    for user in banned_users:
        user_id = user[0]
        c.execute('UPDATE users SET is_banned = 0, ban_reason = NULL WHERE user_id = ?', (user_id,))
        count += 1

        try:
            await bot.send_message(
                user_id,
                "✅ *Ваш аккаунт разблокирован*\n\n"
                "Теперь вы снова можете пользоваться ботом.",
                parse_mode="Markdown"
            )
        except:
            pass

    conn.commit()
    conn.close()

    await callback.answer(f"✅ Разбанено {count} пользователей")
    await show_banned_users(callback)


# Обработчик кнопки "Логи действий"
@dp.callback_query(F.data == "admin_action_logs")
async def show_action_logs(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    logs_text = (
        "📝 *Логи действий*\n\n"
        "Здесь будут отображаться последние действия администраторов:\n\n"
        "1. 📤 Отправка сообщений пользователям\n"
        "2. 🚫 Блокировки/разблокировки\n"
        "3. 📢 Рассылки\n"
        "4. ⚙️ Изменения настроек\n\n"
        "*Для просмотра детальных логов проверьте админ-чат бота.*"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад", callback_data="admin_back")]
        ]
    )

    await callback.message.edit_text(logs_text, reply_markup=keyboard, parse_mode="Markdown")
    await callback.answer()


# Обработчик кнопки "Выход"
@dp.callback_query(F.data == "admin_exit")
async def exit_admin_panel(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    await callback.message.edit_text(
        "👋 *Админ-панель закрыта*\n\n"
        "Для входа снова используйте команду /admin",
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик кнопки "Обновить"
@dp.callback_query(F.data == "admin_refresh")
async def refresh_admin_panel(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    await admin_panel(callback.message)
    await callback.answer("🔄 Обновлено")


# Обработчик кнопки "Назад"
@dp.callback_query(F.data == "admin_back")
async def back_to_admin_panel(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    admin_text = (
        "👑 *Админ-панель*\n\n"
        "Выберите действие:"
    )

    await callback.message.edit_text(admin_text, reply_markup=get_admin_keyboard(), parse_mode="Markdown")
    await callback.answer()


# Обработчик кнопки "Быстрый поиск"
@dp.callback_query(F.data == "admin_quick_search")
async def quick_search_users(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    await state.set_state(AdminStates.waiting_for_user_search)

    await callback.message.edit_text(
        "🔍 *Быстрый поиск пользователей*\n\n"
        "Отправьте ID, имя, фамилию или номер телефона для поиска.\n"
        "❌ Для отмены отправьте /cancel",
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик кнопки "Экспорт"
@dp.callback_query(F.data == "admin_export_users")
async def export_users(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    users = get_all_users()

    if not users:
        await callback.answer("📭 Нет пользователей для экспорта")
        return

    export_text = "Список пользователей бота\n"
    export_text += f"Экспорт от: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
    export_text += "=" * 50 + "\n\n"

    for user in users:
        user_id, first_name, last_name, phone, messages, banned = user
        status = "Забанен" if banned else "Активен"
        export_text += f"Имя: {first_name} {last_name or ''}\n"
        export_text += f"ID: {user_id}\n"
        export_text += f"Телефон: {phone or 'не указан'}\n"
        export_text += f"Сообщений: {messages}\n"
        export_text += f"Статус: {status}\n"
        export_text += "-" * 30 + "\n"

    filename = f"users_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"

    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False, encoding='utf-8') as f:
        f.write(export_text)
        temp_path = f.name

    try:
        with open(temp_path, 'rb') as file:
            await bot.send_document(
                callback.from_user.id,
                BufferedInputFile(file.read(), filename=filename),
                caption=f"📁 Экспорт пользователей ({len(users)} записей)"
            )
        await callback.answer("✅ Экспорт отправлен вам в личные сообщения")
    except Exception as e:
        await callback.answer(f"❌ Ошибка экспорта: {e}")
    finally:
        os.unlink(temp_path)


# Обработчик кнопки "Профиль пользователя"
@dp.callback_query(F.data.startswith("admin_profile_"))
async def show_user_profile(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    user_id = int(callback.data.split("_")[2])
    user_info = get_user_info(user_id)

    if not user_info:
        await callback.answer("❌ Пользователь не найден")
        return

    try:
        user_chat = await bot.get_chat(user_id)
        telegram_info = f"👤 Username: @{user_chat.username}" if user_chat.username else ""
    except:
        telegram_info = ""

    profile_text = (
        f"📋 *Профиль пользователя*\n\n"
        f"👤 Имя: {user_info[3]} {user_info[4] or ''}\n"
        f"🆔 ID: {user_info[0]}\n"
        f"{telegram_info}\n"
        f"📱 Номер: {user_info[1] or 'не указан'}\n"
        f"💬 Сообщений: {user_info[7]}\n"
        f"📅 Регистрация: {user_info[9]}\n"
        f"📅 Последнее сообщение: {user_info[8] or 'никогда'}\n"
        f"🚫 Статус: {'Забанен' if user_info[5] else 'Активен'}\n"
        f"📝 Причина бана: {user_info[6] or 'нет'}"
    )

    await callback.message.edit_text(
        profile_text,
        reply_markup=get_user_actions_keyboard(user_id),
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик кнопки "Статистика пользователя"
@dp.callback_query(F.data.startswith("admin_user_stats_"))
async def show_user_statistics(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    user_id = int(callback.data.split("_")[3])

    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()

    c.execute('''SELECT message_type, COUNT(*) FROM messages 
                 WHERE user_id = ? GROUP BY message_type''', (user_id,))
    message_types = c.fetchall()

    c.execute('''SELECT DATE(timestamp), COUNT(*) FROM messages 
                 WHERE user_id = ? AND timestamp > datetime('now', '-7 days')
                 GROUP BY DATE(timestamp) ORDER BY DATE(timestamp) DESC''', (user_id,))
    last_week_activity = c.fetchall()

    conn.close()

    user_info = get_user_info(user_id)

    stats_text = (
        f"📊 *Статистика пользователя*\n\n"
        f"👤 Имя: {user_info[3]} {user_info[4] or ''}\n"
        f"🆔 ID: {user_id}\n"
        f"📱 Номер: {user_info[1] or 'не указан'}\n"
        f"💬 Всего сообщений: {user_info[7]}\n\n"
        f"📈 *Типы сообщений:*\n"
    )

    for msg_type, count in message_types:
        stats_text += f"   {msg_type}: {count}\n"

    stats_text += f"\n📅 *Активность за последние 7 дней:*\n"
    for date_str, count in last_week_activity:
        stats_text += f"   {date_str}: {count} сообщений\n"

    if not last_week_activity:
        stats_text += "   Нет активности\n"

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад к профилю", callback_data=f"admin_profile_{user_id}")]
        ]
    )

    await callback.message.edit_text(stats_text, reply_markup=keyboard, parse_mode="Markdown")
    await callback.answer()


# Обработчик кнопки "Написать пользователю"
@dp.callback_query(F.data.startswith("admin_write_"))
async def write_to_user(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    user_id = int(callback.data.split("_")[2])
    await state.update_data(target_user_id=user_id)
    await state.set_state(AdminStates.waiting_for_reply)

    await callback.message.edit_text(
        f"💬 *Отправка сообщения пользователю*\n\n"
        f"Получатель: ID {user_id}\n"
        f"Отправьте сообщение для пользователя.\n"
        f"❌ Для отмены отправьте /cancel",
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик сообщения админа для пользователя
@dp.message(AdminStates.waiting_for_reply)
async def send_admin_message(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    data = await state.get_data()
    target_user_id = data.get('target_user_id')

    if not target_user_id:
        await message.answer("❌ Ошибка: не найден пользователь")
        await state.clear()
        return

    try:
        admin_message = (
            f"💬 *Сообщение от администратора*\n\n"
            f"{message.text if message.text else ''}"
        )

        if message.text:
            sent_message = await bot.send_message(target_user_id, admin_message, parse_mode="Markdown")
        elif message.photo:
            sent_message = await bot.send_photo(target_user_id, message.photo[-1].file_id,
                                                caption=admin_message if message.caption else None,
                                                parse_mode="Markdown")
        elif message.document:
            sent_message = await bot.send_document(target_user_id, message.document.file_id,
                                                   caption=admin_message if message.caption else None,
                                                   parse_mode="Markdown")

        await forward_bot_message_to_admin(target_user_id, sent_message)

        await message.answer(f"✅ Сообщение отправлено пользователю ID: {target_user_id}")

    except Exception as e:
        await message.answer(f"❌ Ошибка отправки: {e}")

    await state.clear()


# Обработчик кнопки "Забанить пользователя"
@dp.callback_query(F.data.startswith("admin_ban_"))
async def ban_user_action(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    user_id = int(callback.data.split("_")[2])
    await state.update_data(ban_user_id=user_id)
    await state.set_state(AdminStates.waiting_for_ban)

    await callback.message.edit_text(
        f"🚫 *Блокировка пользователя*\n\n"
        f"Пользователь: ID {user_id}\n"
        f"Отправьте причину бана.\n"
        f"❌ Для отмены отправьте /cancel",
        parse_mode="Markdown"
    )
    await callback.answer()


# Обработчик сообщения с причиной бана
@dp.message(AdminStates.waiting_for_ban)
async def process_ban(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Блокировка отменена")
        return

    data = await state.get_data()
    user_id = data.get('ban_user_id')

    if not user_id:
        await message.answer("❌ Ошибка: не найден пользователь")
        await state.clear()
        return

    ban_user(user_id, message.text)

    try:
        ban_message = await bot.send_message(
            user_id,
            f"🚫 *Ваш аккаунт заблокирован*\n\n"
            f"Причина: {message.text}\n\n"
            f"По вопросам разблокировки обратитесь к администратору.",
            parse_mode="Markdown"
        )

        await forward_bot_message_to_admin(user_id, ban_message)
    except:
        pass

    await message.answer(f"✅ Пользователь ID {user_id} заблокирован")

    await bot.send_message(
        ADMIN_CHAT_ID,
        f"🚫 Админ {message.from_user.id} заблокировал пользователя {user_id}\n"
        f"Причина: {message.text}"
    )

    await state.clear()


# Обработчик кнопки "Разбанить пользователя"
@dp.callback_query(F.data.startswith("admin_unban_"))
async def unban_user_action(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Доступ запрещен")
        return

    user_id = int(callback.data.split("_")[2])
    unban_user(user_id)

    try:
        unban_message = await bot.send_message(
            user_id,
            "✅ *Ваш аккаунт разблокирован*\n\n"
            "Теперь вы снова можете пользоваться ботом.",
            parse_mode="Markdown"
        )

        await forward_bot_message_to_admin(user_id, unban_message)
    except:
        pass

    await callback.answer(f"✅ Пользователь ID {user_id} разблокирован")

    await callback.message.edit_text(
        f"✅ Пользователь ID {user_id} разблокирован",
        reply_markup=get_user_actions_keyboard(user_id)
    )

    await bot.send_message(
        ADMIN_CHAT_ID,
        f"✅ Админ {callback.from_user.id} разблокировал пользователя {user_id}"
    )


# ==================== ПОЛЬЗОВАТЕЛЬСКАЯ ЧАСТЬ ====================

def check_ban(user_id):
    return is_user_banned(user_id)


# Обработчик команды /start для пользователей
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await forward_user_message_to_admin(message)

    if check_ban(message.from_user.id):
        ban_message = await message.answer("🚫 Ваш аккаунт заблокирован.")
        await forward_bot_message_to_admin(message.from_user.id, ban_message)
        return

    user = message.from_user
    user_info = get_user_info(user.id)
    phone = user_info[1] if user_info else None

    greeting = (
        f"Привет, {user.first_name} {user.last_name or ''}!\n"
        f"Ваш ID: {user.id}\n"
    )

    if phone:
        greeting += f"Ваш номер: {phone}"
    else:
        greeting += "\nПожалуйста, поделитесь своим номером телефона."

    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Поздороваться")],
            [KeyboardButton(text="Старт")],
            [KeyboardButton(text="Хелп")],
            [KeyboardButton(text="Номер", request_contact=True)]
        ],
        resize_keyboard=True
    )

    sent_message = await message.answer(greeting, reply_markup=keyboard)

    await forward_bot_message_to_admin(message.from_user.id, sent_message)


# Обработчик кнопки "Поздороваться"
@dp.message(lambda message: message.text == "Поздороваться")
async def greet(message: types.Message):
    await forward_user_message_to_admin(message)

    if check_ban(message.from_user.id):
        ban_message = await message.answer("🚫 Ваш аккаунт заблокирован.")
        await forward_bot_message_to_admin(message.from_user.id, ban_message)
        return

    user = message.from_user
    user_info = get_user_info(user.id)
    phone = user_info[1] if user_info else None

    if phone:
        greeting = (
            f"Привет, {user.first_name} {user.last_name or ''}!\n"
            f"🆔 Ваш ID: {user.id}\n"
            f"📱 Ваш номер: {phone}"
        )
    else:
        greeting = (
            f"Привет, {user.first_name} {user.last_name or ''}!\n"
            f"🆔 Ваш ID: {user.id}\n"
            f"📱 Номер: не указан\n\n"
            f"Нажмите кнопку 'Номер' для добавления телефона"
        )

    sent_message = await message.answer(greeting)
    await forward_bot_message_to_admin(message.from_user.id, sent_message)


# Обработчик кнопки "Старт"
@dp.message(lambda message: message.text == "Старт")
async def start(message: types.Message):
    await forward_user_message_to_admin(message)

    if check_ban(message.from_user.id):
        ban_message = await message.answer("🚫 Ваш аккаунт заблокирован.")
        await forward_bot_message_to_admin(message.from_user.id, ban_message)
        return

    user = message.from_user
    user_info = get_user_info(user.id)
    phone = user_info[1] if user_info else None

    if phone:
        greeting = (
            f"Привет, {user.first_name} {user.last_name or ''}!\n"
            f"🆔 Ваш ID: {user.id}\n"
            f"📱 Ваш номер: {phone}"
        )
    else:
        greeting = (
            f"Привет, {user.first_name} {user.last_name or ''}!\n"
            f"🆔 Ваш ID: {user.id}\n\n"
            f"Пожалуйста, поделитесь номером телефона."
        )

    sent_message = await message.answer(greeting)
    await forward_bot_message_to_admin(message.from_user.id, sent_message)


# Обработчик кнопки "Хелп"
@dp.message(lambda message: message.text == "Хелп")
async def help_command(message: types.Message):
    await forward_user_message_to_admin(message)

    if check_ban(message.from_user.id):
        ban_message = await message.answer("🚫 Ваш аккаунт заблокирован.")
        await forward_bot_message_to_admin(message.from_user.id, ban_message)
        return

    help_text = (
        "🤖 Что умеет этот бот:\n\n"
        "• Поздороваться - выводит приветствие с вашими данными и номером\n"
        "• Старт - показывает стартовое сообщение\n"
        "• Хелп - показывает это сообщение\n"
        "• Номер - добавляет/обновляет ваш номер телефона"
    )

    sent_message = await message.answer(help_text)
    await forward_bot_message_to_admin(message.from_user.id, sent_message)


# Обработчик кнопки "Номер" или получения контакта
@dp.message(lambda message: message.text == "Номер" or message.contact)
async def request_phone_number(message: types.Message, state: FSMContext):
    await forward_user_message_to_admin(message)

    if check_ban(message.from_user.id):
        ban_message = await message.answer("🚫 Ваш аккаунт заблокирован.")
        await forward_bot_message_to_admin(message.from_user.id, ban_message)
        return

    user = message.from_user

    if message.contact:
        phone_number = message.contact.phone_number
        save_user(
            user.id,
            user.username,
            user.first_name,
            user.last_name,
            phone_number
        )

        response = (
            f"✅ Номер успешно сохранен!\n\n"
            f"👤 Имя: {user.first_name} {user.last_name or ''}\n"
            f"🆔 ID: {user.id}\n"
            f"📱 Номер: {phone_number}\n\n"
            f"Теперь при нажатии 'Поздороваться' будет показан ваш номер!"
        )

        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Поздороваться")],
                [KeyboardButton(text="Старт")],
                [KeyboardButton(text="Хелп")],
                [KeyboardButton(text="Номер", request_contact=True)]
            ],
            resize_keyboard=True
        )

        sent_message = await message.answer(response, reply_markup=keyboard)
        await forward_bot_message_to_admin(user.id, sent_message)
        await state.clear()

    else:
        response = await message.answer(
            "📱 Для сохранения номера телефона, пожалуйста:\n\n"
            "1. Нажмите кнопку 'Номер' ниже\n"
            "2. Разрешите доступ к контакту\n"
            "3. Ваш номер будет автоматически сохранен\n\n"
            "После этого вы сможете видеть свой номер при приветствии!",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="Номер", request_contact=True)]],
                resize_keyboard=True
            )
        )
        await forward_bot_message_to_admin(user.id, response)


# Обработчик всех остальных сообщений
@dp.message()
async def handle_all_messages(message: types.Message):
    await forward_user_message_to_admin(message)

    if check_ban(message.from_user.id):
        ban_message = await message.answer("🚫 Ваш аккаунт заблокирован.")
        await forward_bot_message_to_admin(message.from_user.id, ban_message)
        return

    user = message.from_user
    user_info = get_user_info(user.id)
    phone = user_info[1] if user_info else None

    if phone:
        response = (
            f"Пожалуйста, используйте кнопки меню\n\n"
            f"Ваши данные:\n"
            f"👤 Имя: {user.first_name} {user.last_name or ''}\n"
            f"🆔 ID: {user.id}\n"
            f"📱 Номер: {phone}"
        )
    else:
        response = (
            f"Пожалуйста, используйте кнопки меню\n\n"
            f"👤 Имя: {user.first_name} {user.last_name or ''}\n"
            f"🆔 ID: {user.id}\n"
            f"📱 Номер: не указан"
        )

    sent_message = await message.answer(response)
    await forward_bot_message_to_admin(user.id, sent_message)


# ==================== ЗАПУСК БОТА ====================

async def main():
    print("🤖 Бот запущен...")
    print(f"👑 Администраторы: {ADMIN_IDS}")
    print(f"📨 Логи в чат: {ADMIN_CHAT_ID}")
    print("💾 База данных: bot_data.db")
    print("📊 Админ-панель: команда /admin")
    print("✅ Все сообщения пересылаются админу")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
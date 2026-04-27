import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import aiosqlite
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
)
from aiogram.utils.media_group import MediaGroupBuilder

# ======================
# Settings
# ======================
BOT_TOKEN = "8684380540:AAHioweUvJKpIngUZVRQX9EZlV3rricXf0Q"
ADMIN_ID = 8256340679
DB_NAME = "loveshub.db"
ADMIN_PASSWORD = "123456"
MAX_LOGIN_ATTEMPTS = 5
BLOCK_DURATION = timedelta(hours=12)
USE_CUSTOM_EMOJI = os.getenv("USE_CUSTOM_EMOJI", "1") == "1"

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not set")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ======================
# Telegram custom emoji helpers
# Pack: TgAndroidIcons
# NOTE: These IDs are public references found in the pack catalog for a few common icons.
# ======================
CUSTOM_EMOJI_IDS = {
    "star": "335",
    "money": "444",
    "photos": "230",
    "people": "436",
}


def ce(name: str, fallback: str) -> str:
    if USE_CUSTOM_EMOJI and name in CUSTOM_EMOJI_IDS:
        return f'<tg-emoji emoji-id="{CUSTOM_EMOJI_IDS[name]}"></tg-emoji>'
    return fallback


E = {
    "search": ce("search", "🔍"),
    "profiles": ce("photos", "📋"),
    "support": ce("people", "🆘"),
    "premium": ce("star", "⭐"),
    "shield": "🛡",
    "warning": "⚠️",
    "gear": "⚙️",
    "heart": "💞",
    "like": "👍",
    "dislike": "👎",
    "mail": "📩",
    "gift": ce("money", "💰"),
    "photo": ce("photos", "🖼"),
    "users": ce("people", "👥"),
}

BTN = {
    "search": "🔍",
    "profiles": "📋",
    "support": "🆘",
    "premium": "⭐",
    "gear": "⚙️",
}

# ======================
# Database
# ======================


async def init_db() -> None:
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                gender TEXT,
                age_range TEXT,
                looking_gender TEXT,
                looking_age_range TEXT,
                topic TEXT,
                city TEXT,
                country TEXT DEFAULT 'Россия',
                likes INTEGER DEFAULT 0,
                dislikes INTEGER DEFAULT 0,
                is_chatting INTEGER DEFAULT 0,
                partner_id INTEGER DEFAULT NULL,
                rating_limit INTEGER DEFAULT 0,
                is_premium INTEGER DEFAULT 0
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS banned_users (
                user_id INTEGER PRIMARY KEY,
                banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS active_chats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user1_id INTEGER,
                user2_id INTEGER,
                start_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS profiles (
                profile_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE,
                name TEXT,
                about TEXT,
                photo_ids TEXT,
                gender TEXT,
                age_range TEXT,
                city TEXT,
                likes INTEGER DEFAULT 0,
                dislikes INTEGER DEFAULT 0,
                FOREIGN KEY(user_id) REFERENCES users(user_id)
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS profile_ratings (
                rater_id INTEGER,
                profile_id INTEGER,
                reaction TEXT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(rater_id, profile_id)
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS subscriptions (
                user_id INTEGER PRIMARY KEY,
                expiry_date TIMESTAMP,
                auto_renew INTEGER DEFAULT 0
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS tickets (
                ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                username TEXT,
                reason TEXT,
                description TEXT,
                status TEXT DEFAULT 'open',
                admin_reply TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS admin_attempts (
                user_id INTEGER,
                attempt_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )"""
        )
        await db.execute(
            """CREATE TABLE IF NOT EXISTS matches (
                user_low INTEGER,
                user_high INTEGER,
                user_low_agree INTEGER DEFAULT 0,
                user_high_agree INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(user_low, user_high)
            )"""
        )
        await db.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (ADMIN_ID,))
        await db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('bot_enabled', '1')")
        await db.commit()


async def add_user(user_id: int, username: str) -> None:
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)",
            (user_id, username),
        )
        await db.execute(
            "UPDATE users SET username = ? WHERE user_id = ?",
            (username, user_id),
        )
        await db.commit()


async def get_user(user_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            if row:
                return dict(zip([d[0] for d in cur.description], row))
    return None


async def update_user(user_id: int, **kwargs) -> None:
    if not kwargs:
        return
    cols = ", ".join(f"{k}=?" for k in kwargs)
    vals = list(kwargs.values()) + [user_id]
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(f"UPDATE users SET {cols} WHERE user_id = ?", vals)
        await db.commit()


async def get_all_users() -> list[int]:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM users") as cur:
            rows = await cur.fetchall()
    return [r[0] for r in rows]


async def is_admin(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
        return bool(await cur.fetchone())


async def add_admin(user_id: int) -> None:
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (user_id,))
        await db.commit()


async def remove_admin(user_id: int) -> None:
    if user_id == ADMIN_ID:
        return
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        await db.commit()


async def block_user(user_id: int) -> None:
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR IGNORE INTO banned_users (user_id) VALUES (?)", (user_id,))
        await db.commit()


async def unblock_user(user_id: int) -> None:
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
        await db.commit()


async def is_user_blocked(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT 1 FROM banned_users WHERE user_id = ?", (user_id,))
        return bool(await cur.fetchone())


async def set_subscription(user_id: int, days: int) -> None:
    expiry = datetime.now() + (timedelta(days=3650) if days <= 0 else timedelta(days=days))
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "REPLACE INTO subscriptions (user_id, expiry_date) VALUES (?, ?)",
            (user_id, expiry.isoformat()),
        )
        await db.commit()


async def has_subscription(user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT expiry_date FROM subscriptions WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
    if not row or not row[0]:
        return False
    try:
        return datetime.fromisoformat(row[0]) > datetime.now()
    except ValueError:
        return False


async def get_daily_ratings(user_id: int) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM profile_ratings WHERE rater_id = ? AND DATE(timestamp) = ?",
            (user_id, today),
        )
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def create_ticket(user_id: int, username: Optional[str], reason: str, description: str) -> int:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute(
            "INSERT INTO tickets (user_id, username, reason, description) VALUES (?, ?, ?, ?)",
            (user_id, username or "", reason, description),
        )
        ticket_id = cur.lastrowid
        await db.commit()
    return int(ticket_id)


async def get_ticket(ticket_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,))
        row = await cur.fetchone()
        if row:
            return dict(zip([d[0] for d in cur.description], row))
    return None


async def set_bot_enabled(enabled: bool) -> None:
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE settings SET value = ? WHERE key = 'bot_enabled'",
            ("1" if enabled else "0",),
        )
        await db.commit()


async def is_bot_enabled() -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = 'bot_enabled'")
        row = await cur.fetchone()
    return bool(int(row[0])) if row else True


async def get_profile_by_user(user_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        if row:
            return dict(zip([d[0] for d in cur.description], row))
    return None


# ======================
# Filters
# ======================
class EnabledFilter(BaseFilter):
    async def __call__(self, *args, **kwargs) -> bool:
        return await is_bot_enabled()


class NotBlockedFilter(BaseFilter):
    async def __call__(self, event, *args, **kwargs) -> bool:
        user = getattr(event, "from_user", None)
        if not user:
            return False
        return not await is_user_blocked(user.id)


# ======================
# Keyboards
# ======================
def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=f"{BTN['search']} Найти собеседника")],
            [KeyboardButton(text=f"{BTN['profiles']} Анкеты")],
            [KeyboardButton(text=f"{BTN['support']} Поддержка"), KeyboardButton(text=f"{BTN['premium']} Подписка")],
        ],
        resize_keyboard=True,
    )


def admin_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=f"{BTN['gear']} Панель администратора")]],
        resize_keyboard=True,
    )


def admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Вкл/Выкл бота", callback_data="admin_toggle_bot")],
            [InlineKeyboardButton(text="Выдать подписку", callback_data="admin_give_premium")],
            [InlineKeyboardButton(text="Рассылка", callback_data="admin_broadcast")],
            [InlineKeyboardButton(text="Блок/разблок", callback_data="admin_ban_manage")],
            [InlineKeyboardButton(text="Управление админами", callback_data="admin_manage_admins")],
            [InlineKeyboardButton(text="Статистика", callback_data="admin_stats")],
            [InlineKeyboardButton(text="Очистить базу", callback_data="admin_clear_db")],
        ]
    )


def digit_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=str(i), callback_data=f"digit_{i}") for i in range(1, 4)],
        [InlineKeyboardButton(text=str(i), callback_data=f"digit_{i}") for i in range(4, 7)],
        [InlineKeyboardButton(text=str(i), callback_data=f"digit_{i}") for i in range(7, 10)],
        [InlineKeyboardButton(text="0", callback_data="digit_0")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def support_reasons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Не работает поиск", callback_data="reason_поиск")],
            [InlineKeyboardButton(text="Проблема с анкетой", callback_data="reason_анкета")],
            [InlineKeyboardButton(text="Оплата/Подписка", callback_data="reason_оплата")],
            [InlineKeyboardButton(text="Блокировка/Жалоба", callback_data="reason_блокировка")],
            [InlineKeyboardButton(text="Другое", callback_data="reason_другое")],
        ]
    )


def gender_choice() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Мужской", callback_data="gender_male")],
            [InlineKeyboardButton(text="Женский", callback_data="gender_female")],
            [InlineKeyboardButton(text="Другой", callback_data="gender_other")],
        ]
    )


def age_range_choice(prefix: str = "age") -> InlineKeyboardMarkup:
    values = ["18-21", "22-25", "26-30", "31-40", "40+"]
    rows = [[InlineKeyboardButton(text=v, callback_data=f"{prefix}_{v}")] for v in values]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def looking_gender_choice() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Любой", callback_data="looking_gender_any")],
            [InlineKeyboardButton(text="Мужской", callback_data="looking_gender_male")],
            [InlineKeyboardButton(text="Женский", callback_data="looking_gender_female")],
        ]
    )


def looking_age_choice() -> InlineKeyboardMarkup:
    return age_range_choice(prefix="looking_age")


def profile_actions_kb(profile_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=E["like"], callback_data=f"like_profile_{profile_id}"),
                InlineKeyboardButton(text=E["dislike"], callback_data=f"dislike_profile_{profile_id}"),
            ]
        ]
    )


def match_kb(other_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да", callback_data=f"match_yes_{other_id}"),
                InlineKeyboardButton(text="Нет", callback_data=f"match_no_{other_id}"),
            ]
        ]
    )


# ======================
# States
# ======================
class Reg(StatesGroup):
    gender = State()
    age = State()
    looking_gender = State()
    looking_age = State()
    topic = State()
    city = State()


class Support(StatesGroup):
    reason = State()
    description = State()


class AdminLogin(StatesGroup):
    password_input = State()


class AdminReply(StatesGroup):
    waiting = State()


class Broadcast(StatesGroup):
    message = State()
    confirm = State()


class BanManage(StatesGroup):
    action = State()
    user_id = State()


class PremiumGive(StatesGroup):
    identifier = State()
    days = State()


class ProfileCreation(StatesGroup):
    name = State()
    about = State()
    photo = State()


class AdminManage(StatesGroup):
    action = State()
    user_id = State()


class ClearDb(StatesGroup):
    confirm = State()


class MatchDecision(StatesGroup):
    waiting = State()


# ======================
# Helpers
# ======================
def profile_gender_value(gender: str) -> str:
    return {
        "male": "мужской",
        "female": "женский",
        "other": "другой",
    }.get(gender, gender)


async def save_registration(user_id: int, data: dict) -> None:
    await update_user(
        user_id,
        gender=data.get("gender"),
        age_range=data.get("age_range"),
        looking_gender=data.get("looking_gender"),
        looking_age_range=data.get("looking_age_range"),
        topic=data.get("topic"),
        city=data.get("city"),
    )


async def get_match_pair(user_a: int, user_b: int) -> tuple[int, int]:
    return (user_a, user_b) if user_a < user_b else (user_b, user_a)


async def mutual_like_exists(rater_id: int, profile_owner_user_id: int) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute(
            """
            SELECT 1
            FROM profile_ratings pr
            JOIN profiles p ON p.profile_id = pr.profile_id
            WHERE pr.rater_id = ?
              AND p.user_id = ?
              AND pr.reaction = 'like'
            LIMIT 1
            """,
            (profile_owner_user_id, rater_id),
        )
        return bool(await cur.fetchone())


async def send_profile_to_user(target_user_id: int, profile: dict, message: Message | CallbackQuery) -> None:
    photo_ids = (profile.get("photo_ids") or "").split(",")
    photo_ids = [p for p in photo_ids if p]
    if photo_ids:
        builder = MediaGroupBuilder()
        for fid in photo_ids[:10]:
            builder.add_photo(media=fid)
        if isinstance(message, Message):
            await message.answer_media_group(media=builder.build())
        else:
            await message.message.answer_media_group(media=builder.build())
    text = (
        f"👤 <b>{profile['name']}</b>, {profile['age_range']}, {profile['city']}\n"
        f"{profile['about']}\n\n"
        f"{E['like']} {profile['likes']}   {E['dislike']} {profile['dislikes']}"
    )
    reply = profile_actions_kb(profile["profile_id"])
    if isinstance(message, Message):
        await message.answer(text, reply_markup=reply, parse_mode="HTML")
    else:
        await message.message.answer(text, reply_markup=reply, parse_mode="HTML")


# ======================
# Commands / main flow
# ======================
@dp.message(Command("start"), EnabledFilter(), NotBlockedFilter())
async def cmd_start(message: Message, state: FSMContext):
    user_id = message.from_user.id
    await add_user(user_id, message.from_user.username or "unknown")
    user = await get_user(user_id)
    if user and user.get("gender"):
        await message.answer(f"✨ Добро пожаловать в LovesHub!", reply_markup=main_menu())
        return

    await message.answer(
        f"🎉 Привет! Давай настроим профиль. Выбери пол:",
        reply_markup=gender_choice(),
    )
    await state.set_state(Reg.gender)


@dp.callback_query(Reg.gender, F.data.startswith("gender_"))
async def process_gender(callback: CallbackQuery, state: FSMContext):
    gender = callback.data.split("_", 1)[1]
    await state.update_data(gender=gender)
    await callback.message.edit_text("Возрастной диапазон:", reply_markup=age_range_choice())
    await state.set_state(Reg.age)
    await callback.answer()


@dp.callback_query(Reg.age, F.data.startswith("age_"))
async def process_age(callback: CallbackQuery, state: FSMContext):
    age_range = callback.data.split("_", 1)[1]
    await state.update_data(age_range=age_range)
    await callback.message.edit_text("Кого ищешь?", reply_markup=looking_gender_choice())
    await state.set_state(Reg.looking_gender)
    await callback.answer()


@dp.callback_query(Reg.looking_gender, F.data.startswith("looking_gender_"))
async def process_looking_gender(callback: CallbackQuery, state: FSMContext):
    looking_gender = callback.data.split("_", 2)[2]
    await state.update_data(looking_gender=looking_gender)
    await callback.message.edit_text("Какой возраст интересует?", reply_markup=looking_age_choice())
    await state.set_state(Reg.looking_age)
    await callback.answer()


@dp.callback_query(Reg.looking_age, F.data.startswith("looking_age_"))
async def process_looking_age(callback: CallbackQuery, state: FSMContext):
    looking_age_range = callback.data.split("_", 2)[2]
    await state.update_data(looking_age_range=looking_age_range)
    await callback.message.edit_text("Напиши тему общения одним сообщением:")
    await state.set_state(Reg.topic)
    await callback.answer()


@dp.message(Reg.topic)
async def process_topic(message: Message, state: FSMContext):
    await state.update_data(topic=message.text)
    await message.answer("Укажи город:")
    await state.set_state(Reg.city)


@dp.message(Reg.city)
async def process_city(message: Message, state: FSMContext):
    data = await state.get_data()
    data["city"] = message.text.strip()
    await save_registration(message.from_user.id, data)
    await message.answer("✅ Профиль сохранён!", reply_markup=main_menu())
    await state.clear()


@dp.message(F.text == f"{BTN['premium']} Подписка", EnabledFilter(), NotBlockedFilter())
async def show_subscription(message: Message):
    text = (
        f"🌟 <b>LovesHub Premium</b>\n\n"
        f"{E['premium']} Безлимитные оценки анкет\n"
        f"⚡ Быстрая поддержка\n"
        f"👁 Кто меня лайкнул\n"
        f"📈 Приоритет в поиске собеседников\n"
        f"🎭 Скрытие рекламы\n\n"
        f"<b>Цены (Telegram Stars):</b>\n"
        f"1 день — 10⭐\n"
        f"10 дней — 90⭐\n"
        f"30 дней — 150⭐\n"
        f"Навсегда — 215⭐"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="1 день (10⭐)", callback_data="buy_sub_1")],
            [InlineKeyboardButton(text="10 дней (90⭐)", callback_data="buy_sub_10")],
            [InlineKeyboardButton(text="30 дней (150⭐)", callback_data="buy_sub_30")],
            [InlineKeyboardButton(text="Навсегда (215⭐)", callback_data="buy_sub_forever")],
        ]
    )
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@dp.callback_query(F.data.startswith("buy_sub_"))
async def process_buy(callback: CallbackQuery):
    plan = callback.data.split("_", 2)[2]
    prices = {"1": 10, "10": 90, "30": 150, "forever": 215}
    stars = prices.get(plan)
    if not stars:
        await callback.answer("Неизвестный тариф", show_alert=True)
        return

    await bot.send_invoice(
        chat_id=callback.from_user.id,
        title="LovesHub Premium",
        description=f"Подписка на {plan} дн.",
        payload=f"sub_{plan}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="XTR", amount=stars)],
        start_parameter="sub",
    )
    await callback.answer()


@dp.pre_checkout_query()
async def pre_checkout(pre_checkout_query: PreCheckoutQuery):
    await pre_checkout_query.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    plan = payload.split("_", 1)[1]
    days = {"1": 1, "10": 10, "30": 30}.get(plan, 0)
    await set_subscription(message.from_user.id, days)
    await message.answer("✅ Подписка активирована! Спасибо за поддержку.")


@dp.message(F.text == f"{BTN['support']} Поддержка", EnabledFilter(), NotBlockedFilter())
async def support_start(message: Message, state: FSMContext):
    await message.answer("Выберите причину обращения:", reply_markup=support_reasons())
    await state.set_state(Support.reason)


@dp.callback_query(Support.reason, F.data.startswith("reason_"))
async def support_reason(callback: CallbackQuery, state: FSMContext):
    reason = callback.data.split("_", 1)[1]
    await state.update_data(reason=reason)
    await callback.message.edit_text("Опишите проблему подробно:")
    await state.set_state(Support.description)
    await callback.answer()


@dp.message(Support.description, EnabledFilter(), NotBlockedFilter())
async def support_description(message: Message, state: FSMContext):
    data = await state.get_data()
    reason = data.get("reason", "другое")
    desc = message.text
    tid = await create_ticket(message.from_user.id, message.from_user.username, reason, desc)
    admin_msg = (
        f"🎫 <b>Тикет #{tid}</b>\n"
        f"От: {message.from_user.full_name} (ID: {message.from_user.id})\n"
        f"Username: @{message.from_user.username or 'нет'}\n"
        f"Причина: {reason}\n"
        f"Описание: {desc}"
    )
    if await has_subscription(message.from_user.id):
        admin_msg += f"\n{E['premium']} <b>VIP-пользователь</b>"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Принять", callback_data=f"accept_ticket_{tid}")],
            [InlineKeyboardButton(text="Отклонить", callback_data=f"decline_ticket_{tid}")],
        ]
    )
    await bot.send_message(ADMIN_ID, admin_msg, parse_mode="HTML", reply_markup=kb)
    await message.answer(f"✅ Ваше обращение #{tid} принято. Ожидайте ответа.")
    await state.clear()


@dp.callback_query(F.data.startswith("accept_ticket_"))
async def accept_ticket(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    tid = int(callback.data.split("_")[-1])
    await state.update_data(tid=tid, action="accept")
    await state.set_state(AdminReply.waiting)
    await callback.message.answer("Введите ответ для пользователя:")
    await callback.answer()


@dp.callback_query(F.data.startswith("decline_ticket_"))
async def decline_ticket(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    tid = int(callback.data.split("_")[-1])
    await state.update_data(tid=tid, action="decline")
    await state.set_state(AdminReply.waiting)
    await callback.message.answer("Укажите причину отклонения:")
    await callback.answer()


@dp.message(AdminReply.waiting)
async def admin_reply_message(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        return
    data = await state.get_data()
    tid = data.get("tid")
    action = data.get("action")
    ticket = await get_ticket(int(tid)) if tid is not None else None
    if not ticket:
        await message.answer("Тикет не найден.")
        await state.clear()
        return

    reply_text = message.text
    status = "accepted" if action == "accept" else "declined"
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE tickets SET status = ?, admin_reply = ? WHERE ticket_id = ?",
            (status, reply_text, int(tid)),
        )
        await db.commit()

    user_text = f"📩 Ответ по тикету #{tid}:\n{reply_text}"
    try:
        await bot.send_message(ticket["user_id"], user_text)
    except Exception:
        await message.answer("Не удалось отправить ответ пользователю.")
    await message.answer("Ответ отправлен.")
    await state.clear()


@dp.message(F.text == f"{BTN['profiles']} Анкеты", EnabledFilter(), NotBlockedFilter())
async def ankets_menu(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    if not user or not user.get("gender"):
        await message.answer("Сначала заполните профиль через /start.")
        return

    profile = await get_profile_by_user(message.from_user.id)
    if not profile:
        await message.answer("У вас ещё нет анкеты. Напишите ваше имя:")
        await state.set_state(ProfileCreation.name)
        return

    await message.answer(
        "Выберите действие:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Смотреть анкеты", callback_data="view_profiles")],
                [InlineKeyboardButton(text="Редактировать мою", callback_data="edit_profile")],
            ]
        ),
    )


@dp.message(ProfileCreation.name)
async def create_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip())
    await message.answer("Расскажите о себе:")
    await state.set_state(ProfileCreation.about)


@dp.message(ProfileCreation.about)
async def create_about(message: Message, state: FSMContext):
    await state.update_data(about=message.text.strip(), photos=[])
    await message.answer("Отправьте фото (можно несколько). Когда закончите — напишите /done")
    await state.set_state(ProfileCreation.photo)


@dp.message(ProfileCreation.photo, F.photo)
async def add_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = list(data.get("photos", []))
    photos.append(message.photo[-1].file_id)
    await state.update_data(photos=photos)
    await message.answer(f"Фото {len(photos)} добавлено. Отправьте ещё или напишите /done.")


@dp.message(Command("done"), ProfileCreation.photo)
async def finish_profile(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("photos", [])
    if not photos:
        await message.answer("Нужно хотя бы одно фото!")
        return

    user = await get_user(message.from_user.id)
    if not user:
        await message.answer("Сначала нажмите /start.")
        return

    photo_ids = ",".join(photos)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """
            INSERT INTO profiles (user_id, name, about, photo_ids, gender, age_range, city)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                name=excluded.name,
                about=excluded.about,
                photo_ids=excluded.photo_ids,
                gender=excluded.gender,
                age_range=excluded.age_range,
                city=excluded.city
            """,
            (
                message.from_user.id,
                data["name"],
                data["about"],
                photo_ids,
                user.get("gender"),
                user.get("age_range"),
                user.get("city"),
            ),
        )
        await db.commit()

    await message.answer("Анкета создана!", reply_markup=main_menu())
    await state.clear()


@dp.callback_query(F.data == "view_profiles")
async def view_profiles(callback: CallbackQuery):
    user_id = callback.from_user.id
    user = await get_user(user_id)
    if not user:
        await callback.answer("Сначала /start", show_alert=True)
        return

    daily_ratings = await get_daily_ratings(user_id)
    premium = await has_subscription(user_id)
    if not premium and daily_ratings >= 100:
        await callback.answer("Достигнут дневной лимит (100).", show_alert=True)
        return

    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute(
            """
            SELECT p.*
            FROM profiles p
            LEFT JOIN profile_ratings pr
              ON p.profile_id = pr.profile_id AND pr.rater_id = ?
            WHERE pr.rater_id IS NULL
              AND p.user_id != ?
              AND (? = 'any' OR p.gender = ?)
              AND (p.age_range = ? OR ? = '')
              AND (p.city = ? OR ? = '')
            ORDER BY RANDOM()
            LIMIT 1
            """,
            (
                user_id,
                user_id,
                user.get("looking_gender") or "any",
                user.get("looking_gender") or "any",
                user.get("looking_age_range") or "",
                user.get("looking_age_range") or "",
                user.get("city") or "",
                user.get("city") or "",
            ),
        )
        row = await cur.fetchone()
        cols = [d[0] for d in cur.description] if cur.description else []

    if not row:
        await callback.message.edit_text("Анкет больше нет.")
        await callback.answer()
        return

    profile = dict(zip(cols, row))
    await send_profile_to_user(user_id, profile, callback)
    await callback.answer()


@dp.callback_query(F.data.startswith("like_profile_") | F.data.startswith("dislike_profile_"))
async def rate_profile(callback: CallbackQuery):
    user_id = callback.from_user.id
    profile_id = int(callback.data.split("_")[-1])
    reaction = "like" if callback.data.startswith("like_profile_") else "dislike"

    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT user_id FROM profiles WHERE profile_id = ?", (profile_id,))
        row = await cur.fetchone()
        if not row:
            await callback.answer("Анкета не найдена", show_alert=True)
            return
        target_user_id = int(row[0])

        await db.execute(
            "INSERT OR IGNORE INTO profile_ratings (rater_id, profile_id, reaction) VALUES (?,?,?)",
            (user_id, profile_id, reaction),
        )
        if reaction == "like":
            await db.execute("UPDATE profiles SET likes = likes + 1 WHERE profile_id = ?", (profile_id,))
        else:
            await db.execute("UPDATE profiles SET dislikes = dislikes + 1 WHERE profile_id = ?", (profile_id,))
        await db.commit()

    await callback.answer("Оценка учтена")

    if reaction != "like":
        return

    if await mutual_like_exists(user_id, target_user_id):
        await bot.send_message(
            user_id,
            f"{E['heart']} Вы понравились друг другу! Хотите обменяться контактами?",
            reply_markup=match_kb(target_user_id),
        )
        await bot.send_message(
            target_user_id,
            f"{E['heart']} Вы понравились друг другу! Хотите обменяться контактами?",
            reply_markup=match_kb(user_id),
        )


@dp.callback_query(F.data.startswith("match_yes_") | F.data.startswith("match_no_"))
async def handle_match(callback: CallbackQuery):
    action, other_id = callback.data.split("_")[1], int(callback.data.split("_")[2])
    low, high = await get_match_pair(callback.from_user.id, other_id)

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """
            INSERT INTO matches (user_low, user_high, user_low_agree, user_high_agree)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_low, user_high) DO UPDATE SET
                user_low_agree = MAX(user_low_agree, excluded.user_low_agree),
                user_high_agree = MAX(user_high_agree, excluded.user_high_agree)
            """,
            (
                low,
                high,
                1 if (callback.from_user.id == low and action == 'yes') else 0,
                1 if (callback.from_user.id == high and action == 'yes') else 0,
            ),
        )
        await db.commit()

        cur = await db.execute(
            "SELECT user_low_agree, user_high_agree FROM matches WHERE user_low = ? AND user_high = ?",
            (low, high),
        )
        row = await cur.fetchone()

    if action == "no":
        await callback.answer("Вы отказались от обмена.")
        return

    if row and row[0] and row[1]:
        user1 = await get_user(low)
        user2 = await get_user(high)
        if user1 and user2:
            await bot.send_message(low, f"📬 Контакт: @{user2['username'] or 'скрыт'}")
            await bot.send_message(high, f"📬 Контакт: @{user1['username'] or 'скрыт'}")
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("DELETE FROM matches WHERE user_low = ? AND user_high = ?", (low, high))
            await db.commit()
        await callback.answer("Контакты отправлены!")
    else:
        await callback.answer("Ждём ответа партнёра...")


@dp.message(F.text == f"{BTN['gear']} Панель администратора")
async def admin_entry(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        return

    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT MAX(attempt_time) FROM admin_attempts WHERE user_id = ?", (message.from_user.id,))
        last = await cur.fetchone()
    if last and last[0]:
        try:
            last_time = datetime.fromisoformat(last[0])
            if datetime.now() - last_time < BLOCK_DURATION:
                await message.answer("⛔ Доступ временно заблокирован. Повторите позже.")
                return
        except ValueError:
            pass

    await message.answer("Введите пароль (цифры):", reply_markup=digit_keyboard())
    await state.set_state(AdminLogin.password_input)
    await state.update_data(attempts=0, inputted="")


@dp.callback_query(AdminLogin.password_input, F.data.startswith("digit_"))
async def admin_digit(callback: CallbackQuery, state: FSMContext):
    digit = callback.data.split("_", 1)[1]
    data = await state.get_data()
    attempts = int(data.get("attempts", 0))
    inputted = f"{data.get('inputted', '')}{digit}"

    if len(inputted) > 6:
        await callback.answer("Слишком длинный пароль", show_alert=True)
        return

    await state.update_data(inputted=inputted)
    if len(inputted) == 6:
        if inputted == ADMIN_PASSWORD:
            await state.clear()
            await callback.message.edit_text("🔓 Доступ разрешён.")
            await callback.message.answer("Админ-панель:", reply_markup=admin_keyboard())
        else:
            attempts += 1
            await state.update_data(attempts=attempts, inputted="")
            if attempts >= MAX_LOGIN_ATTEMPTS:
                async with aiosqlite.connect(DB_NAME) as db:
                    await db.execute("INSERT INTO admin_attempts (user_id) VALUES (?)", (callback.from_user.id,))
                    await db.commit()
                await callback.message.edit_text("🚫 Превышено число попыток. Панель заблокирована на 12 часов.")
                await state.clear()
            else:
                await callback.message.edit_text(
                    f"❌ Неверный пароль. Осталось попыток: {MAX_LOGIN_ATTEMPTS - attempts}",
                    reply_markup=digit_keyboard(),
                )
    else:
        await callback.message.edit_text(f"Введите пароль: {'*' * len(inputted)}", reply_markup=digit_keyboard())
    await callback.answer()


@dp.callback_query(F.data == "admin_toggle_bot")
async def toggle_bot(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    current = await is_bot_enabled()
    await set_bot_enabled(not current)
    await callback.answer(f"Бот {'отключён' if current else 'включён'}.", show_alert=True)
    await callback.message.answer("Статус изменён.")


@dp.callback_query(F.data == "admin_give_premium")
async def give_premium_prompt(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.message.answer("Введите ID/username пользователя:")
    await state.set_state(PremiumGive.identifier)
    await callback.answer()


@dp.message(PremiumGive.identifier)
async def premium_id(message: Message, state: FSMContext):
    await state.update_data(identifier=message.text.strip())
    await message.answer("На сколько дней? (0 = навсегда)")
    await state.set_state(PremiumGive.days)


@dp.message(PremiumGive.days)
async def premium_days(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        await state.clear()
        return
    data = await state.get_data()
    ident = data.get("identifier", "").lstrip("@")
    try:
        days = int(message.text)
    except ValueError:
        await message.answer("Введите число.")
        return

    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute(
            "SELECT user_id FROM users WHERE username = ? OR user_id = ?",
            (ident, ident),
        )
        row = await cur.fetchone()
    if row:
        uid = int(row[0])
        await set_subscription(uid, days)
        await message.answer(f"Подписка выдана пользователю {uid}.")
    else:
        await message.answer("Пользователь не найден.")
    await state.clear()


@dp.callback_query(F.data == "admin_broadcast")
async def broadcast_start(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.message.answer("Введите сообщение для рассылки:")
    await state.set_state(Broadcast.message)
    await callback.answer()


@dp.message(Broadcast.message)
async def broadcast_message(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        await state.clear()
        return
    await state.update_data(text=message.text)
    await message.answer(
        "Начать рассылку?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Да", callback_data="broadcast_confirm")],
                [InlineKeyboardButton(text="Нет", callback_data="broadcast_cancel")],
            ]
        ),
    )
    await state.set_state(Broadcast.confirm)


@dp.callback_query(Broadcast.confirm, F.data == "broadcast_confirm")
async def broadcast_confirm(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    data = await state.get_data()
    text = data.get("text", "")
    for uid in await get_all_users():
        try:
            await bot.send_message(uid, text)
        except Exception:
            pass
        await asyncio.sleep(0.03)
    await callback.message.answer("Рассылка завершена.")
    await state.clear()
    await callback.answer()


@dp.callback_query(Broadcast.confirm, F.data == "broadcast_cancel")
async def broadcast_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Рассылка отменена.")
    await callback.answer()


@dp.callback_query(F.data == "admin_ban_manage")
async def ban_manage_start(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(BanManage.action)
    await callback.message.answer("Напишите: block / unblock")
    await callback.answer()


@dp.message(BanManage.action)
async def ban_manage_action(message: Message, state: FSMContext):
    if message.text.lower() not in {"block", "unblock"}:
        await message.answer("Напишите block или unblock")
        return
    await state.update_data(action=message.text.lower())
    await message.answer("Введите user_id:")
    await state.set_state(BanManage.user_id)


@dp.message(BanManage.user_id)
async def ban_manage_user_id(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        await state.clear()
        return
    data = await state.get_data()
    action = data.get("action")
    try:
        uid = int(message.text)
    except ValueError:
        await message.answer("Нужен числовой user_id.")
        return
    if action == "block":
        await block_user(uid)
        await message.answer(f"Пользователь {uid} заблокирован.")
    else:
        await unblock_user(uid)
        await message.answer(f"Пользователь {uid} разблокирован.")
    await state.clear()


@dp.callback_query(F.data == "admin_manage_admins")
async def admin_manage_start(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminManage.action)
    await callback.message.answer("Напишите: add / remove")
    await callback.answer()


@dp.message(AdminManage.action)
async def admin_manage_action(message: Message, state: FSMContext):
    if message.text.lower() not in {"add", "remove"}:
        await message.answer("Напишите add или remove")
        return
    await state.update_data(action=message.text.lower())
    await message.answer("Введите user_id:")
    await state.set_state(AdminManage.user_id)


@dp.message(AdminManage.user_id)
async def admin_manage_user_id(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        await state.clear()
        return
    data = await state.get_data()
    action = data.get("action")
    try:
        uid = int(message.text)
    except ValueError:
        await message.answer("Нужен числовой user_id.")
        return
    if action == "add":
        await add_admin(uid)
        await message.answer(f"Админ {uid} добавлен.")
    else:
        await remove_admin(uid)
        await message.answer(f"Админ {uid} удалён.")
    await state.clear()


@dp.callback_query(F.data == "admin_stats")
async def admin_stats(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    async with aiosqlite.connect(DB_NAME) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        users = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM profiles")
        profiles = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM tickets WHERE status = 'open'")
        tickets = (await cur.fetchone())[0]
    await callback.message.answer(
        f"Статистика:\nПользователей: {users}\nАнкет: {profiles}\nОткрытых тикетов: {tickets}"
    )
    await callback.answer()


@dp.callback_query(F.data == "admin_clear_db")
async def clear_db_start(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.message.answer(
        "Введите YES, чтобы очистить данные пользователей, анкет, тикетов, банов, подписок и рейтингов:")
    await state.set_state(ClearDb.confirm)
    await callback.answer()


@dp.message(ClearDb.confirm)
async def clear_db_confirm(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        await state.clear()
        return
    if message.text != "YES":
        await message.answer("Отменено.")
        await state.clear()
        return
    async with aiosqlite.connect(DB_NAME) as db:
        for table in ["users", "profiles", "profile_ratings", "subscriptions", "tickets", "banned_users", "matches"]:
            await db.execute(f"DELETE FROM {table}")
        await db.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (ADMIN_ID,))
        await db.commit()
    await message.answer("База очищена.")
    await state.clear()


# ======================
# Entry point
# ======================
async def main() -> None:
    await init_db()
    webhook_url = os.getenv("WEBHOOK_URL")
    if webhook_url:
        await bot.set_webhook(webhook_url.rstrip("/") + f"/{BOT_TOKEN}")
        from aiohttp import web
        from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

        app = web.Application()
        handler = SimpleRequestHandler(dispatcher=dp, bot=bot)
        handler.register(app, path=f"/{BOT_TOKEN}")
        setup_application(app, dp, bot=bot)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", 8080)
        await site.start()
        logger.info("Webhook enabled")
        await asyncio.Event().wait()
    else:
        logger.info("Polling enabled")
        await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

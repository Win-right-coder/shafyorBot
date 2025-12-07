from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand, ReplyKeyboardMarkup, ReplyKeyboardRemove, KeyboardButton, Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.filters import Command
from dotenv import load_dotenv
import os
import logging
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.client.bot import DefaultBotProperties
from aiogram.enums import ParseMode
import asyncio
from typing import List, Tuple
import re

# Postgres ulanishi
try:
    from postgres.postgres import execute_query, fetch_all, fetch_one
    POSTGRES_AVAILABLE = True
except ImportError:
    POSTGRES_AVAILABLE = False
    # Development uchun mock funksiyalar
    def execute_query(query, params=None):
        print(f"Mock execute: {query} {params}")
        return []
    
    def fetch_all(query, params=None):
        print(f"Mock fetch_all: {query} {params}")
        return []
    
    def fetch_one(query, params=None):
        print(f"Mock fetch_one: {query} {params}")
        return None

load_dotenv()
API_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID")) if os.getenv("ADMIN_ID") else None
DRIVERS_CHANNEL = int(os.getenv("DRIVERS_CHANNEL")) if os.getenv("DRIVERS_CHANNEL") else None
AD_CHANNEL_ID = int(os.getenv("AD_CHANNEL_ID")) if os.getenv("AD_CHANNEL_ID") else None

# Global o'zgaruvchilar
BOT_ON = True
ADD_ON = False
AD_LINK = None
MESSAGE_RETRY_COUNT = 10
DRIVERS_PER_PAGE = 10

dp = Dispatcher()
bot = Bot(token=API_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

# State guruhlari
class DriverOrderStates(StatesGroup):
    choosing_route = State()
    phone_number = State()
    leave_time = State()
    additional_info = State()

class AddDirectionStates(StatesGroup):
    waiting_for_from_direction = State()
    waiting_for_to_direction = State()
    waiting_for_confirmation = State()

class DeleteDirectionStates(StatesGroup):
    waiting_for_direction_selection = State()

class BroadcastStates(StatesGroup):
    waiting_for_broadcast_message = State()

class AdStates(StatesGroup):
    waiting_for_ad_link = State()

class AddDriverStates(StatesGroup):
    waiting_for_driver_info = State()

class DeleteDriverStates(StatesGroup):
    waiting_for_driver_selection = State()

class DriverBookingForm(StatesGroup):
    choosing_route = State()
    phone_number = State()
    people_count = State()
    leave_time = State()
    additional_info = State()

# Helper funksiyalar
async def safe_send_message(chat_id, text, **kwargs):
    """Xabarni xavfsiz yuborish uchun funksiya"""
    for attempt in range(MESSAGE_RETRY_COUNT):
        try:
            return await bot.send_message(chat_id, text, **kwargs)
        except Exception as e:
            if attempt == MESSAGE_RETRY_COUNT - 1:
                logging.error(f"Xabar yuborishda xatolik: {e}")
                raise
            await asyncio.sleep(1)

async def safe_copy_message(chat_id, from_chat_id, message_id, **kwargs):
    """Xabarni xavfsiz nusxalash"""
    for attempt in range(MESSAGE_RETRY_COUNT):
        try:
            return await bot.copy_message(chat_id, from_chat_id, message_id, **kwargs)
        except Exception as e:
            if attempt == MESSAGE_RETRY_COUNT - 1:
                logging.error(f"Xabar nusxalashda xatolik: {e}")
                raise
            await asyncio.sleep(1)

async def create_drivers_keyboard(page: int = 0) -> Tuple[InlineKeyboardMarkup, int]:
    """Haydovchilar uchun inline keyboard yaratish"""
    offset = page * DRIVERS_PER_PAGE
    drivers = fetch_all(
        "SELECT driver_id, full_name FROM drivers ORDER BY driver_id LIMIT %s OFFSET %s",
        (DRIVERS_PER_PAGE + 1, offset)
    )
    
    buttons = []
    for driver in drivers[:DRIVERS_PER_PAGE]:
        driver_id, full_name = driver
        display_name = full_name or f"ID: {driver_id}"
        buttons.append([
            InlineKeyboardButton(
                text=f"👤 {display_name[:20]}",
                callback_data=f"driver_info_{driver_id}"
            ),
            InlineKeyboardButton(
                text="❌ O'chirish",
                callback_data=f"delete_driver_{driver_id}"
            )
        ])
    
    navigation_buttons = []
    if page > 0:
        navigation_buttons.append(
            InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"drivers_page_{page-1}")
        )
    
    if len(drivers) > DRIVERS_PER_PAGE:
        navigation_buttons.append(
            InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"drivers_page_{page+1}")
        )
    
    if navigation_buttons:
        buttons.append(navigation_buttons)
    
    buttons.append([
        InlineKeyboardButton(text="➕ Haydovchi qo'shish", callback_data="add_driver"),
        InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_to_admin")
    ])
    
    total_drivers = fetch_one("SELECT COUNT(*) FROM drivers")[0]
    total_pages = (total_drivers + DRIVERS_PER_PAGE - 1) // DRIVERS_PER_PAGE
    
    return InlineKeyboardMarkup(inline_keyboard=buttons), total_pages

@dp.startup()
async def on_startup():
    """Bot ishga tushganda"""
    try:
        execute_query("""
            CREATE TABLE IF NOT EXISTS directions (
                direction_id SERIAL PRIMARY KEY,
                from_dir VARCHAR(255),
                to_dir VARCHAR(255)
            );
        """)
        execute_query("""
            CREATE TABLE IF NOT EXISTS driver_groups (
                group_id BIGINT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        execute_query("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                full_name VARCHAR(255),
                username VARCHAR(255),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        execute_query("""
            CREATE TABLE IF NOT EXISTS drivers (
                driver_id BIGINT PRIMARY KEY,
                full_name VARCHAR(255),
                username VARCHAR(255),
                phone_number VARCHAR(50),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        logging.basicConfig(level=logging.INFO)
        commands = [
            BotCommand(command="/start", description="Botni boshlash"),
            BotCommand(command="/admin", description="Admin panel"),
        ]
        await bot.set_my_commands(commands)
        logging.info("Bot started successfully")
        
        if ADMIN_ID:
            await safe_send_message(ADMIN_ID, "✅ Bot muvaffaqiyatli ishga tushdi.")
    except Exception as e:
        logging.error(f"Startup xatoligi: {e}")

@dp.message(Command("start"))
async def cmd_start(message: Message):
    """Start komandasi"""
    if not BOT_ON:
        return
    
    if message.chat.type != "private":
        await message.answer("Iltimos, botga shaxsiy xabar yuboring.")
        return
    
    user_id = message.from_user.id
    insert_query = """
        INSERT INTO users (user_id, full_name, username) 
        VALUES (%s, %s, %s) 
        ON CONFLICT (user_id) DO NOTHING;
    """
    execute_query(insert_query, (user_id, message.from_user.full_name, message.from_user.username))
    
    reply_keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🚖 Haydovchi"), KeyboardButton(text="🤵‍♂️ Yo'lovchi")]
        ],
        resize_keyboard=True
    )
    
    await message.answer(
        f"Assalomu alaykum <a href='tg://user?id={user_id}'>{message.from_user.full_name}</a>!\n\n"
        "Xush kelibsiz! Bot orqali ketayotgan manzilingizga haydovchi topishingiz mumkin.\n"
        "Pastdagi tugmalardan foydalaning 👇",
        reply_markup=reply_keyboard
    )

@dp.message(Command("admin"))
async def admin_command(message: Message):
    """Admin panel"""
    if message.from_user.id != ADMIN_ID:
        return
    
    await admin_panel(message)

async def admin_panel(message: Message):
    """Admin panelni ko'rsatish"""
    admin_keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Statistika")],
            [KeyboardButton(text="➕ Yo'nalish qo'shish"), KeyboardButton(text="❌ Yo'nalish o'chirish")],
            [KeyboardButton(text="❌ Botni o'chirish" if BOT_ON else "✅ Botni yoqish")],
            [KeyboardButton(text="✍️ Xabar yuborish")],
            [KeyboardButton(text="💠 Reklama yoqish" if not ADD_ON else "💠 Reklama o'chirish"), KeyboardButton(text="📋 Guruhlar ro'yxati")],
            [KeyboardButton(text="👥 Haydovchilar"), KeyboardButton(text="➕ Guruh qo'shish")],
            [KeyboardButton(text="🔙 Asosiy menyu")]
        ],
        resize_keyboard=True
    )
    await message.answer("👨‍💻 Admin panelga xush kelibsiz:", reply_markup=admin_keyboard)

@dp.message(lambda message: message.text == "🔙 Asosiy menyu")
async def back_to_main(message: Message, state: FSMContext):
    """Asosiy menyuga qaytish"""
    await state.clear()
    await cmd_start(message)

@dp.message(lambda message: message.text == "👥 Haydovchilar")
async def show_drivers(message: Message):
    """Haydovchilarni ko'rsatish"""
    if message.from_user.id != ADMIN_ID:
        return
    
    keyboard, total_pages = await create_drivers_keyboard(0)
    total_drivers = fetch_one("SELECT COUNT(*) FROM drivers")[0]
    
    await message.answer(
        f"👥 Haydovchilar ro'yxati (Jami: {total_drivers}, Sahifa: 1/{max(1, total_pages)}):",
        reply_markup=keyboard
    )

@dp.callback_query(lambda c: c.data.startswith("drivers_page_"))
async def drivers_page_callback(callback: CallbackQuery):
    """Haydovchilar sahifasini o'zgartirish"""
    page = int(callback.data.split("_")[2])
    keyboard, total_pages = await create_drivers_keyboard(page)
    
    total_drivers = fetch_one("SELECT COUNT(*) FROM drivers")[0]
    await callback.message.edit_text(
        f"👥 Haydovchilar ro'yxati (Jami: {total_drivers}, Sahifa: {page+1}/{max(1, total_pages)}):",
        reply_markup=keyboard
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("driver_info_"))
async def driver_info_callback(callback: CallbackQuery):
    """Haydovchi ma'lumotlari"""
    driver_id = int(callback.data.split("_")[2])
    driver = fetch_one("SELECT driver_id, full_name, username, phone_number FROM drivers WHERE driver_id = %s", (driver_id,))
    
    if driver:
        driver_id, full_name, username, phone = driver
        info_text = (
            f"👤 Haydovchi ma'lumotlari:\n\n"
            f"🆔 ID: {driver_id}\n"
            f"📛 Ism: {full_name or 'Nomaʼlum'}\n"
            f"👤 Username: @{username if username else 'yoʻq'}\n"
            f"📞 Telefon: {phone or 'Nomaʼlum'}\n\n"
            f"📍 Profil: <a href='tg://user?id={driver_id}'>Profilga o'tish</a>"
        )
        await callback.answer(info_text, show_alert=True)
    else:
        await callback.answer("Haydovchi topilmadi", show_alert=True)

@dp.callback_query(lambda c: c.data.startswith("delete_driver_"))
async def delete_driver_callback(callback: CallbackQuery):
    """Haydovchini o'chirish"""
    driver_id = int(callback.data.split("_")[2])
    
    # Tasdiqlash tugmalari
    confirm_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Ha", callback_data=f"confirm_delete_{driver_id}"),
                InlineKeyboardButton(text="❌ Yo'q", callback_data="cancel_delete")
            ]
        ]
    )
    
    await callback.message.edit_text(
        f"⚠️ Haydovchini rostdan o'chirmoqchimisiz?",
        reply_markup=confirm_keyboard
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("confirm_delete_"))
async def confirm_delete_driver(callback: CallbackQuery):
    """Haydovchini o'chirishni tasdiqlash"""
    driver_id = int(callback.data.split("_")[2])
    execute_query("DELETE FROM drivers WHERE driver_id = %s", (driver_id,))
    
    # Ortga qaytish
    keyboard, total_pages = await create_drivers_keyboard(0)
    total_drivers = fetch_one("SELECT COUNT(*) FROM drivers")[0]
    
    await callback.message.edit_text(
        f"✅ Haydovchi muvaffaqiyatli o'chirildi!\n\n"
        f"👥 Haydovchilar ro'yxati (Jami: {total_drivers}, Sahifa: 1/{max(1, total_pages)}):",
        reply_markup=keyboard
    )
    await callback.answer("Haydovchi o'chirildi")

@dp.callback_query(lambda c: c.data == "cancel_delete")
async def cancel_delete_driver(callback: CallbackQuery):
    """O'chirishni bekor qilish"""
    keyboard, total_pages = await create_drivers_keyboard(0)
    total_drivers = fetch_one("SELECT COUNT(*) FROM drivers")[0]
    
    await callback.message.edit_text(
        f"👥 Haydovchilar ro'yxati (Jami: {total_drivers}, Sahifa: 1/{max(1, total_pages)}):",
        reply_markup=keyboard
    )
    await callback.answer("Bekor qilindi")

@dp.callback_query(lambda c: c.data == "add_driver")
async def add_driver_callback(callback: CallbackQuery, state: FSMContext):
    """Haydovchi qo'shish"""
    await callback.answer()
    await state.set_state(AddDriverStates.waiting_for_driver_info)
    await callback.message.answer(
        "👤 Haydovchi qo'shish uchun uning:\n"
        "1. Telegram ID sini yuboring\n"
        "2. Yoki username ni (@ bilan)\n"
        "3. Yoki shaxsiy havolasini yuboring\n\n"
        "Misol: 123456789 yoki @username",
        reply_markup=ReplyKeyboardRemove()
    )

@dp.message(AddDriverStates.waiting_for_driver_info)
async def process_driver_info(message: Message, state: FSMContext):
    """Haydovchi ma'lumotlarini qayta ishlash"""
    driver_input = message.text.strip()
    
    try:
        # Telegram ID ni aniqlash
        if driver_input.isdigit():
            driver_id = int(driver_input)
        elif driver_input.startswith('@'):
            # Username orqali
            user_data = await bot.get_chat(driver_input)
            driver_id = user_data.id
        else:
            # URL dan chiqarish
            match = re.search(r't\.me/(\w+)', driver_input)
            if match:
                username = match.group(1)
                user_data = await bot.get_chat(f"@{username}")
                driver_id = user_data.id
            else:
                await message.answer("❌ Noto'g'ri format. Iltimos, ID yoki username yuboring.")
                return
        
        # Foydalanuvchi ma'lumotlarini olish
        try:
            driver_data = await bot.get_chat(driver_id)
        except Exception as e:
            await message.answer(f"❌ Foydalanuvchi topilmadi: {e}")
            return
        
        # Bazaga qo'shish
        execute_query(
            "INSERT INTO drivers (driver_id, full_name, username) VALUES (%s, %s, %s) ON CONFLICT (driver_id) DO NOTHING",
            (driver_id, driver_data.full_name, driver_data.username)
        )
        
        await message.answer(
            f"✅ Haydovchi muvaffaqiyatli qo'shildi!\n\n"
            f"👤 Ism: {driver_data.full_name}\n"
            f"🆔 ID: {driver_id}\n"
            f"📛 Username: @{driver_data.username if driver_data.username else 'yoq'}"
        )
        
    except Exception as e:
        await message.answer(f"❌ Xatolik: {str(e)}")
    
    await state.clear()
    await admin_panel(message)

@dp.callback_query(lambda c: c.data == "back_to_admin")
async def back_to_admin_callback(callback: CallbackQuery):
    """Admin panelga qaytish"""
    await callback.message.delete()
    await admin_panel(callback.message)

@dp.message(lambda message: message.text and "yo'lovchi" in message.text.lower())
async def passenger_menu(message: Message):
    """Yo'lovchi menyusi"""
    if not BOT_ON:
        return
    
    directions = fetch_all("SELECT from_dir, to_dir FROM directions")
    
    if not directions:
        await message.answer("⚠️ Hozircha yo'nalishlar mavjud emas. Iltimos, keyinroq urinib ko'ring.")
        return
    
    keyboard_buttons = [
        [KeyboardButton(text=f"🚕 {direc[0]} ➡️ {direc[1]}")]
        for direc in directions
    ]
    keyboard_buttons.append([KeyboardButton(text="🔙 Orqaga")])
    
    reply_keyboard = ReplyKeyboardMarkup(keyboard=keyboard_buttons, resize_keyboard=True)
    await message.answer("Qayerdan qayerga borasiz?\n\nKerakli yo'nalishni tanlang 👇", reply_markup=reply_keyboard)

@dp.message(lambda message: message.text and "haydovchi" in message.text.lower())
async def driver_menu(message: Message):
    """Haydovchi menyusi"""
    await message.answer(
        "Assalomu alaykum. Hurmatli haydovchi, bizning botimizga qo'shilib ishlamoqchi bo'lsangiz, "
        "quyidagi kontaktlarga murojaat qiling:\n\n"
        "👤 Telegram: @VESTA_4546\n"
        "☎️ Telefon: +998916954546"
    )

# Yo'nalish qo'shish
@dp.message(lambda message: message.text == "➕ Yo'nalish qo'shish")
async def add_direction_start(message: Message, state: FSMContext):
    """Yo'nalish qo'shishni boshlash"""
    if message.from_user.id != ADMIN_ID:
        return
    
    back_keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🔙 Orqaga")]],
        resize_keyboard=True
    )
    await state.set_state(AddDirectionStates.waiting_for_from_direction)
    await message.answer("Yo'lga chiqiladigan manzilni kiriting:", reply_markup=back_keyboard)

@dp.message(AddDirectionStates.waiting_for_from_direction)
async def process_from_direction(message: Message, state: FSMContext):
    """Qayerdan manzilini qayta ishlash"""
    if message.text == "🔙 Orqaga":
        await state.clear()
        await admin_panel(message)
        return
    
    await state.update_data(from_direction=message.text)
    await state.set_state(AddDirectionStates.waiting_for_to_direction)
    await message.answer("Yetib boriladigan manzilni kiriting:")

@dp.message(AddDirectionStates.waiting_for_to_direction)
async def process_to_direction(message: Message, state: FSMContext):
    """Qayerga manzilini qayta ishlash"""
    if message.text == "🔙 Orqaga":
        await state.clear()
        await admin_panel(message)
        return
    
    await state.update_data(to_direction=message.text)
    await state.set_state(AddDirectionStates.waiting_for_confirmation)
    
    user_data = await state.get_data()
    confirmation_keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✅ Tasdiqlash"), KeyboardButton(text="❌ Bekor qilish")]
        ],
        resize_keyboard=True
    )
    
    await message.answer(
        f"Quyidagi yo'nalishni qo'shmoqchimisiz?\n\n"
        f"🚕 {user_data['from_direction']} ➡️ {user_data['to_direction']}",
        reply_markup=confirmation_keyboard
    )

@dp.message(AddDirectionStates.waiting_for_confirmation)
async def confirm_direction(message: Message, state: FSMContext):
    """Yo'nalishni tasdiqlash"""
    if message.text == "✅ Tasdiqlash":
        user_data = await state.get_data()
        execute_query(
            "INSERT INTO directions (from_dir, to_dir) VALUES (%s, %s)",
            (user_data['from_direction'], user_data['to_direction'])
        )
        await message.answer("✅ Yo'nalish muvaffaqiyatli qo'shildi!")
    else:
        await message.answer("❌ Yo'nalish qo'shish bekor qilindi.")
    
    await state.clear()
    await admin_panel(message)

# Yo'nalish o'chirish
@dp.message(lambda message: message.text == "❌ Yo'nalish o'chirish")
async def delete_direction_start(message: Message, state: FSMContext):
    """Yo'nalish o'chirishni boshlash"""
    if message.from_user.id != ADMIN_ID:
        return
    
    directions = fetch_all("SELECT direction_id, from_dir, to_dir FROM directions")
    
    if not directions:
        await message.answer("⚠️ Yo'nalishlar topilmadi.")
        return
    
    keyboard_buttons = [
        [KeyboardButton(text=f"❌ {direc[1]} ➡️ {direc[2]}")]
        for direc in directions
    ]
    keyboard_buttons.append([KeyboardButton(text="🔙 Orqaga")])
    
    directions_keyboard = ReplyKeyboardMarkup(keyboard=keyboard_buttons, resize_keyboard=True)
    await state.set_state(DeleteDirectionStates.waiting_for_direction_selection)
    await message.answer("O'chiriladigan yo'nalishni tanlang:", reply_markup=directions_keyboard)

@dp.message(DeleteDirectionStates.waiting_for_direction_selection)
async def process_direction_deletion(message: Message, state: FSMContext):
    """Yo'nalish o'chirishni qayta ishlash"""
    if message.text == "🔙 Orqaga":
        await state.clear()
        await admin_panel(message)
        return
    
    if message.text.startswith("❌ "):
        direction_text = message.text[3:].strip()
        from_dir, to_dir = direction_text.split(" ➡️ ")
        
        execute_query("DELETE FROM directions WHERE from_dir = %s AND to_dir = %s", (from_dir, to_dir))
        await message.answer(f"✅ Yo'nalish o'chirildi: {from_dir} ➡️ {to_dir}")
    else:
        await message.answer("❌ Noto'g'ri tanlov.")
    
    await state.clear()
    await admin_panel(message)

# Statistika
@dp.message(lambda message: message.text == "📊 Statistika")
async def show_stats(message: Message):
    """Statistikani ko'rsatish"""
    if message.from_user.id != ADMIN_ID:
        return
    
    user_count = fetch_one("SELECT COUNT(*) FROM users")[0]
    driver_count = fetch_one("SELECT COUNT(*) FROM drivers")[0]
    direction_count = fetch_one("SELECT COUNT(*) FROM directions")[0]
    group_count = fetch_one("SELECT COUNT(*) FROM driver_groups")[0]
    
    stats_text = (
        "📊 Bot statistikasi:\n\n"
        f"👤 Foydalanuvchilar: {user_count}\n"
        f"🚖 Haydovchilar: {driver_count}\n"
        f"📍 Yo'nalishlar: {direction_count}\n"
        f"👥 Guruhlar: {group_count}\n"
        f"⚙️ Bot holati: {'✅ Yoqilgan' if BOT_ON else '❌ Ochirilgan'}\n"
        f"📢 Reklama: {'✅ Yoqilgan' if ADD_ON else '❌ Ochirilgan'}"
    )
    
    await message.answer(stats_text)

# Bot holatini o'zgartirish
@dp.message(lambda message: message.text in ["❌ Botni o'chirish", "✅ Botni yoqish"])
async def toggle_bot_status(message: Message):
    """Bot holatini o'zgartirish"""
    if message.from_user.id != ADMIN_ID:
        return
    
    global BOT_ON
    BOT_ON = not BOT_ON
    status = "yoqildi" if BOT_ON else "o'chirildi"
    await message.answer(f"✅ Bot holati muvaffaqiyatli {status}!")
    await admin_panel(message)

# Xabar yuborish
@dp.message(lambda message: message.text == "✍️ Xabar yuborish")
async def broadcast_start(message: Message, state: FSMContext):
    """Xabar yuborishni boshlash"""
    if message.from_user.id != ADMIN_ID:
        return
    
    user_count = fetch_one("SELECT COUNT(*) FROM users")[0]
    if user_count == 0:
        await message.answer("⚠️ Hozircha foydalanuvchilar yo'q.")
        return
    
    await state.set_state(BroadcastStates.waiting_for_broadcast_message)
    back_keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🔙 Orqaga")]],
        resize_keyboard=True
    )
    await message.answer(
        f"📨 Xabar yuborish rejimi\n"
        f"Foydalanuvchilar soni: {user_count}\n\n"
        "Yubormoqchi bo'lgan xabaringizni yuboring:",
        reply_markup=back_keyboard
    )

@dp.message(BroadcastStates.waiting_for_broadcast_message)
async def process_broadcast(message: Message, state: FSMContext):
    """Xabar yuborishni qayta ishlash"""
    if message.text == "🔙 Orqaga":
        await state.clear()
        await admin_panel(message)
        return
    
    users = fetch_all("SELECT user_id FROM users")
    success_count = 0
    fail_count = 0
    
    progress_msg = await message.answer("📤 Xabarlar yuborilmoqda... 0%")
    
    total_users = len(users)
    for idx, user in enumerate(users):
        user_id = user[0]
        try:
            # Asl xabarni nusxalash
            await safe_copy_message(
                chat_id=user_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )
            success_count += 1
        except Exception as e:
            logging.error(f"Foydalanuvchi {user_id} ga xabar yuborishda xatolik: {e}")
            fail_count += 1
        
        # Progress yangilash (har 10% da)
        if idx % max(1, total_users // 10) == 0:
            progress = int((idx + 1) / total_users * 100)
            try:
                await progress_msg.edit_text(f"📤 Xabarlar yuborilmoqda... {progress}%")
            except:
                pass
    
    await progress_msg.delete()
    await message.answer(
        f"✅ Xabar yuborish yakunlandi!\n\n"
        f"✅ Muvaffaqiyatli: {success_count}\n"
        f"❌ Xatolik: {fail_count}"
    )
    
    await state.clear()
    await admin_panel(message)

# Reklama boshqaruvi
@dp.message(lambda message: message.text in ["💠 Reklama yoqish", "💠 Reklama o'chirish"])
async def manage_ads(message: Message, state: FSMContext):
    """Reklamani boshqarish"""
    if message.from_user.id != ADMIN_ID:
        return
    
    global ADD_ON
    if "yoqish" in message.text.lower():
        ADD_ON = True
        await state.set_state(AdStates.waiting_for_ad_link)
        back_keyboard = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="🔙 Orqaga")]],
            resize_keyboard=True
        )
        await message.answer(
            "🔗 Reklama postining linkini yuboring:\n\n"
            "Masalan: https://t.me/channel/123\n"
            "Yoki: https://t.me/c/1234567890/123",
            reply_markup=back_keyboard
        )
    else:
        ADD_ON = False
        await message.answer("✅ Reklama o'chirildi!")
        await admin_panel(message)

@dp.message(AdStates.waiting_for_ad_link)
async def process_ad_link(message: Message, state: FSMContext):
    """Reklama linkini qayta ishlash"""
    if message.text == "🔙 Orqaga":
        await state.clear()
        await admin_panel(message)
        return
    
    global AD_LINK
    AD_LINK = message.text.strip()
    await message.answer(f"✅ Reklama linki saqlandi: {AD_LINK}")
    await state.clear()
    await admin_panel(message)

# Guruh qo'shish
@dp.message(lambda message: message.text == "➕ Guruh qo'shish")
async def add_group(message: Message):
    """Guruh qo'shish"""
    if message.from_user.id != ADMIN_ID:
        return
    
    bot_username = (await bot.get_me()).username
    add_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="➕ Guruhga qo'shish",
                url=f"https://t.me/{bot_username}?startgroup=true"
            )
        ]]
    )
    
    await message.answer(
        "👥 Botni guruhga qo'shish uchun quyidagi tugmani bosing:",
        reply_markup=add_keyboard
    )

# Guruhlar ro'yxati
@dp.message(lambda message: message.text == "📋 Guruhlar ro'yxati")
async def list_groups(message: Message):
    """Guruhlar ro'yxatini ko'rsatish"""
    if message.from_user.id != ADMIN_ID:
        return
    
    groups = fetch_all("SELECT group_id FROM driver_groups")
    
    if not groups:
        await message.answer("⚠️ Hozircha guruhlar yo'q.")
        return
    
    buttons = []
    for group in groups:
        group_id = group[0]
        try:
            chat = await bot.get_chat(group_id)
            title = chat.title
            invite_link = chat.invite_link
            
            button_text = f"👥 {title[:30]}"
            if invite_link:
                buttons.append([InlineKeyboardButton(text=button_text, url=invite_link)])
            else:
                buttons.append([InlineKeyboardButton(text=button_text, callback_data=f"group_{group_id}")])
        except Exception as e:
            logging.error(f"Guruh {group_id} ma'lumotlarini olishda xatolik: {e}")
    
    groups_keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer(f"📋 Guruhlar ro'yxati (Jami: {len(groups)}):", reply_markup=groups_keyboard)

# Guruhda bot holatini kuzatish
@dp.my_chat_member()
async def handle_chat_member_update(my_chat_member):
    """Botning guruhdagi holatini kuzatish"""
    if not ADMIN_ID:
        return
    
    chat = my_chat_member.chat
    old_status = my_chat_member.old_chat_member.status
    new_status = my_chat_member.new_chat_member.status
    
    if chat.type in ["group", "supergroup"]:
        if new_status == "administrator":
            # Bot admin bo'ldi
            execute_query(
                "INSERT INTO driver_groups (group_id) VALUES (%s) ON CONFLICT (group_id) DO NOTHING",
                (chat.id,)
            )
            await bot.send_message(
                ADMIN_ID,
                f"✅ Guruh qo'shildi!\n\n"
                f"📛 Nomi: {chat.title}\n"
                f"🆔 ID: {chat.id}\n"
                f"👤 A'zolar: {chat.member_count if chat.member_count else 'Nomalum'}\n"
                f"📊 Holat: Admin"
            )
        elif new_status in ["left", "kicked"]:
            # Bot guruhdan chiqdi
            execute_query("DELETE FROM driver_groups WHERE group_id = %s", (chat.id,))
            status_text = "chiqib ketdi" if new_status == "left" else "o'chirildi"
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ Bot guruhdan {status_text}!\n\n"
                f"📛 Nomi: {chat.title}\n"
                f"🆔 ID: {chat.id}"
            )
        elif old_status == "administrator" and new_status == "member":
            # Bot adminlikdan olindi
            execute_query("DELETE FROM driver_groups WHERE group_id = %s", (chat.id,))
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ Bot adminlikdan olindi!\n\n"
                f"📛 Nomi: {chat.title}\n"
                f"🆔 ID: {chat.id}\n\n"
                f"❗ Iltimos, botni qayta admin qiling!"
            )

# Guruhdagi xabarlarni qayta ishlash
@dp.message(lambda message: message.chat.type in ["group", "supergroup"])
async def handle_group_message(message: Message):
    """Guruhdagi xabarlarni qayta ishlash"""
    # Faqat haydovchi guruhlarida ishlaymiz
    group_id = message.chat.id
    group_exists = fetch_one("SELECT 1 FROM driver_groups WHERE group_id = %s", (group_id,))
    
    if not group_exists:
        return
    
    # Haydovchi emasligini tekshiramiz
    user_id = message.from_user.id
    is_driver = fetch_one("SELECT 1 FROM drivers WHERE driver_id = %s", (user_id,))
    
    if is_driver:
        return  # Haydovchilarga javob bermaymiz
    
    # Xabarni o'chirish
    try:
        await message.delete()
    except:
        pass
    
    # Reklama yuborish (agar yoqilgan bo'lsa)
    if ADD_ON and AD_LINK:
        try:
            # Linkdan chat_id va message_id ni ajratib olish
            parts = AD_LINK.split('/')
            if len(parts) >= 2:
                message_id = parts[-1]
                chat_identifier = parts[-2]
                
                # Chat identifier ni aniqlash
                try:
                    chat_id = int(chat_identifier)
                except ValueError:
                    chat_id = chat_identifier
                
                # Reklamani yuborish
                await safe_copy_message(
                    chat_id=group_id,
                    from_chat_id=AD_CHANNEL_ID,
                    message_id=int(message_id)
                )
        except Exception as e:
            logging.error(f"Reklama yuborishda xatolik: {e}")
    
    # Buyurtmani haydovchilar kanaliga yuborish
    import random
    from html import escape
    
    # Xabar matnini olish
    if message.text:
        msg_text = escape(message.text)
    elif message.caption:
        msg_text = escape(message.caption)
    else:
        msg_text = "📎 Media fayl"
    
    # Foydalanuvchi havolasi
    user_mention = f'<a href="tg://user?id={user_id}">{escape(message.from_user.full_name)}</a>'
    username = f"@{message.from_user.username}" if message.from_user.username else "—"
    
    # Formatlangan xabar
    formatted_message = (
        "🛎🛎🛎🛎🛎🛎🛎🛎🛎🛎\n\n"
        f"📝 𝗬𝗮𝗻𝗴𝗶 𝗯𝘂𝘆𝘂𝗿𝘁𝗺𝗮:\n\n"
        f"👤 Mijoz: {user_mention}\n"
        f"📛 Username: {username}\n"
        f"🆔 ID: <code>{user_id}</code>\n\n"
        f"📄 Xabar:\n{msg_text}\n\n"
        f"________________________________\n"
        f"♻️ Buyurtma ID: #{random.randint(1000, 9999)}"
    )
    
    # Inline tugmalar
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="👤 Profil", url=f"tg://user?id={user_id}"),
                InlineKeyboardButton(text="✅ Qabul qilindi", callback_data="order_received")
            ]
        ]
    )
    
    # Haydovchilar kanaliga yuborish
    if DRIVERS_CHANNEL:
        try:
            # Asl xabarni nusxalash (agar media bo'lsa)
            if message.photo or message.video or message.document:
                await safe_copy_message(
                    chat_id=DRIVERS_CHANNEL,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=formatted_message,
                    reply_markup=keyboard
                )
            else:
                await safe_send_message(
                    chat_id=DRIVERS_CHANNEL,
                    text=formatted_message,
                    reply_markup=keyboard
                )
        except Exception as e:
            logging.error(f"Kanalga xabar yuborishda xatolik: {e}")
    
    # Guruhga tasdiqlash xabarini yuborish
    await safe_send_message(
        chat_id=group_id,
        text=f"✅ Buyurtma qabul qilindi! Haydovchilar tez orada bog'lanadi."
    )

@dp.callback_query(lambda c: c.data == "order_received")
async def order_received_callback(callback: CallbackQuery):
    """Buyurtmani qabul qilish tugmasi"""
    # Tugma matnini o'zgartirish
    new_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="✅ Qabul qilindi", callback_data="already_received")
        ]]
    )
    
    try:
        await callback.message.edit_reply_markup(reply_markup=new_keyboard)
    except:
        pass
    
    await callback.answer("Buyurtma qabul qilindi!")

# Yo'lovchi buyurtma berish
@dp.message(lambda message: message.text and message.text.startswith("🚕 "))
async def start_booking(message: Message, state: FSMContext):
    """Buyurtma berishni boshlash"""
    if not BOT_ON:
        return
    
    selected_route = message.text[3:].strip()
    await state.update_data(selected_route=selected_route)
    
    cancel_keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🔙 Bekor qilish")]],
        resize_keyboard=True
    )
    
    await message.answer(
        "<b>📞 Telefon raqamingizni kiriting:</b>\n\n"
        "Masalan:\n<code>+998901234567</code>\n"
        "yoki\n<code>901234567</code>",
        reply_markup=cancel_keyboard
    )
    await state.set_state(DriverBookingForm.phone_number)

@dp.message(DriverBookingForm.phone_number)
async def process_phone(message: Message, state: FSMContext):
    """Telefon raqamini qayta ishlash"""
    if message.text == "🔙 Bekor qilish":
        await state.clear()
        await cmd_start(message)
        return
    
    phone = message.text.strip()
    
    # Telefon raqamini tekshirish
    phone_pattern = r'^(\+998|998|8)?(9[0-9]{8}|[0-9]{9})$'
    if not re.match(phone_pattern, phone):
        await message.answer(
            "❌ Noto'g'ri telefon raqami format!\n\n"
            "Iltimos, quyidagi formatlardan birida kiriting:\n"
            "+998901234567\n"
            "998901234567\n"
            "901234567"
        )
        return
    
    # Formatni standartlashtirish
    if phone.startswith('8'):
        phone = '+998' + phone[1:]
    elif phone.startswith('998'):
        phone = '+' + phone
    elif phone.startswith('9') and len(phone) == 9:
        phone = '+998' + phone
    
    await state.update_data(phone=phone)
    
    # Odamlar sonini so'rash
    people_keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="1 kishi"), KeyboardButton(text="2 kishi")],
            [KeyboardButton(text="3 kishi"), KeyboardButton(text="4 kishi")],
            [KeyboardButton(text="🔙 Orqaga"), KeyboardButton(text="🔙 Bekor qilish")]
        ],
        resize_keyboard=True
    )
    
    await message.answer(
        "<b>👥 Necha kuchi yo'lga chiqasiz?</b>\n\n"
        "Quyidagilardan birini tanlang 👇",
        reply_markup=people_keyboard
    )
    await state.set_state(DriverBookingForm.people_count)

@dp.message(DriverBookingForm.people_count)
async def process_people_count(message: Message, state: FSMContext):
    """Odamlar sonini qayta ishlash"""
    if message.text == "🔙 Bekor qilish":
        await state.clear()
        await cmd_start(message)
        return
    elif message.text == "🔙 Orqaga":
        await state.set_state(DriverBookingForm.phone_number)
        cancel_keyboard = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="🔙 Bekor qilish")]],
            resize_keyboard=True
        )
        await message.answer(
            "<b>📞 Telefon raqamingizni qayta kiriting:</b>",
            reply_markup=cancel_keyboard
        )
        return
    
    if "kishi" not in message.text.lower():
        await message.answer("Iltimos, quyidagi variantlardan birini tanlang:")
        return
    
    await state.update_data(people_count=message.text)
    
    # Ketish vaqtini so'rash
    await message.answer(
        "<b>🕒 Qachon yo'lga chiqmoqchisiz?</b>\n\n"
        "Masalan:\n• Hozir\n• 1 soatdan keyin\n• Ertaga ertalab\n• 15:30",
        reply_markup=ReplyKeyboardRemove()
    )
    await state.set_state(DriverBookingForm.leave_time)

@dp.message(DriverBookingForm.leave_time)
async def process_leave_time(message: Message, state: FSMContext):
    """Ketish vaqtini qayta ishlash"""
    if message.text == "🔙 Bekor qilish":
        await state.clear()
        await cmd_start(message)
        return
    
    await state.update_data(leave_time=message.text)
    
    # Qo'shimcha ma'lumotlarni so'rash
    await message.answer(
        "<b>📝 Qo'shimcha ma'lumotlar:</b>\n\n"
        "Agar qo'shimcha ma'lumotlar bo'lsa kiriting,\n"
        "yo'q bo'lsa <code>yo'q</code> deb yozing."
    )
    await state.set_state(DriverBookingForm.additional_info)

@dp.message(DriverBookingForm.additional_info)
async def process_additional_info(message: Message, state: FSMContext):
    """Qo'shimcha ma'lumotlarni qayta ishlash"""
    if message.text == "🔙 Bekor qilish":
        await state.clear()
        await cmd_start(message)
        return
    
    additional_info = message.text if message.text.lower() != "yo'q" else ""
    await state.update_data(additional_info=additional_info)
    
    # Ma'lumotlarni yig'ish
    user_data = await state.get_data()
    
    # Foydalanuvchiga tasdiqlash
    user_confirmation = (
        "✅ <b>Buyurtma muvaffaqiyatli qabul qilindi!</b>\n\n"
        f"🚕 <b>Yo'nalish:</b> {user_data['selected_route']}\n"
        f"📞 <b>Telefon:</b> {user_data['phone']}\n"
        f"👥 <b>Odamlar:</b> {user_data['people_count']}\n"
        f"🕒 <b>Ketish vaqti:</b> {user_data['leave_time']}\n"
    )
    
    if user_data['additional_info']:
        user_confirmation += f"📝 <b>Qo'shimcha:</b> {user_data['additional_info']}\n"
    
    user_confirmation += "\n🎉 Tez orada haydovchilar siz bilan bog'lanadi!"
    
    await message.answer(user_confirmation, reply_markup=ReplyKeyboardRemove())
    
    # Haydovchilar kanaliga yuborish
    if DRIVERS_CHANNEL:
        import random
        order_id = random.randint(1000, 9999)
        
        driver_message = (
            "🛎🛎🛎🛎🛎🛎🛎🛎🛎🛎\n\n"
            f"✅ <b>Yangi buyurtma #{order_id}</b>\n\n"
            f"👤 <b>Mijoz:</b> <a href='tg://user?id={message.from_user.id}'>{message.from_user.full_name}</a>\n"
            f"📛 <b>Username:</b> @{message.from_user.username if message.from_user.username else 'yoq'}\n\n"
            f"📍 <b>Yo'nalish:</b> {user_data['selected_route']}\n"
            f"👥 <b>Odamlar:</b> {user_data['people_count']}\n"
            f"📞 <b>Telefon:</b> <code>{user_data['phone']}</code>\n"
            f"🕒 <b>Ketish vaqti:</b> {user_data['leave_time']}\n"
        )
        
        if user_data['additional_info']:
            driver_message += f"📝 <b>Qo'shimcha:</b> {user_data['additional_info']}\n"
        
        driver_message += f"\n________________________________\n♻️ Buyurtma ID: #{order_id}"
        
        # Inline tugmalar
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(text="👤 Profil", url=f"tg://user?id={message.from_user.id}"),
                InlineKeyboardButton(text="✅ Qabul qilindi", callback_data="order_received")
            ]]
        )
        
        try:
            await safe_send_message(
                chat_id=DRIVERS_CHANNEL,
                text=driver_message,
                reply_markup=keyboard
            )
        except Exception as e:
            logging.error(f"Kanalga buyurtma yuborishda xatolik: {e}")
    
    await state.clear()

# Asosiy funksiya
if __name__ == "__main__":
    try:
        dp.run_polling(bot)
    except Exception as e:
        logging.error(f"Botda xatolik: {e}")
        if ADMIN_ID:
            try:
                asyncio.run(bot.send_message(ADMIN_ID, f"❌ Botda xatolik yuz berdi: {str(e)[:1000]}"))
            except:
                pass
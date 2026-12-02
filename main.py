"""
BuhHelp — Помощник главбуха
Telegram-бот для главных бухгалтеров ТОО на ОУР в Казахстане.
Библиотека: aiogram 3
"""

import asyncio
import os
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from dotenv import load_dotenv

# Загружаем переменные из файла .env (токен бота и т.д.)
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
MANAGER_ID = os.getenv("MANAGER_ID")  # Telegram ID менеджера (можно не указывать)

# Путь к логотипу рядом с main.py (если файла нет — шлём только текст)
LOGO_PATH = Path(__file__).resolve().parent / "logo.jpg"

# ---------- Ставки РК 2026 (зарплата) ----------
OPV_RATE = 0.10   # ОПВ — обязательные пенсионные взносы 10%
OSMS_RATE = 0.02  # ОСМС — обязательное медстрахование 2%
SO_RATE = 0.035   # СО — социальные отчисления 3.5%
SN_RATE = 0.11    # СН — социальный налог 11%
IPN_RATE = 0.10   # ИПН — индивидуальный подоходный налог 10%

# Ставка НДС в Казахстане
NDS_RATE = 0.12  # 12%


# ---------- Состояния FSM (воронка заявки и расчёты) ----------
class LeadForm(StatesGroup):
    """Шаги заявки: имя → ТОО/ИП → НДС → телефон → суть задачи."""
    waiting_name = State()
    waiting_entity = State()
    waiting_nds = State()
    waiting_phone = State()
    waiting_task = State()


class SalaryForm(StatesGroup):
    """Ожидаем оклад для расчёта зарплаты."""
    waiting_salary = State()


class NdsForm(StatesGroup):
    """Ожидаем сумму для расчёта НДС."""
    waiting_amount = State()


# ---------- Клавиатуры (кнопки под сообщениями) ----------
def main_menu_keyboard() -> InlineKeyboardMarkup:
    """Главное меню с четырьмя кнопками."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🧮 Рассчитать зарплату",
                    callback_data="salary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🧾 Рассчитать НДС",
                    callback_data="nds",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📅 Сроки сдачи отчетности",
                    callback_data="deadlines",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📩 Оставить заявку",
                    callback_data="lead",
                )
            ],
        ]
    )


def back_button() -> list[InlineKeyboardButton]:
    """Одна кнопка «Назад» в главное меню (для всех состояний)."""
    return [InlineKeyboardButton(text="⬅️ Назад", callback_data="back")]


def entity_keyboard() -> InlineKeyboardMarkup:
    """Кнопки: ТОО или ИП + Назад."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="ТОО", callback_data="entity_too"),
                InlineKeyboardButton(text="ИП", callback_data="entity_ip"),
            ],
            back_button(),
        ]
    )


def nds_yes_no_keyboard() -> InlineKeyboardMarkup:
    """Кнопки: есть НДС или нет + Назад."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да", callback_data="nds_yes"),
                InlineKeyboardButton(text="Нет", callback_data="nds_no"),
            ],
            back_button(),
        ]
    )


def back_to_menu_keyboard() -> InlineKeyboardMarkup:
    """Только кнопка «⬅️ Назад» в главное меню."""
    return InlineKeyboardMarkup(inline_keyboard=[back_button()])


def contact_keyboard() -> ReplyKeyboardMarkup:
    """Кнопка «Поделиться контактом» (телефон из Telegram)."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text="📱 Поделиться контактом",
                    request_contact=True,
                )
            ]
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


# ---------- Расчёты ----------
def calculate_salary(gross: float) -> dict:
    """
    Считает удержания и налоги работодателя с оклада (брутто).
    Возвращает словарь с суммами.
    """
    opv = gross * OPV_RATE
    osms = gross * OSMS_RATE
    # ИПН обычно считают с (оклад − ОПВ), упрощённо показываем 10% от оклада
    # Здесь: база для ИПН = оклад − ОПВ (часто так считают в учебных примерах)
    ipn_base = gross - opv
    ipn = ipn_base * IPN_RATE

    # Налоги/взносы работодателя
    so = gross * SO_RATE
    sn = gross * SN_RATE

    # На руки сотруднику
    net = gross - opv - osms - ipn

    return {
        "gross": gross,
        "opv": opv,
        "osms": osms,
        "ipn": ipn,
        "so": so,
        "sn": sn,
        "net": net,
        "employer_total": so + sn,
    }


def format_money(amount: float) -> str:
    """Красиво форматирует сумму в тенге."""
    return f"{amount:,.2f}".replace(",", " ")


def save_lead(
    name: str,
    entity: str,
    has_nds: str,
    phone: str,
    task: str,
) -> None:
    """Сохраняет заявку в файл leads.txt."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = (
        f"[{now}] Имя: {name} | Форма: {entity} | "
        f"НДС: {has_nds} | Контакт: {phone} | Задача: {task}\n"
    )
    with open("leads.txt", "a", encoding="utf-8") as file:
        file.write(line)


async def notify_manager(
    bot: Bot,
    name: str,
    phone: str,
    task: str,
) -> None:
    """
    Пишет заявку в консоль и, если есть MANAGER_ID,
    отправляет уведомление менеджеру в Telegram.
    """
    text = (
        f"🔥 Новый лид!\n"
        f"Имя: {name}\n"
        f"Телефон: {phone}\n"
        f"Задача: {task}"
    )
    print("=" * 40)
    print(text)
    print("=" * 40)

    # Если MANAGER_ID нет — не ломаем бота, заявка уже в leads.txt
    if not MANAGER_ID:
        print("MANAGER_ID не задан — уведомление в Telegram не отправлено.")
        return

    try:
        await bot.send_message(chat_id=int(MANAGER_ID.strip()), text=text)
        print(f"Уведомление отправлено менеджеру {MANAGER_ID.strip()}")
    except Exception as error:
        # Ошибка отправки не должна ронять воронку для клиента
        print(f"Не удалось отправить менеджеру: {error}")


# ---------- Обработчики команд и кнопок ----------
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Команда /start — приветствие и главное меню (с логотипом, если есть)."""
    await state.clear()
    text = (
        "👋 Здравствуйте!\n\n"
        "Я <b>BuhHelp</b> — помощник главбуха.\n"
        "Помогаю главным бухгалтерам ТОО на ОУР в Казахстане:\n"
        "считать зарплату, НДС, смотреть сроки отчётности "
        "и оставлять заявку на консультацию.\n\n"
        "Выберите действие:"
    )
    keyboard = main_menu_keyboard()

    # Если в папке есть logo.jpg — отправляем фото с подписью, иначе только текст
    if LOGO_PATH.exists():
        try:
            photo = FSInputFile(LOGO_PATH)
            await message.answer_photo(
                photo=photo,
                caption=text,
                reply_markup=keyboard,
                parse_mode="HTML",
            )
            return
        except Exception as error:
            # Если фото не принялось — не ломаем бота, шлём текст
            print(f"Не удалось отправить логотип: {error}")

    await message.answer(text, reply_markup=keyboard, parse_mode="HTML")


async def show_menu(callback: CallbackQuery, state: FSMContext) -> None:
    """Показать главное меню (кнопка «⬅️ Назад»)."""
    await state.clear()
    # Убираем клавиатуру «Поделиться контактом», если она была открыта
    await callback.message.answer(
        "Возвращаю в меню…",
        reply_markup=ReplyKeyboardRemove(),
    )
    await callback.message.answer(
        "Выберите действие:",
        reply_markup=main_menu_keyboard(),
    )
    await callback.answer()


# ----- Сроки сдачи отчётности -----
async def show_deadlines(callback: CallbackQuery, state: FSMContext) -> None:
    """Показать сроки сдачи форм."""
    await state.clear()
    text = (
        "📅 <b>Сроки сдачи отчётности</b>\n\n"
        "<b>200 форма</b> — до 15.02, 15.05, 15.08, 15.11\n"
        "<b>300 форма</b> — до 15.02, 15.05, 15.08, 15.11\n"
        "<b>910 форма</b> — до 15.02, 15.05, 15.08, 15.11\n\n"
        "Сроки указаны ориентировочно для квартальной сдачи."
    )
    await callback.message.answer(
        text,
        reply_markup=back_to_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


# ----- Расчёт зарплаты -----
async def start_salary(callback: CallbackQuery, state: FSMContext) -> None:
    """Начало расчёта зарплаты — просим оклад."""
    await state.set_state(SalaryForm.waiting_salary)
    await callback.message.answer(
        "🧮 Введите оклад сотрудника (брутто) в тенге.\n"
        "Например: 500000",
        reply_markup=back_to_menu_keyboard(),
    )
    await callback.answer()


async def process_salary(message: Message, state: FSMContext) -> None:
    """Получили оклад — считаем и показываем результат."""
    if not message.text:
        await message.answer(
            "Пожалуйста, введите число текстом.\nНапример: 500000",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        gross = float(raw)
        if gross <= 0:
            raise ValueError
    except ValueError:
        await message.answer(
            "Пожалуйста, введите число больше нуля.\n"
            "Например: 500000",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    result = calculate_salary(gross)
    text = (
        f"🧮 <b>Расчёт зарплаты</b> (ставки РК 2026)\n\n"
        f"Оклад (брутто): <b>{format_money(result['gross'])} ₸</b>\n\n"
        f"<b>Удержания с сотрудника:</b>\n"
        f"• ОПВ 10%: {format_money(result['opv'])} ₸\n"
        f"• ОСМС 2%: {format_money(result['osms'])} ₸\n"
        f"• ИПН 10%: {format_money(result['ipn'])} ₸\n\n"
        f"<b>На руки:</b> {format_money(result['net'])} ₸\n\n"
        f"<b>Нагрузки работодателя:</b>\n"
        f"• СО 3.5%: {format_money(result['so'])} ₸\n"
        f"• СН 11%: {format_money(result['sn'])} ₸\n"
        f"• Итого работодатель: {format_money(result['employer_total'])} ₸\n\n"
        f"<i>Расчёт упрощённый, для ориентира. "
        f"Точные цифры зависят от вычетов и льгот.</i>"
    )
    await state.clear()
    await message.answer(
        text,
        reply_markup=back_to_menu_keyboard(),
        parse_mode="HTML",
    )


# ----- Расчёт НДС -----
async def start_nds(callback: CallbackQuery, state: FSMContext) -> None:
    """Начало расчёта НДС — просим сумму без НДС."""
    await state.set_state(NdsForm.waiting_amount)
    await callback.message.answer(
        "🧾 Введите сумму <b>без НДС</b> в тенге.\n"
        "Например: 100000\n\n"
        "Ставка НДС: 12%.",
        reply_markup=back_to_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


async def process_nds(message: Message, state: FSMContext) -> None:
    """Получили сумму — считаем НДС 12%."""
    if not message.text:
        await message.answer(
            "Пожалуйста, введите число текстом.\nНапример: 100000",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await message.answer(
            "Пожалуйста, введите число больше нуля.\n"
            "Например: 100000",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    nds = amount * NDS_RATE
    total = amount + nds
    text = (
        f"🧾 <b>Расчёт НДС (12%)</b>\n\n"
        f"Сумма без НДС: <b>{format_money(amount)} ₸</b>\n"
        f"НДС 12%: <b>{format_money(nds)} ₸</b>\n"
        f"Итого с НДС: <b>{format_money(total)} ₸</b>"
    )
    await state.clear()
    await message.answer(
        text,
        reply_markup=back_to_menu_keyboard(),
        parse_mode="HTML",
    )


# ----- Воронка заявки (FSM) -----
async def start_lead(callback: CallbackQuery, state: FSMContext) -> None:
    """Шаг 1: спрашиваем имя."""
    await state.set_state(LeadForm.waiting_name)
    await callback.message.answer(
        "📩 Как вас зовут?",
        reply_markup=back_to_menu_keyboard(),
    )
    await callback.answer()


async def lead_name(message: Message, state: FSMContext) -> None:
    """Сохраняем имя → спрашиваем ТОО или ИП."""
    if not message.text:
        await message.answer(
            "Напишите, пожалуйста, имя текстом.",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    name = message.text.strip()
    if len(name) < 2:
        await message.answer(
            "Напишите, пожалуйста, имя (хотя бы 2 буквы).",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    await state.update_data(name=name)
    await state.set_state(LeadForm.waiting_entity)
    await message.answer(
        "У вас ТОО или ИП?",
        reply_markup=entity_keyboard(),
    )


async def lead_entity(callback: CallbackQuery, state: FSMContext) -> None:
    """Сохраняем ТОО/ИП → спрашиваем про НДС."""
    entity = "ТОО" if callback.data == "entity_too" else "ИП"
    await state.update_data(entity=entity)
    await state.set_state(LeadForm.waiting_nds)
    await callback.message.answer(
        "У вас есть НДС?",
        reply_markup=nds_yes_no_keyboard(),
    )
    await callback.answer()


async def lead_nds(callback: CallbackQuery, state: FSMContext) -> None:
    """Сохраняем ответ про НДС → спрашиваем телефон."""
    has_nds = "Да" if callback.data == "nds_yes" else "Нет"
    await state.update_data(has_nds=has_nds)
    await state.set_state(LeadForm.waiting_phone)
    await callback.message.answer(
        "Ваш номер телефона для связи?\n"
        "Нажмите «Поделиться контактом» или напишите номер текстом.\n"
        "Например: +77001234567",
        reply_markup=contact_keyboard(),
    )
    await callback.message.answer(
        "Или вернитесь в меню:",
        reply_markup=back_to_menu_keyboard(),
    )
    await callback.answer()


async def lead_phone(message: Message, state: FSMContext) -> None:
    """Получили телефон (текст или контакт) → спрашиваем суть задачи."""
    phone = ""
    if message.contact and message.contact.phone_number:
        phone = message.contact.phone_number
    elif message.text:
        phone = message.text.strip()

    if len(phone) < 5:
        await message.answer(
            "Поделитесь контактом кнопкой или напишите телефон текстом.",
            reply_markup=contact_keyboard(),
        )
        return

    await state.update_data(phone=phone)
    await state.set_state(LeadForm.waiting_task)
    await message.answer(
        "Кратко опишите суть задачи.\n"
        "Например: нужна помощь с отчётностью / расчёт зарплаты",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(
        "Или вернитесь в меню:",
        reply_markup=back_to_menu_keyboard(),
    )


async def lead_task(message: Message, state: FSMContext) -> None:
    """Последний шаг: сохраняем заявку и уведомляем менеджера."""
    if not message.text:
        await message.answer(
            "Напишите, пожалуйста, суть задачи текстом.",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    task = message.text.strip()
    if len(task) < 2:
        await message.answer(
            "Опишите задачу чуть подробнее (хотя бы 2 символа).",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    data = await state.get_data()
    name = data.get("name", "")
    entity = data.get("entity", "")
    has_nds = data.get("has_nds", "")
    phone = data.get("phone", "")

    # В задачу добавляем ответы ТОО/ИП и НДС — менеджеру так понятнее
    full_task = f"{task} (форма: {entity}, НДС: {has_nds})"

    # Сначала файл — даже если Telegram менеджеру не отправится
    save_lead(name, entity, has_nds, phone, full_task)
    await notify_manager(message.bot, name, phone, full_task)

    await state.clear()
    await message.answer(
        f"Спасибо, {name}! Заявка принята. Менеджер свяжется с вами.",
        reply_markup=back_to_menu_keyboard(),
    )


# ---------- Запуск бота ----------
async def main() -> None:
    """Точка входа: создаём бота и регистрируем обработчики."""
    if not BOT_TOKEN:
        print("Ошибка: не найден BOT_TOKEN. Создайте файл .env по образцу .env.example")
        return

    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()

    # Команды
    dp.message.register(cmd_start, CommandStart())

    # Кнопки меню и «Назад»
    dp.callback_query.register(show_menu, F.data.in_({"menu", "back"}))
    dp.callback_query.register(start_salary, F.data == "salary")
    dp.callback_query.register(start_nds, F.data == "nds")
    dp.callback_query.register(show_deadlines, F.data == "deadlines")
    dp.callback_query.register(start_lead, F.data == "lead")

    # Заявка: кнопки ТОО/ИП и Да/Нет
    dp.callback_query.register(
        lead_entity,
        LeadForm.waiting_entity,
        F.data.in_({"entity_too", "entity_ip"}),
    )
    dp.callback_query.register(
        lead_nds,
        LeadForm.waiting_nds,
        F.data.in_({"nds_yes", "nds_no"}),
    )

    # Текстовые ответы по состояниям FSM
    dp.message.register(process_salary, SalaryForm.waiting_salary)
    dp.message.register(process_nds, NdsForm.waiting_amount)
    dp.message.register(lead_name, LeadForm.waiting_name)
    # Телефон: текст или кнопка «Поделиться контактом»
    dp.message.register(lead_phone, LeadForm.waiting_phone, F.contact)
    dp.message.register(lead_phone, LeadForm.waiting_phone, F.text)
    dp.message.register(lead_task, LeadForm.waiting_task)

    print("BuhHelp запущен. Нажмите Ctrl+C, чтобы остановить.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

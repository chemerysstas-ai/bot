import asyncio
import csv
import io
import logging
import os
import re
from datetime import date
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from dotenv import load_dotenv

import database as db

load_dotenv()
logging.basicConfig(level=logging.INFO)

CATEGORIES = [
    ("uzi", "🩺 УЗД та скринінги"),
    ("tests", "🧪 Аналізи"),
    ("doctors", "👩‍⚕️ Лікарі та консультації"),
    ("meds", "💊 Вітаміни та ліки"),
    ("clinic", "🏥 Пологи / Клініка"),
    ("baby", "👶 Речі для малюка"),
    ("other", "📝 Інше"),
]

CATEGORY_LABELS = dict(CATEGORIES)

CATEGORY_KEYWORDS = {
    "uzi": ["узд", "узі", "скрин", "скрін", "доплер", "ктг"],
    "tests": ["аналіз", "кров", "сеч", "тест", "глюкоз", "ніпт", "nipt", "лабор"],
    "doctors": ["лікар", "гінекол", "прийом", "консульт", "огляд", "терапевт", "ендокрин"],
    "meds": ["вітам", "ліки", "аптек", "таблет", "магній", "фолі", "заліз", "утрож", "свіч"],
    "clinic": ["полог", "клінік", "палат", "роддом", "пологовий", "контракт"],
    "baby": ["візоч", "коляс", "ліжеч", "одяг", "підгуз", "памперс", "пелюш", "автокрісл", "малюк"],
}

MONTH_NAMES_UK = {
    1: "Січень",
    2: "Лютий",
    3: "Березень",
    4: "Квітень",
    5: "Травень",
    6: "Червень",
    7: "Липень",
    8: "Серпень",
    9: "Вересень",
    10: "Жовтень",
    11: "Листопад",
    12: "Грудень",
}

BTN_ADD = "➕ Додати витрату"
BTN_MONTH = "📅 Витрати за місяць"
BTN_TOTAL = "💰 Загальні витрати"
BTN_RECENT = "📋 Останні записи"
BTN_EXPORT = "📤 Експорт CSV"
BTN_CANCEL = "❌ Скасувати"
BTN_SKIP = "⏭ Пропустити опис"

router = Router()


class AddExpenseFSM(StatesGroup):
    choosing_category = State()
    entering_amount = State()
    entering_description = State()


def format_money(value: float) -> str:
    return f"{value:,.2f} грн".replace(",", " ")


def format_ym(ym: str) -> str:
    year_s, month_s = ym.split("-")
    return f"{MONTH_NAMES_UK.get(int(month_s), month_s)} {year_s}"


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_ADD)],
            [KeyboardButton(text=BTN_MONTH), KeyboardButton(text=BTN_TOTAL)],
            [KeyboardButton(text=BTN_RECENT), KeyboardButton(text=BTN_EXPORT)],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
    )


def description_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_SKIP)],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
    )


def categories_inline_kb(prefix: str = "cat") -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(CATEGORIES), 2):
        row = [
            InlineKeyboardButton(text=label, callback_data=f"{prefix}:{key}")
            for key, label in CATEGORIES[i : i + 2]
        ]
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def quick_entry_kb(expense_id: int) -> InlineKeyboardMarkup:
    cat_rows = []
    for i in range(0, len(CATEGORIES), 2):
        row = [
            InlineKeyboardButton(text=label, callback_data=f"setcat:{expense_id}:{key}")
            for key, label in CATEGORIES[i : i + 2]
        ]
        cat_rows.append(row)
    cat_rows.append(
        [InlineKeyboardButton(text="🗑 Видалити цей запис", callback_data=f"del:{expense_id}")]
    )
    return InlineKeyboardMarkup(inline_keyboard=cat_rows)


def month_nav_kb(year: int, month: int) -> InlineKeyboardMarkup:
    prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"⬅️ {MONTH_NAMES_UK[prev_m]}",
                    callback_data=f"month:{prev_y}:{prev_m}",
                ),
                InlineKeyboardButton(
                    text=f"{MONTH_NAMES_UK[next_m]} ➡️",
                    callback_data=f"month:{next_y}:{next_m}",
                ),
            ]
        ]
    )


def parse_amount(text: str) -> Optional[float]:
    cleaned = text.strip().replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", cleaned):
        return None
    val = float(cleaned)
    return val if val > 0 else None


def detect_category(description: str) -> str:
    lowered = description.lower()
    for key, keywords in CATEGORY_KEYWORDS.items():
        if any(kw in lowered for kw in keywords):
            return key
    return "other"


def render_month_text(user_id: int, year: int, month: int) -> str:
    data = db.get_monthly_summary(user_id, year, month)
    title = f"📅 <b>Витрати за {MONTH_NAMES_UK[month]} {year}</b>"
    if data["count"] == 0:
        return f"{title}\n\nЗа цей місяць витрат ще немає."

    lines = [
        title,
        f"Загалом за місяць: <b>{format_money(data['total'])}</b> ({data['count']} зап.)",
        "",
        "<b>По категоріях:</b>",
    ]
    for row in data["by_category"]:
        label = CATEGORY_LABELS.get(row["category"], row["category"])
        lines.append(f"• {label}: <b>{format_money(row['total'])}</b> ({row['cnt']})")

    lines.append("")
    lines.append("<b>Останні записи місяця:</b>")
    for item in data["items"]:
        label = CATEGORY_LABELS.get(item["category"], item["category"])
        desc = f" — {item['description']}" if item["description"] else ""
        lines.append(f"• {item['expense_date']}: <b>{format_money(item['amount'])}</b> ({label}{desc})")

    return "\n".join(lines)


def render_total_text(user_id: int) -> str:
    data = db.get_total_summary(user_id)
    title = "💰 <b>Загальні витрати по вагітності</b>"
    if data["count"] == 0:
        return f"{title}\n\nПоки що немає жодного запису."

    total = data["total"]
    lines = [
        title,
        f"Всього витрачено: <b>{format_money(total)}</b> ({data['count']} зап.)",
        "",
        "<b>По категоріях:</b>",
    ]
    for row in data["by_category"]:
        label = CATEGORY_LABELS.get(row["category"], row["category"])
        pct = (row["total"] / total * 100) if total > 0 else 0
        lines.append(f"• {label}: <b>{format_money(row['total'])}</b> ({pct:.0f}%)")

    lines.append("")
    lines.append("<b>По місяцях:</b>")
    for row in data["by_month"]:
        lines.append(f"• {format_ym(row['ym'])}: <b>{format_money(row['total'])}</b> ({row['cnt']} зап.)")

    return "\n".join(lines)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Вітаю! Я допоможу вести облік витрат під час вагітності: УЗД, скринінги, аналізи, вітаміни, консультації та покупки.\n\n"
        "<b>Як додавати витрати:</b>\n"
        "1. Натисни <b>«➕ Додати витрату»</b> і обери категорію.\n"
        "2. Або просто напиши суму й опис у чат, наприклад:\n"
        "<code>1450 УЗД 1 скринінг</code>\n\n"
        "У меню нижче можна подивитися статистику за місяць, загальні витрати або експортувати дані в CSV.",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>Доступні команди та дії:</b>\n"
        "• <b>➕ Додати витрату</b> — покрокове додавання з вибором категорії\n"
        "• <b>Швидке введення</b> — надішли повідомлення формату <code>1200 узд</code>\n"
        "• <b>/month</b> або <b>📅 Витрати за місяць</b> — звіт за місяць із перемиканням місяців\n"
        "• <b>/total</b> або <b>💰 Загальні витрати</b> — загальна сума, категорії та динаміка по місяцях\n"
        "• <b>📋 Останні записи</b> — перегляд і видалення останніх витрат\n"
        "• <b>📤 Експорт CSV</b> — вивантаження всіх витрат у файл для Excel/Google Sheets",
        reply_markup=main_menu_kb(),
    )


@router.message(F.text == BTN_CANCEL)
async def cancel_flow(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Дію скасовано.", reply_markup=main_menu_kb())


@router.message(F.text == BTN_ADD)
@router.message(Command("add"))
async def start_add_expense(message: Message, state: FSMContext) -> None:
    await state.set_state(AddExpenseFSM.choosing_category)
    await message.answer(
        "Обери категорію витрати:",
        reply_markup=categories_inline_kb(prefix="addcat"),
    )


@router.callback_query(AddExpenseFSM.choosing_category, F.data.startswith("addcat:"))
async def process_category_choice(callback: CallbackQuery, state: FSMContext) -> None:
    cat_key = callback.data.split(":", 1)[1]
    await state.update_data(category=cat_key)
    await state.set_state(AddExpenseFSM.entering_amount)
    await callback.answer()
    await callback.message.answer(
        f"Категорія: <b>{CATEGORY_LABELS[cat_key]}</b>\n\nВведи суму в грн (наприклад, <code>1500</code> або <code>425.50</code>):",
        reply_markup=cancel_kb(),
    )


@router.message(AddExpenseFSM.entering_amount)
async def process_amount_input(message: Message, state: FSMContext) -> None:
    amount = parse_amount(message.text or "")
    if amount is None:
        await message.answer("Не схоже на коректну суму. Введи число більше 0, наприклад <code>1200</code>:")
        return

    await state.update_data(amount=amount)
    await state.set_state(AddExpenseFSM.entering_description)
    await message.answer(
        f"Сума: <b>{format_money(amount)}</b>\n\nДодай короткий коментар (наприклад, <i>2-й скринінг у клініці</i>) або натисни «Пропустити опис»:",
        reply_markup=description_kb(),
    )


@router.message(AddExpenseFSM.entering_description)
async def process_description_input(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    text = (message.text or "").strip()
    description = "" if text == BTN_SKIP else text

    expense_id = db.add_expense(
        user_id=message.from_user.id,
        amount=data["amount"],
        category=data["category"],
        description=description,
    )
    await state.clear()

    label = CATEGORY_LABELS[data["category"]]
    desc_line = f"\nКоментар: {description}" if description else ""
    await message.answer(
        f"✅ Записано!\n\n"
        f"Категорія: <b>{label}</b>\n"
        f"Сума: <b>{format_money(data['amount'])}</b>"
        f"{desc_line}",
        reply_markup=main_menu_kb(),
    )
    await message.answer(
        f"Запис #{expense_id} збережено на {date.today().isoformat()}.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🗑 Видалити", callback_data=f"del:{expense_id}")]
            ]
        ),
    )


@router.message(F.text == BTN_MONTH)
@router.message(Command("month"))
async def show_current_month(message: Message, state: FSMContext) -> None:
    await state.clear()
    today = date.today()
    text = render_month_text(message.from_user.id, today.year, today.month)
    await message.answer(text, reply_markup=month_nav_kb(today.year, today.month))


@router.callback_query(F.data.startswith("month:"))
async def navigate_month(callback: CallbackQuery) -> None:
    _, year_s, month_s = callback.data.split(":")
    year, month = int(year_s), int(month_s)
    text = render_month_text(callback.from_user.id, year, month)
    await callback.message.edit_text(text, reply_markup=month_nav_kb(year, month))
    await callback.answer()


@router.message(F.text == BTN_TOTAL)
@router.message(Command("total"))
async def show_total(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(render_total_text(message.from_user.id), reply_markup=main_menu_kb())


@router.message(F.text == BTN_RECENT)
@router.message(Command("recent"))
async def show_recent(message: Message, state: FSMContext) -> None:
    await state.clear()
    items = db.get_recent_expenses(message.from_user.id, limit=10)
    if not items:
        await message.answer("Записів поки немає.", reply_markup=main_menu_kb())
        return

    lines = ["📋 <b>Останні 10 витрат</b> (натисни кнопку, щоб видалити):"]
    buttons = []
    for item in items:
        label = CATEGORY_LABELS.get(item["category"], item["category"])
        desc = f" — {item['description']}" if item["description"] else ""
        lines.append(f"• {item['expense_date']} | <b>{format_money(item['amount'])}</b> | {label}{desc}")
        btn_text = f"🗑 {item['expense_date']} • {item['amount']:.0f} грн"
        buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"del:{item['id']}")])

    await message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.message(F.text == BTN_EXPORT)
@router.message(Command("export"))
async def export_csv(message: Message, state: FSMContext) -> None:
    await state.clear()
    rows = db.get_all_expenses(message.from_user.id)
    if not rows:
        await message.answer("Немає даних для експорту.", reply_markup=main_menu_kb())
        return

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Дата", "Категорія", "Сума (грн)", "Опис"])
    for r in rows:
        writer.writerow([
            r["id"],
            r["expense_date"],
            CATEGORY_LABELS.get(r["category"], r["category"]),
            f"{r['amount']:.2f}",
            r["description"],
        ])

    csv_bytes = buf.getvalue().encode("utf-8-sig")
    doc = BufferedInputFile(csv_bytes, filename=f"pregnancy_expenses_{date.today().isoformat()}.csv")
    await message.answer_document(doc, caption=f"Експорт витрат ({len(rows)} зап.)")


@router.callback_query(F.data.startswith("setcat:"))
async def change_quick_category(callback: CallbackQuery) -> None:
    _, exp_id_s, cat_key = callback.data.split(":")
    exp_id = int(exp_id_s)
    updated = db.update_expense_category(exp_id, callback.from_user.id, cat_key)
    if not updated:
        await callback.answer("Запис не знайдено або вже видалено.", show_alert=True)
        return
    label = CATEGORY_LABELS.get(cat_key, cat_key)
    await callback.answer(f"Категорію змінено на {label}")
    await callback.message.edit_text(
        f"✅ Запис #{exp_id} оновлено!\nКатегорія: <b>{label}</b>",
        reply_markup=quick_entry_kb(exp_id),
    )


@router.callback_query(F.data.startswith("del:"))
async def delete_record(callback: CallbackQuery) -> None:
    exp_id = int(callback.data.split(":", 1)[1])
    deleted = db.delete_expense(exp_id, callback.from_user.id)
    if deleted:
        await callback.answer("Запис видалено")
        await callback.message.edit_text(f"🗑 Запис #{exp_id} видалено.")
    else:
        await callback.answer("Запис не знайдено або вже видалено.", show_alert=True)


@router.message()
async def quick_expense_entry(message: Message) -> None:
    text = (message.text or "").strip()
    match = re.match(r"^(\d+(?:[.,]\d{1,2})?)\s*(.*)$", text)
    if not match:
        await message.answer(
            "Щоб швидко додати витрату, напиши суму та опис, наприклад: <code>1500 УЗД 1 скринінг</code>\n"
            "Або скористайся кнопками меню нижче.",
            reply_markup=main_menu_kb(),
        )
        return

    amount = parse_amount(match.group(1))
    if amount is None:
        await message.answer("Сума має бути більшою за 0.", reply_markup=main_menu_kb())
        return

    description = match.group(2).strip()
    cat_key = detect_category(description)
    expense_id = db.add_expense(
        user_id=message.from_user.id,
        amount=amount,
        category=cat_key,
        description=description,
    )

    label = CATEGORY_LABELS[cat_key]
    desc_line = f"\nКоментар: {description}" if description else ""
    await message.answer(
        f"✅ Додано #{expense_id}!\n"
        f"Сума: <b>{format_money(amount)}</b>\n"
        f"Категорія: <b>{label}</b>"
        f"{desc_line}\n\n"
        f"<i>Якщо категорія визначилась неточно — обери потрібну нижче:</i>",
        reply_markup=quick_entry_kb(expense_id),
    )


async def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("Не знайдено BOT_TOKEN у змінних середовища або файлі .env")

    db.init_db()
    proxy_url = os.getenv("https_proxy") or os.getenv("http_proxy")
    session = AiohttpSession(proxy=proxy_url) if proxy_url else None
    bot = Bot(
        token=token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

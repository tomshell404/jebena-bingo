from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    WebAppInfo,
)
from sqlalchemy import func, select

from config import STATIC_DIR, settings
from database import async_session_factory
from deposit_verifier import verify_and_record_deposit
from i18n import all_button_texts, t
from models import PromoCode, PromoRedemption, Transaction, User
from transactions_service import (
    award_welcome_bonus_if_eligible,
    get_setting_float,
    get_setting_str,
    process_transaction_decision,
    redeem_promo_atomic,
)

router = Router()


class DepositStates(StatesGroup):
    choosing_method = State()
    entering_amount = State()
    entering_reference = State()


class WithdrawStates(StatesGroup):
    entering_amount = State()
    choosing_method = State()
    entering_account = State()
    entering_name = State()


class PromoStates(StatesGroup):
    entering_code = State()


def main_menu_keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t(lang, "btn_play"))],
            [KeyboardButton(text=t(lang, "btn_profile")), KeyboardButton(text=t(lang, "btn_balance"))],
            [KeyboardButton(text=t(lang, "btn_deposit")), KeyboardButton(text=t(lang, "btn_withdraw"))],
            [KeyboardButton(text=t(lang, "btn_invite")), KeyboardButton(text=t(lang, "btn_promote"))],
            [KeyboardButton(text=t(lang, "btn_promo")), KeyboardButton(text=t(lang, "btn_language"))],
            [KeyboardButton(text=t(lang, "btn_guide")), KeyboardButton(text=t(lang, "btn_support")), KeyboardButton(text=t(lang, "btn_rules"))],
        ],
        resize_keyboard=True,
    )


def cancel_keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t(lang, "cancel_btn"))]],
        resize_keyboard=True,
    )


def language_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇪🇹 አማርኛ", callback_data="set_lang:am"),
                InlineKeyboardButton(text="🇬🇧 English", callback_data="set_lang:en"),
            ]
        ]
    )


async def get_or_create_user(tg_user, referred_by: Optional[int] = None) -> tuple[User, bool]:
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == tg_user.id))
        if user is not None:
            changed = False
            full_name = tg_user.full_name or user.full_name
            if user.full_name != full_name:
                user.full_name = full_name
                changed = True
            if tg_user.username != user.username:
                user.username = tg_user.username
                changed = True
            if changed:
                await session.commit()
            return user, False

        ref_id = referred_by if (referred_by and referred_by != tg_user.id) else None
        user = User(
            telegram_id=tg_user.id,
            username=tg_user.username,
            full_name=tg_user.full_name or "Player",
            language="am",
            referred_by=ref_id,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user, True


def contact_request_keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t(lang, "share_phone_btn"), request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


async def send_welcome_banner(message: Message, caption: str, reply_markup) -> None:
    banner_path = next(
        (STATIC_DIR / name for name in ("welcome_banner.jpg", "welcome_banner.png") if (STATIC_DIR / name).exists()),
        None,
    )
    if banner_path is not None:
        await message.answer_photo(
            photo=FSInputFile(banner_path),
            caption=caption,
            reply_markup=reply_markup,
            parse_mode="HTML",
        )
    else:
        await message.answer(
            caption,
            reply_markup=reply_markup,
            parse_mode="HTML",
        )


async def ensure_registered(message: Message) -> Optional[User]:
    user, _ = await get_or_create_user(message.from_user)
    if not user.phone_number:
        await message.answer(
            t(user.language, "please_register_first"),
            reply_markup=contact_request_keyboard(user.language),
        )
        return None
    return user


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    referred_by: Optional[int] = None
    if command.args and command.args.startswith("ref_"):
        raw_ref = command.args.replace("ref_", "", 1).strip()
        if raw_ref.isdigit():
            referred_by = int(raw_ref)

    user, is_new = await get_or_create_user(message.from_user, referred_by=referred_by)
    if is_new or not user.phone_number:
        await send_welcome_banner(
            message,
            t(user.language, "welcome_banner_caption"),
            contact_request_keyboard(user.language),
        )
        if is_new:
            await message.answer(
                t(user.language, "choose_language"),
                reply_markup=language_inline_keyboard(),
            )
        return

    await send_welcome_banner(
        message,
        t(
            user.language,
            "welcome_back",
            name=user.full_name,
            main=user.main_balance,
            bonus=user.bonus_balance,
        ),
        main_menu_keyboard(user.language),
    )


@router.callback_query(F.data.startswith("set_lang:"))
async def cb_set_language(callback: CallbackQuery) -> None:
    lang = callback.data.split(":", 1)[1]
    if lang not in ("am", "en"):
        lang = "am"

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if user is None:
            user = User(
                telegram_id=callback.from_user.id,
                username=callback.from_user.username,
                full_name=callback.from_user.full_name or "Player",
                language=lang,
            )
            session.add(user)
        else:
            user.language = lang
        await session.commit()
        phone = user.phone_number

    await callback.answer()
    await callback.message.edit_text(t(lang, "language_saved"))

    if not phone:
        await callback.message.answer(
            t(lang, "request_contact"),
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text=t(lang, "share_phone_btn"), request_contact=True)]],
                resize_keyboard=True,
                one_time_keyboard=True,
            ),
        )
    else:
        await callback.message.answer(
            t(lang, "main_menu_prompt"),
            reply_markup=main_menu_keyboard(lang),
        )


@router.message(F.contact)
async def handle_contact(message: Message) -> None:
    phone = message.contact.phone_number
    if not phone.startswith("+"):
        phone = "+" + phone

    awarded_bonus = 0.0
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if user is None:
            return

        is_first_verification = not bool(user.phone_number)
        user.phone_number = phone
        lang = user.language

        if is_first_verification:
            awarded_bonus = await award_welcome_bonus_if_eligible(session, user, phone)

        await session.commit()

    await message.answer(
        t(lang, "phone_verified", phone=phone, bonus=awarded_bonus),
        reply_markup=main_menu_keyboard(lang),
        parse_mode="HTML",
    )


@router.message(F.text.in_(all_button_texts("cancel_btn")))
async def handle_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    user, _ = await get_or_create_user(message.from_user)
    await message.answer(t(user.language, "cancelled"), reply_markup=main_menu_keyboard(user.language))


@router.message(Command("play"))
@router.message(F.text.in_(all_button_texts("btn_play")))
async def handle_play_fallback(message: Message) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    webapp_url = settings.WEBAPP_URL.rstrip("/")
    if webapp_url.startswith("https://"):
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=t(user.language, "btn_play"),
                        web_app=WebAppInfo(url=f"{webapp_url}/app"),
                    )
                ]
            ]
        )
        await message.answer(t(user.language, "play_open_prompt"), reply_markup=kb)
    else:
        await message.answer(
            t(user.language, "play_local_notice", url=webapp_url),
            reply_markup=main_menu_keyboard(user.language),
        )


@router.message(Command("language"))
@router.message(F.text.in_(all_button_texts("btn_language")))
async def handle_language_menu(message: Message) -> None:
    user, _ = await get_or_create_user(message.from_user)
    await message.answer(t(user.language, "choose_language"), reply_markup=language_inline_keyboard())


@router.message(Command("account"))
@router.message(F.text.in_(all_button_texts("btn_balance")))
async def handle_balance(message: Message) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    await message.answer(
        t(
            user.language,
            "balance_info",
            main=user.main_balance,
            bonus=user.bonus_balance,
            locked=user.locked_balance,
        ),
        parse_mode="HTML",
    )


@router.message(Command("history"))
@router.message(F.text.in_(all_button_texts("btn_history")))
async def handle_history(message: Message) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    async with async_session_factory() as session:
        txs = (
            await session.scalars(
                select(Transaction)
                .where(Transaction.user_id == user.id)
                .order_by(Transaction.id.desc())
                .limit(10)
            )
        ).all()

    if not txs:
        await message.answer(t(user.language, "history_empty"))
        return

    lines = [t(user.language, "history_header")]
    for tx in txs:
        sign = "+" if tx.amount > 0 else ""
        lines.append(f"• <b>{tx.type.upper()}</b>: {sign}{tx.amount:.2f} ETB [{tx.status}]")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("referral"))
@router.message(F.text.in_(all_button_texts("btn_invite")))
async def handle_invite(message: Message) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    async with async_session_factory() as session:
        bonus = await get_setting_float(session, "referral_bonus", settings.REFERRAL_BONUS_ETB)
        invited_count = await session.scalar(
            select(func.count(User.id)).where(User.referred_by == user.telegram_id)
        )
    link = f"https://t.me/{settings.BOT_USERNAME}?start=ref_{user.telegram_id}"
    await message.answer(
        t(
            user.language,
            "invite_text",
            bonus=bonus,
            link=link,
            invited=int(invited_count or 0),
            bonus_bal=user.bonus_balance,
        ),
        parse_mode="HTML",
    )


@router.message(F.text.in_(all_button_texts("btn_profile")))
async def handle_profile(message: Message) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    await message.answer(
        t(
            user.language,
            "profile_info",
            name=user.full_name,
            phone=user.phone_number or "—",
            tg_id=user.telegram_id,
            bonus=user.bonus_balance,
            main=user.main_balance,
        ),
        parse_mode="HTML",
    )


@router.message(F.text.in_(all_button_texts("btn_promote")))
async def handle_promote(message: Message) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    link = f"https://t.me/{settings.BOT_USERNAME}?start=ref_{user.telegram_id}"
    await message.answer(t(user.language, "promote_text", link=link), parse_mode="HTML")


@router.message(F.text.in_(all_button_texts("btn_rules")))
async def handle_rules(message: Message) -> None:
    user, _ = await get_or_create_user(message.from_user)
    await message.answer(t(user.language, "rules_text"), parse_mode="HTML")


@router.message(F.text.in_(all_button_texts("btn_guide")))
async def handle_guide(message: Message) -> None:
    user, _ = await get_or_create_user(message.from_user)
    webapp_url = settings.WEBAPP_URL.rstrip("/")
    if webapp_url.startswith("https://"):
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=t(user.language, "btn_play"), web_app=WebAppInfo(url=f"{webapp_url}/app"))]
            ]
        )
        await message.answer(t(user.language, "guide_text"), reply_markup=kb, parse_mode="HTML")
    else:
        await message.answer(t(user.language, "guide_text"), parse_mode="HTML")


@router.message(Command("notifications", "unsubscribe", "stop_promo"))
async def handle_notifications_toggle(message: Message) -> None:
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if user is None:
            return
        if message.text and message.text.strip().lower().startswith(("/unsubscribe", "/stop_promo")):
            user.broadcast_opt_out = True
            await session.commit()
        lang = user.language or "am"
        opted_out = user.broadcast_opt_out

    btn_text = (
        "🔔 ማስታወቂያዎችን አብራ (Enable)" if opted_out else "🔕 ማስታወቂያዎችን አቁም (Opt Out)"
    ) if lang == "am" else (
        "🔔 Enable Announcements" if opted_out else "🔕 Opt Out of Announcements"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=btn_text, callback_data="toggle_broadcast")]]
    )
    status_txt = (
        "🔕 ከማስታወቂያ መልዕክቶች ወጥተዋል።" if opted_out else "🔔 የማስታወቂያ መልዕክቶች በርተዋል።"
    ) if lang == "am" else (
        "🔕 You are currently opted out of broadcast announcements." if opted_out else "🔔 You are subscribed to broadcast announcements."
    )
    await message.answer(status_txt, reply_markup=kb)


@router.callback_query(F.data == "toggle_broadcast")
async def handle_toggle_broadcast_cb(callback: CallbackQuery) -> None:
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if user is None:
            await callback.answer()
            return
        user.broadcast_opt_out = not user.broadcast_opt_out
        opted_out = user.broadcast_opt_out
        lang = user.language or "am"
        await session.commit()

    await callback.answer("Updated!")
    status_txt = (
        "🔕 ከማስታወቂያ መልዕክቶች ወጥተዋል።" if opted_out else "🔔 የማስታወቂያ መልዕክቶች በርተዋል።"
    ) if lang == "am" else (
        "🔕 You have opted out of broadcast announcements." if opted_out else "🔔 Broadcast announcements enabled."
    )
    await callback.message.edit_text(status_txt)


@router.message(F.text.in_(all_button_texts("btn_support")))
async def handle_support(message: Message) -> None:
    user, _ = await get_or_create_user(message.from_user)
    await message.answer(t(user.language, "support_text"), parse_mode="HTML")


# ==========================================
# Promo Code FSM
# ==========================================
@router.message(Command("promo"))
@router.message(F.text.in_(all_button_texts("btn_promo")))
async def handle_promo_start(message: Message, state: FSMContext) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    await state.set_state(PromoStates.entering_code)
    await message.answer(t(user.language, "promo_enter_code"), reply_markup=cancel_keyboard(user.language))


@router.message(PromoStates.entering_code)
async def handle_promo_code(message: Message, state: FSMContext) -> None:
    code_text = (message.text or "").strip().upper()
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        lang = user.language if user else "am"
        if user is None or user.is_deleted:
            await state.clear()
            await message.answer(t(lang, "promo_invalid"), reply_markup=main_menu_keyboard(lang))
            return
        ok, _msg, promo_amt = await redeem_promo_atomic(session, user, code_text)
        if not ok:
            await state.clear()
            await message.answer(t(lang, "promo_invalid"), reply_markup=main_menu_keyboard(lang))
            return
        await session.commit()

    await state.clear()
    await message.answer(
        t(lang, "promo_success", code=code_text, amount=promo_amt),
        reply_markup=main_menu_keyboard(lang),
        parse_mode="HTML",
    )


# ==========================================
# Deposit FSM
# ==========================================
@router.message(Command("deposit"))
@router.message(F.text.in_(all_button_texts("btn_deposit")))
async def handle_deposit_start(message: Message, state: FSMContext) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    await state.set_state(DepositStates.choosing_method)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📱 TeleBirr", callback_data="dep_method:telebirr")],
            [InlineKeyboardButton(text="🏦 CBE Birr", callback_data="dep_method:cbe_birr")],
        ]
    )
    await message.answer(t(user.language, "deposit_choose_method"), reply_markup=kb)


@router.callback_query(DepositStates.choosing_method, F.data.startswith("dep_method:"))
async def handle_deposit_method(callback: CallbackQuery, state: FSMContext) -> None:
    method = callback.data.split(":", 1)[1]
    await state.update_data(method=method)
    await state.set_state(DepositStates.entering_amount)

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        lang = user.language if user else "am"
        min_dep = await get_setting_float(session, "min_deposit", settings.MIN_DEPOSIT_ETB)

    await callback.answer()
    await callback.message.answer(
        t(lang, "deposit_enter_amount", min_dep=min_dep),
        reply_markup=cancel_keyboard(lang),
    )


@router.message(DepositStates.entering_amount)
async def handle_deposit_amount(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        lang = user.language if user else "am"
        min_dep = await get_setting_float(session, "min_deposit", settings.MIN_DEPOSIT_ETB)

        try:
            amount = float((message.text or "").strip())
        except ValueError:
            await message.answer(t(lang, "deposit_invalid_amount", min_dep=min_dep))
            return

        if amount < min_dep:
            await message.answer(t(lang, "deposit_invalid_amount", min_dep=min_dep))
            return

        data = await state.get_data()
        method = data["method"]

        if method == "telebirr":
            acc = await get_setting_str(session, "telebirr_number", "0963236404")
            name = await get_setting_str(session, "telebirr_name", "Feraol")
            label = "TeleBirr"
        else:
            acc = await get_setting_str(session, "cbe_birr_number", "0912616604")
            name = await get_setting_str(session, "cbe_birr_name", "Firaol")
            label = "CBE Birr"

    await state.update_data(amount=amount, method_label=label)
    await state.set_state(DepositStates.entering_reference)
    await message.answer(
        t(lang, "deposit_instructions", method=label, account=acc, name=name, amount=amount),
        parse_mode="HTML",
        reply_markup=cancel_keyboard(lang),
    )


@router.message(DepositStates.entering_reference)
async def handle_deposit_reference(message: Message, state: FSMContext, bot: Bot) -> None:
    ref = (message.text or message.caption or "").strip()
    data = await state.get_data()
    amount = float(data["amount"])
    method = data["method"]

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        lang = user.language if user else "am"
        min_dep = await get_setting_float(session, "min_deposit", settings.MIN_DEPOSIT_ETB)

    if user is None:
        await state.clear()
        return

    # Allow user to type the corrected numeric amount directly after an amount mismatch
    if data.get("awaiting_amount_correction") and re.fullmatch(r"\d+(?:\.\d{1,2})?", ref):
        new_amt = float(ref)
        if new_amt < min_dep:
            await message.answer(t(lang, "deposit_invalid_amount", min_dep=min_dep))
            return
        await state.update_data(amount=new_amt, awaiting_amount_correction=False)
        prompt_resend = (
            f"✅ መጠኑ ወደ <b>{new_amt:.2f} ብር</b> ተስተካክሏል።\n\n"
            f"🔄 አሁን እባክዎ የክፍያውን <b>SMS / Transaction ID / Receipt Link</b> እንደገና ይላኩ:"
            if lang == "am"
            else f"✅ Amount updated to <b>{new_amt:.2f} ETB</b>.\n\n"
            f"🔄 Now please resend your <b>SMS / Transaction ID / Receipt Link</b>:"
        )
        await message.answer(prompt_resend, reply_markup=cancel_keyboard(lang), parse_mode="HTML")
        return

    processing_text = (
        "⏳ ክፍያዎን በማረጋገጥ ላይ ነን... እባክዎ ይጠብቁ።"
        if lang == "am"
        else "⏳ Verifying your deposit... Please wait."
    )
    status_msg = await message.answer(processing_text)

    result = await verify_and_record_deposit(
        user_id=user.id,
        method=method,
        amount=amount,
        raw_reference=ref,
        bot=bot,
    )
    try:
        await status_msg.delete()
    except Exception:
        pass

    if not result.get("ok"):
        err_code = result.get("error_code")
        txn_id = result.get("txn_id", "")
        if err_code == "duplicate":
            err_msg = (
                f"❌ ይህ የክፍያ መለያ ቁጥር (<code>{txn_id}</code>) ከዚህ በፊት ጥቅም ላይ ውሏል። እባክዎ አዲስ ክፍያ ይፈጽሙ።"
                if lang == "am"
                else f"❌ This Transaction ID (<code>{txn_id}</code>) has already been used. Please make a new payment."
            )
            retry_hint = (
                "\n\n🔄 እባክዎ ትክክለኛውን SMS / Transaction ID እንደገና ይላኩ ወይም ❌ ሰርዝ ይጫኑ።"
                if lang == "am"
                else "\n\n🔄 Please send the correct SMS / Transaction ID to retry, or tap Cancel."
            )
        elif err_code == "amount_mismatch":
            rec_amt = float(result.get("receipt_amount", 0.0))
            ent_amt = float(result.get("entered_amount", amount))
            await state.update_data(awaiting_amount_correction=True)
            err_msg = (
                f"❌ <b>የክፍያ መጠን አይዛመድም!</b>\n"
                f"💵 ያስገቡት መጠን: <b>{ent_amt:.2f} ብር</b>\n"
                f"🧾 በትክክለኛው ደረሰኝ (<code>{txn_id}</code>) ላይ ያለው መጠን: <b>{rec_amt:.2f} ብር</b>"
                if lang == "am"
                else f"❌ <b>Deposit Amount Mismatch!</b>\n"
                f"💵 You entered: <b>{ent_amt:.2f} ETB</b>\n"
                f"🧾 Official receipt (<code>{txn_id}</code>) shows: <b>{rec_amt:.2f} ETB</b>"
            )
            retry_hint = (
                f"\n\n✍️ እባክዎ ትክክለኛውን መጠን (<b>{rec_amt:.2f}</b>) አሁን ይጻፉ እና የSMS ወይም የደረሰኝ ሊንኩን እንደገና ይላኩ።"
                if lang == "am"
                else f"\n\n✍️ Please type the correct amount (<b>{rec_amt:.2f}</b>) now, then resend the SMS or receipt link."
            )
        else:
            err_msg = f"❌ {result.get('error', 'Deposit verification failed.')}"
            retry_hint = (
                "\n\n🔄 እባክዎ ትክክለኛውን SMS / Transaction ID እንደገና ይላኩ ወይም ❌ ሰርዝ ይጫኑ።"
                if lang == "am"
                else "\n\n🔄 Please send the correct SMS / Transaction ID to retry, or tap Cancel."
            )
        await message.answer(
            err_msg + retry_hint,
            reply_markup=cancel_keyboard(lang),
            parse_mode="HTML",
        )
        return

    await state.clear()
    new_bal = float(result.get("main_balance", user.main_balance))
    txn_id = result.get("txn_id", "")
    if result.get("auto_approved"):
        msg_text = (
            f"✅ <b>{amount:.2f} ብር በተሳካ ሁኔታ ወደ ሂሳብዎ ገብቷል!</b>\n"
            f"🔖 Transaction ID: <code>{txn_id}</code>\n"
            f"💰 አዲሱ ዋና ሂሳብዎ: <b>{new_bal:.2f} ብር</b>"
            if lang == "am"
            else f"✅ <b>{amount:.2f} ETB verified & added to your Main Wallet!</b>\n"
            f"🔖 Transaction ID: <code>{txn_id}</code>\n"
            f"💰 New Main Balance: <b>{new_bal:.2f} ETB</b>"
        )
    else:
        msg_text = (
            f"⏳ <b>የክፍያ ማረጋገጫ ፖርታሉ በጊዜው ምላሽ አልሰጠም።</b>\n"
            f"የ<b>{amount:.2f} ብር</b> ጥያቄዎ (<code>{txn_id}</code>) ለአስተዳዳሪ ማረጋገጫ ተልኳል።"
            if lang == "am"
            else f"⏳ <b>Receipt portal did not respond in time.</b>\n"
            f"Your <b>{amount:.2f} ETB</b> deposit (<code>{txn_id}</code>) has been queued for admin verification."
        )
    await message.answer(
        msg_text,
        reply_markup=main_menu_keyboard(lang),
        parse_mode="HTML",
    )


# ==========================================
# Withdrawal FSM
# ==========================================
@router.message(Command("withdraw"))
@router.message(F.text.in_(all_button_texts("btn_withdraw")))
async def handle_withdraw_start(message: Message, state: FSMContext) -> None:
    user = await ensure_registered(message)
    if not user:
        return
    async with async_session_factory() as session:
        min_wd = await get_setting_float(session, "min_withdraw", settings.MIN_WITHDRAW_ETB)

    await state.set_state(WithdrawStates.entering_amount)
    await message.answer(
        t(user.language, "withdraw_enter_amount", min_wd=min_wd, main=user.withdrawable_balance),
        parse_mode="HTML",
        reply_markup=cancel_keyboard(user.language),
    )


@router.message(WithdrawStates.entering_amount)
async def handle_withdraw_amount(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        lang = user.language if user else "am"
        min_wd = await get_setting_float(session, "min_withdraw", settings.MIN_WITHDRAW_ETB)

        try:
            amount = float((message.text or "").strip())
        except ValueError:
            await message.answer(t(lang, "withdraw_invalid_amount", min_wd=min_wd))
            return

        if amount < min_wd:
            await message.answer(t(lang, "withdraw_invalid_amount", min_wd=min_wd))
            return
        if amount > user.withdrawable_balance or amount > user.main_balance:
            err_win = (
                f"❌ ወጪ ማድረግ የሚችሉት ያሸነፉትን ገንዘብ ብቻ ነው።\n💰 ሊወጣ የሚችል (አሸናፊ ቀሪ ሂሳብ): <b>{user.withdrawable_balance:.2f} ብር</b>"
                if lang == "am"
                else f"❌ Only winning balance is withdrawable.\n💰 Withdrawable Winnings: <b>{user.withdrawable_balance:.2f} ETB</b>"
            )
            await message.answer(err_win, parse_mode="HTML")
            return

    await state.update_data(amount=amount)
    await state.set_state(WithdrawStates.choosing_method)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📱 TeleBirr", callback_data="wd_method:telebirr")],
            [InlineKeyboardButton(text="🏦 CBE Birr", callback_data="wd_method:cbe_birr")],
        ]
    )
    await message.answer(t(lang, "withdraw_choose_method"), reply_markup=kb)


@router.callback_query(WithdrawStates.choosing_method, F.data.startswith("wd_method:"))
async def handle_withdraw_method(callback: CallbackQuery, state: FSMContext) -> None:
    method = callback.data.split(":", 1)[1]
    await state.update_data(method=method)

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        lang = user.language if user else "am"
        reg_only = (
            await get_setting_str(session, "withdraw_registered_phone_only", "true")
        ).lower() == "true"

    await callback.answer()
    if reg_only and user and user.phone_number:
        digits = "".join(ch for ch in user.phone_number if ch.isdigit())
        if digits.startswith("251") and len(digits) == 12:
            digits = "0" + digits[3:]
        await state.update_data(account_number=digits)
        await state.set_state(WithdrawStates.entering_name)
        notice = (
            f"⚠️ ማሳሰቢያ: ለደህንነት ሲባል ገንዘብ ወጪ ማድረግ የሚቻለው ሲመዘገቡ በተጠቀሙበት ስልክ ቁጥር ብቻ ነው።\n📱 ስልክ ቁጥር: <code>{digits}</code>\n\n"
            + t(lang, "withdraw_enter_name")
        )
        await callback.message.answer(notice, parse_mode="HTML", reply_markup=cancel_keyboard(lang))
        return

    await state.set_state(WithdrawStates.entering_account)
    await callback.message.answer(
        t(lang, "withdraw_enter_account", method=method.upper()),
        reply_markup=cancel_keyboard(lang),
    )


@router.message(WithdrawStates.entering_account)
async def handle_withdraw_account(message: Message, state: FSMContext) -> None:
    await state.update_data(account_number=(message.text or "").strip())
    await state.set_state(WithdrawStates.entering_name)
    user, _ = await get_or_create_user(message.from_user)
    await message.answer(t(user.language, "withdraw_enter_name"), reply_markup=cancel_keyboard(user.language))


@router.message(WithdrawStates.entering_name)
async def handle_withdraw_name(message: Message, state: FSMContext, bot: Bot) -> None:
    account_name = (message.text or "").strip()
    data = await state.get_data()
    amount = float(data["amount"])
    method = data["method"]
    account_number = data["account_number"]

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        lang = user.language if user else "am"
        if user.withdrawable_balance < amount or user.main_balance < amount:
            await state.clear()
            await message.answer(t(lang, "withdraw_insufficient"), reply_markup=main_menu_keyboard(lang))
            return

        # Lock funds
        user.main_balance = round(user.main_balance - amount, 2)
        user.withdrawable_balance = round(max(0.0, user.withdrawable_balance - amount), 2)
        user.locked_balance = round(user.locked_balance + amount, 2)
        tx = Transaction(
            user_id=user.id,
            type="withdrawal",
            amount=amount,
            balance_type="main",
            method=method,
            account_number=account_number,
            account_name=account_name,
            status="pending",
        )
        session.add(tx)
        await session.commit()
        await session.refresh(tx)

    await state.clear()
    await message.answer(
        t(lang, "withdraw_submitted", amount=amount),
        reply_markup=main_menu_keyboard(lang),
        parse_mode="HTML",
    )

    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Approve", callback_data=f"tx_approve:{tx.id}"),
                InlineKeyboardButton(text="❌ Reject", callback_data=f"tx_reject:{tx.id}"),
            ]
        ]
    )
    admin_msg = (
        f"💸 <b>New Withdrawal Request #{tx.id}</b>\n"
        f"User: {user.full_name} (<code>{user.telegram_id}</code>)\n"
        f"Method: <b>{method.upper()}</b>\n"
        f"Amount: <b>{amount:.2f} ETB</b>\n"
        f"Account: <code>{account_number}</code>\n"
        f"Name: <b>{account_name}</b>"
    )
    for admin_id in settings.admin_id_list:
        try:
            await bot.send_message(admin_id, admin_msg, reply_markup=admin_kb, parse_mode="HTML")
        except Exception:
            pass


# ==========================================
# Admin Inline Callbacks & Commands
# ==========================================
@router.callback_query(F.data.startswith("tx_approve:") | F.data.startswith("tx_reject:"))
async def handle_tx_admin_callback(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user.id not in settings.admin_id_list:
        await callback.answer("Unauthorized", show_alert=True)
        return

    action, raw_id = callback.data.split(":", 1)
    approve = action == "tx_approve"
    ok, msg = await process_transaction_decision(int(raw_id), approve=approve, bot=bot)
    await callback.answer(msg, show_alert=not ok)
    if ok:
        status_label = "✅ APPROVED" if approve else "❌ REJECTED"
        await callback.message.edit_text(
            f"{callback.message.text}\n\n<b>{status_label}</b> by admin {callback.from_user.id}",
            parse_mode="HTML",
        )


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if message.from_user.id not in settings.admin_id_list:
        return
    async with async_session_factory() as session:
        user_count = await session.scalar(select(func.count(User.id)))
        pending_tx = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        total_main = await session.scalar(select(func.coalesce(func.sum(User.main_balance), 0.0)))
    await message.answer(
        f"📊 <b>ጀበና ቢንጎ | Jebena Bingo Stats</b>\n\n"
        f"👥 Users: <b>{user_count}</b>\n"
        f"⏳ Pending Requests: <b>{pending_tx}</b>\n"
        f"💰 Total User Main Balances: <b>{total_main:.2f} ETB</b>",
        parse_mode="HTML",
    )


@router.message(Command("addpromo"))
async def cmd_addpromo(message: Message, command: CommandObject) -> None:
    if message.from_user.id not in settings.admin_id_list:
        return
    parts = (command.args or "").split()
    if len(parts) < 2:
        await message.answer("Usage: /addpromo CODE AMOUNT [MAX_USES]")
        return
    code = parts[0].upper()
    amount = float(parts[1])
    max_uses = int(parts[2]) if len(parts) >= 3 else 100

    async with async_session_factory() as session:
        session.add(PromoCode(code=code, amount=amount, max_uses=max_uses, is_active=True))
        await session.commit()
    await message.answer(f"✅ Promo <code>{code}</code> ({amount:.2f} ETB, {max_uses} uses) created.", parse_mode="HTML")


@router.message(Command("addbalance"))
async def cmd_addbalance(message: Message, command: CommandObject) -> None:
    if message.from_user.id not in settings.admin_id_list:
        return
    parts = (command.args or "").split()
    if len(parts) < 2:
        await message.answer("Usage: /addbalance TELEGRAM_ID AMOUNT [main|bonus]")
        return
    tg_id = int(parts[0])
    amount = float(parts[1])
    bal_type = parts[2].lower() if len(parts) >= 3 else "main"

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == tg_id))
        if user is None:
            await message.answer("❌ User not found.")
            return
        if bal_type == "bonus":
            user.bonus_balance = round(user.bonus_balance + amount, 2)
        else:
            user.main_balance = round(user.main_balance + amount, 2)
        session.add(
            Transaction(
                user_id=user.id,
                type="admin_adjust",
                amount=amount,
                balance_type=bal_type,
                status="completed",
                reference_id=f"admin_{message.from_user.id}",
            )
        )
        await session.commit()
    await message.answer(f"✅ Credited {amount:.2f} ETB ({bal_type}) to {tg_id}.")


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, command: CommandObject, bot: Bot) -> None:
    if message.from_user.id not in settings.admin_id_list:
        return
    text = (command.args or "").strip()
    if not text:
        await message.answer("Usage: /broadcast Your message here")
        return

    async with async_session_factory() as session:
        tg_ids = (await session.scalars(select(User.telegram_id))).all()

    sent = 0
    for tg_id in tg_ids:
        try:
            await bot.send_message(tg_id, text, parse_mode="HTML")
            sent += 1
        except Exception:
            pass
    await message.answer(f"📢 Broadcast delivered to {sent}/{len(tg_ids)} users.")


def create_bot_and_dispatcher() -> tuple[Optional[Bot], Dispatcher]:
    dp = Dispatcher()
    dp.include_router(router)
    if not settings.has_valid_bot_token:
        return None, dp
    bot = Bot(token=settings.BOT_TOKEN)
    return bot, dp

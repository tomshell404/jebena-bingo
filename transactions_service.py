from datetime import datetime, timezone
from typing import Optional, Tuple
from aiogram import Bot
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import async_session_factory
from i18n import t
from models import PromoCode, PromoRedemption, SystemSetting, Transaction, User


async def get_setting_float(session: AsyncSession, key: str, default: float) -> float:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if row is None:
        return default
    try:
        return float(row.value)
    except ValueError:
        return default


async def get_setting_str(session: AsyncSession, key: str, default: str = "") -> str:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    return row.value if row is not None else default


async def get_setting_bool(session: AsyncSession, key: str, default: bool = False) -> bool:
    val = await get_setting_str(session, key, "true" if default else "false")
    return val.strip().lower() in ("true", "1", "yes", "on")


async def award_welcome_bonus_if_eligible(
    session: AsyncSession,
    user: User,
    normalized_phone: str,
) -> float:
    """
    Award Welcome Bonus once per user AND once per phone number.
    Applies current wagering multiplier to bonus_wager_required.
    """
    if not await get_setting_bool(session, "welcome_bonus_enabled", True):
        return 0.0

    welcome_bonus = await get_setting_float(session, "welcome_bonus", settings.WELCOME_BONUS_ETB)
    if welcome_bonus <= 0:
        return 0.0

    existing_for_user = await session.scalar(
        select(Transaction.id).where(
            Transaction.user_id == user.id,
            Transaction.type == "welcome_bonus",
        )
    )
    if existing_for_user is not None:
        return 0.0

    phone_ref = f"phone:{normalized_phone}" if normalized_phone else ""
    if phone_ref:
        existing_for_phone = await session.scalar(
            select(Transaction.id).where(
                Transaction.type == "welcome_bonus",
                Transaction.reference_id == phone_ref,
            )
        )
        if existing_for_phone is not None:
            return 0.0

    wager_mult = max(0.0, await get_setting_float(session, "bonus_wagering_multiplier", 1.0))
    user.bonus_balance = round(user.bonus_balance + welcome_bonus, 2)
    user.bonus_wager_required = round(user.bonus_wager_required + (welcome_bonus * wager_mult), 2)
    session.add(
        Transaction(
            user_id=user.id,
            type="welcome_bonus",
            amount=round(welcome_bonus, 2),
            balance_type="bonus",
            status="completed",
            reference_id=phone_ref or f"user:{user.id}",
        )
    )
    return round(welcome_bonus, 2)


async def apply_deposit_bonus_if_eligible(
    session: AsyncSession,
    user: User,
    deposit_tx_id: int,
    deposit_amount: float,
) -> float:
    """
    Award Deposit Bonus once per verified deposit transaction.
    Applies current wagering multiplier to bonus_wager_required.
    """
    if not await get_setting_bool(session, "deposit_bonus_enabled", True):
        return 0.0

    pct = await get_setting_float(session, "deposit_bonus_pct", 50.0)
    min_dep = await get_setting_float(session, "deposit_bonus_min_deposit_etb", 20.0)
    max_etb = await get_setting_float(session, "deposit_bonus_max_etb", 500.0)
    if pct <= 0 or deposit_amount < min_dep:
        return 0.0

    dep_ref = f"dep_tx:{deposit_tx_id}"
    already = await session.scalar(
        select(Transaction.id).where(
            Transaction.type == "deposit_bonus",
            Transaction.reference_id == dep_ref,
        )
    )
    if already is not None:
        return 0.0

    bonus_amt = round(deposit_amount * (pct / 100.0), 2)
    if max_etb > 0:
        bonus_amt = min(bonus_amt, round(max_etb, 2))
    if bonus_amt <= 0:
        return 0.0

    wager_mult = max(0.0, await get_setting_float(session, "bonus_wagering_multiplier", 1.0))
    user.bonus_balance = round(user.bonus_balance + bonus_amt, 2)
    user.bonus_wager_required = round(user.bonus_wager_required + (bonus_amt * wager_mult), 2)
    session.add(
        Transaction(
            user_id=user.id,
            type="deposit_bonus",
            amount=bonus_amt,
            balance_type="bonus",
            status="completed",
            reference_id=dep_ref,
        )
    )
    return bonus_amt


async def redeem_promo_atomic(
    session: AsyncSession,
    user: User,
    code_text: str,
) -> Tuple[bool, str, float]:
    """
    Atomically redeem a promo code:
    - Enforces active status, expiry date, max uses
    - Enforces one redemption per user AND per phone number
    - Uses conditional UPDATE to prevent race conditions on simultaneous requests
    """
    clean_code = (code_text or "").strip().upper()
    promo = await session.scalar(
        select(PromoCode).where(PromoCode.code == clean_code, PromoCode.is_active == True)  # noqa: E712
    )
    if promo is None:
        return False, "Invalid or inactive promo code.", 0.0
    if promo.expires_at is not None:
        exp = promo.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            return False, "Promo code has expired.", 0.0
    if promo.current_uses >= promo.max_uses:
        return False, "Promo code redemption limit reached.", 0.0

    already_user = await session.scalar(
        select(PromoRedemption.id).where(
            PromoRedemption.user_id == user.id,
            PromoRedemption.promo_id == promo.id,
        )
    )
    if already_user is not None:
        return False, "Promo code already redeemed.", 0.0

    if user.phone_number:
        already_phone = await session.scalar(
            select(PromoRedemption.id).where(
                PromoRedemption.phone_number == user.phone_number,
                PromoRedemption.promo_id == promo.id,
            )
        )
        if already_phone is not None:
            return False, "Promo code already redeemed for this phone number.", 0.0

    upd = await session.execute(
        update(PromoCode)
        .where(
            PromoCode.id == promo.id,
            PromoCode.is_active == True,  # noqa: E712
            PromoCode.current_uses < PromoCode.max_uses,
        )
        .values(current_uses=PromoCode.current_uses + 1)
    )
    if upd.rowcount != 1:
        return False, "Promo code redemption limit reached.", 0.0

    wager_mult = max(0.0, await get_setting_float(session, "bonus_wagering_multiplier", 1.0))
    user.bonus_balance = round(user.bonus_balance + promo.amount, 2)
    user.bonus_wager_required = round(user.bonus_wager_required + (promo.amount * wager_mult), 2)
    session.add(
        PromoRedemption(
            user_id=user.id,
            promo_id=promo.id,
            phone_number=user.phone_number,
        )
    )
    session.add(
        Transaction(
            user_id=user.id,
            type="promo",
            amount=promo.amount,
            balance_type="bonus",
            status="completed",
            reference_id=promo.code,
        )
    )
    return True, "Promo code redeemed.", promo.amount


async def process_transaction_decision(
    tx_id: int,
    approve: bool,
    bot: Optional[Bot] = None,
    admin_note: Optional[str] = None,
) -> Tuple[bool, str]:
    """
    Atomically approve or reject a pending deposit or withdrawal transaction.
    Also triggers referral bonus on a user's first approved deposit.
    """
    notify_user_tg_id: Optional[int] = None
    notify_user_text: Optional[str] = None
    notify_ref_tg_id: Optional[int] = None
    notify_ref_text: Optional[str] = None

    async with async_session_factory() as session:
        tx = await session.scalar(select(Transaction).where(Transaction.id == tx_id))
        if tx is None:
            return False, "Transaction not found."
        if tx.status != "pending":
            return False, f"Transaction already {tx.status}."

        target_status = "approved" if approve else "rejected"
        claim_res = await session.execute(
            update(Transaction)
            .where(Transaction.id == tx_id, Transaction.status == "pending")
            .values(status=target_status, admin_note=admin_note)
        )
        if claim_res.rowcount != 1:
            return False, "Transaction already processed."

        user = await session.scalar(select(User).where(User.id == tx.user_id))
        if user is None:
            await session.rollback()
            return False, "User not found."

        lang = user.language or "am"
        notify_user_tg_id = user.telegram_id

        if tx.type == "deposit":
            if approve:
                user.main_balance = round(user.main_balance + tx.amount, 2)
                dep_bonus = await apply_deposit_bonus_if_eligible(session, user, tx.id, tx.amount)
                notify_user_text = t(lang, "deposit_approved_user", amount=tx.amount)
                if dep_bonus > 0:
                    notify_user_text += f"\n🎁 Deposit Bonus: <b>+{dep_bonus:.2f} ETB</b>"

                # Check referral reward on first approved deposit
                if user.referred_by and not user.referral_bonus_paid:
                    referrer = await session.scalar(
                        select(User).where(User.telegram_id == user.referred_by)
                    )
                    if referrer is not None:
                        ref_bonus = await get_setting_float(
                            session, "referral_bonus", settings.REFERRAL_BONUS_ETB
                        )
                        referrer.bonus_balance = round(referrer.bonus_balance + ref_bonus, 2)
                        user.referral_bonus_paid = True
                        session.add(
                            Transaction(
                                user_id=referrer.id,
                                type="referral",
                                amount=ref_bonus,
                                balance_type="bonus",
                                status="completed",
                                reference_id=f"ref_from_{user.telegram_id}",
                            )
                        )
                        notify_ref_tg_id = referrer.telegram_id
                        notify_ref_text = t(
                            referrer.language or "am",
                            "referral_reward_user",
                            bonus=ref_bonus,
                        )
            else:
                notify_user_text = t(lang, "deposit_rejected_user", amount=tx.amount)
                if admin_note:
                    reason_lbl = "ምክንያት" if lang == "am" else "Reason"
                    notify_user_text += f"\n⚠️ {reason_lbl}: {admin_note}"

        elif tx.type == "withdrawal":
            if approve:
                user.locked_balance = max(0.0, round(user.locked_balance - tx.amount, 2))
                notify_user_text = t(lang, "withdraw_approved_user", amount=tx.amount)
            else:
                user.locked_balance = max(0.0, round(user.locked_balance - tx.amount, 2))
                user.main_balance = round(user.main_balance + tx.amount, 2)
                user.withdrawable_balance = round(user.withdrawable_balance + tx.amount, 2)
                notify_user_text = t(lang, "withdraw_rejected_user", amount=tx.amount)
                if admin_note:
                    reason_lbl = "ምክንያት" if lang == "am" else "Reason"
                    notify_user_text += f"\n⚠️ {reason_lbl}: {admin_note}"
        else:
            return False, f"Unsupported transaction type: {tx.type}"

        await session.commit()

    if bot is not None:
        if notify_user_tg_id and notify_user_text:
            try:
                await bot.send_message(notify_user_tg_id, notify_user_text, parse_mode="HTML")
            except Exception:
                pass
        if notify_ref_tg_id and notify_ref_text:
            try:
                await bot.send_message(notify_ref_tg_id, notify_ref_text, parse_mode="HTML")
            except Exception:
                pass

    action_word = "approved" if approve else "rejected"
    return True, f"Transaction #{tx_id} {action_word}."

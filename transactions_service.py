from typing import Optional, Tuple
from aiogram import Bot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import async_session_factory
from i18n import t
from models import SystemSetting, Transaction, User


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

        user = await session.scalar(select(User).where(User.id == tx.user_id))
        if user is None:
            return False, "User not found."

        lang = user.language or "am"
        notify_user_tg_id = user.telegram_id

        if tx.type == "deposit":
            if approve:
                tx.status = "approved"
                tx.admin_note = admin_note
                user.main_balance = round(user.main_balance + tx.amount, 2)
                notify_user_text = t(lang, "deposit_approved_user", amount=tx.amount)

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
                tx.status = "rejected"
                tx.admin_note = admin_note
                notify_user_text = t(lang, "deposit_rejected_user", amount=tx.amount)

        elif tx.type == "withdrawal":
            if approve:
                tx.status = "approved"
                tx.admin_note = admin_note
                user.locked_balance = max(0.0, round(user.locked_balance - tx.amount, 2))
                notify_user_text = t(lang, "withdraw_approved_user", amount=tx.amount)
            else:
                tx.status = "rejected"
                tx.admin_note = admin_note
                user.locked_balance = max(0.0, round(user.locked_balance - tx.amount, 2))
                user.main_balance = round(user.main_balance + tx.amount, 2)
                user.withdrawable_balance = round(user.withdrawable_balance + tx.amount, 2)
                notify_user_text = t(lang, "withdraw_rejected_user", amount=tx.amount)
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

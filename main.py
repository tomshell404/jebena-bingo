import asyncio
import secrets
import sys
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from typing import Optional

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from starlette.middleware.sessions import SessionMiddleware

from admin_routes import admin_router
from bot import create_bot_and_dispatcher
from config import STATIC_DIR, settings
from database import async_session_factory, init_db
from deposit_verifier import verify_and_record_deposit
from game_engine import game_manager
from i18n import SUPPORTED_LANGUAGES, TRANSLATIONS
from models import GameCard, GameRound, PromoCode, PromoRedemption, Transaction, User
from security import (
    create_web_token,
    hash_password,
    validate_telegram_init_data,
    verify_password,
    verify_web_token,
)
from transactions_service import (
    award_welcome_bonus_if_eligible,
    get_setting_bool,
    get_setting_float,
    get_setting_str,
)

# Enforce UTF-8 on Windows consoles for Amharic script (ግዕዝ)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


async def resolve_or_create_test_user(telegram_id: int) -> User:
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
        if user is None:
            user = User(
                telegram_id=telegram_id,
                username=f"test_{telegram_id}",
                full_name=f"Test Player #{telegram_id}",
                phone_number="+251900000000",
                language="am",
                main_balance=500.0,
                bonus_balance=100.0,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
        return user


def normalize_eth_phone(raw: str) -> Optional[str]:
    digits = "".join(ch for ch in (raw or "").strip() if ch.isdigit())
    if digits.startswith("251") and len(digits) == 12:
        return "+" + digits
    if digits.startswith("0") and len(digits) == 10 and digits[1] in ("9", "7"):
        return "+251" + digits[1:]
    if len(digits) == 9 and digits[0] in ("9", "7"):
        return "+251" + digits
    return None


async def authenticate_webapp_user(
    init_data: Optional[str],
    test_user: Optional[str],
    web_token: Optional[str] = None,
) -> Optional[User]:
    if init_data:
        parsed = validate_telegram_init_data(init_data)
        if not parsed:
            return None
        tg_user = parsed["user"]
        tg_id = int(tg_user["id"])
        async with async_session_factory() as session:
            user = await session.scalar(select(User).where(User.telegram_id == tg_id))
            if user is None:
                full_name = " ".join(
                    filter(None, [tg_user.get("first_name"), tg_user.get("last_name")])
                ) or "Player"
                user = User(
                    telegram_id=tg_id,
                    username=tg_user.get("username"),
                    full_name=full_name,
                    language="am",
                )
                session.add(user)
                await session.commit()
                await session.refresh(user)
            return user

    if web_token:
        uid = verify_web_token(web_token)
        if uid is not None:
            async with async_session_factory() as session:
                user = await session.scalar(select(User).where(User.id == uid))
                if user is not None and not user.is_banned:
                    return user

    if settings.TEST_MODE and test_user:
        raw_id = test_user.strip()
        tg_id = int(raw_id) if raw_id.isdigit() else 999001
        return await resolve_or_create_test_user(tg_id)

    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await game_manager.start()

    bot, dp = create_bot_and_dispatcher()
    app.state.bot = bot
    polling_task: Optional[asyncio.Task] = None

    if bot is not None:
        from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo

        print("[Bot] Starting aiogram polling in shared asyncio loop...")
        try:
            await bot.set_my_name("ጀበና ቢንጎ | Jebena Bingo")
            await bot.set_my_short_description(
                "በጀበና ቢንጎ ይጫወቱ፣ ይዝናኑ፣ ያሸንፉ! 20 ETB ነፃ የምዝገባ ቦነስ!"
            )
            await bot.set_my_commands(
                [
                    BotCommand(command="start", description="🚀 ጀምር | Start / Register"),
                    BotCommand(command="play", description="🎮 ጌም ይጫወቱ | Play Bingo"),
                    BotCommand(command="account", description="💰 ሂሳብ ማረጋገጫ | Wallet & Balance"),
                    BotCommand(command="deposit", description="📥 ገቢ ማድረግ | Deposit ETB"),
                    BotCommand(command="withdraw", description="📤 ወጪ ማድረግ | Withdraw ETB"),
                    BotCommand(command="referral", description="🤝 ጓደኛ ይጋብዙ | Invite Friends"),
                    BotCommand(command="promo", description="🎟️ ኩፖን ኮድ | Promo Code"),
                    BotCommand(command="history", description="📜 ታሪክ | Transaction History"),
                    BotCommand(command="language", description="⚙️ ቋንቋ | Change Language"),
                ]
            )
            webapp_url = settings.WEBAPP_URL.rstrip("/")
            if webapp_url.startswith("https://"):
                await bot.set_chat_menu_button(
                    menu_button=MenuButtonWebApp(
                        text="🎮 Play",
                        web_app=WebAppInfo(url=f"{webapp_url}/app"),
                    )
                )
        except Exception:
            pass
        polling_task = asyncio.create_task(
            dp.start_polling(bot, handle_signals=False)
        )
    else:
        print("[Bot] BOT_TOKEN not configured — running FastAPI Mini App & Admin only.")

    try:
        yield
    finally:
        if polling_task is not None:
            polling_task.cancel()
            try:
                await polling_task
            except asyncio.CancelledError:
                pass
        if bot is not None:
            await bot.session.close()
        await game_manager.stop()


app = FastAPI(title="ጀበና ቢንጎ | Jebena Bingo", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.SESSION_SECRET)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(admin_router)


@app.get("/")
async def root_redirect():
    return RedirectResponse(url="/app")


@app.get("/app")
async def serve_mini_app():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/i18n/{lang}")
async def get_i18n(lang: str):
    code = lang if lang in SUPPORTED_LANGUAGES else "am"
    return JSONResponse(TRANSLATIONS[code])


@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    from datetime import datetime, timezone
    from sqlalchemy import text

    db_ok = True
    try:
        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    return JSONResponse(
        content={
            "status": "ok" if db_ok else "degraded",
            "service": "jebena-bingo",
            "db": "ok" if db_ok else "error",
            "rooms": len(game_manager.rooms),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
        status_code=200 if db_ok else 503,
        headers={"Cache-Control": "no-store"},
    )


class WebRegisterPayload(BaseModel):
    full_name: str
    phone_number: str
    password: str
    referral_code: Optional[str] = None


class WebLoginPayload(BaseModel):
    phone_number: str
    password: str


@app.post("/api/auth/register")
async def api_auth_register(payload: WebRegisterPayload):
    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=400, detail="Please enter your full name.")
    phone = normalize_eth_phone(payload.phone_number)
    if not phone:
        raise HTTPException(status_code=400, detail="Invalid Ethiopian phone number (use 09... or 07...).")
    if len(payload.password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters.")

    async with async_session_factory() as session:
        existing = await session.scalar(select(User).where(User.phone_number == phone))
        if existing is not None:
            raise HTTPException(status_code=400, detail="Phone number already registered. Please login.")

        referred_by: Optional[int] = None
        if payload.referral_code:
            ref_clean = payload.referral_code.strip()
            if ref_clean.isdigit():
                ref_user = await session.scalar(
                    select(User).where(User.telegram_id == int(ref_clean))
                )
                if ref_user:
                    referred_by = ref_user.telegram_id

        synthetic_tg_id = 9_000_000_000 + secrets.randbelow(900_000_000)
        user = User(
            telegram_id=synthetic_tg_id,
            full_name=full_name,
            phone_number=phone,
            password_hash=hash_password(payload.password),
            language="am",
            bonus_balance=0.0,
            referred_by=referred_by,
        )
        session.add(user)
        await session.flush()
        await award_welcome_bonus_if_eligible(session, user, phone)
        await session.commit()
        await session.refresh(user)

    token = create_web_token(user.id)
    return {"ok": True, "token": token}


@app.post("/api/auth/login")
async def api_auth_login(payload: WebLoginPayload):
    phone = normalize_eth_phone(payload.phone_number)
    if not phone:
        raise HTTPException(status_code=400, detail="Invalid phone number (use 09... or 07...).")

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.phone_number == phone))
        if user is None or not verify_password(payload.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid phone number or password.")
        if user.is_banned:
            raise HTTPException(status_code=403, detail="Account is suspended.")

    token = create_web_token(user.id)
    return {"ok": True, "token": token}


@app.get("/api/me")
async def api_me(
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    if not x_telegram_init_data and not x_web_token and not (settings.TEST_MODE and x_test_user):
        raise HTTPException(status_code=401, detail="Auth required")
    if x_telegram_init_data and not settings.has_valid_bot_token:
        raise HTTPException(status_code=401, detail="BOT_TOKEN not configured on server.")
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid session or initData.")
    return {
        "telegram_id": user.telegram_id,
        "full_name": user.full_name,
        "username": user.username,
        "phone_number": user.phone_number,
        "is_registered": bool(user.phone_number),
        "language": user.language,
        "main_balance": user.main_balance,
        "withdrawable_balance": user.withdrawable_balance,
        "bonus_balance": user.bonus_balance,
        "bonus_wager_required": user.bonus_wager_required,
        "bonus_wagered": user.bonus_wagered,
        "locked_balance": user.locked_balance,
        "broadcast_opt_out": user.broadcast_opt_out,
        "bot_username": settings.BOT_USERNAME,
        "test_mode": settings.TEST_MODE and not bool(x_telegram_init_data),
    }


@app.get("/api/wallet")
async def api_wallet(
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    async with async_session_factory() as session:
        txs = (
            await session.scalars(
                select(Transaction)
                .where(Transaction.user_id == user.id)
                .order_by(Transaction.id.desc())
                .limit(20)
            )
        ).all()
    return {
        "main_balance": user.main_balance,
        "withdrawable_balance": user.withdrawable_balance,
        "bonus_balance": user.bonus_balance,
        "bonus_wager_required": user.bonus_wager_required,
        "bonus_wagered": user.bonus_wagered,
        "locked_balance": user.locked_balance,
        "broadcast_opt_out": user.broadcast_opt_out,
        "transactions": [
            {
                "id": tx.id,
                "type": tx.type,
                "amount": tx.amount,
                "balance_type": tx.balance_type,
                "method": tx.method,
                "account_number": tx.account_number,
                "account_name": tx.account_name,
                "reference_id": tx.reference_id,
                "admin_note": tx.admin_note,
                "status": tx.status,
                "created_at": tx.created_at.isoformat() if tx.created_at else "",
            }
            for tx in txs
        ],
    }


@app.get("/api/payment-methods")
async def api_payment_methods():
    async with async_session_factory() as session:
        return {
            "min_deposit": await get_setting_float(session, "min_deposit", settings.MIN_DEPOSIT_ETB),
            "min_withdraw": await get_setting_float(session, "min_withdraw", settings.MIN_WITHDRAW_ETB),
            "withdraw_registered_phone_only": await get_setting_bool(
                session, "withdraw_registered_phone_only", True
            ),
            "welcome_bonus_enabled": await get_setting_bool(session, "welcome_bonus_enabled", True),
            "welcome_bonus": await get_setting_float(session, "welcome_bonus", settings.WELCOME_BONUS_ETB),
            "deposit_bonus_enabled": await get_setting_bool(session, "deposit_bonus_enabled", True),
            "deposit_bonus_pct": await get_setting_float(session, "deposit_bonus_pct", 50.0),
            "deposit_bonus_max_etb": await get_setting_float(session, "deposit_bonus_max_etb", 500.0),
            "deposit_bonus_min_deposit_etb": await get_setting_float(
                session, "deposit_bonus_min_deposit_etb", 20.0
            ),
            "bonus_wagering_multiplier": await get_setting_float(
                session, "bonus_wagering_multiplier", 1.0
            ),
            "methods": {
                "telebirr": {
                    "label": "TeleBirr",
                    "account": await get_setting_str(session, "telebirr_number", "0963236404"),
                    "name": await get_setting_str(session, "telebirr_name", "Feraol"),
                },
                "cbe_birr": {
                    "label": "CBE Birr",
                    "account": await get_setting_str(session, "cbe_birr_number", "0912616604"),
                    "name": await get_setting_str(session, "cbe_birr_name", "Firaol"),
                },
            },
        }


class WebDepositPayload(BaseModel):
    method: str
    amount: float
    reference_id: str


@app.post("/api/wallet/deposit")
async def api_wallet_deposit(
    payload: WebDepositPayload,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    ref = payload.reference_id.strip()
    if not ref:
        raise HTTPException(status_code=400, detail="Please enter payment reference or SMS.")

    bot = getattr(app.state, "bot", None)
    result = await verify_and_record_deposit(
        user_id=user.id,
        method=payload.method,
        amount=payload.amount,
        raw_reference=ref,
        bot=bot,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Deposit verification failed."))
    return result


class WebWithdrawPayload(BaseModel):
    method: str
    amount: float
    account_number: str
    account_name: str = ""


@app.post("/api/wallet/withdraw")
async def api_wallet_withdraw(
    payload: WebWithdrawPayload,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")

    method_norm = (payload.method or "").strip().lower()
    if method_norm not in ("telebirr", "cbe_birr"):
        raise HTTPException(status_code=400, detail="Only TeleBirr and CBE Birr withdrawals are supported.")

    async with async_session_factory() as session:
        min_wd = await get_setting_float(session, "min_withdraw", settings.MIN_WITHDRAW_ETB)
        if payload.amount < min_wd:
            raise HTTPException(status_code=400, detail=f"Minimum withdrawal is {min_wd:.0f} ETB.")
        db_user = await session.scalar(select(User).where(User.id == user.id))
        if db_user is None:
            raise HTTPException(status_code=404, detail="User not found.")
        if db_user.withdrawable_balance < payload.amount or db_user.main_balance < payload.amount:
            raise HTTPException(
                status_code=400,
                detail=f"Only winning balance is withdrawable. Available winnings: {db_user.withdrawable_balance:.2f} ETB.",
            )

        reg_only = (
            await get_setting_str(session, "withdraw_registered_phone_only", "true")
        ).lower() == "true"
        raw_acc = (payload.account_number or "").strip()
        if reg_only:
            reg_norm = normalize_eth_phone(db_user.phone_number or "")
            if not reg_norm:
                raise HTTPException(
                    status_code=400,
                    detail="Please register your phone number first to withdraw.",
                )
            req_norm = normalize_eth_phone(raw_acc) if raw_acc else reg_norm
            if not req_norm or req_norm != reg_norm:
                raise HTTPException(
                    status_code=400,
                    detail="For security, withdrawals are only allowed to your registered phone number.",
                )
            final_account = reg_norm
        else:
            if not raw_acc:
                raise HTTPException(status_code=400, detail="Please enter an account or phone number.")
            final_account = normalize_eth_phone(raw_acc) or raw_acc

        db_user.main_balance = round(db_user.main_balance - payload.amount, 2)
        db_user.withdrawable_balance = round(
            max(0.0, db_user.withdrawable_balance - payload.amount), 2
        )
        db_user.locked_balance = round(db_user.locked_balance + payload.amount, 2)
        tx = Transaction(
            user_id=db_user.id,
            type="withdrawal",
            amount=round(payload.amount, 2),
            balance_type="main",
            method=method_norm,
            account_number=final_account,
            account_name=(payload.account_name or db_user.full_name).strip(),
            status="pending",
        )
        session.add(tx)
        await session.commit()
        await session.refresh(tx)

    bot = getattr(app.state, "bot", None)
    if bot is not None:
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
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
            f"Method: <b>{method_norm.upper()}</b>\n"
            f"Amount: <b>{payload.amount:.2f} ETB</b>\n"
            f"Account: <code>{final_account}</code>\n"
            f"Name: <b>{tx.account_name}</b>"
        )
        for admin_id in settings.admin_id_list:
            try:
                await bot.send_message(admin_id, admin_msg, reply_markup=admin_kb, parse_mode="HTML")
            except Exception:
                pass

    return {
        "ok": True,
        "tx_id": tx.id,
        "main_balance": db_user.main_balance,
        "withdrawable_balance": db_user.withdrawable_balance,
        "message": f"Withdrawal request #{tx.id} submitted!",
    }


class WebPromoPayload(BaseModel):
    code: str


@app.post("/api/promo/redeem")
async def api_promo_redeem(
    payload: WebPromoPayload,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    code_text = payload.code.strip().upper()

    async with async_session_factory() as session:
        promo = await session.scalar(
            select(PromoCode).where(PromoCode.code == code_text, PromoCode.is_active == True)  # noqa: E712
        )
        if promo is None or promo.current_uses >= promo.max_uses:
            raise HTTPException(status_code=400, detail="Invalid or expired promo code.")
        already = await session.scalar(
            select(PromoRedemption).where(
                PromoRedemption.user_id == user.id,
                PromoRedemption.promo_id == promo.id,
            )
        )
        if already is not None:
            raise HTTPException(status_code=400, detail="Promo code already redeemed.")

        db_user = await session.scalar(select(User).where(User.id == user.id))
        promo.current_uses += 1
        db_user.bonus_balance = round(db_user.bonus_balance + promo.amount, 2)
        session.add(PromoRedemption(user_id=db_user.id, promo_id=promo.id))
        session.add(
            Transaction(
                user_id=db_user.id,
                type="promo",
                amount=promo.amount,
                balance_type="bonus",
                status="completed",
                reference_id=promo.code,
            )
        )
        await session.commit()
        return {"ok": True, "amount": promo.amount, "bonus_balance": db_user.bonus_balance}


class BroadcastOptOutPayload(BaseModel):
    opt_out: bool


@app.post("/api/profile/broadcast-opt-out")
async def api_broadcast_opt_out(
    payload: BroadcastOptOutPayload,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    async with async_session_factory() as session:
        db_user = await session.scalar(select(User).where(User.id == user.id))
        if db_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        db_user.broadcast_opt_out = bool(payload.opt_out)
        await session.commit()
    return {"ok": True, "broadcast_opt_out": bool(payload.opt_out)}


class UpdateProfileNamePayload(BaseModel):
    full_name: str


@app.post("/api/profile/name")
async def api_update_profile_name(
    payload: UpdateProfileNamePayload,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    cleaned_name = " ".join((payload.full_name or "").split())
    if len(cleaned_name) < 2 or len(cleaned_name) > 64:
        raise HTTPException(status_code=400, detail="Name must be between 2 and 64 characters.")

    async with async_session_factory() as session:
        db_user = await session.scalar(select(User).where(User.id == user.id))
        if db_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        db_user.full_name = cleaned_name
        await session.commit()

    return {"ok": True, "full_name": cleaned_name}


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/auth/change-password")
async def api_change_password(
    payload: ChangePasswordPayload,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if len(payload.new_password) < 4:
        raise HTTPException(status_code=400, detail="New password must be at least 4 characters.")

    async with async_session_factory() as session:
        db_user = await session.scalar(select(User).where(User.id == user.id))
        if db_user.password_hash and not verify_password(payload.current_password, db_user.password_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        db_user.password_hash = hash_password(payload.new_password)
        await session.commit()
    return {"ok": True}


def _min_remaining_to_win(grid: list, drawn: set) -> int:
    if not grid or len(grid) != 5:
        return 5

    def unmarked(val) -> int:
        return 0 if (val == "FREE" or val in drawn) else 1

    best = 5
    for r in range(5):
        best = min(best, sum(unmarked(grid[r][c]) for c in range(5)))
    for c in range(5):
        best = min(best, sum(unmarked(grid[r][c]) for r in range(5)))
    best = min(best, sum(unmarked(grid[i][i]) for i in range(5)))
    best = min(best, sum(unmarked(grid[i][4 - i]) for i in range(5)))
    best = min(
        best,
        unmarked(grid[0][0]) + unmarked(grid[0][4]) + unmarked(grid[4][0]) + unmarked(grid[4][4]),
    )
    return best


@app.get("/api/profile/stats")
async def api_profile_stats(
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")

    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    async with async_session_factory() as session:
        tickets_week = await session.scalar(
            select(func.count(GameCard.id)).where(
                GameCard.user_id == user.id,
                GameCard.created_at >= week_ago,
            )
        )
        won_week = await session.scalar(
            select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                Transaction.user_id == user.id,
                Transaction.type == "game_win",
                Transaction.created_at >= week_ago,
            )
        )
        recent_rows = (
            await session.execute(
                select(GameCard, GameRound)
                .join(GameRound, GameCard.round_id == GameRound.id)
                .where(GameCard.user_id == user.id)
                .order_by(GameRound.id.desc(), GameCard.card_number.asc())
                .limit(80)
            )
        ).all()

    eat_tz = timezone(timedelta(hours=3))
    rounds_map = {}
    for gc, gr in recent_rows:
        entry = rounds_map.get(gr.id)
        drawn_balls = list(gr.drawn_balls or [])
        drawn_set = set(drawn_balls)
        rem = _min_remaining_to_win(gc.grid_data, drawn_set)
        if entry is None:
            if len(rounds_map) >= 20:
                continue
            dt_src = gr.finished_at or gr.started_at or gr.created_at
            ts_str = dt_src.astimezone(eat_tz).strftime("%d %b %Y, %H:%M:%S EAT") if dt_src else ""
            rounds_map[gr.id] = {
                "round_id": gr.id,
                "stake": gr.stake_amount,
                "status": gr.status,
                "won": gr.winner_user_id == user.id,
                "prize": round(float(gr.prize_amount or 0.0), 2) if gr.winner_user_id == user.id else 0.0,
                "winner_count": 1 if gr.winner_user_id else 0,
                "timestamp": ts_str,
                "cards": [gc.card_number],
                "called_numbers": drawn_balls,
                "remaining_to_win": rem,
            }
        else:
            entry["cards"].append(gc.card_number)
            entry["remaining_to_win"] = min(entry["remaining_to_win"], rem)

    return {
        "tickets_week": int(tickets_week or 0),
        "won_week": round(float(won_week or 0.0), 2),
        "games": list(rounds_map.values()),
    }


@app.get("/api/leaderboard")
async def api_leaderboard(
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    me = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    async with async_session_factory() as session:
        rows = (
            await session.execute(
                select(
                    User.id,
                    User.full_name,
                    func.count(GameCard.id).label("cards_count"),
                )
                .join(GameCard, GameCard.user_id == User.id)
                .group_by(User.id, User.full_name)
                .order_by(func.count(GameCard.id).desc())
                .limit(10)
            )
        ).all()

        my_cards = 0
        my_rank: Optional[int] = None
        if me is not None:
            my_cards = int(
                await session.scalar(
                    select(func.count(GameCard.id)).where(GameCard.user_id == me.id)
                )
                or 0
            )
            for idx, r in enumerate(rows, start=1):
                if r.id == me.id:
                    my_rank = idx
                    break

    return {
        "top": [
            {"name": r.full_name, "cards": int(r.cards_count)}
            for r in rows
        ],
        "my_rank": my_rank,
        "my_cards": my_cards,
    }


class LanguageUpdate(BaseModel):
    language: str


@app.post("/api/user/language")
async def api_update_language(
    payload: LanguageUpdate,
    x_telegram_init_data: Optional[str] = Header(default=None),
    x_test_user: Optional[str] = Header(default=None),
    x_web_token: Optional[str] = Header(default=None),
):
    user = await authenticate_webapp_user(x_telegram_init_data, x_test_user, x_web_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    lang = payload.language if payload.language in SUPPORTED_LANGUAGES else "am"
    async with async_session_factory() as session:
        db_user = await session.scalar(select(User).where(User.id == user.id))
        if db_user:
            db_user.language = lang
            await session.commit()
    return {"ok": True, "language": lang}


@app.websocket("/ws/{stake}")
async def websocket_bingo(
    websocket: WebSocket,
    stake: int,
    init_data: Optional[str] = Query(default=None),
    test_user: Optional[str] = Query(default=None),
    web_token: Optional[str] = Query(default=None),
):
    room = game_manager.get_room(stake)
    if room is None:
        await websocket.close(code=4004)
        return

    user = await authenticate_webapp_user(init_data, test_user, web_token)
    if user is None:
        await websocket.close(code=4001)
        return

    await websocket.accept()
    room.connections.add(websocket)

    try:
        await websocket.send_json(room.get_public_state(for_telegram_id=user.telegram_id))

        while True:
            msg = await websocket.receive_json()
            action = msg.get("action")

            if action == "claim_card":
                card_number = int(msg.get("card_number", 0))
                ok, text, data = await room.claim_card(user.telegram_id, card_number)
                await websocket.send_json(
                    {
                        "type": "claim_card_result",
                        "ok": ok,
                        "message": text,
                        **(data or {}),
                    }
                )
            elif action == "claim_bingo":
                card_number = int(msg.get("card_number", 0))
                ok, text, winner_info = await room.claim_bingo(user.telegram_id, card_number)
                await websocket.send_json(
                    {
                        "type": "bingo_result",
                        "ok": ok,
                        "message": text,
                        "winner": winner_info,
                    }
                )
    except WebSocketDisconnect:
        room.connections.discard(websocket)
    except Exception:
        room.connections.discard(websocket)


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=False,
        log_level="info",
    )

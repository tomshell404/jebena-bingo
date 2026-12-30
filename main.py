import asyncio
import secrets
import sys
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
from game_engine import game_manager
from i18n import SUPPORTED_LANGUAGES, TRANSLATIONS
from models import Transaction, User
from security import (
    create_web_token,
    hash_password,
    validate_telegram_init_data,
    verify_password,
    verify_web_token,
)
from transactions_service import get_setting_float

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
        welcome_bonus = await get_setting_float(
            session, "welcome_bonus", settings.WELCOME_BONUS_ETB
        )
        user = User(
            telegram_id=synthetic_tg_id,
            full_name=full_name,
            phone_number=phone,
            password_hash=hash_password(payload.password),
            language="am",
            bonus_balance=round(welcome_bonus, 2),
            referred_by=referred_by,
        )
        session.add(user)
        await session.flush()
        if welcome_bonus > 0:
            session.add(
                Transaction(
                    user_id=user.id,
                    type="welcome_bonus",
                    amount=welcome_bonus,
                    balance_type="bonus",
                    status="completed",
                    reference_id="web_registration_bonus",
                )
            )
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
        "bonus_balance": user.bonus_balance,
        "locked_balance": user.locked_balance,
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
        "bonus_balance": user.bonus_balance,
        "locked_balance": user.locked_balance,
        "transactions": [
            {
                "id": tx.id,
                "type": tx.type,
                "amount": tx.amount,
                "balance_type": tx.balance_type,
                "status": tx.status,
                "created_at": tx.created_at.isoformat() if tx.created_at else "",
            }
            for tx in txs
        ],
    }


@app.get("/api/leaderboard")
async def api_leaderboard():
    async with async_session_factory() as session:
        rows = (
            await session.execute(
                select(
                    User.full_name,
                    func.coalesce(func.sum(Transaction.amount), 0.0).label("total_won"),
                    func.count(Transaction.id).label("wins_count"),
                )
                .join(Transaction, Transaction.user_id == User.id)
                .where(Transaction.type == "game_win")
                .group_by(User.id, User.full_name)
                .order_by(func.sum(Transaction.amount).desc())
                .limit(10)
            )
        ).all()
    return [
        {"name": r.full_name, "total_won": round(float(r.total_won), 2), "wins": r.wins_count}
        for r in rows
    ]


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

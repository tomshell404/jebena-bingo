from typing import Optional

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select, update

from config import TEMPLATES_DIR, settings
from database import async_session_factory
from game_engine import game_manager
from models import GameRound, PromoCode, SystemSetting, Transaction, User
from transactions_service import process_transaction_decision

admin_router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def is_admin_authenticated(request: Request) -> bool:
    return request.session.get("admin_authenticated") is True


@admin_router.get("/login", response_class=HTMLResponse)
async def admin_login_page(request: Request):
    return templates.TemplateResponse(request, "admin_login.html", {"error": None})


@admin_router.post("/login", response_class=HTMLResponse)
async def admin_login_submit(request: Request, password: str = Form(...)):
    if password == settings.ADMIN_PASSWORD:
        request.session["admin_authenticated"] = True
        return RedirectResponse(url="/admin", status_code=303)
    return templates.TemplateResponse(request, "admin_login.html", {"error": "Invalid password"})


@admin_router.get("/logout")
async def admin_logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/admin/login", status_code=303)


@admin_router.get("", response_class=HTMLResponse)
async def admin_dashboard(request: Request, q: Optional[str] = Query(default=None)):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    search_q = (q or "").strip()

    async with async_session_factory() as session:
        user_count = await session.scalar(select(func.count(User.id)))
        total_main = await session.scalar(select(func.coalesce(func.sum(User.main_balance), 0.0)))
        total_bonus = await session.scalar(select(func.coalesce(func.sum(User.bonus_balance), 0.0)))

        pending_rows = (
            await session.execute(
                select(Transaction, User)
                .join(User, Transaction.user_id == User.id)
                .where(Transaction.status == "pending")
                .order_by(Transaction.id.desc())
            )
        ).all()

        user_stmt = select(User)
        if search_q:
            like_pattern = f"%{search_q}%"
            filters = [
                User.full_name.ilike(like_pattern),
                User.username.ilike(like_pattern),
                User.phone_number.ilike(like_pattern),
            ]
            if search_q.isdigit():
                filters.append(User.telegram_id == int(search_q))
            user_stmt = user_stmt.where(or_(*filters))
        users = (
            await session.scalars(user_stmt.order_by(User.id.desc()).limit(50))
        ).all()

        settings_rows = (await session.scalars(select(SystemSetting))).all()
        sys_settings = {s.key: s.value for s in settings_rows}

        promos = (await session.scalars(select(PromoCode).order_by(PromoCode.id.desc()).limit(20))).all()

    rooms_summary = [
        {
            "stake": room.stake,
            "round_id": room.round_id,
            "status": room.status,
            "players": len({c["telegram_id"] for c in room.claimed_cards.values()}),
            "cards": len(room.claimed_cards),
            "drawn_count": len(room.drawn_balls),
            "pool": round(len(room.claimed_cards) * room.stake, 2),
        }
        for room in game_manager.rooms.values()
    ]

    return templates.TemplateResponse(
        request,
        "admin_dashboard.html",
        {
            "user_count": user_count or 0,
            "total_main": total_main or 0.0,
            "total_bonus": total_bonus or 0.0,
            "pending_rows": pending_rows,
            "users": users,
            "search_q": search_q,
            "sys_settings": sys_settings,
            "promos": promos,
            "rooms_summary": rooms_summary,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.post("/tx/{tx_id}/decide")
async def admin_decide_tx(request: Request, tx_id: int, decision: str = Form(...)):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    bot = getattr(request.app.state, "bot", None)
    ok, msg = await process_transaction_decision(tx_id, approve=(decision == "approve"), bot=bot)
    request.session["flash"] = msg
    return RedirectResponse(url="/admin", status_code=303)


@admin_router.post("/settings")
async def admin_update_settings(
    request: Request,
    house_commission_pct: str = Form(...),
    telebirr_number: str = Form(...),
    telebirr_name: str = Form(...),
    cbe_birr_number: str = Form(...),
    cbe_birr_name: str = Form(...),
    cbe_account: str = Form(...),
    cbe_name: str = Form(...),
    referral_bonus: str = Form(...),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    updates = {
        "house_commission_pct": house_commission_pct.strip(),
        "telebirr_number": telebirr_number.strip(),
        "telebirr_name": telebirr_name.strip(),
        "cbe_birr_number": cbe_birr_number.strip(),
        "cbe_birr_name": cbe_birr_name.strip(),
        "cbe_account": cbe_account.strip(),
        "cbe_name": cbe_name.strip(),
        "referral_bonus": referral_bonus.strip(),
    }

    async with async_session_factory() as session:
        for k, v in updates.items():
            row = await session.scalar(select(SystemSetting).where(SystemSetting.key == k))
            if row:
                row.value = v
            else:
                session.add(SystemSetting(key=k, value=v))
        await session.commit()

    request.session["flash"] = "Settings updated."
    return RedirectResponse(url="/admin", status_code=303)


@admin_router.post("/promos")
async def admin_create_promo(
    request: Request,
    code: str = Form(...),
    amount: float = Form(...),
    max_uses: int = Form(100),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    clean_code = code.strip().upper()
    async with async_session_factory() as session:
        existing = await session.scalar(select(PromoCode).where(PromoCode.code == clean_code))
        if existing:
            request.session["flash"] = f"Promo {clean_code} already exists."
        else:
            session.add(PromoCode(code=clean_code, amount=amount, max_uses=max_uses, is_active=True))
            await session.commit()
            request.session["flash"] = f"Promo {clean_code} created."
    return RedirectResponse(url="/admin", status_code=303)


@admin_router.post("/broadcast")
async def admin_broadcast(request: Request, message_text: str = Form(...)):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    bot = getattr(request.app.state, "bot", None)
    if bot is None:
        request.session["flash"] = "Bot is not active (check BOT_TOKEN in .env)."
        return RedirectResponse(url="/admin", status_code=303)

    async with async_session_factory() as session:
        tg_ids = (await session.scalars(select(User.telegram_id))).all()

    sent = 0
    for tg_id in tg_ids:
        try:
            await bot.send_message(tg_id, message_text, parse_mode="HTML")
            sent += 1
        except Exception:
            pass
    request.session["flash"] = f"Broadcast sent to {sent}/{len(tg_ids)} users."
    return RedirectResponse(url="/admin", status_code=303)


@admin_router.post("/users/{user_id}/balance")
async def admin_adjust_user_balance(
    request: Request,
    user_id: int,
    amount: float = Form(...),
    balance_type: str = Form("main"),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    bal_type = "bonus" if balance_type == "bonus" else "main"
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin", status_code=303)

        if bal_type == "bonus":
            new_val = round(user.bonus_balance + amount, 2)
            if new_val < 0:
                request.session["flash"] = "Cannot reduce bonus balance below 0."
                return RedirectResponse(url="/admin", status_code=303)
            user.bonus_balance = new_val
        else:
            new_val = round(user.main_balance + amount, 2)
            if new_val < 0:
                request.session["flash"] = "Cannot reduce main balance below 0."
                return RedirectResponse(url="/admin", status_code=303)
            user.main_balance = new_val

        session.add(
            Transaction(
                user_id=user.id,
                type="admin_adjust",
                amount=amount,
                balance_type=bal_type,
                status="completed",
                reference_id="web_admin",
            )
        )
        await session.commit()
        tg_id = user.telegram_id
        full_name = user.full_name

    bot = getattr(request.app.state, "bot", None)
    if bot is not None and amount != 0:
        sign = "+" if amount > 0 else ""
        try:
            await bot.send_message(
                tg_id,
                f"💳 Admin adjusted your <b>{bal_type}</b> balance: <b>{sign}{amount:.2f} ETB</b>.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    sign = "+" if amount > 0 else ""
    request.session["flash"] = f"Updated {full_name} ({bal_type}): {sign}{amount:.2f} ETB."
    return RedirectResponse(url="/admin", status_code=303)


@admin_router.post("/users/{user_id}/toggle-ban")
async def admin_toggle_user_ban(request: Request, user_id: int):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin", status_code=303)
        user.is_banned = not user.is_banned
        status_word = "banned" if user.is_banned else "unbanned"
        full_name = user.full_name
        await session.commit()

    request.session["flash"] = f"User {full_name} has been {status_word}."
    return RedirectResponse(url="/admin", status_code=303)


@admin_router.post("/users/{user_id}/delete")
async def admin_delete_user(request: Request, user_id: int):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin", status_code=303)

        full_name = user.full_name
        await session.execute(
            update(GameRound)
            .where(GameRound.winner_user_id == user.id)
            .values(winner_user_id=None)
        )
        await session.delete(user)
        await session.commit()

    request.session["flash"] = f"User {full_name} has been deleted."
    return RedirectResponse(url="/admin", status_code=303)

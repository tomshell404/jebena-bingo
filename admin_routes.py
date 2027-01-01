import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, func, or_, select, update

from config import TEMPLATES_DIR, settings
from database import async_session_factory
from game_engine import game_manager
from models import (
    GameCard,
    GameRound,
    PromoCode,
    PromoRedemption,
    SystemSetting,
    Transaction,
    User,
)
from transactions_service import get_setting_str, process_transaction_decision

admin_router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def is_admin_authenticated(request: Request) -> bool:
    return request.session.get("admin_authenticated") is True


async def get_pending_count() -> int:
    async with async_session_factory() as session:
        count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        return int(count or 0)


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
async def admin_overview(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        user_count = await session.scalar(select(func.count(User.id)))
        total_main = await session.scalar(select(func.coalesce(func.sum(User.main_balance), 0.0)))
        total_withdrawable = await session.scalar(
            select(func.coalesce(func.sum(User.withdrawable_balance), 0.0))
        )
        total_bonus = await session.scalar(select(func.coalesce(func.sum(User.bonus_balance), 0.0)))
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )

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
        "admin_overview.html",
        {
            "active_tab": "overview",
            "user_count": user_count or 0,
            "pending_count": int(pending_count or 0),
            "total_main": total_main or 0.0,
            "total_withdrawable": total_withdrawable or 0.0,
            "total_bonus": total_bonus or 0.0,
            "rooms_summary": rooms_summary,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/transactions", response_class=HTMLResponse)
async def admin_transactions(
    request: Request,
    status: str = Query(default="pending"),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    status_filter = status if status in ("pending", "approved", "rejected", "all") else "pending"

    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        stmt = (
            select(Transaction, User)
            .join(User, Transaction.user_id == User.id)
            .where(Transaction.type.in_(["deposit", "withdrawal"]))
        )
        if status_filter != "all":
            stmt = stmt.where(Transaction.status == status_filter)
        rows = (await session.execute(stmt.order_by(Transaction.id.desc()).limit(100))).all()
        tb_base = await get_setting_str(session, "telebirr_receipt_base_url", "https://transactioninfo.ethiotelecom.et")
        cb_base = await get_setting_str(session, "cbebirr_receipt_base_url", "https://cbepay1.cbe.com.et")
        cb_number = await get_setting_str(session, "cbe_birr_number", "0912616604")
        from deposit_verifier import normalize_phone_251
        cb_number_251 = normalize_phone_251(cb_number)

    return templates.TemplateResponse(
        request,
        "admin_transactions.html",
        {
            "active_tab": "transactions",
            "pending_count": int(pending_count or 0),
            "status_filter": status_filter,
            "rows": rows,
            "tb_base": tb_base.rstrip("/"),
            "cb_base": cb_base.rstrip("/"),
            "cb_number_251": cb_number_251,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.post("/tx/{tx_id}/reverify")
async def admin_reverify_tx(
    request: Request,
    tx_id: int,
    next_url: str = Form("/admin/transactions?status=pending"),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    from deposit_verifier import reverify_pending_deposit

    bot = getattr(request.app.state, "bot", None)
    _, msg = await reverify_pending_deposit(tx_id, bot=bot)
    request.session["flash"] = msg
    return RedirectResponse(url=next_url, status_code=303)


@admin_router.get("/users", response_class=HTMLResponse)
async def admin_users(request: Request, q: Optional[str] = Query(default=None)):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    search_q = (q or "").strip()

    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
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
        users = (await session.scalars(user_stmt.order_by(User.id.desc()).limit(100))).all()

    return templates.TemplateResponse(
        request,
        "admin_users.html",
        {
            "active_tab": "users",
            "pending_count": int(pending_count or 0),
            "users": users,
            "search_q": search_q,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/promos", response_class=HTMLResponse)
async def admin_promos(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        promos = (await session.scalars(select(PromoCode).order_by(PromoCode.id.desc()).limit(50))).all()

    return templates.TemplateResponse(
        request,
        "admin_promos.html",
        {
            "active_tab": "promos",
            "pending_count": int(pending_count or 0),
            "promos": promos,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/settings", response_class=HTMLResponse)
async def admin_settings_page(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        settings_rows = (await session.scalars(select(SystemSetting))).all()
        sys_settings = {s.key: s.value for s in settings_rows}

    return templates.TemplateResponse(
        request,
        "admin_settings.html",
        {
            "active_tab": "settings",
            "pending_count": int(pending_count or 0),
            "sys_settings": sys_settings,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.post("/tx/{tx_id}/decide")
async def admin_decide_tx(
    request: Request,
    tx_id: int,
    decision: str = Form(...),
    next_url: str = Form("/admin/transactions"),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    bot = getattr(request.app.state, "bot", None)
    _, msg = await process_transaction_decision(tx_id, approve=(decision == "approve"), bot=bot)
    request.session["flash"] = msg
    target = next_url if next_url.startswith("/admin") else "/admin/transactions"
    return RedirectResponse(url=target, status_code=303)


@admin_router.post("/settings")
async def admin_update_settings(
    request: Request,
    house_commission_pct: str = Form(...),
    welcome_bonus: str = Form("20"),
    referral_bonus: str = Form(...),
    telebirr_number: str = Form(...),
    telebirr_name: str = Form(...),
    cbe_birr_number: str = Form(...),
    cbe_birr_name: str = Form(...),
    cbe_account: str = Form("1000123456789"),
    cbe_name: str = Form("Jebena Bingo PLC"),
    telebirr_receipt_base_url: str = Form("https://transactioninfo.ethiotelecom.et"),
    cbebirr_receipt_base_url: str = Form("https://cbepay1.cbe.com.et"),
    receipt_relay_url: str = Form(""),
    receipt_relay_secret: str = Form(""),
    withdraw_registered_phone_only: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    updates = {
        "house_commission_pct": house_commission_pct.strip(),
        "welcome_bonus": welcome_bonus.strip(),
        "referral_bonus": referral_bonus.strip(),
        "telebirr_number": telebirr_number.strip(),
        "telebirr_name": telebirr_name.strip(),
        "cbe_birr_number": cbe_birr_number.strip(),
        "cbe_birr_name": cbe_birr_name.strip(),
        "cbe_account": cbe_account.strip(),
        "cbe_name": cbe_name.strip(),
        "telebirr_receipt_base_url": telebirr_receipt_base_url.strip().rstrip("/"),
        "cbebirr_receipt_base_url": cbebirr_receipt_base_url.strip().rstrip("/"),
        "receipt_relay_url": receipt_relay_url.strip().rstrip("/"),
        "receipt_relay_secret": receipt_relay_secret.strip(),
        "withdraw_registered_phone_only": "true" if withdraw_registered_phone_only == "true" else "false",
    }

    async with async_session_factory() as session:
        for k, v in updates.items():
            row = await session.scalar(select(SystemSetting).where(SystemSetting.key == k))
            if row:
                row.value = v
            else:
                session.add(SystemSetting(key=k, value=v))
        await session.commit()

    await game_manager.refresh_commission()
    request.session["flash"] = "Settings updated."
    return RedirectResponse(url="/admin/settings", status_code=303)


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
    return RedirectResponse(url="/admin/promos", status_code=303)


@admin_router.post("/broadcast")
async def admin_broadcast(request: Request, message_text: str = Form(...)):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    bot = getattr(request.app.state, "bot", None)
    if bot is None:
        request.session["flash"] = "Bot is not active (check BOT_TOKEN in .env)."
        return RedirectResponse(url="/admin/settings", status_code=303)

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
    return RedirectResponse(url="/admin/settings", status_code=303)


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
            return RedirectResponse(url="/admin/users", status_code=303)

        if bal_type == "bonus":
            new_val = round(user.bonus_balance + amount, 2)
            if new_val < 0:
                request.session["flash"] = "Cannot reduce bonus balance below 0."
                return RedirectResponse(url="/admin/users", status_code=303)
            user.bonus_balance = new_val
        else:
            new_val = round(user.main_balance + amount, 2)
            if new_val < 0:
                request.session["flash"] = "Cannot reduce main balance below 0."
                return RedirectResponse(url="/admin/users", status_code=303)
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
    return RedirectResponse(url="/admin/users", status_code=303)


@admin_router.post("/users/{user_id}/toggle-ban")
async def admin_toggle_user_ban(request: Request, user_id: int):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin/users", status_code=303)
        user.is_banned = not user.is_banned
        status_word = "banned" if user.is_banned else "unbanned"
        full_name = user.full_name
        await session.commit()

    request.session["flash"] = f"User {full_name} has been {status_word}."
    return RedirectResponse(url="/admin/users", status_code=303)


@admin_router.post("/users/{user_id}/delete")
async def admin_delete_user(request: Request, user_id: int):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin/users", status_code=303)

        full_name = user.full_name
        await session.execute(
            update(GameRound)
            .where(GameRound.winner_user_id == user.id)
            .values(winner_user_id=None)
        )
        await session.delete(user)
        await session.commit()

    request.session["flash"] = f"User {full_name} has been deleted."
    return RedirectResponse(url="/admin/users", status_code=303)


def _dt_to_iso(val: Optional[datetime]) -> Optional[str]:
    return val.isoformat() if val is not None else None


def _iso_to_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@admin_router.get("/backup", response_class=HTMLResponse)
async def admin_backup_page(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        counts = {
            "users": int(await session.scalar(select(func.count(User.id))) or 0),
            "transactions": int(await session.scalar(select(func.count(Transaction.id))) or 0),
            "promos": int(await session.scalar(select(func.count(PromoCode.id))) or 0),
            "rounds": int(await session.scalar(select(func.count(GameRound.id))) or 0),
        }

    return templates.TemplateResponse(
        request,
        "admin_backup.html",
        {
            "active_tab": "backup",
            "pending_count": int(pending_count or 0),
            "counts": counts,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/backup/export")
async def admin_backup_export(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    async with async_session_factory() as session:
        settings_rows = (await session.scalars(select(SystemSetting))).all()
        users = (await session.scalars(select(User).order_by(User.id))).all()
        promos = (await session.scalars(select(PromoCode).order_by(PromoCode.id))).all()
        redemptions = (await session.scalars(select(PromoRedemption).order_by(PromoRedemption.id))).all()
        txs = (await session.scalars(select(Transaction).order_by(Transaction.id))).all()
        rounds = (await session.scalars(select(GameRound).order_by(GameRound.id))).all()
        cards = (await session.scalars(select(GameCard).order_by(GameCard.id))).all()

    payload: Dict[str, Any] = {
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tables": {
            "system_settings": [{"key": s.key, "value": s.value} for s in settings_rows],
            "users": [
                {
                    "id": u.id,
                    "telegram_id": u.telegram_id,
                    "username": u.username,
                    "full_name": u.full_name,
                    "phone_number": u.phone_number,
                    "password_hash": u.password_hash,
                    "language": u.language,
                    "main_balance": u.main_balance,
                    "bonus_balance": u.bonus_balance,
                    "locked_balance": u.locked_balance,
                    "referred_by": u.referred_by,
                    "referral_bonus_paid": u.referral_bonus_paid,
                    "is_banned": u.is_banned,
                    "created_at": _dt_to_iso(u.created_at),
                }
                for u in users
            ],
            "promo_codes": [
                {
                    "id": p.id,
                    "code": p.code,
                    "amount": p.amount,
                    "max_uses": p.max_uses,
                    "current_uses": p.current_uses,
                    "is_active": p.is_active,
                    "created_at": _dt_to_iso(p.created_at),
                }
                for p in promos
            ],
            "promo_redemptions": [
                {
                    "id": r.id,
                    "user_id": r.user_id,
                    "promo_id": r.promo_id,
                    "redeemed_at": _dt_to_iso(r.redeemed_at),
                }
                for r in redemptions
            ],
            "transactions": [
                {
                    "id": tx.id,
                    "user_id": tx.user_id,
                    "type": tx.type,
                    "amount": tx.amount,
                    "balance_type": tx.balance_type,
                    "method": tx.method,
                    "reference_id": tx.reference_id,
                    "account_number": tx.account_number,
                    "account_name": tx.account_name,
                    "status": tx.status,
                    "admin_note": tx.admin_note,
                    "created_at": _dt_to_iso(tx.created_at),
                    "updated_at": _dt_to_iso(tx.updated_at),
                }
                for tx in txs
            ],
            "game_rounds": [
                {
                    "id": gr.id,
                    "stake_amount": gr.stake_amount,
                    "status": gr.status,
                    "drawn_balls": gr.drawn_balls,
                    "winner_user_id": gr.winner_user_id,
                    "winner_card_number": gr.winner_card_number,
                    "win_pattern": gr.win_pattern,
                    "total_pool": gr.total_pool,
                    "house_commission": gr.house_commission,
                    "prize_amount": gr.prize_amount,
                    "started_at": _dt_to_iso(gr.started_at),
                    "finished_at": _dt_to_iso(gr.finished_at),
                    "created_at": _dt_to_iso(gr.created_at),
                }
                for gr in rounds
            ],
            "game_cards": [
                {
                    "id": gc.id,
                    "round_id": gc.round_id,
                    "user_id": gc.user_id,
                    "card_number": gc.card_number,
                    "grid_data": gc.grid_data,
                    "stake_paid_main": gc.stake_paid_main,
                    "stake_paid_bonus": gc.stake_paid_bonus,
                    "created_at": _dt_to_iso(gc.created_at),
                }
                for gc in cards
            ],
        },
    }

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"jebena_bingo_backup_{ts}.json"
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@admin_router.post("/backup/import")
async def admin_backup_import(request: Request, backup_file: UploadFile = File(...)):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    try:
        raw_bytes = await backup_file.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        tables = data["tables"]
        if not isinstance(tables, dict):
            raise ValueError("Invalid backup format")
    except Exception as exc:
        request.session["flash"] = f"Invalid backup JSON file: {exc}"
        return RedirectResponse(url="/admin/backup", status_code=303)

    async with async_session_factory() as session:
        # Clear in reverse foreign-key order
        await session.execute(delete(GameCard))
        await session.execute(delete(GameRound))
        await session.execute(delete(Transaction))
        await session.execute(delete(PromoRedemption))
        await session.execute(delete(PromoCode))
        await session.execute(delete(User))
        await session.execute(delete(SystemSetting))

        for s in tables.get("system_settings", []):
            session.add(SystemSetting(key=s["key"], value=s["value"]))

        for u in tables.get("users", []):
            session.add(
                User(
                    id=u["id"],
                    telegram_id=u["telegram_id"],
                    username=u.get("username"),
                    full_name=u["full_name"],
                    phone_number=u.get("phone_number"),
                    password_hash=u.get("password_hash"),
                    language=u.get("language", "am"),
                    main_balance=u.get("main_balance", 0.0),
                    bonus_balance=u.get("bonus_balance", 0.0),
                    locked_balance=u.get("locked_balance", 0.0),
                    referred_by=u.get("referred_by"),
                    referral_bonus_paid=u.get("referral_bonus_paid", False),
                    is_banned=u.get("is_banned", False),
                    created_at=_iso_to_dt(u.get("created_at")),
                )
            )
        await session.flush()

        for p in tables.get("promo_codes", []):
            session.add(
                PromoCode(
                    id=p["id"],
                    code=p["code"],
                    amount=p["amount"],
                    max_uses=p["max_uses"],
                    current_uses=p.get("current_uses", 0),
                    is_active=p.get("is_active", True),
                    created_at=_iso_to_dt(p.get("created_at")),
                )
            )
        await session.flush()

        for r in tables.get("promo_redemptions", []):
            session.add(
                PromoRedemption(
                    id=r["id"],
                    user_id=r["user_id"],
                    promo_id=r["promo_id"],
                    redeemed_at=_iso_to_dt(r.get("redeemed_at")),
                )
            )

        for tx in tables.get("transactions", []):
            session.add(
                Transaction(
                    id=tx["id"],
                    user_id=tx["user_id"],
                    type=tx["type"],
                    amount=tx["amount"],
                    balance_type=tx.get("balance_type", "main"),
                    method=tx.get("method"),
                    reference_id=tx.get("reference_id"),
                    account_number=tx.get("account_number"),
                    account_name=tx.get("account_name"),
                    status=tx.get("status", "pending"),
                    admin_note=tx.get("admin_note"),
                    created_at=_iso_to_dt(tx.get("created_at")),
                    updated_at=_iso_to_dt(tx.get("updated_at")),
                )
            )

        for gr in tables.get("game_rounds", []):
            session.add(
                GameRound(
                    id=gr["id"],
                    stake_amount=gr["stake_amount"],
                    status=gr.get("status", "finished"),
                    drawn_balls=gr.get("drawn_balls", []),
                    winner_user_id=gr.get("winner_user_id"),
                    winner_card_number=gr.get("winner_card_number"),
                    win_pattern=gr.get("win_pattern"),
                    total_pool=gr.get("total_pool", 0.0),
                    house_commission=gr.get("house_commission", 0.0),
                    prize_amount=gr.get("prize_amount", 0.0),
                    started_at=_iso_to_dt(gr.get("started_at")),
                    finished_at=_iso_to_dt(gr.get("finished_at")),
                    created_at=_iso_to_dt(gr.get("created_at")),
                )
            )
        await session.flush()

        for gc in tables.get("game_cards", []):
            session.add(
                GameCard(
                    id=gc["id"],
                    round_id=gc["round_id"],
                    user_id=gc["user_id"],
                    card_number=gc["card_number"],
                    grid_data=gc["grid_data"],
                    stake_paid_main=gc.get("stake_paid_main", 0.0),
                    stake_paid_bonus=gc.get("stake_paid_bonus", 0.0),
                    created_at=_iso_to_dt(gc.get("created_at")),
                )
            )

        await session.commit()

    # Re-initialize live rooms so active round IDs are fresh
    await game_manager.start()

    u_cnt = len(tables.get("users", []))
    tx_cnt = len(tables.get("transactions", []))
    request.session["flash"] = f"Backup restored successfully ({u_cnt} users, {tx_cnt} transactions)."
    return RedirectResponse(url="/admin/backup", status_code=303)

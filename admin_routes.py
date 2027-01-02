import asyncio
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, delete, func, or_, select, update

from config import DATA_DIR, DEFAULT_DB_PATH, TEMPLATES_DIR, settings
from database import async_session_factory
from game_engine import game_manager
from models import (
    AdminAuditLog,
    GameCard,
    GameRound,
    PromoCode,
    PromoRedemption,
    SettingAuditLog,
    SystemSetting,
    Transaction,
    User,
)
from transactions_service import get_setting_str, process_transaction_decision

admin_router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

_LOGIN_FAILURES: Dict[str, list[float]] = {}
_LOGIN_WINDOW_SECONDS = 900
_LOGIN_MAX_ATTEMPTS = 5
_PLACEHOLDER_SECRETS = {
    "change_this_to_a_strong_secret",
    "your-secret-key",
    "changeme",
    "secret",
    "123456",
    "password",
}
_PAYMENT_SETTING_KEYS = {
    "telebirr_number",
    "telebirr_name",
    "cbe_birr_number",
    "cbe_birr_name",
    "cbe_account",
    "cbe_name",
}


def get_csrf_token(request: Request) -> str:
    tok = request.session.get("csrf_token")
    if not tok:
        tok = secrets.token_urlsafe(32)
        request.session["csrf_token"] = tok
    return tok


templates.env.globals["csrf_token"] = get_csrf_token


def _verify_csrf(request: Request, submitted_token: Optional[str]) -> bool:
    session_tok = request.session.get("csrf_token")
    if not session_tok:
        return True
    if not submitted_token:
        submitted_token = request.headers.get("X-CSRF-Token")
    if not submitted_token:
        return False
    return hmac.compare_digest(str(session_tok), str(submitted_token))


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    if fwd:
        return fwd
    return request.client.host if request.client else "unknown"


def _is_login_rate_limited(ip: str) -> Optional[int]:
    now = time.time()
    attempts = [ts for ts in _LOGIN_FAILURES.get(ip, []) if now - ts < _LOGIN_WINDOW_SECONDS]
    _LOGIN_FAILURES[ip] = attempts
    if len(attempts) >= _LOGIN_MAX_ATTEMPTS:
        retry_mins = max(1, int((_LOGIN_WINDOW_SECONDS - (now - attempts[0])) // 60) + 1)
        return retry_mins
    return None


def _record_login_failure(ip: str) -> None:
    now = time.time()
    attempts = [ts for ts in _LOGIN_FAILURES.get(ip, []) if now - ts < _LOGIN_WINDOW_SECONDS]
    attempts.append(now)
    _LOGIN_FAILURES[ip] = attempts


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
    get_csrf_token(request)
    return templates.TemplateResponse(request, "admin_login.html", {"error": None})


@admin_router.post("/login", response_class=HTMLResponse)
async def admin_login_submit(
    request: Request,
    password: str = Form(...),
    csrf_token: Optional[str] = Form(default=None),
):
    if not _verify_csrf(request, csrf_token):
        return templates.TemplateResponse(
            request, "admin_login.html", {"error": "Invalid CSRF token. Refresh and try again."}, status_code=403
        )
    ip = _client_ip(request)
    wait_mins = _is_login_rate_limited(ip)
    if wait_mins is not None:
        return templates.TemplateResponse(
            request,
            "admin_login.html",
            {"error": f"Too many failed login attempts. Try again in {wait_mins} minute(s)."},
            status_code=429,
        )
    if hmac.compare_digest(password, settings.ADMIN_PASSWORD):
        _LOGIN_FAILURES.pop(ip, None)
        request.session["admin_authenticated"] = True
        get_csrf_token(request)
        return RedirectResponse(url="/admin", status_code=303)
    _record_login_failure(ip)
    return templates.TemplateResponse(request, "admin_login.html", {"error": "Invalid password"}, status_code=401)


@admin_router.get("/logout")
async def admin_logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/admin/login", status_code=303)


@admin_router.get("", response_class=HTMLResponse)
async def admin_overview(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    get_csrf_token(request)
    now_utc = datetime.now(timezone.utc)
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    thirty_days_ago = today_start - timedelta(days=29)

    async with async_session_factory() as session:
        user_count = int(
            await session.scalar(select(func.count(User.id)).where(User.is_deleted == False)) or 0  # noqa: E712
        )
        active_tx_users = set(
            (
                await session.scalars(
                    select(Transaction.user_id).where(Transaction.created_at >= today_start).distinct()
                )
            ).all()
        )
        active_card_users = set(
            (
                await session.scalars(
                    select(GameCard.user_id).where(GameCard.created_at >= today_start).distinct()
                )
            ).all()
        )
        active_today = len(active_tx_users | active_card_users)

        total_deposits = float(
            await session.scalar(
                select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                    Transaction.type == "deposit",
                    Transaction.status == "approved",
                )
            )
            or 0.0
        )
        total_withdrawals = float(
            await session.scalar(
                select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                    Transaction.type == "withdrawal",
                    Transaction.status == "approved",
                )
            )
            or 0.0
        )
        commission_earned = float(
            await session.scalar(
                select(func.coalesce(func.sum(GameRound.house_commission), 0.0)).where(
                    GameRound.status == "finished"
                )
            )
            or 0.0
        )
        bonus_given = float(
            await session.scalar(
                select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                    Transaction.type.in_(["welcome_bonus", "deposit_bonus", "promo", "referral"]),
                    Transaction.status == "completed",
                )
            )
            or 0.0
        )
        total_main = float(await session.scalar(select(func.coalesce(func.sum(User.main_balance), 0.0))) or 0.0)
        total_withdrawable = float(
            await session.scalar(select(func.coalesce(func.sum(User.withdrawable_balance), 0.0))) or 0.0
        )
        total_bonus = float(await session.scalar(select(func.coalesce(func.sum(User.bonus_balance), 0.0))) or 0.0)
        pending_count = int(
            await session.scalar(select(func.count(Transaction.id)).where(Transaction.status == "pending")) or 0
        )

        # Build real 30-day daily chart data
        day_buckets: Dict[str, Dict[str, float]] = {}
        for i in range(30):
            d = (thirty_days_ago + timedelta(days=i)).strftime("%Y-%m-%d")
            day_buckets[d] = {"date": d, "label": (thirty_days_ago + timedelta(days=i)).strftime("%m/%d"), "deposits": 0.0, "withdrawals": 0.0, "commission": 0.0}

        recent_txs_30 = (
            await session.scalars(
                select(Transaction).where(
                    Transaction.created_at >= thirty_days_ago,
                    Transaction.type.in_(["deposit", "withdrawal"]),
                    Transaction.status == "approved",
                )
            )
        ).all()
        for tx in recent_txs_30:
            if tx.created_at:
                k = tx.created_at.strftime("%Y-%m-%d")
                if k in day_buckets:
                    if tx.type == "deposit":
                        day_buckets[k]["deposits"] = round(day_buckets[k]["deposits"] + tx.amount, 2)
                    else:
                        day_buckets[k]["withdrawals"] = round(day_buckets[k]["withdrawals"] + tx.amount, 2)

        recent_rounds_30 = (
            await session.scalars(
                select(GameRound).where(
                    GameRound.created_at >= thirty_days_ago,
                    GameRound.status == "finished",
                )
            )
        ).all()
        for gr in recent_rounds_30:
            if gr.created_at:
                k = gr.created_at.strftime("%Y-%m-%d")
                if k in day_buckets:
                    day_buckets[k]["commission"] = round(day_buckets[k]["commission"] + gr.house_commission, 2)

        chart_30d = list(day_buckets.values())
        chart_7d = chart_30d[-7:]

        recent_activity = (
            await session.execute(
                select(Transaction, User)
                .join(User, Transaction.user_id == User.id)
                .order_by(Transaction.id.desc())
                .limit(12)
            )
        ).all()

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
            "user_count": user_count,
            "active_today": active_today,
            "total_deposits": total_deposits,
            "total_withdrawals": total_withdrawals,
            "commission_earned": commission_earned,
            "bonus_given": bonus_given,
            "pending_count": pending_count,
            "total_main": total_main,
            "total_withdrawable": total_withdrawable,
            "total_bonus": total_bonus,
            "chart_7d": chart_7d,
            "chart_30d": chart_30d,
            "recent_activity": recent_activity,
            "rooms_summary": rooms_summary,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/transactions", response_class=HTMLResponse)
async def admin_transactions(
    request: Request,
    status: str = Query(default="pending"),
    q: Optional[str] = Query(default=None),
    method: str = Query(default="all"),
    sort: str = Query(default="newest"),
    page: int = Query(default=1, ge=1),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    get_csrf_token(request)
    status_filter = status if status in ("pending", "approved", "rejected", "all") else "pending"
    method_filter = method if method in ("all", "telebirr", "cbe_birr", "cbe") else "all"
    sort_key = sort if sort in ("newest", "oldest", "amount_desc", "amount_asc") else "newest"
    search_q = (q or "").strip()
    per_page = 25

    async with async_session_factory() as session:
        pending_count = int(
            await session.scalar(select(func.count(Transaction.id)).where(Transaction.status == "pending")) or 0
        )
        stmt = (
            select(Transaction, User)
            .join(User, Transaction.user_id == User.id)
            .where(Transaction.type.in_(["deposit", "withdrawal"]))
        )
        count_stmt = (
            select(func.count(Transaction.id))
            .join(User, Transaction.user_id == User.id)
            .where(Transaction.type.in_(["deposit", "withdrawal"]))
        )
        if status_filter != "all":
            stmt = stmt.where(Transaction.status == status_filter)
            count_stmt = count_stmt.where(Transaction.status == status_filter)
        if method_filter != "all":
            stmt = stmt.where(Transaction.method == method_filter)
            count_stmt = count_stmt.where(Transaction.method == method_filter)
        if search_q:
            like = f"%{search_q}%"
            flt = or_(
                User.full_name.ilike(like),
                User.phone_number.ilike(like),
                Transaction.reference_id.ilike(like),
                Transaction.account_number.ilike(like),
            )
            stmt = stmt.where(flt)
            count_stmt = count_stmt.where(flt)

        total_rows = int(await session.scalar(count_stmt) or 0)
        total_pages = max(1, (total_rows + per_page - 1) // per_page)
        cur_page = min(page, total_pages)

        order_col = {
            "newest": Transaction.id.desc(),
            "oldest": Transaction.id.asc(),
            "amount_desc": Transaction.amount.desc(),
            "amount_asc": Transaction.amount.asc(),
        }[sort_key]

        rows = (
            await session.execute(
                stmt.order_by(order_col).offset((cur_page - 1) * per_page).limit(per_page)
            )
        ).all()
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
            "pending_count": pending_count,
            "status_filter": status_filter,
            "method_filter": method_filter,
            "sort_key": sort_key,
            "search_q": search_q,
            "page": cur_page,
            "total_pages": total_pages,
            "total_rows": total_rows,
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
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    from deposit_verifier import reverify_pending_deposit

    bot = getattr(request.app.state, "bot", None)
    _, msg = await reverify_pending_deposit(tx_id, bot=bot)
    request.session["flash"] = msg
    target = next_url if next_url.startswith("/admin") else "/admin/transactions?status=pending"
    return RedirectResponse(url=target, status_code=303)


@admin_router.get("/users", response_class=HTMLResponse)
async def admin_users(
    request: Request,
    q: Optional[str] = Query(default=None),
    status: str = Query(default="active"),
    sort: str = Query(default="newest"),
    page: int = Query(default=1, ge=1),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    get_csrf_token(request)
    search_q = (q or "").strip()
    status_filter = status if status in ("all", "active", "banned", "deleted") else "active"
    sort_key = sort if sort in ("newest", "main_desc", "winning_desc", "bonus_desc") else "newest"
    per_page = 25

    async with async_session_factory() as session:
        pending_count = int(
            await session.scalar(select(func.count(Transaction.id)).where(Transaction.status == "pending")) or 0
        )
        user_stmt = select(User)
        count_stmt = select(func.count(User.id))

        if status_filter == "active":
            flt_st = and_(User.is_deleted == False, User.is_banned == False)  # noqa: E712
        elif status_filter == "banned":
            flt_st = and_(User.is_deleted == False, User.is_banned == True)  # noqa: E712
        elif status_filter == "deleted":
            flt_st = User.is_deleted == True  # noqa: E712
        else:
            flt_st = None

        if flt_st is not None:
            user_stmt = user_stmt.where(flt_st)
            count_stmt = count_stmt.where(flt_st)

        if search_q:
            like_pattern = f"%{search_q}%"
            filters = [
                User.full_name.ilike(like_pattern),
                User.username.ilike(like_pattern),
                User.phone_number.ilike(like_pattern),
            ]
            if search_q.isdigit():
                filters.append(User.telegram_id == int(search_q))
            q_flt = or_(*filters)
            user_stmt = user_stmt.where(q_flt)
            count_stmt = count_stmt.where(q_flt)

        total_rows = int(await session.scalar(count_stmt) or 0)
        total_pages = max(1, (total_rows + per_page - 1) // per_page)
        cur_page = min(page, total_pages)

        order_col = {
            "newest": User.id.desc(),
            "main_desc": User.main_balance.desc(),
            "winning_desc": User.withdrawable_balance.desc(),
            "bonus_desc": User.bonus_balance.desc(),
        }[sort_key]

        users = (
            await session.scalars(user_stmt.order_by(order_col).offset((cur_page - 1) * per_page).limit(per_page))
        ).all()

    return templates.TemplateResponse(
        request,
        "admin_users.html",
        {
            "active_tab": "users",
            "pending_count": pending_count,
            "users": users,
            "search_q": search_q,
            "status_filter": status_filter,
            "sort_key": sort_key,
            "page": cur_page,
            "total_pages": total_pages,
            "total_rows": total_rows,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/api/users/{user_id}")
async def admin_api_user_detail(request: Request, user_id: int):
    if not is_admin_authenticated(request):
        return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            return JSONResponse({"ok": False, "detail": "User not found"}, status_code=404)
        txs = (
            await session.scalars(
                select(Transaction).where(Transaction.user_id == user.id).order_by(Transaction.id.desc()).limit(30)
            )
        ).all()
    return {
        "ok": True,
        "user": {
            "id": user.id,
            "telegram_id": user.telegram_id,
            "username": user.username,
            "full_name": user.full_name,
            "phone_number": user.phone_number,
            "language": user.language,
            "main_balance": user.main_balance,
            "withdrawable_balance": user.withdrawable_balance,
            "bonus_balance": user.bonus_balance,
            "bonus_wager_required": user.bonus_wager_required,
            "bonus_wagered": user.bonus_wagered,
            "locked_balance": user.locked_balance,
            "is_banned": user.is_banned,
            "is_deleted": user.is_deleted,
            "created_at": _dt_to_iso(user.created_at),
        },
        "transactions": [
            {
                "id": tx.id,
                "type": tx.type,
                "amount": tx.amount,
                "balance_type": tx.balance_type,
                "method": tx.method,
                "reference_id": tx.reference_id,
                "status": tx.status,
                "admin_note": tx.admin_note,
                "created_at": _dt_to_iso(tx.created_at),
            }
            for tx in txs
        ],
    }


@admin_router.get("/promos", response_class=HTMLResponse)
async def admin_promos(
    request: Request,
    q: Optional[str] = Query(default=None),
    status: str = Query(default="all"),
    page: int = Query(default=1, ge=1),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    get_csrf_token(request)
    search_q = (q or "").strip().upper()
    status_filter = status if status in ("all", "active", "inactive") else "all"
    per_page = 25

    async with async_session_factory() as session:
        pending_count = int(
            await session.scalar(select(func.count(Transaction.id)).where(Transaction.status == "pending")) or 0
        )
        stmt = select(PromoCode)
        count_stmt = select(func.count(PromoCode.id))
        if status_filter == "active":
            stmt = stmt.where(PromoCode.is_active == True)  # noqa: E712
            count_stmt = count_stmt.where(PromoCode.is_active == True)  # noqa: E712
        elif status_filter == "inactive":
            stmt = stmt.where(PromoCode.is_active == False)  # noqa: E712
            count_stmt = count_stmt.where(PromoCode.is_active == False)  # noqa: E712
        if search_q:
            stmt = stmt.where(PromoCode.code.ilike(f"%{search_q}%"))
            count_stmt = count_stmt.where(PromoCode.code.ilike(f"%{search_q}%"))

        total_rows = int(await session.scalar(count_stmt) or 0)
        total_pages = max(1, (total_rows + per_page - 1) // per_page)
        cur_page = min(page, total_pages)
        promos = (
            await session.scalars(
                stmt.order_by(PromoCode.id.desc()).offset((cur_page - 1) * per_page).limit(per_page)
            )
        ).all()

    return templates.TemplateResponse(
        request,
        "admin_promos.html",
        {
            "active_tab": "promos",
            "pending_count": pending_count,
            "promos": promos,
            "search_q": search_q,
            "status_filter": status_filter,
            "page": cur_page,
            "total_pages": total_pages,
            "total_rows": total_rows,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/api/promos/{promo_id}/redemptions")
async def admin_api_promo_redemptions(request: Request, promo_id: int):
    if not is_admin_authenticated(request):
        return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
    async with async_session_factory() as session:
        promo = await session.scalar(select(PromoCode).where(PromoCode.id == promo_id))
        if promo is None:
            return JSONResponse({"ok": False, "detail": "Promo code not found"}, status_code=404)
        rows = (
            await session.execute(
                select(PromoRedemption, User)
                .join(User, PromoRedemption.user_id == User.id)
                .where(PromoRedemption.promo_id == promo_id)
                .order_by(PromoRedemption.id.desc())
                .limit(100)
            )
        ).all()
    return {
        "ok": True,
        "promo": {"id": promo.id, "code": promo.code, "amount": promo.amount},
        "redemptions": [
            {
                "id": r.id,
                "user_name": u.full_name,
                "telegram_id": u.telegram_id,
                "phone_number": r.phone_number or u.phone_number or "—",
                "redeemed_at": _dt_to_iso(r.redeemed_at),
            }
            for r, u in rows
        ],
    }


@admin_router.get("/settings", response_class=HTMLResponse)
async def admin_settings_page(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    get_csrf_token(request)
    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        settings_rows = (await session.scalars(select(SystemSetting))).all()
        raw_settings = {s.key: s.value for s in settings_rows}
        has_relay_secret = bool(raw_settings.get("receipt_relay_secret", "").strip())
        # Never send the stored secret value back to the browser
        raw_settings.pop("receipt_relay_secret", None)

        eligible_broadcast_count = await session.scalar(
            select(func.count(User.id)).where(
                User.is_banned == False,  # noqa: E712
                User.broadcast_opt_out == False,  # noqa: E712
            )
        )
        opted_out_count = await session.scalar(
            select(func.count(User.id)).where(User.broadcast_opt_out == True)  # noqa: E712
        )
        audit_logs = (
            await session.scalars(
                select(SettingAuditLog).order_by(SettingAuditLog.id.desc()).limit(25)
            )
        ).all()
        money_audit_logs = (
            await session.scalars(
                select(AdminAuditLog).order_by(AdminAuditLog.id.desc()).limit(30)
            )
        ).all()

    return templates.TemplateResponse(
        request,
        "admin_settings.html",
        {
            "active_tab": "settings",
            "pending_count": int(pending_count or 0),
            "sys_settings": raw_settings,
            "has_relay_secret": has_relay_secret,
            "eligible_broadcast_count": int(eligible_broadcast_count or 0),
            "opted_out_count": int(opted_out_count or 0),
            "audit_logs": audit_logs,
            "money_audit_logs": money_audit_logs,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.post("/tx/{tx_id}/decide")
async def admin_decide_tx(
    request: Request,
    tx_id: int,
    decision: str = Form(...),
    reason: str = Form(""),
    next_url: str = Form("/admin/transactions"),
    csrf_token: Optional[str] = Form(default=None),
):
    is_ajax = "application/json" in request.headers.get("Accept", "")
    if not is_admin_authenticated(request):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Invalid CSRF token"}, status_code=403)
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    approve = decision == "approve"
    clean_reason = (reason or "").strip()
    if not approve and not clean_reason:
        msg = "A rejection reason is required."
        if is_ajax:
            return JSONResponse({"ok": False, "detail": msg}, status_code=400)
        request.session["flash"] = msg
        return RedirectResponse(url="/admin/transactions", status_code=303)

    bot = getattr(request.app.state, "bot", None)
    note = clean_reason if not approve else (clean_reason or "Approved by admin")
    ok, msg = await process_transaction_decision(tx_id, approve=approve, bot=bot, admin_note=note)
    if ok:
        async with async_session_factory() as session:
            session.add(
                AdminAuditLog(
                    action_type="tx_decision",
                    target_ref=f"tx#{tx_id}",
                    summary=f"Transaction #{tx_id} {'approved' if approve else 'rejected'}",
                    old_value="pending",
                    new_value="approved" if approve else "rejected",
                    reason=note,
                    admin_ip=_client_ip(request),
                )
            )
            await session.commit()

    if is_ajax:
        return JSONResponse({"ok": ok, "message": msg, "detail": msg}, status_code=200 if ok else 400)
    request.session["flash"] = msg
    target = next_url if next_url.startswith("/admin") else "/admin/transactions"
    return RedirectResponse(url=target, status_code=303)


def _parse_float_range(raw: str, name: str, min_v: float, max_v: float) -> float:
    try:
        val = float((raw or "").strip())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} must be a valid number.")
    if val < min_v or val > max_v:
        raise HTTPException(status_code=400, detail=f"{name} must be between {min_v} and {max_v}.")
    return val


def _validate_http_url(raw: str, name: str, required: bool = False) -> str:
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        if required:
            raise HTTPException(status_code=400, detail=f"{name} is required.")
        return ""
    if not cleaned.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail=f"{name} must start with http:// or https://.")
    return cleaned


@admin_router.post("/settings")
async def admin_update_settings(
    request: Request,
    csrf_token: Optional[str] = Form(default=None),
    house_commission_pct: str = Form(...),
    welcome_bonus: str = Form("25"),
    welcome_bonus_enabled: Optional[str] = Form(default=None),
    deposit_bonus_enabled: Optional[str] = Form(default=None),
    deposit_bonus_pct: str = Form("50"),
    deposit_bonus_max_etb: str = Form("500"),
    deposit_bonus_min_deposit_etb: str = Form("20"),
    bonus_wagering_multiplier: str = Form("1"),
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
    clear_relay_secret: Optional[str] = Form(default=None),
    withdraw_registered_phone_only: Optional[str] = Form(default=None),
    confirm_password: str = Form(""),
):
    is_ajax = "application/json" in request.headers.get("Accept", "")
    if not is_admin_authenticated(request):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
        return RedirectResponse(url="/admin/login", status_code=303)

    if not _verify_csrf(request, csrf_token):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Invalid CSRF token"}, status_code=403)
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    try:
        comm = _parse_float_range(house_commission_pct, "House Commission (%)", 0.0, 50.0)
        wb = _parse_float_range(welcome_bonus, "Welcome Bonus (ETB)", 0.0, 10000.0)
        db_pct = _parse_float_range(deposit_bonus_pct, "Deposit Bonus (%)", 0.0, 500.0)
        db_max = _parse_float_range(deposit_bonus_max_etb, "Deposit Bonus Max (ETB)", 0.0, 100000.0)
        db_min = _parse_float_range(deposit_bonus_min_deposit_etb, "Deposit Bonus Min Deposit (ETB)", 1.0, 100000.0)
        wager_mult = _parse_float_range(bonus_wagering_multiplier, "Wagering Requirement (x)", 0.0, 50.0)
        ref_b = _parse_float_range(referral_bonus, "Referral Bonus (ETB)", 0.0, 10000.0)

        tb_url = _validate_http_url(telebirr_receipt_base_url, "TeleBirr Receipt Domain", required=True)
        cb_url = _validate_http_url(cbebirr_receipt_base_url, "CBE Birr Receipt Domain", required=True)
        relay_url_clean = _validate_http_url(receipt_relay_url, "Ethiopian Receipt API URL", required=False)

        secret_input = (receipt_relay_secret or "").strip()
        if secret_input and secret_input != "••••••••" and secret_input.lower() in _PLACEHOLDER_SECRETS:
            raise HTTPException(status_code=400, detail="Please choose a real Receipt Relay Secret (placeholder values are rejected).")
        if secret_input and secret_input != "••••••••" and len(secret_input) < 8:
            raise HTTPException(status_code=400, detail="Receipt Relay Secret must be at least 8 characters.")

        updates: Dict[str, str] = {
            "house_commission_pct": f"{comm:g}",
            "welcome_bonus": f"{wb:g}",
            "welcome_bonus_enabled": "true" if welcome_bonus_enabled == "true" else "false",
            "deposit_bonus_enabled": "true" if deposit_bonus_enabled == "true" else "false",
            "deposit_bonus_pct": f"{db_pct:g}",
            "deposit_bonus_max_etb": f"{db_max:g}",
            "deposit_bonus_min_deposit_etb": f"{db_min:g}",
            "bonus_wagering_multiplier": f"{wager_mult:g}",
            "referral_bonus": f"{ref_b:g}",
            "telebirr_number": telebirr_number.strip(),
            "telebirr_name": telebirr_name.strip(),
            "cbe_birr_number": cbe_birr_number.strip(),
            "cbe_birr_name": cbe_birr_name.strip(),
            "cbe_account": cbe_account.strip(),
            "cbe_name": cbe_name.strip(),
            "telebirr_receipt_base_url": tb_url,
            "cbebirr_receipt_base_url": cb_url,
            "receipt_relay_url": relay_url_clean,
            "withdraw_registered_phone_only": "true" if withdraw_registered_phone_only == "true" else "false",
        }
        for pk in _PAYMENT_SETTING_KEYS:
            if not updates[pk]:
                raise HTTPException(status_code=400, detail=f"{pk} cannot be empty.")

        ip = _client_ip(request)
        async with async_session_factory() as session:
            existing_rows = (await session.scalars(select(SystemSetting))).all()
            existing_map = {r.key: r for r in existing_rows}

            secret_changing = (clear_relay_secret == "true") or (
                bool(secret_input) and secret_input != "••••••••"
            )
            payment_changing = any(
                (existing_map[k].value if k in existing_map else "") != updates[k]
                for k in _PAYMENT_SETTING_KEYS
            )
            if secret_changing or payment_changing:
                if not hmac.compare_digest(confirm_password or "", settings.ADMIN_PASSWORD):
                    raise HTTPException(
                        status_code=403,
                        detail="Admin password confirmation is required to change Payment Accounts or Receipt Relay Secret.",
                    )

            if clear_relay_secret == "true":
                updates["receipt_relay_secret"] = ""
            elif secret_input and secret_input != "••••••••":
                updates["receipt_relay_secret"] = secret_input

            changed_count = 0
            for k, v in updates.items():
                row = existing_map.get(k)
                old_val = row.value if row else ""
                if old_val != v:
                    changed_count += 1
                    session.add(
                        SettingAuditLog(
                            setting_key=k,
                            old_value="[REDACTED]" if k == "receipt_relay_secret" else old_val,
                            new_value="[REDACTED]" if k == "receipt_relay_secret" else v,
                            admin_ip=ip,
                        )
                    )
                if row:
                    row.value = v
                else:
                    session.add(SystemSetting(key=k, value=v))
            await session.commit()
    except HTTPException as exc:
        if is_ajax:
            return JSONResponse({"ok": False, "detail": exc.detail}, status_code=exc.status_code)
        request.session["flash"] = f"Error: {exc.detail}"
        return RedirectResponse(url="/admin/settings", status_code=303)

    await game_manager.refresh_commission()
    msg = f"Settings saved ({changed_count} updated)." if changed_count else "Settings saved (no changes)."
    if is_ajax:
        return JSONResponse({"ok": True, "message": msg, "changed": changed_count})
    request.session["flash"] = msg
    return RedirectResponse(url="/admin/settings", status_code=303)


@admin_router.post("/promos")
async def admin_create_promo(
    request: Request,
    code: str = Form(...),
    amount: float = Form(...),
    max_uses: int = Form(100),
    expires_at: str = Form(""),
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    clean_code = code.strip().upper()
    if not clean_code or len(clean_code) > 64 or amount <= 0 or max_uses < 1:
        request.session["flash"] = "Invalid promo code parameters."
        return RedirectResponse(url="/admin/promos", status_code=303)

    exp_dt: Optional[datetime] = None
    if (expires_at or "").strip():
        try:
            exp_dt = datetime.fromisoformat(expires_at.strip())
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
        except ValueError:
            request.session["flash"] = "Invalid expiry date format."
            return RedirectResponse(url="/admin/promos", status_code=303)

    async with async_session_factory() as session:
        existing = await session.scalar(select(PromoCode).where(PromoCode.code == clean_code))
        if existing:
            request.session["flash"] = f"Promo {clean_code} already exists."
        else:
            session.add(
                PromoCode(
                    code=clean_code,
                    amount=round(amount, 2),
                    max_uses=max_uses,
                    expires_at=exp_dt,
                    is_active=True,
                )
            )
            session.add(
                AdminAuditLog(
                    action_type="promo_create",
                    target_ref=clean_code,
                    summary=f"Created promo {clean_code}: {amount:.2f} ETB x {max_uses}",
                    new_value=f"{amount:.2f} ETB x {max_uses}",
                    admin_ip=_client_ip(request),
                )
            )
            await session.commit()
            request.session["flash"] = f"Promo {clean_code} created."
    return RedirectResponse(url="/admin/promos", status_code=303)


@admin_router.post("/promos/{promo_id}/edit")
async def admin_edit_promo(
    request: Request,
    promo_id: int,
    amount: float = Form(...),
    max_uses: int = Form(...),
    expires_at: str = Form(""),
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    exp_dt: Optional[datetime] = None
    if (expires_at or "").strip():
        exp_dt = datetime.fromisoformat(expires_at.strip())
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)

    async with async_session_factory() as session:
        promo = await session.scalar(select(PromoCode).where(PromoCode.id == promo_id))
        if promo is None:
            request.session["flash"] = "Promo code not found."
            return RedirectResponse(url="/admin/promos", status_code=303)
        old_desc = f"{promo.amount:.2f} ETB x {promo.max_uses}"
        promo.amount = round(max(0.01, amount), 2)
        promo.max_uses = max(promo.current_uses, max_uses)
        promo.expires_at = exp_dt
        session.add(
            AdminAuditLog(
                action_type="promo_edit",
                target_ref=promo.code,
                summary=f"Edited promo {promo.code}",
                old_value=old_desc,
                new_value=f"{promo.amount:.2f} ETB x {promo.max_uses}",
                admin_ip=_client_ip(request),
            )
        )
        await session.commit()
        request.session["flash"] = f"Promo {promo.code} updated."
    return RedirectResponse(url="/admin/promos", status_code=303)


@admin_router.post("/promos/{promo_id}/toggle")
async def admin_toggle_promo(
    request: Request,
    promo_id: int,
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    async with async_session_factory() as session:
        promo = await session.scalar(select(PromoCode).where(PromoCode.id == promo_id))
        if promo is None:
            request.session["flash"] = "Promo code not found."
            return RedirectResponse(url="/admin/promos", status_code=303)
        promo.is_active = not promo.is_active
        state_str = "activated" if promo.is_active else "deactivated"
        session.add(
            AdminAuditLog(
                action_type="promo_toggle",
                target_ref=promo.code,
                summary=f"Promo {promo.code} {state_str}",
                new_value=state_str,
                admin_ip=_client_ip(request),
            )
        )
        await session.commit()
        request.session["flash"] = f"Promo {promo.code} {state_str}."
    return RedirectResponse(url="/admin/promos", status_code=303)


@admin_router.post("/broadcast")
async def admin_broadcast(
    request: Request,
    message_text: str = Form(...),
    image_url: str = Form(""),
    image_file: Optional[UploadFile] = File(default=None),
    mode: str = Form("all"),
    csrf_token: Optional[str] = Form(default=None),
):
    is_ajax = "application/json" in request.headers.get("Accept", "")
    if not is_admin_authenticated(request):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
        return RedirectResponse(url="/admin/login", status_code=303)

    if not _verify_csrf(request, csrf_token):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Invalid CSRF token"}, status_code=403)
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    clean_msg = (message_text or "").strip()
    if not clean_msg:
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Message cannot be empty."}, status_code=400)
        request.session["flash"] = "Broadcast message cannot be empty."
        return RedirectResponse(url="/admin/settings", status_code=303)

    clean_img = (image_url or "").strip()
    photo_bytes: Optional[bytes] = None
    photo_filename = "broadcast.jpg"
    if image_file is not None and image_file.filename:
        raw_bytes = await image_file.read()
        if raw_bytes:
            if len(raw_bytes) > 5 * 1024 * 1024:
                msg = "Uploaded image must be 5 MB or smaller."
                if is_ajax:
                    return JSONResponse({"ok": False, "detail": msg}, status_code=400)
                request.session["flash"] = msg
                return RedirectResponse(url="/admin/settings", status_code=303)
            ct = (image_file.content_type or "").lower()
            fname_low = image_file.filename.lower()
            if not (ct.startswith("image/") or fname_low.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))):
                msg = "Uploaded file must be a valid image (PNG, JPG, WEBP, or GIF)."
                if is_ajax:
                    return JSONResponse({"ok": False, "detail": msg}, status_code=400)
                request.session["flash"] = msg
                return RedirectResponse(url="/admin/settings", status_code=303)
            photo_bytes = raw_bytes
            photo_filename = image_file.filename

    if not photo_bytes and clean_img and not clean_img.startswith(("http://", "https://")):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Image URL must start with http:// or https://."}, status_code=400)
        request.session["flash"] = "Image URL must start with http:// or https://."
        return RedirectResponse(url="/admin/settings", status_code=303)

    bot = getattr(request.app.state, "bot", None)
    if bot is None:
        msg = "Bot is not active (check BOT_TOKEN in .env)."
        if is_ajax:
            return JSONResponse({"ok": False, "detail": msg}, status_code=400)
        request.session["flash"] = msg
        return RedirectResponse(url="/admin/settings", status_code=303)

    is_test = (mode or "").strip().lower() == "test"
    skipped_opt_out = 0
    if is_test:
        tg_ids = settings.admin_id_list
        if not tg_ids:
            msg = "No ADMIN_IDS configured in .env for test broadcast."
            if is_ajax:
                return JSONResponse({"ok": False, "detail": msg}, status_code=400)
            request.session["flash"] = msg
            return RedirectResponse(url="/admin/settings", status_code=303)
    else:
        async with async_session_factory() as session:
            tg_ids = (
                await session.scalars(
                    select(User.telegram_id).where(
                        User.is_banned == False,  # noqa: E712
                        User.broadcast_opt_out == False,  # noqa: E712
                    )
                )
            ).all()
            skipped_opt_out = int(
                (
                    await session.scalar(
                        select(func.count(User.id)).where(User.broadcast_opt_out == True)  # noqa: E712
                    )
                )
                or 0
            )

    from aiogram.types import BufferedInputFile

    sent = 0
    failed = 0
    for idx, tg_id in enumerate(tg_ids):
        try:
            if photo_bytes:
                await bot.send_photo(
                    tg_id,
                    photo=BufferedInputFile(photo_bytes, filename=photo_filename),
                    caption=clean_msg,
                    parse_mode="HTML",
                )
            elif clean_img:
                await bot.send_photo(tg_id, photo=clean_img, caption=clean_msg, parse_mode="HTML")
            else:
                await bot.send_message(tg_id, clean_msg, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        if idx < len(tg_ids) - 1:
            await asyncio.sleep(0.05)  # Rate limit ~20 msg/s

    label = "Test broadcast" if is_test else "Broadcast"
    summary = f"{label} complete: {sent} sent, {failed} failed" + (
        f", {skipped_opt_out} opted-out skipped." if not is_test else "."
    )
    if is_ajax:
        return JSONResponse(
            {
                "ok": True,
                "message": summary,
                "sent": sent,
                "failed": failed,
                "skipped_opt_out": skipped_opt_out,
            }
        )
    request.session["flash"] = summary
    return RedirectResponse(url="/admin/settings", status_code=303)


@admin_router.post("/users/{user_id}/balance")
async def admin_adjust_user_balance(
    request: Request,
    user_id: int,
    amount: float = Form(...),
    balance_type: str = Form("main"),
    reason: str = Form(""),
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    clean_reason = (reason or "").strip()
    if not clean_reason:
        request.session["flash"] = "A reason is required for balance adjustments."
        return RedirectResponse(url="/admin/users", status_code=303)

    bal_type = balance_type if balance_type in ("main", "winning", "bonus") else "main"
    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin/users", status_code=303)

        if bal_type == "bonus":
            old_val = user.bonus_balance
            new_val = round(user.bonus_balance + amount, 2)
            if new_val < 0:
                request.session["flash"] = "Cannot reduce bonus balance below 0."
                return RedirectResponse(url="/admin/users", status_code=303)
            user.bonus_balance = new_val
        elif bal_type == "winning":
            old_val = user.withdrawable_balance
            new_val = round(user.withdrawable_balance + amount, 2)
            if new_val < 0 or round(user.main_balance + amount, 2) < 0:
                request.session["flash"] = "Cannot reduce winning/main balance below 0."
                return RedirectResponse(url="/admin/users", status_code=303)
            user.withdrawable_balance = new_val
            user.main_balance = round(user.main_balance + amount, 2)
        else:
            old_val = user.main_balance
            new_val = round(user.main_balance + amount, 2)
            if new_val < 0:
                request.session["flash"] = "Cannot reduce main balance below 0."
                return RedirectResponse(url="/admin/users", status_code=303)
            user.main_balance = new_val
            user.withdrawable_balance = round(min(user.withdrawable_balance, user.main_balance), 2)

        session.add(
            Transaction(
                user_id=user.id,
                type="admin_adjust",
                amount=amount,
                balance_type=bal_type,
                status="completed",
                reference_id="web_admin",
                admin_note=clean_reason,
            )
        )
        session.add(
            AdminAuditLog(
                action_type="balance_adjust",
                target_ref=f"user#{user.id} ({user.telegram_id})",
                summary=f"Adjusted {user.full_name} {bal_type} balance",
                old_value=f"{old_val:.2f} ETB",
                new_value=f"{new_val:.2f} ETB",
                reason=clean_reason,
                admin_ip=_client_ip(request),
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
                f"Admin adjusted your <b>{bal_type}</b> balance: <b>{sign}{amount:.2f} ETB</b>.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    sign = "+" if amount > 0 else ""
    request.session["flash"] = f"Updated {full_name} ({bal_type}): {sign}{amount:.2f} ETB."
    return RedirectResponse(url="/admin/users", status_code=303)


@admin_router.post("/users/{user_id}/toggle-ban")
async def admin_toggle_user_ban(
    request: Request,
    user_id: int,
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin/users", status_code=303)
        user.is_banned = not user.is_banned
        status_word = "banned" if user.is_banned else "unbanned"
        full_name = user.full_name
        session.add(
            AdminAuditLog(
                action_type="user_ban",
                target_ref=f"user#{user.id}",
                summary=f"User {full_name} {status_word}",
                new_value=status_word,
                admin_ip=_client_ip(request),
            )
        )
        await session.commit()

    request.session["flash"] = f"User {full_name} has been {status_word}."
    return RedirectResponse(url="/admin/users", status_code=303)


@admin_router.post("/users/{user_id}/delete")
async def admin_delete_user(
    request: Request,
    user_id: int,
    csrf_token: Optional[str] = Form(default=None),
):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if not _verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    async with async_session_factory() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None:
            request.session["flash"] = "User not found."
            return RedirectResponse(url="/admin/users", status_code=303)

        full_name = user.full_name
        user.is_deleted = True
        user.is_banned = True
        user.deleted_at = datetime.now(timezone.utc)
        session.add(
            AdminAuditLog(
                action_type="user_delete",
                target_ref=f"user#{user.id} ({user.telegram_id})",
                summary=f"Soft-deleted user {full_name} (financial records preserved)",
                new_value="deleted",
                admin_ip=_client_ip(request),
            )
        )
        await session.commit()

    request.session["flash"] = f"User {full_name} soft-deleted (financial records preserved)."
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


def _backups_dir():
    bdir = DATA_DIR / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    return bdir


async def _build_backup_payload() -> Dict[str, Any]:
    async with async_session_factory() as session:
        settings_rows = (await session.scalars(select(SystemSetting))).all()
        users = (await session.scalars(select(User).order_by(User.id))).all()
        promos = (await session.scalars(select(PromoCode).order_by(PromoCode.id))).all()
        redemptions = (await session.scalars(select(PromoRedemption).order_by(PromoRedemption.id))).all()
        txs = (await session.scalars(select(Transaction).order_by(Transaction.id))).all()
        rounds = (await session.scalars(select(GameRound).order_by(GameRound.id))).all()
        cards = (await session.scalars(select(GameCard).order_by(GameCard.id))).all()
        audits = (await session.scalars(select(SettingAuditLog).order_by(SettingAuditLog.id))).all()
        admin_audits = (await session.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id))).all()

    return {
        "version": 2,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "data_dir": str(DATA_DIR),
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
                    "withdrawable_balance": u.withdrawable_balance,
                    "bonus_balance": u.bonus_balance,
                    "bonus_wager_required": u.bonus_wager_required,
                    "bonus_wagered": u.bonus_wagered,
                    "locked_balance": u.locked_balance,
                    "referred_by": u.referred_by,
                    "referral_bonus_paid": u.referral_bonus_paid,
                    "broadcast_opt_out": u.broadcast_opt_out,
                    "is_banned": u.is_banned,
                    "is_deleted": u.is_deleted,
                    "deleted_at": _dt_to_iso(u.deleted_at),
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
                    "expires_at": _dt_to_iso(p.expires_at),
                    "created_at": _dt_to_iso(p.created_at),
                }
                for p in promos
            ],
            "promo_redemptions": [
                {
                    "id": r.id,
                    "user_id": r.user_id,
                    "promo_id": r.promo_id,
                    "phone_number": r.phone_number,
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
            "setting_audit_logs": [
                {
                    "id": al.id,
                    "setting_key": al.setting_key,
                    "old_value": al.old_value,
                    "new_value": al.new_value,
                    "admin_ip": al.admin_ip,
                    "created_at": _dt_to_iso(al.created_at),
                }
                for al in audits
            ],
            "admin_audit_logs": [
                {
                    "id": aal.id,
                    "action_type": aal.action_type,
                    "target_ref": aal.target_ref,
                    "summary": aal.summary,
                    "old_value": aal.old_value,
                    "new_value": aal.new_value,
                    "reason": aal.reason,
                    "admin_ip": aal.admin_ip,
                    "created_at": _dt_to_iso(aal.created_at),
                }
                for aal in admin_audits
            ],
        },
    }


@admin_router.get("/backup", response_class=HTMLResponse)
async def admin_backup_page(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    get_csrf_token(request)
    async with async_session_factory() as session:
        pending_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.status == "pending")
        )
        counts = {
            "users": int(await session.scalar(select(func.count(User.id))) or 0),
            "transactions": int(await session.scalar(select(func.count(Transaction.id))) or 0),
            "promos": int(await session.scalar(select(func.count(PromoCode.id))) or 0),
            "rounds": int(await session.scalar(select(func.count(GameRound.id))) or 0),
            "audit_logs": int(await session.scalar(select(func.count(SettingAuditLog.id))) or 0),
        }

    db_size_kb = round(DEFAULT_DB_PATH.stat().st_size / 1024.0, 1) if DEFAULT_DB_PATH.exists() else 0.0
    storage_info = {
        "data_dir": str(DATA_DIR),
        "db_path": str(DEFAULT_DB_PATH),
        "db_size_kb": db_size_kb,
        "is_persistent_mount": str(DATA_DIR).startswith("/var/data"),
    }

    bdir = _backups_dir()
    history_files = []
    for p in sorted(bdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:20]:
        st = p.stat()
        history_files.append(
            {
                "name": p.name,
                "size_kb": round(st.st_size / 1024.0, 1),
                "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            }
        )

    return templates.TemplateResponse(
        request,
        "admin_backup.html",
        {
            "active_tab": "backup",
            "pending_count": int(pending_count or 0),
            "counts": counts,
            "storage_info": storage_info,
            "history_files": history_files,
            "flash": request.session.pop("flash", None),
        },
    )


@admin_router.get("/backup/export")
async def admin_backup_export(request: Request):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    payload = await _build_backup_payload()
    content_str = json.dumps(payload, ensure_ascii=False, indent=2)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"jebena_bingo_backup_{ts}.json"
    (_backups_dir() / filename).write_text(content_str, encoding="utf-8")
    return Response(
        content=content_str,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@admin_router.get("/backup/history/{filename}")
async def admin_backup_history_download(request: Request, filename: str):
    if not is_admin_authenticated(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    if "/" in filename or "\\" in filename or ".." in filename or not filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="Invalid backup filename")
    target = _backups_dir() / filename
    if not target.exists():
        raise HTTPException(status_code=404, detail="Backup file not found")
    return Response(
        content=target.read_bytes(),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _validate_backup_payload(data: Any) -> Dict[str, list]:
    if not isinstance(data, dict):
        raise ValueError("Backup root must be a JSON object.")
    tables = data.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("Missing 'tables' object in backup file.")

    required_lists = ["system_settings", "users", "promo_codes", "transactions", "game_rounds", "game_cards"]
    for t_name in required_lists:
        if t_name not in tables or not isinstance(tables[t_name], list):
            raise ValueError(f"Missing or invalid '{t_name}' list in backup.")

    for idx, s in enumerate(tables["system_settings"]):
        if not isinstance(s, dict) or not s.get("key") or "value" not in s:
            raise ValueError(f"Invalid system_settings entry at index {idx}.")
    for idx, u in enumerate(tables["users"]):
        if not isinstance(u, dict) or "id" not in u or "telegram_id" not in u or not u.get("full_name"):
            raise ValueError(f"Invalid user entry at index {idx}.")
    for idx, p in enumerate(tables["promo_codes"]):
        if not isinstance(p, dict) or "id" not in p or not p.get("code") or "amount" not in p or "max_uses" not in p:
            raise ValueError(f"Invalid promo_codes entry at index {idx}.")
    for idx, tx in enumerate(tables["transactions"]):
        if not isinstance(tx, dict) or "id" not in tx or "user_id" not in tx or not tx.get("type") or "amount" not in tx:
            raise ValueError(f"Invalid transaction entry at index {idx}.")
    for idx, gr in enumerate(tables["game_rounds"]):
        if not isinstance(gr, dict) or "id" not in gr or "stake_amount" not in gr:
            raise ValueError(f"Invalid game_rounds entry at index {idx}.")
    for idx, gc in enumerate(tables["game_cards"]):
        if not isinstance(gc, dict) or "id" not in gc or "round_id" not in gc or "user_id" not in gc or "grid_data" not in gc:
            raise ValueError(f"Invalid game_cards entry at index {idx}.")
    return tables


@admin_router.post("/backup/import")
async def admin_backup_import(
    request: Request,
    backup_file: UploadFile = File(...),
    confirm_password: str = Form(""),
    csrf_token: Optional[str] = Form(default=None),
):
    is_ajax = "application/json" in request.headers.get("Accept", "")
    if not is_admin_authenticated(request):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
        return RedirectResponse(url="/admin/login", status_code=303)

    if not _verify_csrf(request, csrf_token):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Invalid CSRF token"}, status_code=403)
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not hmac.compare_digest(confirm_password or "", settings.ADMIN_PASSWORD):
        msg = "Admin password confirmation is required to restore a backup."
        if is_ajax:
            return JSONResponse({"ok": False, "detail": msg}, status_code=403)
        request.session["flash"] = msg
        return RedirectResponse(url="/admin/backup", status_code=303)

    try:
        raw_bytes = await backup_file.read()
        if not raw_bytes or len(raw_bytes) > 50 * 1024 * 1024:
            raise ValueError("Backup file is empty or exceeds 50 MB limit.")
        data = json.loads(raw_bytes.decode("utf-8"))
        tables = _validate_backup_payload(data)
    except Exception as exc:
        err_msg = f"Invalid backup file: {exc}"
        if is_ajax:
            return JSONResponse({"ok": False, "detail": err_msg}, status_code=400)
        request.session["flash"] = err_msg
        return RedirectResponse(url="/admin/backup", status_code=303)

    # Automatic pre-restore safety snapshot
    try:
        pre_payload = await _build_backup_payload()
        pre_ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        (_backups_dir() / f"pre_restore_{pre_ts}.json").write_text(
            json.dumps(pre_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass

    try:
        async with async_session_factory() as session:
            # Clear in reverse foreign-key order inside one atomic transaction
            await session.execute(delete(GameCard))
            await session.execute(delete(GameRound))
            await session.execute(delete(Transaction))
            await session.execute(delete(PromoRedemption))
            await session.execute(delete(PromoCode))
            await session.execute(delete(User))
            await session.execute(delete(SystemSetting))
            await session.execute(delete(SettingAuditLog))
            await session.execute(delete(AdminAuditLog))

            for s in tables.get("system_settings", []):
                session.add(SystemSetting(key=s["key"], value=str(s["value"])))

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
                        withdrawable_balance=u.get("withdrawable_balance", 0.0),
                        bonus_balance=u.get("bonus_balance", 0.0),
                        bonus_wager_required=u.get("bonus_wager_required", 0.0),
                        bonus_wagered=u.get("bonus_wagered", 0.0),
                        locked_balance=u.get("locked_balance", 0.0),
                        referred_by=u.get("referred_by"),
                        referral_bonus_paid=u.get("referral_bonus_paid", False),
                        broadcast_opt_out=u.get("broadcast_opt_out", False),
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

            for al in tables.get("setting_audit_logs", []):
                session.add(
                    SettingAuditLog(
                        id=al["id"],
                        setting_key=al["setting_key"],
                        old_value=al.get("old_value", ""),
                        new_value=al.get("new_value", ""),
                        admin_ip=al.get("admin_ip", ""),
                        created_at=_iso_to_dt(al.get("created_at")),
                    )
                )

            await session.commit()
    except Exception as exc:
        err_msg = f"Restore failed cleanly (no data changed): {exc}"
        if is_ajax:
            return JSONResponse({"ok": False, "detail": err_msg}, status_code=400)
        request.session["flash"] = err_msg
        return RedirectResponse(url="/admin/backup", status_code=303)

    # Re-initialize live rooms so active round IDs are fresh
    await game_manager.start()

    u_cnt = len(tables.get("users", []))
    tx_cnt = len(tables.get("transactions", []))
    ok_msg = f"Backup restored successfully ({u_cnt} users, {tx_cnt} transactions)."
    if is_ajax:
        return JSONResponse({"ok": True, "message": ok_msg, "users": u_cnt, "transactions": tx_cnt})
    request.session["flash"] = ok_msg
    return RedirectResponse(url="/admin/backup", status_code=303)


@admin_router.post("/backup/wipe")
async def admin_backup_wipe(
    request: Request,
    confirm_password: str = Form(""),
    confirm_phrase: str = Form(""),
    wipe_settings: str = Form("false"),
    csrf_token: Optional[str] = Form(default=None),
):
    is_ajax = "application/json" in request.headers.get("Accept", "")
    if not is_admin_authenticated(request):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Unauthorized"}, status_code=401)
        return RedirectResponse(url="/admin/login", status_code=303)

    if not _verify_csrf(request, csrf_token):
        if is_ajax:
            return JSONResponse({"ok": False, "detail": "Invalid CSRF token"}, status_code=403)
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not hmac.compare_digest(confirm_password or "", settings.ADMIN_PASSWORD):
        msg = "Admin password confirmation is required to wipe the database."
        if is_ajax:
            return JSONResponse({"ok": False, "detail": msg}, status_code=403)
        request.session["flash"] = msg
        return RedirectResponse(url="/admin/backup", status_code=303)

    if (confirm_phrase or "").strip().upper() != "WIPE ALL DATA":
        msg = "Please type WIPE ALL DATA to confirm."
        if is_ajax:
            return JSONResponse({"ok": False, "detail": msg}, status_code=400)
        request.session["flash"] = msg
        return RedirectResponse(url="/admin/backup", status_code=303)

    # Automatic pre-wipe safety snapshot
    snap_name = ""
    try:
        pre_payload = await _build_backup_payload()
        pre_ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        snap_name = f"pre_wipe_{pre_ts}.json"
        (_backups_dir() / snap_name).write_text(
            json.dumps(pre_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        snap_name = ""

    also_settings = (wipe_settings or "").strip().lower() in ("true", "1", "yes", "on")
    try:
        async with async_session_factory() as session:
            await session.execute(delete(GameCard))
            await session.execute(delete(GameRound))
            await session.execute(delete(Transaction))
            await session.execute(delete(PromoRedemption))
            await session.execute(delete(PromoCode))
            await session.execute(delete(User))
            await session.execute(delete(SettingAuditLog))
            await session.execute(delete(AdminAuditLog))
            if also_settings:
                await session.execute(delete(SystemSetting))

            session.add(
                AdminAuditLog(
                    action_type="database_wipe",
                    target_ref="database",
                    summary=f"Wiped all users & records (settings_wiped={also_settings}, snapshot={snap_name or 'none'})",
                    new_value="wiped",
                    admin_ip=_client_ip(request),
                )
            )
            await session.commit()
    except Exception as exc:
        err_msg = f"Database wipe failed: {exc}"
        if is_ajax:
            return JSONResponse({"ok": False, "detail": err_msg}, status_code=500)
        request.session["flash"] = err_msg
        return RedirectResponse(url="/admin/backup", status_code=303)

    await game_manager.start()
    ok_msg = "Database wiped cleanly." + (f" Safety snapshot saved: {snap_name}" if snap_name else "")
    if is_ajax:
        return JSONResponse({"ok": True, "message": ok_msg, "snapshot": snap_name})
    request.session["flash"] = ok_msg
    return RedirectResponse(url="/admin/backup", status_code=303)

import asyncio
import hmac
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, func, or_, select, update

from config import DATA_DIR, DEFAULT_DB_PATH, TEMPLATES_DIR, settings
from database import async_session_factory
from game_engine import game_manager
from models import (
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

    return templates.TemplateResponse(
        request,
        "admin_backup.html",
        {
            "active_tab": "backup",
            "pending_count": int(pending_count or 0),
            "counts": counts,
            "storage_info": storage_info,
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
        audits = (await session.scalars(select(SettingAuditLog).order_by(SettingAuditLog.id))).all()

    payload: Dict[str, Any] = {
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
        },
    }

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"jebena_bingo_backup_{ts}.json"
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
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

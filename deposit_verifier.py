"""
Automatic Deposit Receipt Verification for TeleBirr & CBE Birr.
Extracts Transaction IDs / receipt links from SMS or direct inputs, blocks duplicates,
fetches official receipts from admin-configured domains, and auto-credits verified deposits.
"""
from __future__ import annotations

import asyncio
import html as html_lib
import io
import re
import shutil
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
from pypdf import PdfReader
from sqlalchemy import func, select

from config import settings
from database import async_session_factory
from models import Transaction, User
from transactions_service import apply_deposit_bonus_if_eligible, get_setting_float, get_setting_str

_ORIG_HTTPX_ASYNC_CLIENT = httpx.AsyncClient
_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


async def _fetch_receipt_bytes(
    url: str,
    relay_url: str = "",
    relay_secret: str = "",
) -> Tuple[Optional[int], bytes, str, str]:
    """
    Fetch receipt URL:
    1) If an Ethiopian Receipt Relay URL is configured in Admin Settings, fetch through it
       so Render (US) can reach Ethio Telecom / CBE via an Ethiopian IP.
    2) Otherwise use curl (HTTP/2 + Chrome headers) with httpx.AsyncClient fallback.
    Returns: (status_code, body_bytes, content_type, error_reason)
    """
    req_headers = {
        "User-Agent": _CHROME_UA,
        "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.9",
        "Accept-Language": "en-US,en;q=0.9",
    }

    clean_relay = (relay_url or "").strip().rstrip("/")
    if clean_relay:
        from urllib.parse import quote
        sep = "&" if "?" in clean_relay else "?"
        if clean_relay.lower().endswith(".php"):
            relay_endpoint = f"{clean_relay}{sep}url={quote(url, safe='')}"
        else:
            relay_endpoint = f"{clean_relay}/fetch?url={quote(url, safe='')}"
        relay_headers = {"X-Relay-Secret": (relay_secret or "").strip()}
        last_err = ""
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(30.0, connect=12.0),
                    follow_redirects=True,
                ) as client:
                    resp = await client.get(relay_endpoint, headers=relay_headers)
                ct = resp.headers.get("content-type", "")
                if resp.status_code == 200 and resp.content:
                    return resp.status_code, resp.content, ct, ""
                detail = f"Relay HTTP {resp.status_code}"
                if "json" in ct.lower() and resp.content:
                    try:
                        err_json = resp.json()
                        if isinstance(err_json, dict) and err_json.get("error"):
                            detail = f"Relay HTTP {resp.status_code}: {err_json['error']}"
                    except Exception:
                        pass
                last_err = detail
                if resp.status_code not in (502, 503, 504) or attempt == 1:
                    return resp.status_code, resp.content or b"", ct, detail
            except Exception as exc:
                last_err = f"Relay unreachable: {type(exc).__name__}"
                if attempt == 1:
                    return None, b"", "", last_err
            await asyncio.sleep(0.8)
        return None, b"", "", last_err or "Relay unreachable"

    curl_bin = shutil.which("curl") or shutil.which("curl.exe")
    if httpx.AsyncClient is _ORIG_HTTPX_ASYNC_CLIENT and curl_bin:
        try:
            proc = await asyncio.create_subprocess_exec(
                curl_bin,
                "-sSL",
                "-m",
                "20",
                "--connect-timeout",
                "10",
                "-A",
                _CHROME_UA,
                "-H",
                "Accept: text/html,application/xhtml+xml,application/pdf,*/*;q=0.9",
                "-H",
                "Accept-Language: en-US,en;q=0.9",
                "-w",
                "\n__HTTP_CODE__:%{http_code}__CT__:%{content_type}",
                url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _stderr = await asyncio.wait_for(proc.communicate(), timeout=24.0)
            marker = b"\n__HTTP_CODE__:"
            idx = stdout.rfind(marker)
            if idx != -1:
                body = stdout[:idx]
                meta = stdout[idx + len(marker):].decode("utf-8", "ignore")
                m_meta = re.match(r"(\d+)__CT__:(.*)", meta.strip())
                code = int(m_meta.group(1)) if m_meta else 0
                ct = m_meta.group(2).strip() if m_meta else ""
                if code == 200 and body:
                    return code, body, ct, ""
                if code > 0:
                    return code, body, ct, f"Portal HTTP {code}"
        except Exception:
            pass

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=10.0),
            follow_redirects=True,
        ) as client:
            resp = await client.get(url, headers=req_headers)
        ct = resp.headers.get("content-type", "")
        if resp.status_code == 200 and resp.content:
            return resp.status_code, resp.content, ct, ""
        return resp.status_code, resp.content or b"", ct, f"Portal HTTP {resp.status_code}"
    except Exception as exc:
        return None, b"", "", f"Portal unreachable: {type(exc).__name__}"


def normalize_phone_251(phone: str) -> str:
    digits = re.sub(r"\D+", "", phone or "")
    if digits.startswith("251") and len(digits) >= 12:
        return digits[:12]
    if digits.startswith("0") and len(digits) == 10:
        return "251" + digits[1:]
    if len(digits) == 9 and digits.startswith("9"):
        return "251" + digits
    return digits


def _normalize_host(url: str) -> str:
    try:
        host = urlparse(url.strip()).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def extract_deposit_reference(
    raw_text: str,
    method: str,
    telebirr_base_url: str,
    cbebirr_base_url: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Parse user input (full SMS, receipt URL, or Transaction ID).
    Returns: (txn_id, receipt_url, error_message)
    """
    text = (raw_text or "").strip()
    if not text:
        return None, None, "Please enter a Transaction ID, receipt link, or SMS."

    expected_base = telebirr_base_url if method == "telebirr" else cbebirr_base_url
    expected_host = _normalize_host(expected_base)

    urls = re.findall(r"https?://[^\s<>\"']+", text, flags=re.IGNORECASE)
    matched_url: Optional[str] = None
    suspicious_urls: list[str] = []

    for u in urls:
        u_clean = u.rstrip(".,;)")
        u_host = _normalize_host(u_clean)
        if expected_host and u_host == expected_host:
            matched_url = u_clean
            break
        suspicious_urls.append(u_clean)

    txn_id: Optional[str] = None
    if matched_url:
        parsed = urlparse(matched_url)
        if method == "telebirr":
            m = re.search(r"/receipt/([A-Za-z0-9_-]{6,32})", parsed.path, flags=re.IGNORECASE)
            if m:
                txn_id = m.group(1).upper()
        else:
            qs = parse_qs(parsed.query)
            tid_vals = qs.get("TID") or qs.get("tid") or qs.get("id")
            if tid_vals:
                txn_id = tid_vals[0].strip().upper()
        if not txn_id:
            return None, matched_url, "Could not extract Transaction ID from the receipt link."
        return txn_id, matched_url, None

    # If the user pasted a receipt URL from a wrong/untrusted domain (and no valid receipt URL matched)
    if suspicious_urls:
        for su in suspicious_urls:
            lower_su = su.lower()
            if "receipt" in lower_su or "tid=" in lower_su or "ethiotelecom" in lower_su or "cbe.com.et" in lower_su:
                return None, None, f"Receipt URL domain does not match configured {method.replace('_', ' ').title()} portal ({expected_host})."

    # Try extracting Transaction ID from SMS text
    sms_patterns = [
        r"ቁጥርዎ\s+([A-Za-z0-9]{6,24})",
        r"transaction\s*number\s*is\s*([A-Za-z0-9]{6,24})",
        r"(?:Txn\s*ID|Transaction\s*(?:ID|No\.?)|Invoice\s*No\.?|Order\s*ID)\s*[:#]?\s*([A-Za-z0-9]{6,24})",
    ]
    for pat in sms_patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            txn_id = m.group(1).strip().upper()
            break

    if not txn_id:
        # Direct Transaction ID input (single token)
        if re.fullmatch(r"[A-Za-z0-9_-]{6,32}", text):
            txn_id = text.upper()
        elif suspicious_urls:
            return None, None, f"Receipt URL domain does not match configured {method.replace('_', ' ').title()} portal ({expected_host})."

    if not txn_id:
        return None, None, "Could not find a valid Transaction ID in your input."

    return txn_id, None, None


def _extract_sms_amount(text: str, method: str) -> Optional[float]:
    lower = text.lower()
    if method == "telebirr":
        patterns = [
            r"transferred\s*(?:etb|birr)\s*([0-9,]+(?:\.[0-9]+)?)",
            r"([0-9,]+(?:\.[0-9]+)?)\s*(?:ብር|birr|etb)\s*(?:በ|on)?",
        ]
    else:
        patterns = [
            r"sent\s*([0-9,]+(?:\.[0-9]+)?)\s*(?:br\.?|birr|etb)",
        ]
    for pat in patterns:
        m = re.search(pat, lower)
        if m:
            return float(m.group(1).replace(",", ""))
    return None


def _prevalidate_sms_if_present(
    raw_text: str,
    method: str,
    expected_name: str,
    expected_number: str,
    expected_amount: float,
) -> Optional[str]:
    """
    If the user pasted a full TeleBirr or CBE Birr SMS, verify recipient name, account,
    and amount from the SMS text immediately.
    """
    text = (raw_text or "").strip()
    lower = text.lower()
    if len(text.split()) < 4:
        return None

    exp_name_clean = re.sub(r"\s+", " ", (expected_name or "").strip()).lower()
    digits = re.sub(r"\D+", "", expected_number or "")
    last4 = digits[-4:] if len(digits) >= 4 else digits

    if method == "telebirr" and ("ብር" in text or "telebirr" in lower or "ቴሌብር" in text or "transferred etb" in lower):
        sms_amt = _extract_sms_amount(text, "telebirr")
        if sms_amt is not None and abs(sms_amt - float(expected_amount)) > 0.01:
            return f"Amount mismatch: SMS shows {sms_amt:.2f} ETB, you entered {expected_amount:.2f} ETB."
        if exp_name_clean:
            if " to " in lower or "ውድ" in text or "dear" in lower:
                if exp_name_clean not in lower:
                    return f"Recipient name in SMS does not match '{expected_name}'."
        if last4:
            m_rec_acct = re.search(r"to\s+[^(\n]+\([^)]*\*+(\d{4})\)", lower)
            if m_rec_acct and m_rec_acct.group(1) != last4:
                return f"Recipient account in SMS does not match *{last4}."

    if method == "cbe_birr" and ("sent" in lower or "txn id" in lower or "cbebirr" in lower):
        sms_amt = _extract_sms_amount(text, "cbe_birr")
        if sms_amt is not None and abs(sms_amt - float(expected_amount)) > 0.01:
            return f"Amount mismatch: SMS shows {sms_amt:.2f} ETB, you entered {expected_amount:.2f} ETB."
        if exp_name_clean and " to " in lower and exp_name_clean not in lower:
            return f"Recipient name in SMS does not match '{expected_name}'."

    return None


def _verify_sms_strict(
    raw_text: str,
    method: str,
    expected_name: str,
    expected_number: str,
    expected_amount: float,
) -> Tuple[bool, str]:
    """
    Full SMS-level verification used when the external receipt portal times out
    (e.g., cloud host IP blocked by Ethio Telecom / CBE).
    """
    text = (raw_text or "").strip()
    lower = text.lower()
    if len(text.split()) < 6:
        return False, "Receipt portal is currently unreachable. Please paste the full TeleBirr/CBE Birr SMS confirmation message."

    sms_amt = _extract_sms_amount(text, method)
    if sms_amt is None:
        return False, "Could not read the payment amount from your SMS. Please paste the full confirmation SMS."
    if abs(sms_amt - float(expected_amount)) > 0.01:
        return False, f"Amount mismatch: SMS shows {sms_amt:.2f} ETB, you entered {expected_amount:.2f} ETB."

    exp_name_clean = re.sub(r"\s+", " ", (expected_name or "").strip()).lower()
    if exp_name_clean and exp_name_clean not in lower:
        return False, f"Recipient name in SMS does not match '{expected_name}'."

    if method == "telebirr":
        digits = re.sub(r"\D+", "", expected_number or "")
        last4 = digits[-4:] if len(digits) >= 4 else digits
        if last4:
            m_rec_acct = re.search(r"to\s+[^(\n]+\([^)]*\*+(\d{4})\)", lower)
            if m_rec_acct and m_rec_acct.group(1) != last4:
                return False, f"Recipient account in SMS does not match *{last4}."

    return True, "Auto-verified via SMS confirmation"


def _html_to_text(html_body: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_body, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_telebirr_receipt_html(
    html_body: str,
    expected_txn_id: str,
    expected_name: str,
    expected_number: str,
    expected_amount: float,
) -> Tuple[bool, str]:
    text = _html_to_text(html_body)
    lower = text.lower()

    if not text or len(text) < 40:
        return False, "Empty or invalid TeleBirr receipt response."

    if expected_txn_id.lower() not in lower:
        return False, f"Transaction ID {expected_txn_id} was not found on the TeleBirr receipt."

    # Verify status is Completed
    if not re.search(r"transaction\s*status\s*completed", lower):
        if "completed" not in lower:
            return False, "TeleBirr transaction status is not Completed."

    # Verify recipient name (e.g., "Feraol" matches "Feraol Girma Daba")
    exp_name_clean = re.sub(r"\s+", " ", (expected_name or "").strip()).lower()
    if exp_name_clean and exp_name_clean not in lower:
        return False, f"Recipient name on TeleBirr receipt does not match '{expected_name}'."

    # Verify recipient account last 4 digits (e.g., 2519****6404)
    digits = re.sub(r"\D+", "", expected_number or "")
    last4 = digits[-4:] if len(digits) >= 4 else digits
    if last4:
        acct_match = re.search(r"credited\s*party\s*account\s*no\s*([^\s]+)", lower)
        if acct_match:
            if last4 not in acct_match.group(1):
                return False, f"Recipient account on TeleBirr receipt does not match *{last4}."
        elif last4 not in lower:
            return False, f"Recipient account *{last4} not found on TeleBirr receipt."

    # Verify Settled Amount
    amt_match = re.search(r"settled\s*amount\s*([0-9,]+(?:\.[0-9]+)?)\s*(?:birr|etb)?", lower)
    if not amt_match:
        # Fallback: look after invoice no / payment date
        amt_match = re.search(
            rf"{re.escape(expected_txn_id.lower())}\s+[0-9-]{{8,12}}\s+[0-9:]{{5,8}}\s+([0-9,]+(?:\.[0-9]+)?)\s*(?:birr|etb)",
            lower,
        )
    if not amt_match:
        return False, "Could not read Settled Amount from TeleBirr receipt."

    settled_amt = float(amt_match.group(1).replace(",", ""))
    if abs(settled_amt - float(expected_amount)) > 0.01:
        return False, f"Amount mismatch: receipt shows {settled_amt:.2f} ETB, you entered {expected_amount:.2f} ETB."

    return True, "Verified via TeleBirr receipt portal"


def parse_cbebirr_receipt_pdf(
    pdf_bytes: bytes,
    expected_txn_id: str,
    expected_name: str,
    expected_number: str,
    expected_amount: float,
) -> Tuple[bool, str]:
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages_text = [p.extract_text() or "" for p in reader.pages]
        text = re.sub(r"\s+", " ", " ".join(pages_text)).strip()
    except Exception as exc:
        return False, f"Could not parse CBE Birr receipt PDF: {exc}"

    lower = text.lower()
    if not text:
        return False, "Empty CBE Birr receipt PDF."

    if expected_txn_id.lower() not in lower:
        return False, f"Transaction ID {expected_txn_id} was not found in the CBE Birr receipt."

    if "completed" not in lower:
        return False, "CBE Birr transaction status is not Completed."

    # Verify receiver name or receiver phone
    exp_name_clean = re.sub(r"\s+", " ", (expected_name or "").strip()).lower()
    norm_phone = normalize_phone_251(expected_number)
    last9 = norm_phone[-9:] if len(norm_phone) >= 9 else norm_phone
    name_ok = bool(exp_name_clean and exp_name_clean in lower)
    phone_ok = bool(last9 and last9 in lower)
    if (exp_name_clean or last9) and not (name_ok or phone_ok):
        return False, f"Recipient on CBE Birr receipt does not match '{expected_name}' ({expected_number})."

    # Verify Paid amount
    amt_match = re.search(r"paid\s*amount\s*([0-9,]+(?:\.[0-9]+)?)", lower)
    if not amt_match:
        amt_match = re.search(r"total\s*paid\s*amount\s*([0-9,]+(?:\.[0-9]+)?)", lower)
    if not amt_match:
        amt_match = re.search(
            rf"{re.escape(expected_txn_id.lower())}\s+[0-9-]{{8,12}}\s+[0-9:]{{4,8}}\s+([0-9,]+(?:\.[0-9]+)?)",
            lower,
        )
    if not amt_match:
        return False, "Could not read Paid amount from CBE Birr receipt."

    paid_amt = float(amt_match.group(1).replace(",", ""))
    if abs(paid_amt - float(expected_amount)) > 0.01:
        return False, f"Amount mismatch: receipt shows {paid_amt:.2f} ETB, you entered {expected_amount:.2f} ETB."

    return True, "Verified via CBE Birr receipt portal"


async def _log_rejected_deposit(
    session: Any,
    user_id: int,
    amount: float,
    method: str,
    ref_id: Optional[str],
    reason: str,
) -> None:
    session.add(
        Transaction(
            user_id=user_id,
            type="deposit",
            amount=round(amount, 2),
            balance_type="main",
            method=method,
            reference_id=(ref_id or "")[:120] or None,
            status="rejected",
            admin_note=reason[:240],
        )
    )
    await session.commit()


async def _notify_user_deposit_rejected(
    bot: Optional[Any],
    user: User,
    amount: float,
    txn_id: Optional[str],
    reason: str,
    is_duplicate: bool = False,
    receipt_amount: Optional[float] = None,
) -> None:
    if not bot or not getattr(user, "telegram_id", None):
        return
    lang = getattr(user, "language", "am") or "am"
    if is_duplicate and txn_id:
        msg = (
            f"❌ <b>የ{amount:.2f} ብር ገቢ ጥያቄ ውድቅ ተደርጓል</b>\n"
            f"🔖 Transaction ID: <code>{txn_id}</code>\n"
            f"⚠️ ምክንያት: ይህ የክፍያ መለያ ቁጥር ከዚህ በፊት ጥቅም ላይ ውሏል።"
            if lang == "am"
            else f"❌ <b>Deposit of {amount:.2f} ETB Rejected</b>\n"
            f"🔖 Transaction ID: <code>{txn_id}</code>\n"
            f"⚠️ Reason: This Transaction ID has already been used."
        )
    elif receipt_amount is not None:
        txn_line = f" (<code>{txn_id}</code>)" if txn_id else ""
        msg = (
            f"❌ <b>የክፍያ መጠን አይዛመድም!</b>\n"
            f"💵 ያስገቡት መጠን: <b>{amount:.2f} ብር</b>\n"
            f"🧾 በደረሰኙ{txn_line} ላይ ያለው ትክክለኛ መጠን: <b>{receipt_amount:.2f} ብር</b>\n"
            f"✍️ እባክዎ ትክክለኛውን መጠን ({receipt_amount:.2f} ብር) አስገብተው የSMS ወይም የደረሰኝ ሊንኩን እንደገና ይላኩ።"
            if lang == "am"
            else f"❌ <b>Deposit Amount Mismatch!</b>\n"
            f"💵 You entered: <b>{amount:.2f} ETB</b>\n"
            f"🧾 Official receipt{txn_line} shows: <b>{receipt_amount:.2f} ETB</b>\n"
            f"✍️ Please enter the correct amount ({receipt_amount:.2f} ETB) and resend your SMS or receipt link."
        )
    else:
        txn_line = f"\n🔖 Transaction ID: <code>{txn_id}</code>" if txn_id else ""
        msg = (
            f"❌ <b>የ{amount:.2f} ብር ገቢ ጥያቄ ውድቅ ተደርጓል</b>{txn_line}\n"
            f"⚠️ ምክንያት: {reason}"
            if lang == "am"
            else f"❌ <b>Deposit of {amount:.2f} ETB Rejected</b>{txn_line}\n"
            f"⚠️ Reason: {reason}"
        )
    try:
        await bot.send_message(user.telegram_id, msg, parse_mode="HTML")
    except Exception:
        pass


def _extract_mismatch_amount(reason: str) -> Optional[float]:
    m = re.search(
        r"Amount mismatch:\s*(?:receipt|SMS) shows\s*([0-9]+(?:\.[0-9]+)?)\s*ETB",
        reason or "",
        flags=re.IGNORECASE,
    )
    return float(m.group(1)) if m else None


async def verify_and_record_deposit(
    user_id: int,
    method: str,
    amount: float,
    raw_reference: str,
    bot: Optional[Any] = None,
    notify_on_reject: bool = False,
) -> Dict[str, Any]:
    """
    Validate, de-duplicate, and verify a TeleBirr or CBE Birr deposit.
    Credits user.main_balance immediately on verified receipt, or falls back to
    'pending' admin review if the external receipt portal is unreachable.
    """
    method_norm = (method or "").strip().lower()
    if method_norm not in ("telebirr", "cbe_birr"):
        return {"ok": False, "error": "Only TeleBirr and CBE Birr deposits are supported."}

    async with async_session_factory() as session:
        min_dep = await get_setting_float(session, "min_deposit", settings.MIN_DEPOSIT_ETB)
        if amount < min_dep:
            return {"ok": False, "error": f"Minimum deposit is {min_dep:.0f} ETB."}

        user_res = await session.execute(select(User).where(User.id == user_id))
        user = user_res.scalar_one_or_none()
        if not user:
            return {"ok": False, "error": "User not found."}

        tb_number = await get_setting_str(session, "telebirr_number", "0963236404")
        tb_name = await get_setting_str(session, "telebirr_name", "Feraol")
        cb_number = await get_setting_str(session, "cbe_birr_number", "0912616604")
        cb_name = await get_setting_str(session, "cbe_birr_name", "Firaol")
        tb_base = await get_setting_str(session, "telebirr_receipt_base_url", "https://transactioninfo.ethiotelecom.et")
        cb_base = await get_setting_str(session, "cbebirr_receipt_base_url", "https://cbepay1.cbe.com.et")
        relay_url = await get_setting_str(session, "receipt_relay_url", "")
        relay_secret = await get_setting_str(session, "receipt_relay_secret", "")

        txn_id, receipt_url, extract_err = extract_deposit_reference(raw_reference, method_norm, tb_base, cb_base)
        if extract_err or not txn_id:
            err_msg = extract_err or "Invalid Transaction ID or receipt."
            await _log_rejected_deposit(session, user.id, amount, method_norm, raw_reference[:64], err_msg)
            if notify_on_reject:
                await _notify_user_deposit_rejected(bot, user, amount, None, err_msg, is_duplicate=False)
            return {"ok": False, "error_code": "invalid", "error": err_msg}

        # Duplicate check across approved & pending deposits
        dup_res = await session.execute(
            select(Transaction.id).where(
                Transaction.type == "deposit",
                Transaction.status.in_(["approved", "pending"]),
                func.upper(Transaction.reference_id) == txn_id.upper(),
            )
        )
        if dup_res.scalar_one_or_none() is not None:
            dup_msg = f"Transaction ID {txn_id} has already been used."
            await _log_rejected_deposit(session, user.id, amount, method_norm, txn_id, f"Duplicate: {dup_msg}")
            if notify_on_reject:
                await _notify_user_deposit_rejected(bot, user, amount, txn_id, dup_msg, is_duplicate=True)
            return {
                "ok": False,
                "error_code": "duplicate",
                "txn_id": txn_id,
                "error": dup_msg,
            }

        expected_name = tb_name if method_norm == "telebirr" else cb_name
        expected_number = tb_number if method_norm == "telebirr" else cb_number

        sms_err = _prevalidate_sms_if_present(raw_reference, method_norm, expected_name, expected_number, amount)
        if sms_err:
            await _log_rejected_deposit(session, user.id, amount, method_norm, txn_id, sms_err)
            rec_amt = _extract_mismatch_amount(sms_err)
            if notify_on_reject:
                await _notify_user_deposit_rejected(
                    bot, user, amount, txn_id, sms_err, is_duplicate=False, receipt_amount=rec_amt
                )
            if rec_amt is not None:
                return {
                    "ok": False,
                    "error_code": "amount_mismatch",
                    "txn_id": txn_id,
                    "receipt_amount": rec_amt,
                    "entered_amount": round(float(amount), 2),
                    "error": sms_err,
                }
            return {"ok": False, "error_code": "mismatch", "txn_id": txn_id, "error": sms_err}

        if receipt_url:
            target_url = receipt_url
        elif method_norm == "telebirr":
            target_url = f"{tb_base.rstrip('/')}/receipt/{txn_id}"
        else:
            ph = normalize_phone_251(expected_number)
            target_url = f"{cb_base.rstrip('/')}/aureceipt?TID={txn_id}&PH={ph}"

        # Attempt live verification against official receipt portal
        portal_reachable = False
        verify_ok = False
        verify_reason = ""
        status_code, body_bytes, content_type, fetch_err = await _fetch_receipt_bytes(
            target_url, relay_url=relay_url, relay_secret=relay_secret
        )
        if status_code == 200 and body_bytes:
            if method_norm == "telebirr":
                portal_reachable = True
                verify_ok, verify_reason = parse_telebirr_receipt_html(
                    body_bytes.decode("utf-8", "ignore"),
                    txn_id,
                    expected_name,
                    expected_number,
                    amount,
                )
            else:
                is_pdf = b"%PDF" in body_bytes[:64] or "pdf" in content_type.lower()
                if not is_pdf and not receipt_url and user.phone_number:
                    # CBE Birr ?PH= expects the payer's phone; retry with user's registered phone
                    payer_ph = normalize_phone_251(user.phone_number)
                    if payer_ph and payer_ph != normalize_phone_251(expected_number):
                        alt_url = f"{cb_base.rstrip('/')}/aureceipt?TID={txn_id}&PH={payer_ph}"
                        sc2, bb2, ct2, _ = await _fetch_receipt_bytes(
                            alt_url, relay_url=relay_url, relay_secret=relay_secret
                        )
                        if sc2 == 200 and bb2 and (b"%PDF" in bb2[:64] or "pdf" in ct2.lower()):
                            body_bytes, content_type, is_pdf = bb2, ct2, True
                if is_pdf:
                    portal_reachable = True
                    verify_ok, verify_reason = parse_cbebirr_receipt_pdf(
                        body_bytes, txn_id, expected_name, expected_number, amount
                    )
                else:
                    verify_reason = "CBE Birr portal returned HTML instead of PDF (receipt may be expired or unavailable for auto-download)."
        else:
            verify_reason = fetch_err or "Portal unreachable"

        if portal_reachable and not verify_ok:
            await _log_rejected_deposit(session, user.id, amount, method_norm, txn_id, verify_reason)
            rec_amt = _extract_mismatch_amount(verify_reason)
            if notify_on_reject:
                await _notify_user_deposit_rejected(
                    bot, user, amount, txn_id, verify_reason, is_duplicate=False, receipt_amount=rec_amt
                )
            if rec_amt is not None:
                return {
                    "ok": False,
                    "error_code": "amount_mismatch",
                    "txn_id": txn_id,
                    "receipt_amount": rec_amt,
                    "entered_amount": round(float(amount), 2),
                    "error": verify_reason,
                }
            return {"ok": False, "error_code": "mismatch", "txn_id": txn_id, "error": verify_reason}

        if portal_reachable and verify_ok:
            tx = Transaction(
                user_id=user.id,
                type="deposit",
                amount=round(amount, 2),
                balance_type="main",
                method=method_norm,
                reference_id=txn_id,
                status="approved",
                admin_note=verify_reason,
            )
            session.add(tx)
            await session.flush()
            user.main_balance = round(user.main_balance + amount, 2)
            dep_bonus = await apply_deposit_bonus_if_eligible(session, user, tx.id, amount)

            if user.referred_by and not user.referral_bonus_paid:
                ref_res = await session.execute(
                    select(User).where(User.telegram_id == user.referred_by)
                )
                referrer = ref_res.scalar_one_or_none()
                if referrer:
                    ref_bonus = await get_setting_float(
                        session, "referral_bonus", settings.REFERRAL_BONUS_ETB
                    )
                    if ref_bonus > 0:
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

            await session.commit()
            await session.refresh(tx)
            await session.refresh(user)

            if bot:
                for admin_id in settings.admin_id_list:
                    try:
                        await bot.send_message(
                            admin_id,
                            f"✅ <b>Auto-Verified Deposit #{tx.id}</b>\n"
                            f"👤 User: {user.full_name} (<code>{user.telegram_id}</code>)\n"
                            f"💰 Amount: <b>{amount:.2f} ETB</b>\n"
                            f"💳 Method: <b>{method_norm.upper()}</b>\n"
                            f"🔖 Txn ID: <code>{txn_id}</code>\n"
                            f"📝 Note: {verify_reason}",
                            parse_mode="HTML",
                        )
                    except Exception:
                        pass

            return {
                "ok": True,
                "auto_approved": True,
                "status": "approved",
                "tx_id": tx.id,
                "txn_id": txn_id,
                "main_balance": user.main_balance,
                "message": f"Deposit of {amount:.2f} ETB verified & credited! Txn ID: {txn_id}",
            }

        # Portal unreachable -> NEVER auto-credit from SMS text; queue as pending for admin verification
        tx = Transaction(
            user_id=user.id,
            type="deposit",
            amount=round(amount, 2),
            balance_type="main",
            method=method_norm,
            reference_id=txn_id,
            status="pending",
            admin_note=verify_reason or "Receipt portal unreachable; awaiting admin verification",
        )
        session.add(tx)
        await session.commit()
        await session.refresh(tx)

        if bot:
            from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🔗 Open Receipt Link", url=target_url)],
                    [
                        InlineKeyboardButton(text="✅ Approve", callback_data=f"tx_approve:{tx.id}"),
                        InlineKeyboardButton(text="❌ Reject", callback_data=f"tx_reject:{tx.id}"),
                    ],
                ]
            )
            for admin_id in settings.admin_id_list:
                try:
                    await bot.send_message(
                        admin_id,
                        f"💰 <b>Deposit Needs Verification #{tx.id}</b>\n"
                        f"👤 User: {user.full_name} (<code>{user.telegram_id}</code>)\n"
                        f"💵 Amount: <b>{amount:.2f} ETB</b>\n"
                        f"💳 Method: <b>{method_norm.upper()}</b>\n"
                        f"🔖 Txn ID: <code>{txn_id}</code>\n"
                        f"⚠️ Reason: {verify_reason}",
                        reply_markup=kb,
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

        return {
            "ok": True,
            "auto_approved": False,
            "status": "pending",
            "tx_id": tx.id,
            "txn_id": txn_id,
            "main_balance": user.main_balance,
            "message": f"Receipt portal unreachable. Deposit #{tx.id} (Txn ID: {txn_id}) sent for admin verification.",
        }


async def reverify_pending_deposit(tx_id: int, bot: Optional[Any] = None) -> Tuple[bool, str]:
    """Re-attempt live receipt portal verification for an existing pending deposit."""
    from transactions_service import process_transaction_decision

    async with async_session_factory() as session:
        tx = await session.scalar(select(Transaction).where(Transaction.id == tx_id))
        if tx is None:
            return False, "Transaction not found."
        if tx.type != "deposit" or tx.status != "pending":
            return False, f"Transaction #{tx_id} is {tx.status}, not a pending deposit."

        method_norm = (tx.method or "").strip().lower()
        if method_norm not in ("telebirr", "cbe_birr") or not tx.reference_id:
            return False, "Only TeleBirr / CBE Birr deposits with a Transaction ID can be re-verified."

        tb_number = await get_setting_str(session, "telebirr_number", "0963236404")
        tb_name = await get_setting_str(session, "telebirr_name", "Feraol")
        cb_number = await get_setting_str(session, "cbe_birr_number", "0912616604")
        cb_name = await get_setting_str(session, "cbe_birr_name", "Firaol")
        tb_base = await get_setting_str(session, "telebirr_receipt_base_url", "https://transactioninfo.ethiotelecom.et")
        cb_base = await get_setting_str(session, "cbebirr_receipt_base_url", "https://cbepay1.cbe.com.et")
        relay_url = await get_setting_str(session, "receipt_relay_url", "")
        relay_secret = await get_setting_str(session, "receipt_relay_secret", "")

        user_phone = ""
        if method_norm == "cbe_birr":
            u_row = await session.scalar(select(User.phone_number).where(User.id == tx.user_id))
            user_phone = u_row or ""

        txn_id = tx.reference_id.strip().upper()
        expected_name = tb_name if method_norm == "telebirr" else cb_name
        expected_number = tb_number if method_norm == "telebirr" else cb_number
        if method_norm == "telebirr":
            target_url = f"{tb_base.rstrip('/')}/receipt/{txn_id}"
        else:
            target_url = f"{cb_base.rstrip('/')}/aureceipt?TID={txn_id}&PH={normalize_phone_251(expected_number)}"
        expected_amount = float(tx.amount)

    status_code, body_bytes, content_type, fetch_err = await _fetch_receipt_bytes(
        target_url, relay_url=relay_url, relay_secret=relay_secret
    )
    if status_code != 200 or not body_bytes:
        return False, fetch_err or "Portal unreachable."

    if method_norm == "telebirr":
        ok, reason = parse_telebirr_receipt_html(
            body_bytes.decode("utf-8", "ignore"), txn_id, expected_name, expected_number, expected_amount
        )
    else:
        is_pdf = b"%PDF" in body_bytes[:64] or "pdf" in content_type.lower()
        if not is_pdf and user_phone:
            payer_ph = normalize_phone_251(user_phone)
            if payer_ph and payer_ph != normalize_phone_251(expected_number):
                alt_url = f"{cb_base.rstrip('/')}/aureceipt?TID={txn_id}&PH={payer_ph}"
                sc2, bb2, ct2, _ = await _fetch_receipt_bytes(
                    alt_url, relay_url=relay_url, relay_secret=relay_secret
                )
                if sc2 == 200 and bb2 and (b"%PDF" in bb2[:64] or "pdf" in ct2.lower()):
                    body_bytes, content_type, is_pdf = bb2, ct2, True
        if not is_pdf:
            return False, "CBE Birr portal returned HTML instead of PDF (receipt may be expired or unavailable for auto-download)."
        ok, reason = parse_cbebirr_receipt_pdf(body_bytes, txn_id, expected_name, expected_number, expected_amount)

    if ok:
        decided, msg = await process_transaction_decision(tx_id, approve=True, bot=bot, admin_note=reason)
        return decided, f"Auto-verified & approved #{tx_id} ({reason})" if decided else msg

    return False, f"Verification mismatch: {reason}"

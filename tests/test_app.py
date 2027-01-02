import hashlib
import hmac
import json
import secrets
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from game_engine import check_bingo_win, generate_bingo_card
from i18n import t
from security import validate_telegram_init_data


def test_i18n_bilingual():
    assert "PLAY" in t("am", "btn_play")
    assert "Play Bingo" in t("en", "btn_play")


def test_telegram_init_data_hmac():
    bot_token = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
    user_json = json.dumps({"id": 777001, "first_name": "Abebe", "username": "abebe"})
    data = {"auth_date": "1700000000", "query_id": "AAHdF6IQAAAAAN0XohDhrOrc", "user": user_json}
    data_check_string = "\n".join(f"{k}={data[k]}" for k in sorted(data.keys()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    valid_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    init_data = urlencode({**data, "hash": valid_hash})
    parsed = validate_telegram_init_data(init_data, bot_token=bot_token)
    assert parsed is not None
    assert parsed["user"]["id"] == 777001

    tampered = urlencode({**data, "hash": "0" * 64})
    assert validate_telegram_init_data(tampered, bot_token=bot_token) is None


def test_bingo_card_generation_and_win_patterns():
    grid = generate_bingo_card()
    assert len(grid) == 5
    assert all(len(row) == 5 for row in grid)
    assert grid[2][2] == "FREE"

    # Column ranges
    for r in range(5):
        assert 1 <= grid[r][0] <= 15
        assert 16 <= grid[r][1] <= 30
        if r != 2:
            assert 31 <= grid[r][2] <= 45
        assert 46 <= grid[r][3] <= 60
        assert 61 <= grid[r][4] <= 75

    # Row 1 win
    row1_balls = set(grid[0])
    assert check_bingo_win(grid, row1_balls) == "Row 1"

    # Four Corners win
    corners = {grid[0][0], grid[0][4], grid[4][0], grid[4][4]}
    assert check_bingo_win(grid, corners) == "Four Corners"

    # Diagonal win
    diag = {grid[i][i] for i in range(5) if grid[i][i] != "FREE"}
    assert check_bingo_win(grid, diag) == "Diagonal (Main)"

    # No win with single ball
    assert check_bingo_win(grid, {grid[0][1]}) is None


def test_fastapi_endpoints_and_websocket(monkeypatch):
    from config import settings
    from main import app

    monkeypatch.setattr(settings, "TEST_MODE", True)
    monkeypatch.setattr(settings, "BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE")

    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"
        assert r_health.json()["db"] == "ok"

        r_head = client.head("/health")
        assert r_head.status_code == 200

        r_app = client.get("/app")
        assert r_app.status_code == 200
        assert "Jebena Bingo" in r_app.text
        assert 'name="color-scheme"' in r_app.text

        assert client.get("/static/theme.css").status_code == 200
        assert client.get("/static/theme.js").status_code == 200

        r_me = client.get("/api/me", headers={"X-Test-User": "888001"})
        assert r_me.status_code == 200
        payload = r_me.json()
        assert payload["telegram_id"] == 888001
        assert payload["main_balance"] >= 0

        import re
        r_admin = client.get("/admin/login")
        assert r_admin.status_code == 200
        assert 'name="color-scheme"' in r_admin.text
        m_csrf = re.search(r'name="csrf_token" value="([^"]+)"', r_admin.text)
        assert m_csrf is not None
        login_csrf = m_csrf.group(1)

        r_login = client.post(
            "/admin/login",
            data={"password": settings.ADMIN_PASSWORD, "csrf_token": login_csrf},
            follow_redirects=False,
        )
        assert r_login.status_code == 303

        r_dash = client.get("/admin")
        assert r_dash.status_code == 200
        assert "Platform Overview" in r_dash.text

        r_tx = client.get("/admin/transactions")
        assert r_tx.status_code == 200
        assert "Deposits" in r_tx.text

        r_users = client.get("/admin/users?status=all&q=888001")
        assert r_users.status_code == 200
        assert "Users Management" in r_users.text
        assert "888001" in r_users.text
        assert "/delete" in r_users.text

        r_promos = client.get("/admin/promos")
        assert r_promos.status_code == 200

        r_settings = client.get("/admin/settings")
        assert r_settings.status_code == 200
        m_set_csrf = re.search(r'name="csrf_token" value="([^"]+)"', r_settings.text)
        assert m_set_csrf is not None
        settings_csrf = m_set_csrf.group(1)

        base_settings_form = {
            "csrf_token": settings_csrf,
            "house_commission_pct": "15",
            "welcome_bonus": "25",
            "welcome_bonus_enabled": "true",
            "deposit_bonus_enabled": "true",
            "deposit_bonus_pct": "50",
            "deposit_bonus_max_etb": "500",
            "deposit_bonus_min_deposit_etb": "20",
            "bonus_wagering_multiplier": "1",
            "referral_bonus": "25",
            "telebirr_number": "0963236404",
            "telebirr_name": "Feraol",
            "cbe_birr_number": "0912616604",
            "cbe_birr_name": "Firaol",
            "cbe_account": "1000123456789",
            "cbe_name": "Jebena Bingo PLC",
            "telebirr_receipt_base_url": "https://transactioninfo.ethiotelecom.et",
            "cbebirr_receipt_base_url": "https://cbepay1.cbe.com.et",
            "receipt_relay_url": "",
            "receipt_relay_secret": "",
            "withdraw_registered_phone_only": "true",
            "confirm_password": "",
        }
        r_set_ok = client.post(
            "/admin/settings",
            data={**base_settings_form, "confirm_password": settings.ADMIN_PASSWORD},
            headers={"Accept": "application/json"},
        )
        assert r_set_ok.status_code == 200
        assert r_set_ok.json()["ok"] is True

        # Placeholder secret must be rejected
        r_set_ph = client.post(
            "/admin/settings",
            data={**base_settings_form, "receipt_relay_secret": "CHANGE_THIS_TO_A_STRONG_SECRET", "confirm_password": settings.ADMIN_PASSWORD},
            headers={"Accept": "application/json"},
        )
        assert r_set_ph.status_code == 400

        # Changing secret without password confirmation must be rejected (403)
        r_set_nopw = client.post(
            "/admin/settings",
            data={**base_settings_form, "receipt_relay_secret": "real_secret_key_2027"},
            headers={"Accept": "application/json"},
        )
        assert r_set_nopw.status_code == 403

        # Changing secret with password confirmation succeeds and is masked on GET
        r_set_sec = client.post(
            "/admin/settings",
            data={**base_settings_form, "receipt_relay_secret": "real_secret_key_2027", "confirm_password": settings.ADMIN_PASSWORD},
            headers={"Accept": "application/json"},
        )
        assert r_set_sec.status_code == 200
        r_settings_after = client.get("/admin/settings")
        assert "real_secret_key_2027" not in r_settings_after.text

        r_backup_page = client.get("/admin/backup")
        assert r_backup_page.status_code == 200
        m_backup_csrf = re.search(r'name="csrf_token" value="([^"]+)"', r_backup_page.text)
        assert m_backup_csrf is not None
        backup_csrf = m_backup_csrf.group(1)

        from config import DATA_DIR, DEFAULT_DB_PATH
        assert DATA_DIR.exists()
        assert DEFAULT_DB_PATH.parent == DATA_DIR

        r_export = client.get("/admin/backup/export")
        assert r_export.status_code == 200
        backup_json = r_export.json()
        assert backup_json["version"] == 2
        assert "tables" in backup_json
        assert "users" in backup_json["tables"]
        assert "setting_audit_logs" in backup_json["tables"]

        # Corrupted backup file must be rejected cleanly (400) without wiping DB
        r_bad_import = client.post(
            "/admin/backup/import",
            data={"csrf_token": backup_csrf, "confirm_password": settings.ADMIN_PASSWORD},
            files={"backup_file": ("bad.json", b'{"tables": {"users": "not-a-list"}}', "application/json")},
            headers={"Accept": "application/json"},
        )
        assert r_bad_import.status_code == 400
        assert r_bad_import.json()["ok"] is False

        # Backup import without password confirmation must be rejected (403)
        r_nopw_import = client.post(
            "/admin/backup/import",
            data={"csrf_token": backup_csrf},
            files={"backup_file": ("backup.json", r_export.content, "application/json")},
            headers={"Accept": "application/json"},
        )
        assert r_nopw_import.status_code == 403

        r_import = client.post(
            "/admin/backup/import",
            data={"csrf_token": backup_csrf, "confirm_password": settings.ADMIN_PASSWORD},
            files={"backup_file": ("backup.json", r_export.content, "application/json")},
            follow_redirects=False,
        )
        assert r_import.status_code == 303

        # Danger Zone: wrong phrase must fail (400), valid wipe must succeed (200)
        r_bad_phrase = client.post(
            "/admin/backup/wipe",
            data={
                "csrf_token": backup_csrf,
                "confirm_password": settings.ADMIN_PASSWORD,
                "confirm_phrase": "NO",
            },
            headers={"Accept": "application/json"},
        )
        assert r_bad_phrase.status_code == 400

        r_wipe = client.post(
            "/admin/backup/wipe",
            data={
                "csrf_token": backup_csrf,
                "confirm_password": settings.ADMIN_PASSWORD,
                "confirm_phrase": "WIPE ALL DATA",
            },
            headers={"Accept": "application/json"},
        )
        assert r_wipe.status_code == 200
        assert r_wipe.json()["ok"] is True

        # Rejecting a transaction without a reason must fail (400)
        r_rej_noreason = client.post(
            "/admin/tx/999999/decide",
            data={"csrf_token": settings_csrf, "decision": "reject", "reason": ""},
            headers={"Accept": "application/json"},
        )
        assert r_rej_noreason.status_code == 400

        # Browser register & login flow
        unique_phone = f"09{secrets.randbelow(89999999) + 10000000}"
        r_reg = client.post(
            "/api/auth/register",
            json={
                "full_name": "Dawit Test",
                "phone_number": unique_phone,
                "password": "secret123",
            },
        )
        assert r_reg.status_code == 200
        token = r_reg.json()["token"]

        r_web_me = client.get("/api/me", headers={"X-Web-Token": token})
        assert r_web_me.status_code == 200
        assert r_web_me.json()["bonus_balance"] == 25.0

        r_opt = client.post(
            "/api/profile/broadcast-opt-out",
            headers={"X-Web-Token": token},
            json={"opt_out": True},
        )
        assert r_opt.status_code == 200
        assert r_opt.json()["broadcast_opt_out"] is True

        r_login_web = client.post(
            "/api/auth/login",
            json={"phone_number": unique_phone, "password": "secret123"},
        )
        assert r_login_web.status_code == 200

        # Ensure test user 888001 has enough balance via auto-verified deposit
        from unittest.mock import AsyncMock, MagicMock
        import deposit_verifier

        unique_tid = f"DLV{secrets.token_hex(4).upper()}"
        sample_html = f"""
        <table>
          <tr><td>Credited Party name</td><td>Feraol Girma Daba</td></tr>
          <tr><td>Credited party account no</td><td>2519****6404</td></tr>
          <tr><td>transaction status</td><td>Completed</td></tr>
          <tr><th>Invoice No.</th><th>Payment date</th><th>Settled Amount</th></tr>
          <tr><td>{unique_tid}</td><td>31-12-2026 14:44:43</td><td>50 Birr</td></tr>
        </table>
        """
        mock_resp = MagicMock(
            status_code=200,
            text=sample_html,
            content=sample_html.encode(),
            headers={"content-type": "text/html"},
        )
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_resp)
        monkeypatch.setattr(deposit_verifier.httpx, "AsyncClient", lambda *a, **kw: mock_client)

        r_pm = client.get("/api/payment-methods")
        assert r_pm.status_code == 200
        methods = r_pm.json()["methods"]
        assert list(methods.keys()) == ["telebirr", "cbe_birr"]
        assert methods["telebirr"]["account"] == "0963236404"
        assert methods["telebirr"]["name"] == "Feraol"
        assert methods["cbe_birr"]["account"] == "0912616604"
        assert methods["cbe_birr"]["name"] == "Firaol"

        headers = {"X-Test-User": "888001"}
        r1 = client.post(
            "/api/wallet/deposit",
            headers=headers,
            json={"method": "telebirr", "amount": 50, "reference_id": unique_tid},
        )
        assert r1.status_code == 200
        assert r1.json()["auto_approved"] is True
        assert r1.json()["status"] == "approved"

        r2 = client.post(
            "/api/wallet/deposit",
            headers=headers,
            json={
                "method": "telebirr",
                "amount": 50,
                "reference_id": f"https://transactioninfo.ethiotelecom.et/receipt/{unique_tid}",
            },
        )
        assert r2.status_code == 400
        assert "already" in r2.json()["detail"].lower()

        with client.websocket_connect("/ws/10?test_user=888001") as ws:
            state = ws.receive_json()
            assert state["type"] == "room_state"
            assert state["stake"] == 10

            # Test cards across 1-700 and max 4 cards limit + net prize after commission
            def claim_and_wait(card_num: int):
                ws.send_json({"action": "claim_card", "card_number": card_num})
                claimed_evt = None
                result_evt = None
                for _ in range(15):
                    msg = ws.receive_json()
                    if msg.get("type") == "card_claimed":
                        claimed_evt = msg
                    if msg.get("type") == "claim_card_result":
                        result_evt = msg
                        break
                assert result_evt is not None, "Did not receive claim_card_result"
                return result_evt, claimed_evt

            res1, evt1 = claim_and_wait(695)
            assert res1["ok"] is True
            assert res1["card_number"] == 695
            assert res1["grid"][2][2] == "FREE"
            assert evt1 is not None
            assert evt1["total_pool"] < evt1["cards_count"] * 10

            assert claim_and_wait(696)[0]["ok"] is True
            assert claim_and_wait(697)[0]["ok"] is True
            assert claim_and_wait(698)[0]["ok"] is True
            res5, _ = claim_and_wait(699)
            assert res5["ok"] is False
            assert "4" in res5["message"]

        # Simulate portal ConnectTimeout with full English TeleBirr SMS -> must NOT auto-approve (stays pending!)
        import httpx
        unique_tid_sms = f"DLV{secrets.token_hex(4).upper()}"
        mock_timeout_client = AsyncMock()
        mock_timeout_client.__aenter__.return_value.get = AsyncMock(
            side_effect=httpx.ConnectTimeout("timed out")
        )
        monkeypatch.setattr(deposit_verifier.httpx, "AsyncClient", lambda *a, **kw: mock_timeout_client)

        eng_sms = (
            f"Dear Biruk You have transferred ETB 20.00 to Feraol Girma (2519****6404) "
            f"on 31/12/2026 19:50:30. Your transaction number is {unique_tid_sms}. "
            f"https://transactioninfo.ethiotelecom.et/receipt/{unique_tid_sms}."
        )
        r_sms = client.post(
            "/api/wallet/deposit",
            headers=headers,
            json={"method": "telebirr", "amount": 20, "reference_id": eng_sms},
        )
        assert r_sms.status_code == 200
        assert r_sms.json()["auto_approved"] is False
        assert r_sms.json()["status"] == "pending"

        # Duplicate Txn ID (even while pending) must be blocked and logged in Rejected
        r_sms_dup = client.post(
            "/api/wallet/deposit",
            headers=headers,
            json={"method": "telebirr", "amount": 20, "reference_id": eng_sms},
        )
        assert r_sms_dup.status_code == 400
        assert "already" in r_sms_dup.json()["detail"].lower()

        # Rejected deposit attempt must be logged in Admin -> Rejected
        r_rej = client.get("/admin/transactions?status=rejected")
        assert r_rej.status_code == 200
        assert unique_tid_sms in r_rej.text

        # Profile name update endpoint
        r_bad_name = client.post("/api/profile/name", headers=headers, json={"full_name": "A"})
        assert r_bad_name.status_code == 400
        r_good_name = client.post("/api/profile/name", headers=headers, json={"full_name": "Abebe Kebede"})
        assert r_good_name.status_code == 200
        assert r_good_name.json()["full_name"] == "Abebe Kebede"
        r_me_after = client.get("/api/me", headers=headers)
        assert r_me_after.json()["full_name"] == "Abebe Kebede"

        # Deposit-only user (web user with 20 bonus, 0 winnings) cannot withdraw
        r_wd_nowin = client.post(
            "/api/wallet/withdraw",
            headers={"X-Web-Token": token},
            json={"method": "telebirr", "amount": 50, "account_number": unique_phone, "account_name": "Dawit"},
        )
        assert r_wd_nowin.status_code == 400
        assert "winning" in r_wd_nowin.json()["detail"].lower()

        # Credit winnings via admin or direct DB to test withdraw phone lock & admin copy button
        r_pm_cfg = client.get("/api/payment-methods")
        assert "withdraw_registered_phone_only" in r_pm_cfg.json()

        from game_engine import BingoRoom
        assert BingoRoom._mask_phone("+251983154247") == "+25198XXXX47"
        assert BingoRoom._mask_phone("0983154247") == "+25198XXXX47"


def test_deposit_extraction_and_telebirr_html_parser():
    from deposit_verifier import extract_deposit_reference, parse_telebirr_receipt_html

    tb_base = "https://transactioninfo.ethiotelecom.et"
    cb_base = "https://cbepay1.cbe.com.et"

    # 1. TeleBirr Amharic SMS
    sms_tb = (
        "ውድ Feraol\n"
        "ከ Biruk Dawit(2519****1844) 10.00 ብር በ 31/12/2026 14:44:43 ተቀብለዋል፡፡ "
        "የሂሳብ እንቅስቃሴ ቁጥርዎ DLV4F4UUUK ነዉ፡፡ አሁን ያለዎት ቀሪ ሂሳብ 10.00 ብር ነዉ፡፡"
    )
    tid, url, err = extract_deposit_reference(sms_tb, "telebirr", tb_base, cb_base)
    assert err is None
    assert tid == "DLV4F4UUUK"

    # 2. TeleBirr direct URL
    tid2, url2, err2 = extract_deposit_reference(
        "https://transactioninfo.ethiotelecom.et/receipt/DLV4F4UUUK", "telebirr", tb_base, cb_base
    )
    assert err2 is None
    assert tid2 == "DLV4F4UUUK"
    assert url2 == "https://transactioninfo.ethiotelecom.et/receipt/DLV4F4UUUK"

    # 3. CBE Birr SMS with both invoice URL and feedback shorturl
    sms_cb = (
        "Dear ENDALKACHEW, you have sent 100.00Br. to YOHANIS ABRHAM on 30/12/26 17:29,"
        "Txn ID DLU820Y0GNS. Your CBE Birr account balance is 31.05Br.Thank you! "
        "For invoice https://cbepay1.cbe.com.et/aureceipt?TID=DLU820Y0GNS&PH=251969591702 "
        "For your feedback please click the link https://shorturl.at/gy3A0"
    )
    tid3, url3, err3 = extract_deposit_reference(sms_cb, "cbe_birr", tb_base, cb_base)
    assert err3 is None
    assert tid3 == "DLU820Y0GNS"
    assert "TID=DLU820Y0GNS" in (url3 or "")

    # 4. Untrusted receipt domain must be rejected
    _, _, err4 = extract_deposit_reference(
        "https://evil.example.com/receipt/DLV4F4UUUK", "telebirr", tb_base, cb_base
    )
    assert err4 is not None

    # 5. TeleBirr HTML parser
    sample_html = """
    <table>
      <tr><td>Credited Party name</td><td>Feraol Girma Daba</td></tr>
      <tr><td>Credited party account no</td><td>2519****6404</td></tr>
      <tr><td>transaction status</td><td>Completed</td></tr>
      <tr><th>Invoice No.</th><th>Payment date</th><th>Settled Amount</th></tr>
      <tr><td>DLV4F4UUUK</td><td>31-12-2026 14:44:43</td><td>10 Birr</td></tr>
    </table>
    """
    ok, _ = parse_telebirr_receipt_html(sample_html, "DLV4F4UUUK", "Feraol", "0963236404", 10.0)
    assert ok is True

    ok_bad_amt, _ = parse_telebirr_receipt_html(sample_html, "DLV4F4UUUK", "Feraol", "0963236404", 50.0)
    assert ok_bad_amt is False

    ok_bad_name, _ = parse_telebirr_receipt_html(sample_html, "DLV4F4UUUK", "OtherPerson", "0963236404", 10.0)
    assert ok_bad_name is False

    # 6. SMS pre-validation catches amount mismatch (e.g. 50 entered for 10 ETB SMS)
    from deposit_verifier import _prevalidate_sms_if_present
    assert _prevalidate_sms_if_present(sms_tb, "telebirr", "Feraol", "0963236404", 10.0) is None
    assert _prevalidate_sms_if_present(sms_tb, "telebirr", "Feraol", "0963236404", 50.0) is not None
    assert _prevalidate_sms_if_present(sms_cb, "cbe_birr", "YOHANIS", "0912616604", 100.0) is None
    assert _prevalidate_sms_if_present(sms_cb, "cbe_birr", "YOHANIS", "0912616604", 50.0) is not None


@pytest.mark.asyncio
async def test_duplicate_deposit_notification_and_reverify():
    from database import async_session_factory, init_db
    from deposit_verifier import reverify_pending_deposit, verify_and_record_deposit
    from models import Transaction, User

    await init_db()

    class DummyBot:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text, **kwargs):
            self.sent.append((chat_id, text))

    bot = DummyBot()
    test_tg_id = secrets.randbelow(899999999) + 100000000
    test_txn_id = f"EA{secrets.token_hex(4).upper()}"
    async with async_session_factory() as session:
        u = User(
            telegram_id=test_tg_id,
            full_name="Tester Deposit",
            language="en",
            main_balance=0.0,
        )
        session.add(u)
        await session.flush()
        session.add(
            Transaction(
                user_id=u.id,
                type="deposit",
                amount=30.0,
                balance_type="main",
                method="telebirr",
                reference_id=test_txn_id,
                status="approved",
            )
        )
        await session.commit()
        uid = u.id

    res = await verify_and_record_deposit(
        user_id=uid,
        method="telebirr",
        amount=30.0,
        raw_reference=test_txn_id,
        bot=bot,
        notify_on_reject=True,
    )
    assert res["ok"] is False
    assert res["error_code"] == "duplicate"
    assert any(chat_id == test_tg_id and test_txn_id in text for chat_id, text in bot.sent)

    # reverify_pending_deposit should run cleanly without NameError on missing tx
    ok_rev, msg_rev = await reverify_pending_deposit(9999999, bot=bot)
    assert ok_rev is False
    assert "not found" in msg_rev.lower()

    # Fake edited SMS amount (30.00) vs real live receipt (10.00) must return amount_mismatch with receipt_amount
    from unittest.mock import AsyncMock, patch
    fake_edited_sms = (
        "Dear Biruk\n"
        "You have transferred ETB 30.00 to Feraol Girma (2519****6404) on 31/12/2026.\n"
        "Your transaction number is EA18GR5NDE.\n"
        "https://transactioninfo.ethiotelecom.et/receipt/EA18GR5NDE"
    )
    real_receipt_html = """
    <table>
      <tr><td>Credited Party name</td><td>Feraol Girma Daba</td></tr>
      <tr><td>Credited party account no</td><td>2519****6404</td></tr>
      <tr><td>transaction status</td><td>Completed</td></tr>
      <tr><th>Invoice No.</th><th>Payment date</th><th>Settled Amount</th></tr>
      <tr><td>EA18GR5NDE</td><td>31-12-2026 14:44:43</td><td>10 Birr</td></tr>
    </table>
    """
    with patch("deposit_verifier._fetch_receipt_bytes", new=AsyncMock(return_value=(200, real_receipt_html.encode(), "text/html", ""))):
        res_mismatch = await verify_and_record_deposit(
            user_id=uid,
            method="telebirr",
            amount=30.0,
            raw_reference=fake_edited_sms,
            bot=bot,
            notify_on_reject=True,
        )
    assert res_mismatch["ok"] is False
    assert res_mismatch["error_code"] == "amount_mismatch"
    assert res_mismatch["receipt_amount"] == 10.0
    assert res_mismatch["entered_amount"] == 30.0
    assert any(chat_id == test_tg_id and "10.00" in text and "30.00" in text for chat_id, text in bot.sent)

# ጀበና ቢንጎ | Jebena Bingo (`@jebena_bingo_bot`) — Multiplayer Telegram Bingo Bot & Mini App

A complete, runnable bilingual (**Amharic / አማርኛ** & **English**) Multiplayer 75-Ball Bingo Telegram Bot, Mini App (WebApp), and Web Admin Dashboard built with **Python**, **FastAPI**, **WebSockets**, **aiogram v3**, and **SQLAlchemy 2.0 Async**.

## Project Structure

```text
Bingo-Habesha/
├── main.py                  # Unified FastAPI + Uvicorn + aiogram v3 polling entrypoint
├── config.py                # Pydantic settings (.env) & pathlib.Path directories
├── database.py              # Async SQLAlchemy engine (SQLite default / MySQL ready)
├── models.py                # User, Transaction, PromoCode, GameRound, GameCard, SystemSetting
├── i18n.py                  # Shared Amharic (am) & English (en) localization dictionary
├── security.py              # Telegram WebApp.initData HMAC-SHA256 verification
├── transactions_service.py  # Atomic deposit/withdrawal approval & referral bonus logic
├── game_engine.py           # Async 75-ball WebSocket Bingo rooms (10, 20, 50, 100 ETB)
├── bot.py                   # aiogram v3 handlers, FSM flows (Deposit/Withdraw/Promo) & Admin cmds
├── admin_routes.py          # Password-protected /admin dashboard routes
├── static/
│   ├── index.html           # Telegram Mini App UI (Tailwind CSS + telegram-web-app.js)
│   └── app.js               # Real-time WebSocket client, 1-100 grid, auto/manual daub, voice
├── templates/
│   ├── admin_login.html     # Admin login page
│   └── admin_dashboard.html # Live rooms, pending payments, settings, promos, broadcast
├── requirements.txt
├── .env.example
└── run_windows.bat          # One-click Windows setup & launcher
```

## Quick Start on Windows (Local Browser Testing)

1. Double-click `run_windows.bat` (or run it in PowerShell/CMD).
   - It creates `.env` from `.env.example`, sets up `venv`, installs dependencies, and starts `python main.py` with `PYTHONUTF8=1`.
2. Open **two browser tabs** to test real-time multiplayer WebSockets immediately (`TEST_MODE=true`):
   - Player 1: `http://127.0.0.1:8000/app?test_user=1`
   - Player 2: `http://127.0.0.1:8000/app?test_user=2`
3. Open the **Web Admin Dashboard**:
   - `http://127.0.0.1:8000/admin` (default password in `.env.example`: `habesha_admin_2025`).

## Testing Inside Telegram (Windows + Cloudflared / Ngrok)

Telegram Mini Apps require an **HTTPS** URL. To test your local Windows server inside Telegram:

1. Create a bot with `@BotFather` and copy your `BOT_TOKEN` and `BOT_USERNAME` into `.env`.
2. Get your Telegram User ID (e.g. from `@userinfobot`) and set `ADMIN_IDS=your_id` in `.env`.
3. Start a tunnel to port `8000`:
   - **Cloudflared (no account needed):**
     ```powershell
     cloudflared tunnel --url http://127.0.0.1:8000
     ```
   - **Ngrok:**
     ```powershell
     ngrok http 8000
     ```
4. Copy the generated `https://...` URL into `.env`:
   ```env
   WEBAPP_URL=https://your-tunnel-url.trycloudflare.com
   TEST_MODE=false
   ```
5. Restart `python main.py` and send `/start` to your bot in Telegram!

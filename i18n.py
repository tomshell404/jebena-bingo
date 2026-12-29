from typing import Dict

SUPPORTED_LANGUAGES = ("am", "en")

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "am": {
        # Onboarding & Language
        "choose_language": "🇪🇹 እንኳን ወደ ጀበና ቢንጎ | Jebena Bingo በደህና መጡ!\nእባክዎ ቋንቋ ይምረጡ / Please choose your language:",
        "language_saved": "✅ ቋንቋዎ ወደ አማርኛ ተቀይሯል።",
        "welcome_banner_caption": (
            "🟢 <b>ጀበና ቢንጎ</b> ⚪ <b>JEBENA BINGO</b>\n\n"
            "👋 እንኳን ወደ <b>ጀበና ቢንጎ</b> በደህና መጡ!\n"
            "🎁 ሲመዘገቡ <b>20 ብር ነፃ ቦነስ</b> ያግኙ!\n\n"
            "ጌሙን ለመጀመር ከታች ያለውን '📱 ለመመዝገብ ስልክ ቁጥር ያጋሩ' ይጫኑ።"
        ),
        "request_contact": "📱 ለመመዝገብ ከታች ያለውን ቁልፍ በመጫን ስልክ ቁጥርዎን ያጋሩ።",
        "share_phone_btn": "📱 ለመመዝገብ ስልክ ቁጥር ያጋሩ",
        "please_register_first": "እባክዎ መጀመሪያ /start ብለው ይመዝገቡ።",
        "phone_verified": (
            "✅ ስልክ ቁጥርዎ ({phone}) ተረጋግጧል!\n\n"
            "🎁 እንኳን ደስ አለዎት! <b>{bonus:.2f} ብር</b> ነፃ የምዝገባ ቦነስ ወደ ቦነስ ሂሳብዎ ገብቷል!\n"
            "አሁን መጫወት ይችላሉ።"
        ),
        "welcome_back": "👋 እንኳን ደህና መጡ፣ {name}!\n\n💳 ዋና ሂሳብ: {main:.2f} ብር\n🎁 ቦነስ ሂሳብ: {bonus:.2f} ብር",
        "main_menu_prompt": "ከታች ካለው ምናሌ የሚፈልጉትን ይምረጡ:",
        "cancel_btn": "❌ ሰርዝ",
        "cancelled": "ሂደቱ ተሰርዟል።",

        # Main Menu Buttons
        "btn_play": "🎮 ቢንጎ ይጫወቱ",
        "btn_deposit": "💰 ገንዘብ ያስገቡ",
        "btn_withdraw": "💸 ገንዘብ ያውጡ",
        "btn_balance": "💳 ቀሪ ሂሳብ",
        "btn_promo": "🎟️ ኩፖን ኮድ",
        "btn_invite": "👥 ጓደኛ ይጋብዙ",
        "btn_history": "📜 ታሪክ",
        "btn_language": "⚙️ ቋንቋ",

        # Play
        "play_local_notice": "🎮 ጀበና ቢንጎ | Jebena Bingo ለመክፈት ከታች ያለውን ሊንክ ይጫኑ (በአካባቢያዊ ሙከራ ሁነታ):\n{url}/app\n\n💡 በTelegram ውስጥ ለመክፈት ngrok ወይም cloudflared HTTPS ሊንክ በ .env ውስጥ WEBAPP_URL ላይ ያስገቡ።",
        "play_open_prompt": "🎮 ከታች ያለውን 'ቢንጎ ይጫወቱ' ቁልፍ በመጫን ጨዋታውን ይጀምሩ!",

        # Balance & History
        "balance_info": (
            "💳 <b>የሂሳብዎ ዝርዝር</b>\n\n"
            "💵 ዋና ሂሳብ (ለማውጣት የሚቻል): <b>{main:.2f} ብር</b>\n"
            "🎁 ቦነስ ሂሳብ (ለመጫወት ብቻ): <b>{bonus:.2f} ብር</b>\n"
            "🔒 በሂደት ላይ ያለ (Pending): <b>{locked:.2f} ብር</b>"
        ),
        "history_empty": "📜 እስካሁን ምንም የግብይት ታሪክ የለዎትም።",
        "history_header": "📜 <b>የቅርብ ጊዜ ግብይቶችዎ:</b>\n\n",

        # Deposit FSM
        "deposit_choose_method": "💰 የገንዘብ ማስገቢያ ዘዴ ይምረጡ:",
        "deposit_enter_amount": "💵 ማስገባት የሚፈልጉትን የገንዘብ መጠን (በብር) ያስገቡ (ዝቅተኛ {min_dep:.0f} ብር):",
        "deposit_invalid_amount": "❌ እባክዎ ትክክለኛ ቁጥር ያስገቡ (ቢያንስ {min_dep:.0f} ብር)።",
        "deposit_instructions": (
            "📲 <b>የክፍያ መመሪያ ({method})</b>\n\n"
            "የወኪል ቁጥር: <code>{account}</code>\n"
            "ስም: <b>{name}</b>\n"
            "መጠን: <b>{amount:.2f} ብር</b>\n\n"
            "ክፍያውን ከፈጸሙ በኋላ የደረሰዎትን <b>Transaction ID / SMS Reference</b> እዚህ ይላኩ:"
        ),
        "deposit_submitted": "✅ የ{amount:.2f} ብር የገንዘብ ማስገቢያ ጥያቄዎ ለአስተዳዳሪ ተልኳል። እንደተረጋገጠ ሂሳብዎ ይጨምራል።",
        "deposit_approved_user": "🎉 እንኳን ደስ አለዎት! የ<b>{amount:.2f} ብር</b> ገቢዎ ተቀባይነት አግኝቶ ወደ ዋና ሂሳብዎ ገብቷል።",
        "deposit_rejected_user": "❌ የ{amount:.2f} ብር ገቢ ጥያቄዎ ውድቅ ተደርጓል። እባክዎ Transaction ID በትክክል መላክዎን ያረጋግጡ።",

        # Withdrawal FSM
        "withdraw_enter_amount": "💸 ማውጣት የሚፈልጉትን መጠን ያስገቡ (ዝቅተኛ {min_wd:.0f} ብር)\n💵 ያለዎት ዋና ሂሳብ: <b>{main:.2f} ብር</b>",
        "withdraw_insufficient": "❌ በቂ ዋና ሂሳብ የለዎትም። (ቦነስ ሂሳብ ማውጣት አይቻልም)።",
        "withdraw_invalid_amount": "❌ ዝቅተኛው የማውጣት መጠን {min_wd:.0f} ብር ነው።",
        "withdraw_choose_method": "🏦 ገንዘቡ የሚላክበትን ዘዴ ይምረጡ:",
        "withdraw_enter_account": "📱 የ{method} ስልክ ቁጥርዎን ወይም የባንክ ሂሳብ ቁጥርዎን ያስገቡ:",
        "withdraw_enter_name": "👤 የሂሳብ ባለቤቱን ሙሉ ስም ያስገቡ:",
        "withdraw_submitted": "✅ የ<b>{amount:.2f} ብር</b> ወጪ ጥያቄዎ ቀርቧል። አስተዳዳሪው እንዳጸደቀው ገንዘቡ ይላክልዎታል።",
        "withdraw_approved_user": "✅ የ<b>{amount:.2f} ብር</b> ወጪ ጥያቄዎ ተፈጽሟል! ሂሳብዎን ያረጋግጡ።",
        "withdraw_rejected_user": "❌ የ{amount:.2f} ብር ወጪ ጥያቄዎ ተሰርዟል፤ ገንዘቡ ወደ ዋና ሂሳብዎ ተመልሷል።",

        # Promo & Referral
        "promo_enter_code": "🎟️ የኩፖን ኮድዎን (Promo Code) ያስገቡ:",
        "promo_invalid": "❌ ይህ ኩፖን ኮድ የተሳሳተ፣ ጊዜው ያለፈበት ወይም አስቀድመው የተጠቀሙበት ነው።",
        "promo_success": "🎉 ኩፖን <b>{code}</b> ተቀባይነት አግኝቷል! <b>{amount:.2f} ብር</b> ወደ ቦነስ ሂሳብዎ ገብቷል።",
        "invite_text": (
            "👥 <b>ጓደኞችዎን ይጋብዙና ቦነስ ያግኙ!</b>\n\n"
            "ጓደኛዎ በሊንክዎ ተመዝግቦ የመጀመሪያ ገቢ ሲያደርግ <b>{bonus:.2f} ብር</b> ቦነስ ያገኛሉ!\n\n"
            "🔗 የእርስዎ መጋበዣ ሊንክ:\n<code>{link}</code>"
        ),
        "referral_reward_user": "🎁 አንድ የጋበዙት ጓደኛ የመጀመሪያ ገቢ ስላደረገ <b>{bonus:.2f} ብር</b> ቦነስ አግኝተዋል!",

        # Mini App UI Keys
        "app_title": "ጀበና ቢንጎ | Jebena Bingo",
        "app_main_bal": "ዋና ሂሳብ",
        "app_bonus_bal": "ቦነስ",
        "app_select_stake": "የጨዋታ መደብ ይምረጡ (ETB)",
        "app_players": "ተጫዋቾች",
        "app_pool": "ጠቅላላ ሽልማት",
        "app_waiting": "ተጫዋቾችን በመጠባበቅ ላይ...",
        "app_countdown": "ጨዋታው ሊጀመር ነው",
        "app_playing": "ጨዋታው በመካሄድ ላይ",
        "app_pick_card": "ካርድ ይምረጡ (1 - 100)",
        "app_auto_daub": "ራስ-ሰር ምልክት",
        "app_manual_daub": "በእጅ ምልክት",
        "app_voice_on": "ድምጽ ክፍት",
        "app_voice_off": "ድምጽ ዝግ",
        "app_claim_bingo": "ቢንጎ! (BINGO!)",
        "app_winner_title": "🎉 አሸናፊ ተገኝቷል!",
        "app_no_bingo": "❌ ገና ቢንጎ አልሞላም! የሳቱትን ቁጥሮች ያረጋግጡ።",
        "app_insufficient": "❌ በቂ ሂሳብ የለዎትም! እባክዎ በቦቱ ገንዘብ ያስገቡ።",
    },
    "en": {
        # Onboarding & Language
        "choose_language": "🇪🇹 Welcome to ጀበና ቢንጎ | Jebena Bingo!\nPlease choose your language / እባክዎ ቋንቋ ይምረጡ:",
        "language_saved": "✅ Language updated to English.",
        "welcome_banner_caption": (
            "🟢 <b>ጀበና ቢንጎ</b> ⚪ <b>JEBENA BINGO</b>\n\n"
            "👋 Welcome to <b>Jebena Bingo</b>!\n"
            "🎁 Get a <b>20 ETB Free Registration Bonus</b> when you sign up!\n\n"
            "To start playing, tap '📱 Share Phone Number to Register' below."
        ),
        "request_contact": "📱 Please tap the button below to share your phone number and register.",
        "share_phone_btn": "📱 Share Phone Number to Register",
        "please_register_first": "Please register first by sending /start.",
        "phone_verified": (
            "✅ Phone number ({phone}) verified!\n\n"
            "🎁 Congratulations! A <b>{bonus:.2f} ETB</b> Free Registration Bonus has been credited to your Bonus Balance!\n"
            "You are ready to play."
        ),
        "welcome_back": "👋 Welcome back, {name}!\n\n💳 Main Balance: {main:.2f} ETB\n🎁 Bonus Balance: {bonus:.2f} ETB",
        "main_menu_prompt": "Choose an option from the menu below:",
        "cancel_btn": "❌ Cancel",
        "cancelled": "Action cancelled.",

        # Main Menu Buttons
        "btn_play": "🎮 Play Bingo",
        "btn_deposit": "💰 Deposit",
        "btn_withdraw": "💸 Withdraw",
        "btn_balance": "💳 Balance",
        "btn_promo": "🎟️ Promo Code",
        "btn_invite": "👥 Invite Friends",
        "btn_history": "📜 History",
        "btn_language": "⚙️ Language",

        # Play
        "play_local_notice": "🎮 Open ጀበና ቢንጎ | Jebena Bingo in your browser (local TEST_MODE):\n{url}/app\n\n💡 To launch inside Telegram, set WEBAPP_URL to your https:// ngrok or cloudflared URL in .env.",
        "play_open_prompt": "🎮 Tap the 'Play Bingo' button below to launch the game!",

        # Balance & History
        "balance_info": (
            "💳 <b>Your Wallet</b>\n\n"
            "💵 Main Balance (Withdrawable): <b>{main:.2f} ETB</b>\n"
            "🎁 Bonus Balance (Play-only): <b>{bonus:.2f} ETB</b>\n"
            "🔒 Pending Withdrawal: <b>{locked:.2f} ETB</b>"
        ),
        "history_empty": "📜 You have no transactions yet.",
        "history_header": "📜 <b>Recent Transactions:</b>\n\n",

        # Deposit FSM
        "deposit_choose_method": "💰 Select a deposit method:",
        "deposit_enter_amount": "💵 Enter the deposit amount in ETB (minimum {min_dep:.0f} ETB):",
        "deposit_invalid_amount": "❌ Please enter a valid amount (at least {min_dep:.0f} ETB).",
        "deposit_instructions": (
            "📲 <b>Payment Instructions ({method})</b>\n\n"
            "Agent Account: <code>{account}</code>\n"
            "Account Name: <b>{name}</b>\n"
            "Amount: <b>{amount:.2f} ETB</b>\n\n"
            "After sending the payment, reply with your <b>Transaction ID / SMS Reference</b>:"
        ),
        "deposit_submitted": "✅ Your deposit request of {amount:.2f} ETB has been sent to Admin for verification.",
        "deposit_approved_user": "🎉 Your deposit of <b>{amount:.2f} ETB</b> has been approved and credited to your Main Balance!",
        "deposit_rejected_user": "❌ Your deposit request of {amount:.2f} ETB was rejected. Please verify your Transaction ID.",

        # Withdrawal FSM
        "withdraw_enter_amount": "💸 Enter withdrawal amount (minimum {min_wd:.0f} ETB)\n💵 Available Main Balance: <b>{main:.2f} ETB</b>",
        "withdraw_insufficient": "❌ Insufficient Main Balance. (Bonus balance cannot be withdrawn).",
        "withdraw_invalid_amount": "❌ Minimum withdrawal is {min_wd:.0f} ETB.",
        "withdraw_choose_method": "🏦 Select withdrawal method:",
        "withdraw_enter_account": "📱 Enter your {method} phone or bank account number:",
        "withdraw_enter_name": "👤 Enter the account holder's full name:",
        "withdraw_submitted": "✅ Your withdrawal request of <b>{amount:.2f} ETB</b> is pending admin approval.",
        "withdraw_approved_user": "✅ Your withdrawal of <b>{amount:.2f} ETB</b> has been approved and sent!",
        "withdraw_rejected_user": "❌ Your withdrawal of {amount:.2f} ETB was rejected. Funds have been returned to your Main Balance.",

        # Promo & Referral
        "promo_enter_code": "🎟️ Enter your Promo Code:",
        "promo_invalid": "❌ Invalid, expired, or already redeemed promo code.",
        "promo_success": "🎉 Promo <b>{code}</b> redeemed! <b>{amount:.2f} ETB</b> added to your Bonus Balance.",
        "invite_text": (
            "👥 <b>Invite Friends & Earn!</b>\n\n"
            "Earn <b>{bonus:.2f} ETB</b> Bonus Balance when your invited friend makes their first approved deposit!\n\n"
            "🔗 Your Referral Link:\n<code>{link}</code>"
        ),
        "referral_reward_user": "🎁 Your invited friend completed their first deposit! You earned <b>{bonus:.2f} ETB</b> bonus!",

        # Mini App UI Keys
        "app_title": "ጀበና ቢንጎ | Jebena Bingo",
        "app_main_bal": "Main",
        "app_bonus_bal": "Bonus",
        "app_select_stake": "Select Stake Room (ETB)",
        "app_players": "Players",
        "app_pool": "Prize Pool",
        "app_waiting": "Waiting for players...",
        "app_countdown": "Starting in",
        "app_playing": "Game in Progress",
        "app_pick_card": "Pick a Card (1 - 100)",
        "app_auto_daub": "Auto-Daub",
        "app_manual_daub": "Manual Tap",
        "app_voice_on": "Voice On",
        "app_voice_off": "Voice Off",
        "app_claim_bingo": "BINGO!",
        "app_winner_title": "🎉 We Have a Winner!",
        "app_no_bingo": "❌ Not a valid Bingo yet! Keep watching the draws.",
        "app_insufficient": "❌ Insufficient balance! Please deposit via the Telegram bot.",
    },
}


def t(lang: str, key: str, **kwargs) -> str:
    lang_code = lang if lang in SUPPORTED_LANGUAGES else "am"
    text = TRANSLATIONS[lang_code].get(key) or TRANSLATIONS["en"].get(key) or key
    if kwargs:
        return text.format(**kwargs)
    return text


def all_button_texts(key: str) -> tuple[str, ...]:
    return tuple(TRANSLATIONS[lang][key] for lang in SUPPORTED_LANGUAGES if key in TRANSLATIONS[lang])

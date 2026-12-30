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

        # Main Menu Buttons (6-row pro layout)
        "btn_play": "🎮 ጌም ይጫወቱ (PLAY)",
        "btn_profile": "👤 ፕሮፋይል",
        "btn_balance": "💰 ሂሳብ",
        "btn_deposit": "📥 ገቢ (Deposit)",
        "btn_withdraw": "📤 ወጪ (Withdraw)",
        "btn_invite": "🔗 ጋብዝ & አግኝ",
        "btn_promote": "🗣️ ድርጅቱን አስተዋውቅ",
        "btn_promo": "🎟️ ፕሮሞ ኮድ",
        "btn_language": "🌐 ቋንቋ (Language)",
        "btn_guide": "📖 መመሪያ",
        "btn_support": "🆘 እርዳታ",
        "btn_rules": "📜 ደንቦች",
        "btn_history": "📜 ታሪክ",

        # Play
        "play_local_notice": "🎮 ጀበና ቢንጎ | Jebena Bingo ለመክፈት ከታች ያለውን ሊንክ ይጫኑ (በአካባቢያዊ ሙከራ ሁነታ):\n{url}/app\n\n💡 በTelegram ውስጥ ለመክፈት ngrok ወይም cloudflared HTTPS ሊንክ በ .env ውስጥ WEBAPP_URL ላይ ያስገቡ።",
        "play_open_prompt": "🎮 ከታች ያለውን 'ቢንጎ ይጫወቱ' ቁልፍ በመጫን ጨዋታውን ይጀምሩ!",

        # Balance & History
        "balance_info": (
            "💰 <b>የሂሳብ ማረጋገጫ:</b>\n\n"
            "🟢 መጫወቻ ሂሳብ (Play): <b>{bonus:.2f} ETB</b>\n"
            "🟡 ዋና ሂሳብ (Main): <b>{main:.2f} ETB</b>\n"
            "🔒 በሂደት ላይ (Pending): <b>{locked:.2f} ETB</b>"
        ),
        "profile_info": (
            "👤 <b>የተጫዋች ፕሮፋይል</b>\n\n"
            "📛 ስም: <b>{name}</b>\n"
            "📱 ስልክ: <code>{phone}</code>\n"
            "🆔 መለያ: <code>{tg_id}</code>\n"
            "🟢 መጫወቻ ሂሳብ (Play): <b>{bonus:.2f} ETB</b>\n"
            "🟡 ዋና ሂሳብ (Main): <b>{main:.2f} ETB</b>"
        ),
        "promote_text": (
            "🗣️ <b>ጀበና ቢንጎን ያስተዋውቁና ይሸለሙ!</b>\n\n"
            "ከታች ያለውን መልእክት ለጓደኞችዎ ወይም ለግሩፖች ያጋሩ:\n\n"
            "🔥 <b>ጀበና ቢንጎ | JEBENA BINGO!</b>\n"
            "🎁 ሲመዘገቡ <b>20 ETB ነፃ ቦነስ</b> ያግኙ!\n"
            "👉 {link}"
        ),
        "rules_text": (
            "📜 <b>የጨዋታው ደንቦች:</b>\n\n"
            "1️⃣ <b>የሂሳብ ደንቦች:</b>\n"
            "🟢 <b>መጫወቻ ሂሳብ:</b> ካርድ ገዝቶ ለመጫወት ብቻ የሚያገለግል ሲሆን በፍፁም ወጪ (Withdraw) ማድረግ አይቻልም።\n"
            "🟡 <b>ዋና ሂሳብ:</b> ተጫውተው ሲያሸንፉ ወይም ገቢ ሲያደርጉ የሚገባ ሲሆን በማንኛውም ሰዓት ወጪ ማድረግ ይችላሉ።\n\n"
            "2️⃣ <b>የገቢ ደንብ:</b>\n"
            "👉 ከ ቴሌብር ወደ ቴሌብር\n"
            "👉 ከ ሲቢኢ ብር ወደ ሲቢኢ ብር ብቻ ያስገቡ።\n\n"
            "3️⃣ <b>ማረጋገጫ:</b> ገቢ ሲያደርጉ የደረሰዎትን ትክክለኛ የባንክ (SMS/TxRef ወይም ሊንክ) በትክክል ያስገቡ።\n"
            "4️⃣ <b>እድሜ:</b> ተጫዋቾች ከ 21 ዓመት በላይ መሆን አለባቸው።"
        ),
        "guide_text": (
            "📖 <b>እንዴት መጫወት እና ማሸነፍ ይቻላል?</b>\n\n"
            "1. ከታች <b>🎮 ጌም ይጫወቱ (PLAY)</b> የሚለውን ይጫኑ።\n"
            "2. የሚፈልጉትን መደብ (10, 20, 50, 100 ETB) ይምረጡ።\n"
            "3. ከ 1-100 ካርቴላ ይምረጡ (ካርዱ ወዲያውኑ ይያዛል)።\n"
            "4. ቁጥሮች ሲወጡ አግድም፣ ቁልቁል፣ ሰያፍ ወይም 4 ማዕዘን ሲሞሉ <b>BINGO!</b> ይጫኑ!"
        ),
        "support_text": (
            "🆘 <b>እርዳታ እና ድጋፍ</b>\n\n"
            "ማንኛውም ጥያቄ ወይም የክፍያ ችግር ካለዎት Transaction IDዎን በመያዝ የድጋፍ አገልግሎታችንን ያግኙ።"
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
            "🔗 <b>ጋብዝ & አግኝ</b>\n\n"
            "ይህንን የራስዎ የሆነ መጋበዣ ሊንክ ለጓደኞችዎ ይላኩ። ጓደኛዎ በእርስዎ ሊንክ ገብቶ ሲመዘገብ እና ገቢ ሲያደርግ <b>{bonus:.2f} ETB</b> መጫወቻ ቦነስ ያገኛሉ!\n\n"
            "👇 የጋብዝ ሊንክዎ:\n<code>{link}</code>\n\n"
            "📊 <b>የእርስዎ መረጃ (Your Stats):</b>\n"
            "👥 የጋበዙት ሰው (Invited): <b>{invited} ሰው</b>\n"
            "💰 አሁን ያለው መጫወቻ ሂሳብ: <b>{bonus_bal:.2f} ETB</b>"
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

        # Main Menu Buttons (6-row pro layout)
        "btn_play": "🎮 Play Bingo (PLAY)",
        "btn_profile": "👤 Profile",
        "btn_balance": "💰 Balance",
        "btn_deposit": "📥 Deposit",
        "btn_withdraw": "📤 Withdraw",
        "btn_invite": "🔗 Invite & Earn",
        "btn_promote": "🗣️ Promote",
        "btn_promo": "🎟️ Promo Code",
        "btn_language": "🌐 Language",
        "btn_guide": "📖 Guide",
        "btn_support": "🆘 Support",
        "btn_rules": "📜 Rules",
        "btn_history": "📜 History",

        # Play
        "play_local_notice": "🎮 Open ጀበና ቢንጎ | Jebena Bingo in your browser (local TEST_MODE):\n{url}/app\n\n💡 To launch inside Telegram, set WEBAPP_URL to your https:// ngrok or cloudflared URL in .env.",
        "play_open_prompt": "🎮 Tap the 'Play Bingo' button below to launch the game!",

        # Balance & History
        "balance_info": (
            "💰 <b>Wallet Balance:</b>\n\n"
            "🟢 Play Wallet (Bonus): <b>{bonus:.2f} ETB</b>\n"
            "🟡 Main Wallet (Withdrawable): <b>{main:.2f} ETB</b>\n"
            "🔒 Pending Withdrawal: <b>{locked:.2f} ETB</b>"
        ),
        "profile_info": (
            "👤 <b>Player Profile</b>\n\n"
            "📛 Name: <b>{name}</b>\n"
            "📱 Phone: <code>{phone}</code>\n"
            "🆔 ID: <code>{tg_id}</code>\n"
            "🟢 Play Wallet: <b>{bonus:.2f} ETB</b>\n"
            "🟡 Main Wallet: <b>{main:.2f} ETB</b>"
        ),
        "promote_text": (
            "🗣️ <b>Promote Jebena Bingo & Earn!</b>\n\n"
            "Forward this message to friends or groups:\n\n"
            "🔥 <b>ጀበና ቢንጎ | JEBENA BINGO!</b>\n"
            "🎁 Get a <b>20 ETB Free Registration Bonus</b>!\n"
            "👉 {link}"
        ),
        "rules_text": (
            "📜 <b>Game Rules:</b>\n\n"
            "1️⃣ <b>Wallet Rules:</b>\n"
            "🟢 <b>Play Wallet:</b> Used only for buying bingo cards; cannot be withdrawn.\n"
            "🟡 <b>Main Wallet:</b> Winnings and deposits; withdrawable anytime.\n\n"
            "2️⃣ <b>Deposit Rules:</b>\n"
            "👉 Transfer Telebirr-to-Telebirr or CBE Birr-to-CBE Birr.\n"
            "3️⃣ <b>Verification:</b> Submit your exact SMS/TxRef or receipt link.\n"
            "4️⃣ <b>Age:</b> Players must be 21+."
        ),
        "guide_text": (
            "📖 <b>How to Play & Win</b>\n\n"
            "1. Tap <b>🎮 Play Bingo (PLAY)</b>.\n"
            "2. Choose a stake room (10, 20, 50, or 100 ETB).\n"
            "3. Pick your lucky card (1–100).\n"
            "4. Complete any Row, Column, Diagonal, or Four Corners and tap <b>BINGO!</b>"
        ),
        "support_text": (
            "🆘 <b>Help & Support</b>\n\n"
            "If you have any payment or game issues, please contact support with your Transaction ID."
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
            "🔗 <b>Invite & Earn</b>\n\n"
            "Share your referral link with friends. Earn <b>{bonus:.2f} ETB</b> Play Bonus when they join and complete their first deposit!\n\n"
            "👇 Your Referral Link:\n<code>{link}</code>\n\n"
            "📊 <b>Your Stats:</b>\n"
            "👥 Invited: <b>{invited} users</b>\n"
            "💰 Current Play Wallet: <b>{bonus_bal:.2f} ETB</b>"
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

(() => {
  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  if (tg) {
    tg.ready();
    tg.expand();
  }

  const urlParams = new URLSearchParams(window.location.search);
  const hasTestUserParam = urlParams.has("test_user");
  const testUserParam = urlParams.get("test_user") || "";
  const initData = tg && tg.initData ? tg.initData : "";
  let webToken = localStorage.getItem("jb_web_token") || "";

  let currentLang = "am";
  let i18n = {};
  let currentStake = 10;
  let currentTab = "home";
  let ws = null;
  let roomState = null;
  let autoDaub = true;
  let voiceOn = true;
  let manualMarked = new Set();

  const el = (id) => document.getElementById(id);

  function haptic(type = "light") {
    try {
      if (tg && tg.HapticFeedback) {
        if (type === "success" || type === "error") tg.HapticFeedback.notificationOccurred(type);
        else tg.HapticFeedback.impactOccurred(type);
      }
    } catch (_) {}
  }

  function showToast(msg, isError = false) {
    const box = el("toast-box");
    box.textContent = msg;
    box.className = `text-xs font-semibold px-3 py-2 rounded-xl border ${
      isError
        ? "bg-rose-500/15 border-rose-500/40 text-rose-200"
        : "bg-emerald-500/15 border-emerald-500/40 text-emerald-200"
    }`;
    box.classList.remove("hidden");
    setTimeout(() => box.classList.add("hidden"), 3500);
  }

  function speakBall(letter, ball) {
    if (!voiceOn || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(`${letter} ${ball}`);
      utter.rate = 1.05;
      utter.lang = "en-US";
      window.speechSynthesis.speak(utter);
    } catch (_) {}
  }

  function speakBingo(winnerName) {
    if (!voiceOn) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        const ctx = new AudioCtx();
        [523.25, 659.25, 783.99, 1046.5].forEach((freq, idx) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = "triangle";
          osc.frequency.value = freq;
          gain.gain.setValueAtTime(0.12, ctx.currentTime + idx * 0.08);
          gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + idx * 0.08 + 0.35);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(ctx.currentTime + idx * 0.08);
          osc.stop(ctx.currentTime + idx * 0.08 + 0.36);
        });
      }
    } catch (_) {}
    if ("speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(`Bingo! ${winnerName || ""}`);
        utter.rate = 1.0;
        utter.pitch = 1.1;
        utter.lang = "en-US";
        window.speechSynthesis.speak(utter);
      } catch (_) {}
    }
  }

  function authHeaders() {
    const headers = { "Content-Type": "application/json" };
    if (initData) headers["X-Telegram-Init-Data"] = initData;
    else if (webToken) headers["X-Web-Token"] = webToken;
    else if (hasTestUserParam && testUserParam) headers["X-Test-User"] = testUserParam;
    return headers;
  }

  function showAuthScreen(mode = "register") {
    el("auth-screen").classList.remove("hidden");
    el("auth-error").classList.add("hidden");
    const isReg = mode === "register";
    el("form-register").classList.toggle("hidden", !isReg);
    el("form-login").classList.toggle("hidden", isReg);
    el("auth-subtitle").textContent = isReg
      ? "ይመዝገቡ (20 ETB ነፃ ቦነስ ያግኙ)"
      : "ወደ አካውንትዎ ይግቡ (Login)";
  }

  function hideAuthScreen() {
    el("auth-screen").classList.add("hidden");
  }

  function formatTimer(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return `${mm}:${ss}`;
  }

  function switchTab(tab) {
    currentTab = tab;
    ["home", "game", "wallet", "rank", "profile"].forEach((t) => {
      el(`view-${t}`).classList.toggle("hidden", t !== tab);
    });
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      const active = btn.dataset.tab === tab;
      btn.className = `nav-tab flex flex-col items-center gap-0.5 ${active ? "text-amber-400" : "text-slate-400"}`;
    });
    if (tab === "wallet") loadWallet();
    if (tab === "rank") loadLeaderboard();
  }

  async function fetchI18n(lang) {
    const res = await fetch(`/api/i18n/${lang}`);
    i18n = await res.json();
    currentLang = lang;
    applyTranslations();
  }

  function applyTranslations() {
    const isAm = currentLang === "am";
    el("btn-lang-am").className = `px-2.5 py-1 rounded-md transition ${isAm ? "bg-white text-slate-950" : "text-slate-400"}`;
    el("btn-lang-en").className = `px-2.5 py-1 rounded-md transition ${!isAm ? "bg-white text-slate-950" : "text-slate-400"}`;

    el("lbl-kpi-timer").textContent = isAm ? "ጨዋታው ሊጀምር ነው" : "Starting In";
    el("lbl-kpi-pool").textContent = isAm ? "ደራሽ" : "Prize Pool";
    el("lbl-kpi-status").textContent = isAm ? "ሁኔታ" : "Status";
    el("lbl-pick-card").textContent = isAm ? "ካርቴላ ይምረጡ" : "Pick a Card";
    el("lbl-birr").textContent = isAm ? "ብር" : "ETB";
    el("lbl-taken").textContent = isAm ? "የተያዙ ካርዶች" : "Taken";
    el("lbl-live-pool").textContent = isAm ? "ደራሽ" : "Pool";
    el("lbl-my-ticket").textContent = isAm ? "የእኔ ካርቴላ (My Ticket)" : "My Ticket";
    el("btn-daub-mode").textContent = autoDaub ? "AUTO" : "TAP";
    el("btn-voice-mode").textContent = voiceOn ? "🔊" : "🔇";
  }

  async function loadUser() {
    if (!initData && !webToken && !hasTestUserParam) {
      showAuthScreen("register");
      return null;
    }

    const res = await fetch("/api/me", { headers: authHeaders() });
    if (!res.ok) {
      if (webToken) {
        localStorage.removeItem("jb_web_token");
        webToken = "";
      }
      if (!initData && !hasTestUserParam) {
        showAuthScreen("login");
        return null;
      }
      let detail = "Auth failed";
      try {
        const err = await res.json();
        if (err && err.detail) detail = err.detail;
      } catch (_) {}
      el("ui-player-name").textContent = "Auth Required";
      el("ui-player-phone").textContent = initData ? "initData rejected" : "Missing initData";
      showToast(detail, true);
      roomState = { claimed_numbers: [], my_cards: [], cards_count: 0, total_pool: 0, status: "waiting" };
      renderLobbyGrid();
      return null;
    }
    hideAuthScreen();
    const user = await res.json();
    el("ui-player-name").textContent = user.full_name;
    el("ui-player-phone").textContent = user.phone_number || "Unverified";
    el("ui-main-bal").textContent = user.main_balance.toFixed(2);
    el("ui-bonus-bal").textContent = user.bonus_balance.toFixed(2);
    el("ui-bot-footer").textContent = `@${user.bot_username || "jebena_bingo_bot"}`;

    el("p-name").textContent = user.full_name;
    el("p-phone").textContent = user.phone_number || "Not shared";
    el("p-tgid").textContent = user.telegram_id;
    el("btn-web-logout").classList.toggle("hidden", !webToken || Boolean(initData));

    if (user.test_mode) el("test-mode-banner").classList.remove("hidden");
    if (!user.is_registered && !user.test_mode) {
      el("unregistered-notice").classList.remove("hidden");
    }

    await fetchI18n(user.language || "am");
    return user;
  }

  async function loadWallet() {
    const res = await fetch("/api/wallet", { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    el("w-main").textContent = `${data.main_balance.toFixed(2)} ETB`;
    el("w-bonus").textContent = `${data.bonus_balance.toFixed(2)} ETB`;
    const list = el("wallet-tx-list");
    if (!data.transactions.length) {
      list.innerHTML = `<div class="text-slate-500">No transactions yet.</div>`;
      return;
    }
    list.innerHTML = data.transactions
      .map((tx) => {
        const sign = tx.amount > 0 ? "+" : "";
        const color = tx.amount >= 0 ? "text-emerald-400" : "text-rose-400";
        return `<div class="flex justify-between py-1.5 border-b border-slate-800/70">
          <span class="uppercase font-bold text-slate-300">${tx.type} <span class="text-[10px] text-slate-500">[${tx.status}]</span></span>
          <span class="font-black ${color}">${sign}${tx.amount.toFixed(2)} ETB</span>
        </div>`;
      })
      .join("");
  }

  async function loadLeaderboard() {
    const res = await fetch("/api/leaderboard");
    if (!res.ok) return;
    const rows = await res.json();
    const list = el("rank-list");
    if (!rows.length) {
      list.innerHTML = `<div class="text-slate-500">No winners yet.</div>`;
      return;
    }
    list.innerHTML = rows
      .map((r, i) => `<div class="flex justify-between items-center py-1.5 border-b border-slate-800/70">
        <div><span class="text-amber-400 font-black">#${i + 1}</span> <span class="font-bold text-white">${r.name}</span> <span class="text-[10px] text-slate-400">(${r.wins} wins)</span></div>
        <div class="font-black text-emerald-400">${r.total_won.toFixed(2)} ETB</div>
      </div>`)
      .join("");
  }

  function connectRoom(stake) {
    if (ws) {
      ws.close();
      ws = null;
    }
    currentStake = stake;
    el("ui-stake-label").textContent = stake;

    document.querySelectorAll(".stake-btn").forEach((btn) => {
      const s = Number(btn.dataset.stake);
      btn.className = s === stake
        ? "stake-btn py-1.5 rounded-xl font-extrabold text-xs bg-emerald-600 text-white shadow"
        : "stake-btn py-1.5 rounded-xl font-extrabold text-xs bg-[#11192c] border border-slate-800 text-slate-300";
    });

    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const query = initData
      ? `init_data=${encodeURIComponent(initData)}`
      : webToken
      ? `web_token=${encodeURIComponent(webToken)}`
      : `test_user=${encodeURIComponent(testUserParam)}`;
    ws = new WebSocket(`${proto}//${window.location.host}/ws/${stake}?${query}`);

    ws.onmessage = (event) => handleWsMessage(JSON.parse(event.data));
    ws.onclose = () => {
      setTimeout(() => {
        if (currentStake === stake) connectRoom(stake);
      }, 2500);
    };
  }

  function handleWsMessage(data) {
    if (data.type === "room_state") {
      roomState = data;
      if (data.status === "playing" && currentTab === "home") switchTab("game");
      if (data.status === "waiting" && currentTab === "game") switchTab("home");
      renderAll();
    } else if (data.type === "card_claimed") {
      if (!roomState) return;
      roomState.claimed_numbers = data.claimed_numbers;
      roomState.cards_count = data.cards_count;
      roomState.player_count = data.player_count;
      roomState.total_pool = data.total_pool;
      renderLobbyGrid();
      renderStatus();
    } else if (data.type === "claim_card_result") {
      if (!data.ok) {
        haptic("error");
        showToast(data.message, true);
        return;
      }
      haptic("medium");
      if (data.balances) {
        el("ui-main-bal").textContent = data.balances.main_balance.toFixed(2);
        el("ui-bonus-bal").textContent = data.balances.bonus_balance.toFixed(2);
      }
      if (!roomState.my_cards) roomState.my_cards = [];
      roomState.my_cards.push({ card_number: data.card_number, grid: data.grid });
      renderStatus();
      renderLobbyGrid();
      renderMyCards();
    } else if (data.type === "countdown_tick") {
      if (!roomState) return;
      roomState.status = "countdown";
      roomState.countdown_left = data.countdown_left;
      renderStatus();
    } else if (data.type === "game_started") {
      if (!roomState) return;
      roomState.status = "playing";
      roomState.drawn_balls = [];
      haptic("success");
      switchTab("game");
      renderAll();
    } else if (data.type === "ball_drawn") {
      if (!roomState) return;
      roomState.drawn_balls = data.drawn_balls;
      roomState.last_ball = data.ball;
      roomState.last_letter = data.letter;
      haptic("light");
      speakBall(data.letter, data.ball);
      renderBalls();
      renderMasterBoard();
      renderMyCards();
    } else if (data.type === "bingo_result") {
      if (!data.ok) {
        haptic("error");
        showToast(i18n.app_no_bingo || data.message, true);
      }
    } else if (data.type === "bingo_winner") {
      haptic("success");
      showWinnerModal(data.winner);
      loadUser();
    } else if (data.type === "round_ended_no_winner") {
      showToast("All 75 balls drawn! Starting next round...", false);
    }
  }

  function showWinnerModal(w) {
    speakBingo(w.player_name);
    el("ui-winner-name").textContent = w.player_name;
    el("ui-winner-phone").textContent = `ስልክ: ${w.player_phone || "09XXXXXX"}`;
    el("ui-winner-card-num").textContent = `አሸናፊ ካርቴላ: #${w.card_number}`;
    el("ui-winner-prize").textContent = `${w.prize.toFixed(2)} ETB`;

    const drawnSet = new Set(w.drawn_balls || (roomState ? roomState.drawn_balls : []));
    const gridEl = el("winner-card-grid");
    gridEl.innerHTML = "";
    (w.grid || []).forEach((row) => {
      row.forEach((val) => {
        const cell = document.createElement("div");
        if (val === "FREE") {
          cell.className = "h-8 rounded-lg flex items-center justify-center text-sky-500 text-sm";
          cell.textContent = "★";
        } else if (drawnSet.has(val)) {
          cell.className = "h-8 rounded-full bg-emerald-500 text-white flex items-center justify-center shadow";
          cell.textContent = val;
        } else {
          cell.className = "h-8 rounded-lg text-slate-700 flex items-center justify-center";
          cell.textContent = val;
        }
        gridEl.appendChild(cell);
      });
    });

    el("winner-modal").classList.remove("hidden");
  }

  function renderAll() {
    if (!roomState) return;
    if (roomState.status === "waiting") {
      el("winner-modal").classList.add("hidden");
      manualMarked.clear();
    }
    renderStatus();
    renderLobbyGrid();
    renderBalls();
    renderMasterBoard();
    renderMyCards();
  }

  function renderStatus() {
    if (!roomState) return;
    const poolStr = Number(roomState.total_pool || 0).toFixed(2);
    el("ui-pool-amount").textContent = poolStr;
    el("ui-floating-pool").textContent = poolStr;
    el("ui-cards-count").textContent = roomState.cards_count || 0;
    el("ui-my-cards-count").textContent = `${(roomState.my_cards || []).length} / 4`;

    el("ui-countdown-val").textContent = roomState.status === "countdown"
      ? formatTimer(roomState.countdown_left)
      : (roomState.status === "playing" ? "LIVE" : "00:30");

    const statusBadge = {
      waiting: "⏳ Waiting",
      countdown: "⏱️ Ready",
      playing: "🔴 LIVE",
      finished: "🏆 Winner",
    }[roomState.status] || roomState.status;
    el("ui-room-status").textContent = statusBadge;

    // Game view top stats
    el("ui-g-round").textContent = `#${roomState.round_id || 1}`;
    el("ui-g-stake").textContent = Number(roomState.stake || 10).toFixed(2);
    el("ui-g-prize").textContent = poolStr;
    el("ui-g-balls").textContent = `${(roomState.drawn_balls || []).length}/75`;
  }

  function renderLobbyGrid() {
    const grid = el("card-grid-100");
    grid.innerHTML = "";
    const claimedSet = new Set(roomState.claimed_numbers || []);
    const mySet = new Set((roomState.my_cards || []).map((c) => c.card_number));

    for (let i = 1; i <= 100; i++) {
      const btn = document.createElement("button");
      btn.textContent = i;
      const isMine = mySet.has(i);
      const isClaimed = claimedSet.has(i);

      if (isMine) {
        btn.className = "h-8 rounded-lg text-[11px] font-black bg-emerald-500 text-slate-950 shadow";
        btn.disabled = true;
      } else if (isClaimed) {
        btn.className = "h-8 rounded-lg text-[11px] font-bold bg-[#1a2235] border border-slate-700 text-slate-300 cursor-not-allowed";
        btn.disabled = true;
      } else {
        btn.className = "h-8 rounded-lg text-[11px] font-bold bg-[#101829] hover:bg-emerald-600/80 border border-slate-800/80 text-slate-400 hover:text-white transition";
        btn.onclick = () => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: "claim_card", card_number: i }));
          }
        };
      }
      grid.appendChild(btn);
    }
  }

  function renderBalls() {
    const drawn = roomState.drawn_balls || [];
    el("ui-g-balls").textContent = `${drawn.length}/75`;
    el("current-ball-label").textContent =
      roomState.last_ball ? `${roomState.last_letter}-${roomState.last_ball}` : "--";

    const strip = el("recent-balls-strip");
    strip.innerHTML = "";
    drawn.slice(-6).reverse().forEach((b) => {
      const l = b <= 15 ? "B" : b <= 30 ? "I" : b <= 45 ? "N" : b <= 60 ? "G" : "O";
      const pill = document.createElement("div");
      pill.className = "w-8 h-8 rounded-full border-2 border-emerald-400 bg-emerald-500/20 text-white text-[9px] font-black flex items-center justify-center shrink-0";
      pill.textContent = `${l}-${b}`;
      strip.appendChild(pill);
    });
  }

  function renderMasterBoard() {
    const board = el("master-board-75");
    board.innerHTML = "";
    const drawnSet = new Set(roomState.drawn_balls || []);
    const lastBall = roomState.last_ball;
    const colColors = ["text-sky-400", "text-indigo-400", "text-purple-400", "text-emerald-400", "text-orange-400"];

    for (let row = 0; row < 15; row++) {
      for (let col = 0; col < 5; col++) {
        const num = col * 15 + row + 1;
        const cell = document.createElement("div");
        cell.textContent = num;
        if (num === lastBall) {
          cell.className = "py-0.5 rounded bg-white text-slate-950 font-black shadow";
        } else if (drawnSet.has(num)) {
          cell.className = "py-0.5 rounded bg-emerald-500 text-slate-950 font-black";
        } else {
          cell.className = `py-0.5 rounded bg-[#0c1220] ${colColors[col]}`;
        }
        board.appendChild(cell);
      }
    }
  }

  function renderMyCards() {
    const container = el("my-cards-container");
    const myCards = roomState.my_cards || [];
    const drawnSet = new Set(roomState.drawn_balls || []);

    if (myCards.length === 0) {
      container.innerHTML = `<div class="text-xs text-slate-500 text-center py-6">No card selected for this round.</div>`;
      return;
    }

    container.innerHTML = "";
    myCards.forEach((card) => {
      const wrapper = document.createElement("div");
      wrapper.className = "bg-[#0c1220] border border-slate-800 rounded-xl p-2 space-y-1.5";

      const header = document.createElement("div");
      header.className = "flex items-center justify-between";
      header.innerHTML = `<span class="text-[11px] font-black text-amber-400">#${card.card_number}</span>`;

      if (roomState.status === "playing") {
        const bingoBtn = document.createElement("button");
        bingoBtn.textContent = "BINGO!";
        bingoBtn.className = "px-3 py-1 rounded-lg bg-gradient-to-r from-amber-400 to-orange-500 text-slate-950 font-black text-[11px] shadow active:scale-95";
        bingoBtn.onclick = () => {
          haptic("medium");
          ws.send(JSON.stringify({ action: "claim_bingo", card_number: card.card_number }));
        };
        header.appendChild(bingoBtn);
      }
      wrapper.appendChild(header);

      const letters = document.createElement("div");
      letters.className = "grid grid-cols-5 gap-1 text-center text-[10px] font-black text-white";
      [
        ["B", "bg-sky-500"],
        ["I", "bg-indigo-500"],
        ["N", "bg-purple-500"],
        ["G", "bg-emerald-500"],
        ["O", "bg-orange-500"],
      ].forEach(([l, bg]) => {
        const d = document.createElement("div");
        d.className = `${bg} rounded py-0.5`;
        d.textContent = l;
        letters.appendChild(d);
      });
      wrapper.appendChild(letters);

      const gridEl = document.createElement("div");
      gridEl.className = "grid grid-cols-5 gap-1";
      card.grid.forEach((row) => {
        row.forEach((val) => {
          const cell = document.createElement("button");
          const isFree = val === "FREE";
          const markKey = `${card.card_number}:${val}`;
          const isMarked = isFree || (autoDaub ? drawnSet.has(val) : manualMarked.has(markKey));

          cell.textContent = isFree ? "★" : val;
          cell.className = `bingo-cell h-8 rounded-lg font-extrabold text-xs flex items-center justify-center border ${
            isMarked
              ? "bg-emerald-500 text-slate-950 border-emerald-300 shadow"
              : "bg-slate-800/80 text-slate-200 border-slate-700"
          }`;

          if (!isFree && !autoDaub) {
            cell.onclick = () => {
              if (manualMarked.has(markKey)) manualMarked.delete(markKey);
              else manualMarked.add(markKey);
              haptic("light");
              renderMyCards();
            };
          }
          gridEl.appendChild(cell);
        });
      });
      wrapper.appendChild(gridEl);
      container.appendChild(wrapper);
    });
  }

  // Event Listeners
  document.querySelectorAll(".stake-btn").forEach((btn) => {
    btn.onclick = () => connectRoom(Number(btn.dataset.stake));
  });

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });

  async function setLanguage(lang) {
    await fetch("/api/user/language", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ language: lang }),
    });
    await fetchI18n(lang);
    renderAll();
  }

  el("btn-lang-am").onclick = () => setLanguage("am");
  el("btn-lang-en").onclick = () => setLanguage("en");

  el("btn-daub-mode").onclick = () => {
    autoDaub = !autoDaub;
    applyTranslations();
    renderMyCards();
  };

  el("btn-voice-mode").onclick = () => {
    voiceOn = !voiceOn;
    applyTranslations();
  };

  el("btn-close-webapp").onclick = () => {
    if (tg) tg.close();
  };

  // Browser Auth Form Handlers
  el("btn-show-login").onclick = () => showAuthScreen("login");
  el("btn-show-register").onclick = () => showAuthScreen("register");
  el("toggle-reg-pass").onclick = () => {
    const inp = el("reg-pass");
    inp.type = inp.type === "password" ? "text" : "password";
  };

  el("form-register").onsubmit = async (e) => {
    e.preventDefault();
    el("auth-error").classList.add("hidden");
    const res = await fetch("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        full_name: el("reg-name").value,
        phone_number: el("reg-phone").value,
        password: el("reg-pass").value,
        referral_code: el("reg-ref").value || null,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      el("auth-error").textContent = data.detail || "Registration failed";
      el("auth-error").classList.remove("hidden");
      return;
    }
    webToken = data.token;
    localStorage.setItem("jb_web_token", webToken);
    const u = await loadUser();
    if (u) connectRoom(10);
  };

  el("form-login").onsubmit = async (e) => {
    e.preventDefault();
    el("auth-error").classList.add("hidden");
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        phone_number: el("login-phone").value,
        password: el("login-pass").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      el("auth-error").textContent = data.detail || "Login failed";
      el("auth-error").classList.remove("hidden");
      return;
    }
    webToken = data.token;
    localStorage.setItem("jb_web_token", webToken);
    const u = await loadUser();
    if (u) connectRoom(10);
  };

  el("btn-web-logout").onclick = () => {
    localStorage.removeItem("jb_web_token");
    webToken = "";
    if (ws) ws.close();
    showAuthScreen("login");
  };

  loadUser().then((u) => {
    if (u) connectRoom(10);
  });
})();

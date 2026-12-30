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
  let lastSpokenBall = null;
  let lastCountdownRound = null;
  const audioPlayer = new Audio();
  audioPlayer.preload = "auto";

  function unlockAudio() {
    try {
      audioPlayer.muted = true;
      const p = audioPlayer.play();
      if (p && p.catch) p.catch(() => {});
      audioPlayer.pause();
      audioPlayer.currentTime = 0;
      audioPlayer.muted = false;
    } catch (_) {}
  }
  document.addEventListener("pointerdown", unlockAudio, { once: true });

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

  function playAudioFile(src) {
    if (!voiceOn) return;
    try {
      audioPlayer.pause();
      audioPlayer.currentTime = 0;
      audioPlayer.src = src;
      const p = audioPlayer.play();
      if (p && p.catch) p.catch(() => {});
    } catch (_) {}
  }

  function speakBall(letter, ball) {
    if (!voiceOn || !letter || !ball) return;
    if (lastSpokenBall === ball) return;
    lastSpokenBall = ball;
    playAudioFile(`/static/audio/${letter}${ball}.mp3`);
  }

  function speakBingo() {
    if (!voiceOn) return;
    playAudioFile("/static/audio/game_stopped.mp3");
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
    ["home", "ticket", "wallet", "rank", "profile"].forEach((t) => {
      el(`view-${t}`).classList.toggle("hidden", t !== tab);
    });
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      const active = btn.dataset.tab === tab;
      btn.className = `nav-tab flex flex-col items-center gap-0.5 ${active ? "text-amber-400" : "text-slate-400"}`;
    });
    if (tab === "wallet") loadWallet();
    if (tab === "rank") loadLeaderboard();
    if (tab === "profile") loadProfileStats();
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
    el("p-avatar-letter").textContent = (user.full_name || "P").charAt(0).toUpperCase();
    el("p-share-link").value = `https://t.me/${user.bot_username || "jebena_bingo_bot"}?start=ref_${user.telegram_id}`;
    el("wd-account").value = user.phone_number || "";
    el("wd-name").value = user.full_name || "";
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
    const res = await fetch("/api/leaderboard", { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    const rows = data.top || [];
    const podium = el("rank-podium");
    const list = el("rank-list");

    el("rank-my-pos").textContent = data.my_rank ? `#${data.my_rank}` : "—";
    el("rank-my-cards").textContent = `${data.my_cards || 0} ካርዶች`;

    if (!rows.length) {
      podium.innerHTML = "";
      list.innerHTML = `<div class="text-slate-500 text-center py-6 bg-[#11192c] border border-slate-800 rounded-2xl">እስካሁን ተጫዋቾች የሉም (No ranked players yet).</div>`;
      return;
    }

    const podiumSlots = [
      { row: rows[1], rank: 2, border: "border-slate-400/50", badgeBg: "bg-slate-300 text-slate-950", pad: "pt-6 pb-3", crown: "" },
      { row: rows[0], rank: 1, border: "border-amber-400/70 shadow-[0_0_20px_rgba(245,158,11,0.18)]", badgeBg: "bg-amber-400 text-slate-950", pad: "pt-8 pb-4", crown: '<div class="text-lg -mt-8 mb-0.5">👑</div>' },
      { row: rows[2], rank: 3, border: "border-orange-500/50", badgeBg: "bg-amber-600 text-white", pad: "pt-6 pb-2.5", crown: "" },
    ];

    podium.innerHTML = podiumSlots
      .map((s) => {
        if (!s.row) return `<div></div>`;
        return `<div class="relative bg-[#11192c] border ${s.border} rounded-2xl ${s.pad} px-2 text-center">
          <div class="absolute -top-4 left-1/2 -translate-x-1/2 flex flex-col items-center">
            ${s.crown}
            <div class="w-8 h-8 rounded-full ${s.badgeBg} font-black text-sm flex items-center justify-center shadow-lg">${s.rank}</div>
          </div>
          <div class="text-xs font-extrabold text-white truncate mt-1">${s.row.name}</div>
          <div class="mt-1.5 inline-block px-2 py-0.5 rounded bg-amber-100/90 text-slate-950 text-[10px] font-black">
            ${s.row.cards.toLocaleString()} Cards
          </div>
        </div>`;
      })
      .join("");

    list.innerHTML = rows.slice(3)
      .map((r, i) => `<div class="bg-[#11192c] border border-slate-800 border-l-2 border-l-emerald-500 rounded-xl px-3 py-2.5 flex justify-between items-center">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="w-6 h-6 rounded-full border border-emerald-500/50 bg-emerald-500/10 text-emerald-300 text-[11px] font-black flex items-center justify-center shrink-0">${i + 4}</span>
          <span class="font-bold text-white truncate">${r.name}</span>
        </div>
        <span class="font-black text-emerald-400 shrink-0">${r.cards.toLocaleString()} Cards</span>
      </div>`)
      .join("");
  }

  async function loadProfileStats() {
    const res = await fetch("/api/profile/stats", { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    el("p-tickets-week").textContent = data.tickets_week;
    el("p-won-week").textContent = `${data.won_week.toFixed(2)} ETB`;
    const hist = el("game-history-list");
    if (!data.games.length) {
      hist.innerHTML = `<div class="text-center py-6 text-slate-500">ታሪክ የለም (No games played yet)</div>`;
      return;
    }
    hist.innerHTML = data.games
      .map((g) => `<div class="flex justify-between items-center py-2 border-b border-slate-800/70">
        <div>
          <div class="font-bold text-white">Round #${g.round_id} • Card #${g.card_number}</div>
          <div class="text-[10px] text-slate-400">Stake: ${g.stake} ETB [${g.status}]</div>
        </div>
        <div class="font-black ${g.won ? "text-emerald-400" : "text-slate-500"}">
          ${g.won ? `+${g.prize.toFixed(2)} ETB` : "—"}
        </div>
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
      renderAll();
    } else if (data.type === "card_claimed") {
      if (!roomState) return;
      roomState.claimed_numbers = data.claimed_numbers;
      roomState.cards_count = data.cards_count;
      roomState.player_count = data.player_count;
      roomState.total_pool = data.total_pool;
      renderLobbyGrid();
      renderStatus();
    } else if (data.type === "pool_updated") {
      if (!roomState) return;
      roomState.total_pool = data.total_pool;
      roomState.cards_count = data.cards_count;
      roomState.player_count = data.player_count;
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
      if (lastCountdownRound !== roomState.round_id) {
        lastCountdownRound = roomState.round_id;
        playAudioFile("/static/audio/game_started.mp3");
      }
      renderStatus();
    } else if (data.type === "game_started") {
      if (!roomState) return;
      roomState.status = "playing";
      roomState.drawn_balls = [];
      lastSpokenBall = null;
      haptic("success");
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
    const isPlaying = roomState.status === "playing";
    el("lobby-section").classList.toggle("hidden", isPlaying);
    el("home-live-arena").classList.toggle("hidden", !isPlaying);

    const poolStr = Number(roomState.total_pool || 0).toFixed(2);
    el("ui-pool-amount").textContent = poolStr;
    el("ui-floating-pool").textContent = poolStr;
    el("ui-cards-count").textContent = roomState.cards_count || 0;
    el("ui-my-cards-count").textContent = `${(roomState.my_cards || []).length} / 4`;

    el("ui-countdown-val").textContent = roomState.status === "countdown"
      ? formatTimer(roomState.countdown_left)
      : (isPlaying ? "LIVE" : "00:30");

    const statusBadge = {
      waiting: "⏳ Waiting",
      countdown: "⏱️ Ready",
      playing: "🔴 LIVE",
      finished: "🏆 Winner",
    }[roomState.status] || roomState.status;
    el("ui-room-status").textContent = statusBadge;

    // Home Live Arena & Ticket tab stats
    el("ui-g-round").textContent = `#${roomState.round_id || 1}`;
    el("ui-g-stake").textContent = Number(roomState.stake || 10).toFixed(2);
    el("ui-g-prize").textContent = poolStr;
    el("ui-g-balls").textContent = `${(roomState.drawn_balls || []).length}/75`;
    el("t-balls").textContent = `${(roomState.drawn_balls || []).length}/75`;
    el("t-prize").textContent = poolStr;
    el("t-cards-count").textContent = (roomState.my_cards || []).length;
  }

  function renderLobbyGrid() {
    const grid = el("card-grid-700");
    grid.innerHTML = "";
    const claimedSet = new Set(roomState.claimed_numbers || []);
    const myCards = roomState.my_cards || [];
    const mySet = new Set(myCards.map((c) => c.card_number));
    const maxReached = myCards.length >= 4;

    const frag = document.createDocumentFragment();
    for (let i = 1; i <= 700; i++) {
      const btn = document.createElement("button");
      btn.textContent = i;
      const isMine = mySet.has(i);
      const isClaimed = claimedSet.has(i);

      if (isMine) {
        btn.className = "h-8 rounded-lg text-[11px] font-black bg-emerald-500 text-slate-950 shadow-[0_0_12px_rgba(16,185,129,0.6)] cursor-not-allowed";
        btn.disabled = true;
      } else if (isClaimed) {
        btn.className = "h-8 rounded-lg text-[11px] font-bold bg-slate-500/15 border border-slate-500/20 text-slate-400 opacity-30 blur-[1.5px] pointer-events-none select-none cursor-not-allowed";
        btn.disabled = true;
      } else {
        btn.className = `h-8 rounded-lg text-[11px] font-bold bg-[#11192c] border border-slate-800/90 text-slate-200 transition ${
          maxReached ? "opacity-50 cursor-not-allowed" : "hover:bg-emerald-600/80 hover:text-white"
        }`;
        btn.disabled = maxReached;
        btn.onclick = () => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: "claim_card", card_number: i }));
          }
        };
      }
      frag.appendChild(btn);
    }
    grid.appendChild(frag);
    renderLobbySelectedTray();
  }

  function renderLobbySelectedTray() {
    const tray = el("lobby-selected-tray");
    const container = el("lobby-selected-cards");
    const livePill = el("lobby-floating-live");
    const myCards = roomState.my_cards || [];
    const isPlaying = roomState.status === "playing";

    if (myCards.length === 0 || isPlaying) {
      tray.classList.add("hidden");
      if (livePill) {
        livePill.classList.remove("bottom-56");
        livePill.classList.add("bottom-20");
      }
      return;
    }

    tray.classList.remove("hidden");
    if (livePill) {
      livePill.classList.remove("bottom-20");
      livePill.classList.add("bottom-56");
    }
    el("tray-cards-count").textContent = myCards.length;
    el("tray-total-stake").textContent = `${myCards.length * (roomState.stake || 10)} ETB`;

    container.innerHTML = myCards
      .map((card) => {
        const rowsHtml = card.grid
          .map((row) =>
            row
              .map((val) =>
                val === "FREE"
                  ? `<div class="h-4 flex items-center justify-center text-sky-500 text-[9px]">★</div>`
                  : `<div class="h-4 flex items-center justify-center text-[9px] font-extrabold text-slate-800">${val}</div>`
              )
              .join("")
          )
          .join("");
        return `<div class="w-28 shrink-0 bg-white text-slate-900 rounded-xl p-1.5 shadow-lg">
          <div class="text-center text-[10px] font-black text-slate-700 mb-0.5">#${card.card_number}</div>
          <div class="grid grid-cols-5 gap-0.5 text-center text-[8px] font-black text-white mb-0.5">
            <div class="bg-sky-500 rounded-sm">B</div>
            <div class="bg-indigo-500 rounded-sm">I</div>
            <div class="bg-purple-500 rounded-sm">N</div>
            <div class="bg-emerald-500 rounded-sm">G</div>
            <div class="bg-orange-500 rounded-sm">O</div>
          </div>
          <div class="grid grid-cols-5 gap-0.5">${rowsHtml}</div>
        </div>`;
      })
      .join("");
  }

  function renderBalls() {
    const drawn = roomState.drawn_balls || [];
    const labelText = roomState.last_ball ? `${roomState.last_letter}-${roomState.last_ball}` : "--";
    el("ui-g-balls").textContent = `${drawn.length}/75`;
    el("current-ball-label").textContent = labelText;
    el("t-balls").textContent = `${drawn.length}/75`;
    el("t-current-ball").textContent = labelText;

    const stripHtml = drawn.slice(-8).reverse().map((b) => {
      const l = b <= 15 ? "B" : b <= 30 ? "I" : b <= 45 ? "N" : b <= 60 ? "G" : "O";
      return `<div class="w-8 h-8 rounded-full border-2 border-emerald-400 bg-emerald-500/20 text-white text-[9px] font-black flex items-center justify-center shrink-0">${l}-${b}</div>`;
    }).join("");

    el("recent-balls-strip").innerHTML = stripHtml;
    el("t-recent-strip").innerHTML = stripHtml;
  }

  function renderMasterBoardInto(boardEl) {
    boardEl.innerHTML = "";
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
        boardEl.appendChild(cell);
      }
    }
  }

  function renderMasterBoard() {
    renderMasterBoardInto(el("master-board-75"));
    renderMasterBoardInto(el("t-master-board-75"));
  }

  function renderMyCardsInto(container, whiteStyle = false) {
    const myCards = roomState.my_cards || [];
    const drawnSet = new Set(roomState.drawn_balls || []);

    if (myCards.length === 0) {
      container.innerHTML = `<div class="text-xs text-slate-500 text-center py-6">እስካሁን ካርቴላ አልገዙም (No card selected).</div>`;
      return;
    }

    container.innerHTML = "";
    myCards.forEach((card) => {
      const wrapper = document.createElement("div");
      wrapper.className = whiteStyle
        ? "bg-white text-slate-900 rounded-2xl p-2.5 shadow-xl space-y-1.5"
        : "bg-[#0c1220] border border-slate-800 rounded-xl p-2 space-y-1.5";

      const header = document.createElement("div");
      header.className = "flex items-center justify-between";
      header.innerHTML = `<span class="text-[11px] font-black ${whiteStyle ? "text-slate-700" : "text-amber-400"}">#${card.card_number}</span>`;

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
          if (whiteStyle) {
            cell.className = `bingo-cell h-8 rounded-lg font-extrabold text-xs flex items-center justify-center ${
              isMarked
                ? "bg-slate-950 text-white shadow"
                : "bg-slate-100 text-slate-800"
            }`;
          } else {
            cell.className = `bingo-cell h-8 rounded-lg font-extrabold text-xs flex items-center justify-center border ${
              isMarked
                ? "bg-emerald-500 text-slate-950 border-emerald-300 shadow"
                : "bg-slate-800/80 text-slate-200 border-slate-700"
            }`;
          }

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

  function renderMyCards() {
    renderMyCardsInto(el("my-cards-container"), false);
    renderMyCardsInto(el("t-my-cards-container"), true);
  }

  // Event Listeners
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

  el("btn-toggle-ticket-board").onclick = () => {
    const wrap = el("t-master-board-wrap");
    const isHidden = wrap.classList.toggle("hidden");
    el("t-board-arrow").textContent = isHidden ? "▼" : "▲";
  };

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

  // Profile sub-tabs & actions
  el("btn-prof-account").onclick = () => {
    el("prof-tab-account").classList.remove("hidden");
    el("prof-tab-history").classList.add("hidden");
    el("btn-prof-account").className = "px-2.5 py-1 rounded-md bg-emerald-600 text-white";
    el("btn-prof-history").className = "px-2.5 py-1 rounded-md text-slate-400";
  };
  el("btn-prof-history").onclick = () => {
    el("prof-tab-account").classList.add("hidden");
    el("prof-tab-history").classList.remove("hidden");
    el("btn-prof-history").className = "px-2.5 py-1 rounded-md bg-emerald-600 text-white";
    el("btn-prof-account").className = "px-2.5 py-1 rounded-md text-slate-400";
    loadProfileStats();
  };
  el("btn-copy-share").onclick = () => {
    navigator.clipboard.writeText(el("p-share-link").value);
    showToast("Referral link copied!", false);
  };

  // Wallet Deposit / Withdraw Modals
  let paymentMethodsCache = null;
  function updateDepositAgentBox() {
    if (!paymentMethodsCache) return;
    const m = paymentMethodsCache.methods[el("dep-method").value];
    if (m) {
      el("dep-agent-name").textContent = m.name;
      el("dep-agent-acc").textContent = m.account;
    }
  }
  el("dep-method").onchange = updateDepositAgentBox;
  el("btn-copy-agent").onclick = () => {
    navigator.clipboard.writeText(el("dep-agent-acc").textContent);
    showToast("Account copied!", false);
  };
  el("btn-open-deposit").onclick = async () => {
    const res = await fetch("/api/payment-methods");
    paymentMethodsCache = await res.json();
    el("dep-method").innerHTML = Object.entries(paymentMethodsCache.methods)
      .map(([k, v]) => `<option value="${k}">${v.label}</option>`)
      .join("");
    updateDepositAgentBox();
    el("modal-deposit").classList.remove("hidden");
  };
  el("form-deposit").onsubmit = async (e) => {
    e.preventDefault();
    const res = await fetch("/api/wallet/deposit", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        method: el("dep-method").value,
        amount: Number(el("dep-amount").value),
        reference_id: el("dep-ref").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) return showToast(data.detail || "Deposit failed", true);
    el("modal-deposit").classList.add("hidden");
    el("form-deposit").reset();
    showToast("Deposit submitted for admin approval!", false);
    loadWallet();
  };

  el("btn-open-withdraw").onclick = () => el("modal-withdraw").classList.remove("hidden");
  el("form-withdraw").onsubmit = async (e) => {
    e.preventDefault();
    const res = await fetch("/api/wallet/withdraw", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        method: el("wd-method").value,
        amount: Number(el("wd-amount").value),
        account_number: el("wd-account").value,
        account_name: el("wd-name").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) return showToast(data.detail || "Withdrawal failed", true);
    el("modal-withdraw").classList.add("hidden");
    showToast("Withdrawal request submitted!", false);
    loadUser();
    loadWallet();
  };

  // Promo, Change Password, Guide & Support Modals
  el("btn-open-promo").onclick = () => el("modal-promo").classList.remove("hidden");
  el("form-promo").onsubmit = async (e) => {
    e.preventDefault();
    const res = await fetch("/api/promo/redeem", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ code: el("promo-code-input").value }),
    });
    const data = await res.json();
    if (!res.ok) return showToast(data.detail || "Invalid promo code", true);
    el("modal-promo").classList.add("hidden");
    el("form-promo").reset();
    showToast(`Promo redeemed! +${data.amount.toFixed(2)} ETB`, false);
    loadUser();
  };

  el("btn-open-chpass").onclick = () => el("modal-chpass").classList.remove("hidden");
  el("form-chpass").onsubmit = async (e) => {
    e.preventDefault();
    const res = await fetch("/api/auth/change-password", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        current_password: el("cp-current").value,
        new_password: el("cp-new").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) return showToast(data.detail || "Failed", true);
    el("modal-chpass").classList.add("hidden");
    el("form-chpass").reset();
    showToast("Password updated!", false);
  };

  el("btn-open-guide").onclick = () => {
    const patterns = [
      { label: "1. በአግድም (Row)", active: (r, c) => r === 2 },
      { label: "2. ወደ ታች (Col)", active: (r, c) => c === 2 },
      { label: "3. በሰያፍ (Diag)", active: (r, c) => r === c },
      { label: "4. አራት ጥግ (Corners)", active: (r, c) => (r === 0 || r === 4) && (c === 0 || c === 4) },
    ];
    const container = el("guide-patterns-grid");
    container.innerHTML = patterns
      .map((p) => {
        let cells = "";
        for (let r = 0; r < 5; r++) {
          for (let c = 0; c < 5; c++) {
            const on = p.active(r, c);
            cells += `<div class="w-3.5 h-3.5 rounded-sm ${on ? "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]" : "bg-slate-800"}"></div>`;
          }
        }
        return `<div class="flex flex-col items-center gap-1.5">
          <div class="text-[10px] font-bold text-slate-300">${p.label}</div>
          <div class="grid grid-cols-5 gap-0.5 p-1.5 rounded-lg bg-[#0b111e] border border-slate-800">${cells}</div>
        </div>`;
      })
      .join("");
    el("modal-guide").classList.remove("hidden");
  };
  el("btn-open-support").onclick = () => {
    el("modal-info-title").textContent = "📞 እርዳታ (Support)";
    el("modal-info-body").textContent =
      "ማንኛውም ጥያቄ ወይም የክፍያ ችግር ካለዎት በቴሌግራም ቦቱ (@jebena_bingo_bot) ላይ 🆘 እርዳታ የሚለውን ይጫኑ።";
    el("modal-info").classList.remove("hidden");
  };

  loadUser().then((u) => {
    if (u) connectRoom(10);
  });
})();

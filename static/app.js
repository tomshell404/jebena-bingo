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
    box.className = `text-xs font-semibold px-3 py-2 rounded-xl ${
      isError ? "jb-alert-error" : "jb-alert-success"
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
      btn.setAttribute("data-active", String(active));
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
    el("btn-lang-am").setAttribute("data-active", String(isAm));
    el("btn-lang-en").setAttribute("data-active", String(!isAm));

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
      list.innerHTML = `<div class="jb-text-muted py-4 text-center">ታሪክ የለም (No transactions yet).</div>`;
      return;
    }
    list.innerHTML = data.transactions
      .map((tx, idx) => {
        const isWd = tx.type === "withdrawal";
        const absAmt = Math.abs(Number(tx.amount || 0));
        let sign = tx.amount > 0 ? "+" : "";
        let color = tx.amount >= 0 ? "jb-text-accent" : "jb-text-danger";
        let statusColor = "jb-text-muted";

        if (isWd) {
          sign = "-";
          if (tx.status === "pending") {
            color = "jb-text-gold";
            statusColor = "jb-text-gold";
          } else if (tx.status === "rejected") {
            sign = "";
            color = "jb-text-danger opacity-75 line-through";
            statusColor = "jb-text-danger";
          } else {
            color = "jb-text-danger";
          }
        } else if (tx.status === "pending") {
          color = "jb-text-gold";
          statusColor = "jb-text-gold";
        } else if (tx.status === "rejected") {
          color = "jb-text-danger";
          statusColor = "jb-text-danger";
        }

        const dtStr = tx.created_at
          ? new Date(tx.created_at).toLocaleString("en-GB", {
              timeZone: "Africa/Addis_Ababa",
              day: "2-digit",
              month: "short",
              year: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            })
          : "—";
        const methodLabel = tx.method ? tx.method.replace("_", " ").toUpperCase() : "SYSTEM";
        const detailsRows = [
          `<div class="flex justify-between"><span class="jb-text-muted">Method:</span><span class="font-bold jb-text">${methodLabel}</span></div>`,
          tx.account_number
            ? `<div class="flex justify-between"><span class="jb-text-muted">Account / Phone:</span><span class="font-mono font-bold jb-text-info">${tx.account_number}</span></div>`
            : "",
          tx.account_name
            ? `<div class="flex justify-between"><span class="jb-text-muted">Account Name:</span><span class="font-bold jb-text">${tx.account_name}</span></div>`
            : "",
          tx.reference_id
            ? `<div class="flex justify-between gap-2"><span class="jb-text-muted shrink-0">Reference:</span><span class="font-mono jb-text-secondary truncate">${tx.reference_id}</span></div>`
            : "",
          tx.admin_note
            ? `<div class="flex justify-between gap-2"><span class="jb-text-muted shrink-0">Note:</span><span class="jb-text-secondary text-right">${tx.admin_note}</span></div>`
            : "",
          `<div class="flex justify-between"><span class="jb-text-muted">Date (EAT):</span><span class="jb-text-secondary">${dtStr}</span></div>`,
        ]
          .filter(Boolean)
          .join("");

        return `<div class="jb-row-hover rounded-lg px-2 transition" style="border-bottom: 1px solid var(--jb-border-subtle);">
          <button type="button" onclick="const d=document.getElementById('tx-det-${idx}'); if(d) d.classList.toggle('hidden');"
            class="w-full flex items-center justify-between py-2 text-left">
            <span class="uppercase font-bold jb-text-secondary">
              ${tx.type} <span class="text-[10px] font-bold ${statusColor}">[${tx.status}]</span>
              <span class="text-[10px] jb-text-muted ml-1">▾</span>
            </span>
            <span class="font-black tabular-nums ${color}">${sign}${absAmt.toFixed(2)} ETB</span>
          </button>
          <div id="tx-det-${idx}" class="hidden jb-card-inset rounded-xl p-2.5 mb-2 space-y-1 text-[11px]">
            ${detailsRows}
          </div>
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
      list.innerHTML = `<div class="jb-card jb-text-muted text-center py-6 rounded-2xl">እስካሁን ተጫዋቾች የሉም (No ranked players yet).</div>`;
      return;
    }

    const podiumSlots = [
      { row: rows[1], rank: 2, cardCls: "jb-card", badgeBg: "bg-slate-300 text-slate-950", pad: "pt-6 pb-3", crown: "" },
      { row: rows[0], rank: 1, cardCls: "jb-card-gold", badgeBg: "bg-amber-400 text-slate-950", pad: "pt-8 pb-4", crown: '<div class="text-lg -mt-8 mb-0.5">👑</div>' },
      { row: rows[2], rank: 3, cardCls: "jb-card", badgeBg: "bg-amber-600 text-white", pad: "pt-6 pb-2.5", crown: "" },
    ];

    podium.innerHTML = podiumSlots
      .map((s) => {
        if (!s.row) return `<div></div>`;
        return `<div class="relative ${s.cardCls} rounded-2xl ${s.pad} px-2 text-center">
          <div class="absolute -top-4 left-1/2 -translate-x-1/2 flex flex-col items-center">
            ${s.crown}
            <div class="w-8 h-8 rounded-full ${s.badgeBg} font-black text-sm flex items-center justify-center shadow-lg">${s.rank}</div>
          </div>
          <div class="text-xs font-extrabold jb-text truncate mt-1">${s.row.name}</div>
          <div class="mt-1.5 inline-block px-2 py-0.5 rounded bg-amber-100 text-slate-950 text-[10px] font-black tabular-nums">
            ${s.row.cards.toLocaleString()} Cards
          </div>
        </div>`;
      })
      .join("");

    list.innerHTML = rows.slice(3)
      .map((r, i) => `<div class="jb-rank-row rounded-xl px-3 py-2.5 flex justify-between items-center">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="jb-pill-play w-6 h-6 rounded-full text-[11px] font-black flex items-center justify-center shrink-0 tabular-nums">${i + 4}</span>
          <span class="font-bold jb-text truncate">${r.name}</span>
        </div>
        <span class="font-black jb-text-accent shrink-0 tabular-nums">${r.cards.toLocaleString()} Cards</span>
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
      hist.innerHTML = `<div class="jb-card rounded-2xl text-center py-8 jb-text-muted">ታሪክ የለም (No games played yet)</div>`;
      return;
    }
    hist.innerHTML = data.games
      .map((g) => {
        const isFinished = g.status === "finished";
        const statusLabel = g.won
          ? `Won (+${g.prize.toFixed(2)} ETB)`
          : isFinished
          ? "Lost"
          : "Live";
        const statusCls = g.won
          ? "jb-text-accent"
          : isFinished
          ? "jb-text-danger"
          : "jb-text-gold";
        const remHtml = !g.won && isFinished && g.remaining_to_win > 0
          ? `<div class="text-[10px] jb-text-danger font-semibold">${g.remaining_to_win} remaining to win a line</div>`
          : "";
        const winnerHtml = isFinished && g.winner_count > 0
          ? `<div class="text-[10px] jb-text-muted">Winner Count: ${g.winner_count} Winner${g.winner_count > 1 ? "s" : ""}</div>`
          : "";
        const cardsStr = (g.cards || []).join(", ");
        const ballsHtml = (g.called_numbers || []).length
          ? g.called_numbers
              .map(
                (n) =>
                  `<span class="jb-board-cell w-6 h-6 rounded-full inline-flex items-center justify-center text-[10px] font-bold jb-text-secondary tabular-nums" style="border: 1px solid var(--jb-border);">${n}</span>`
              )
              .join("")
          : `<span class="text-[10px] jb-text-muted">No balls drawn yet</span>`;

        return `<div class="jb-card rounded-2xl p-3.5 space-y-2">
          <div class="flex items-start justify-between gap-2">
            <div class="text-sm font-black jb-text-info tabular-nums">Round #${g.round_id}</div>
            <div class="text-right">
              <div class="text-xs font-black ${statusCls} tabular-nums">${statusLabel}</div>
              ${remHtml}
              ${winnerHtml}
            </div>
          </div>
          <div class="text-[11px] jb-text-muted flex items-center gap-1.5 tabular-nums">
            <span>🕒</span><span>${g.timestamp || "—"}</span>
          </div>
          <div class="text-[11px] jb-text-secondary">
            Cards/Tickets Held: <b class="jb-text tabular-nums">${cardsStr}</b>
          </div>
          <div class="space-y-1.5 pt-0.5">
            <div class="text-[11px] jb-text-muted font-semibold">Called Numbers</div>
            <div class="flex flex-wrap gap-1">${ballsHtml}</div>
          </div>
        </div>`;
      })
      .join("");
  }

  function connectRoom(stake) {
    if (ws) {
      ws.close();
      ws = null;
    }
    currentStake = stake;
    el("ui-stake-label").textContent = stake;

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
        if ((data.message || "").toLowerCase().includes("maximum 4") || (data.message || "").includes("4")) {
          el("modal-max-cards").classList.remove("hidden");
        } else {
          showToast(data.message, true);
        }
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
    const winners = Array.isArray(w.winners) && w.winners.length ? w.winners : [w];
    const isMulti = winners.length > 1;
    speakBingo(isMulti ? `${winners.length} winners` : w.player_name);

    el("ui-winner-header").textContent = isMulti
      ? `🏆 ${winners.length} አሸናፊዎች! (CO-WINNERS)`
      : "አሸናፊ (WINNER)";

    const singleBox = el("winner-single-box");
    const multiList = el("winner-multi-list");
    if (isMulti) {
      singleBox.classList.add("hidden");
      multiList.classList.remove("hidden");
      multiList.innerHTML = winners
        .map(
          (item) => `<div class="jb-card-inset rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
            <div class="min-w-0">
              <div class="font-black jb-text truncate">${item.player_name}</div>
              <div class="text-[10px] jb-text-muted font-mono">${item.player_phone} • #${item.card_number}</div>
            </div>
            <div class="font-black jb-text-gold tabular-nums shrink-0">${Number(item.prize).toFixed(2)} ETB</div>
          </div>`
        )
        .join("");
      el("ui-winner-prize-label").textContent = `ጠቅላላ ሽልማት (${Number(w.total_prize || w.prize).toFixed(2)} ETB Split)`;
      el("ui-winner-prize").textContent = `${Number(w.prize).toFixed(2)} ETB / ea`;
    } else {
      singleBox.classList.remove("hidden");
      multiList.classList.add("hidden");
      el("ui-winner-name").textContent = w.player_name;
      el("ui-winner-phone").textContent = `ስልክ: ${w.player_phone || "+251XXXXXX"}`;
      el("ui-winner-card-num").textContent = `አሸናፊ ካርቴላ: #${w.card_number}`;
      el("ui-winner-prize-label").textContent = "የገንዘብ ሽልማት (PRIZE)";
      el("ui-winner-prize").textContent = `${Number(w.prize).toFixed(2)} ETB`;
    }

    const drawnSet = new Set(w.drawn_balls || (roomState ? roomState.drawn_balls : []));
    const { winningCoords } = analyzeCardLines(w.grid || [], drawnSet);
    const gridEl = el("winner-card-grid");
    gridEl.innerHTML = "";
    (w.grid || []).forEach((row, rIdx) => {
      row.forEach((val, cIdx) => {
        const cell = document.createElement("div");
        const isWinCell = winningCoords.has(`${rIdx},${cIdx}`);
        const winRing = isWinCell ? " jb-cell-win-line" : "";
        if (val === "FREE") {
          cell.className = `h-8 rounded-lg flex items-center justify-center text-sky-500 text-sm${winRing}`;
          cell.textContent = "★";
        } else if (drawnSet.has(val)) {
          cell.className = `h-8 rounded-full bg-emerald-500 text-white flex items-center justify-center shadow${winRing}`;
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
    const kpiCards = el("home-kpi-cards");
    if (kpiCards) kpiCards.classList.toggle("hidden", isPlaying);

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
        btn.className = "h-8 rounded-lg text-[11px] jb-tile-mine";
        btn.disabled = true;
      } else if (isClaimed) {
        btn.className = "h-8 rounded-lg text-[11px] font-bold jb-tile-taken";
        btn.disabled = true;
      } else {
        btn.className = `h-8 rounded-lg text-[11px] font-bold jb-tile ${
          maxReached ? "jb-tile-disabled opacity-50" : ""
        }`;
        btn.onclick = () => {
          if (maxReached) {
            haptic("error");
            el("modal-max-cards").classList.remove("hidden");
            return;
          }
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
                  ? `<div class="h-3.5 flex items-center justify-center text-sky-500 text-[8px]">★</div>`
                  : `<div class="h-3.5 flex items-center justify-center text-[8px] font-extrabold text-slate-800">${val}</div>`
              )
              .join("")
          )
          .join("");
        return `<div class="w-full jb-paper-card rounded-lg p-1">
          <div class="text-center text-[9px] font-black text-slate-700 leading-tight">#${card.card_number}</div>
          <div class="grid grid-cols-5 gap-0.5 text-center text-[7px] font-black text-white my-0.5">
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
      return `<div class="w-8 h-8 rounded-full jb-recent-ball text-[9px] font-black flex items-center justify-center shrink-0">${l}-${b}</div>`;
    }).join("");

    el("recent-balls-strip").innerHTML = stripHtml;
    el("t-recent-strip").innerHTML = stripHtml;
  }

  function renderMasterBoardInto(boardEl) {
    boardEl.innerHTML = "";
    const drawnSet = new Set(roomState.drawn_balls || []);
    const lastBall = roomState.last_ball;
    const colColors = ["jb-col-b", "jb-col-i", "jb-col-n", "jb-col-g", "jb-col-o"];

    for (let row = 0; row < 15; row++) {
      for (let col = 0; col < 5; col++) {
        const num = col * 15 + row + 1;
        const cell = document.createElement("div");
        cell.textContent = num;
        if (num === lastBall) {
          cell.className = "flex items-center justify-center rounded jb-board-last";
        } else if (drawnSet.has(num)) {
          cell.className = "flex items-center justify-center rounded jb-board-drawn";
        } else {
          cell.className = `flex items-center justify-center rounded jb-board-cell ${colColors[col]}`;
        }
        boardEl.appendChild(cell);
      }
    }
  }

  function renderMasterBoard() {
    renderMasterBoardInto(el("master-board-75"));
    renderMasterBoardInto(el("t-master-board-75"));
  }

  function analyzeCardLines(grid, drawnSet) {
    const nearWinCoords = new Set();
    const winningCoords = new Set();
    if (!Array.isArray(grid) || grid.length !== 5) {
      return { nearWinCoords, winningCoords };
    }
    const lines = [];
    for (let r = 0; r < 5; r++) {
      lines.push([0, 1, 2, 3, 4].map((c) => [r, c]));
    }
    for (let c = 0; c < 5; c++) {
      lines.push([0, 1, 2, 3, 4].map((r) => [r, c]));
    }
    lines.push([0, 1, 2, 3, 4].map((i) => [i, i]));
    lines.push([0, 1, 2, 3, 4].map((i) => [i, 4 - i]));
    lines.push([[0, 0], [0, 4], [4, 0], [4, 4]]);

    const isCellMarked = (r, c) => {
      const val = grid[r][c];
      return val === "FREE" || drawnSet.has(val);
    };

    lines.forEach((coords) => {
      const unmarked = coords.filter(([r, c]) => !isCellMarked(r, c));
      if (unmarked.length === 0) {
        coords.forEach(([r, c]) => winningCoords.add(`${r},${c}`));
      } else if (unmarked.length === 1) {
        const [ur, uc] = unmarked[0];
        nearWinCoords.add(`${ur},${uc}`);
      }
    });
    return { nearWinCoords, winningCoords };
  }

  function renderMyCardsInto(container, whiteStyle = false) {
    const myCards = roomState.my_cards || [];
    const drawnSet = new Set(roomState.drawn_balls || []);

    if (myCards.length === 0) {
      container.innerHTML = `<div class="col-span-2 text-xs jb-text-muted text-center py-6">እስካሁን ካርቴላ አልገዙም (No card selected).</div>`;
      return;
    }

    container.innerHTML = "";
    const compactHome = !whiteStyle;
    myCards.forEach((card) => {
      const wrapper = document.createElement("div");
      wrapper.className = compactHome
        ? `jb-paper-card rounded-xl p-1 space-y-0.5 ${myCards.length === 1 ? "col-span-2" : ""}`
        : "jb-paper-card rounded-xl p-1.5 space-y-1";

      const header = document.createElement("div");
      header.className = "flex items-center justify-between gap-1";
      header.innerHTML = `<span class="text-[10px] font-black text-slate-700">#${card.card_number}</span>`;

      if (roomState.status === "playing") {
        const bingoBtn = document.createElement("button");
        bingoBtn.textContent = "BINGO!";
        bingoBtn.className = compactHome
          ? "px-1.5 py-0.5 rounded bg-gradient-to-r from-amber-400 to-orange-500 text-slate-950 font-black text-[8px] shadow active:scale-95"
          : "px-2 py-0.5 rounded-md bg-gradient-to-r from-amber-400 to-orange-500 text-slate-950 font-black text-[10px] shadow active:scale-95";
        bingoBtn.onclick = () => {
          haptic("medium");
          ws.send(JSON.stringify({ action: "claim_bingo", card_number: card.card_number }));
        };
        header.appendChild(bingoBtn);
      }
      wrapper.appendChild(header);

      const letters = document.createElement("div");
      letters.className = "grid grid-cols-5 gap-0.5 text-center text-[8px] font-black text-white";
      [
        ["B", "bg-sky-500"],
        ["I", "bg-indigo-500"],
        ["N", "bg-purple-500"],
        ["G", "bg-emerald-500"],
        ["O", "bg-orange-500"],
      ].forEach(([l, bg]) => {
        const d = document.createElement("div");
        d.className = `${bg} rounded-sm py-[1px]`;
        d.textContent = l;
        letters.appendChild(d);
      });
      wrapper.appendChild(letters);

      const gridEl = document.createElement("div");
      gridEl.className = "grid grid-cols-5 gap-0.5";
      const cellHeight = compactHome ? (myCards.length === 1 ? "h-6 text-[10px]" : "h-[19px] text-[8px]") : "h-6 text-[10px]";
      const { nearWinCoords, winningCoords } = analyzeCardLines(card.grid, drawnSet);
      card.grid.forEach((row, rIdx) => {
        row.forEach((val, cIdx) => {
          const cell = document.createElement("button");
          const isFree = val === "FREE";
          const markKey = `${card.card_number}:${val}`;
          const isMarked = isFree || (autoDaub ? drawnSet.has(val) : manualMarked.has(markKey));
          const coordKey = `${rIdx},${cIdx}`;
          const isNearWin = !isMarked && nearWinCoords.has(coordKey);
          const isWinCell = isMarked && winningCoords.has(coordKey);

          cell.textContent = isFree ? "★" : val;
          let stateCls = "bg-slate-100 text-slate-900";
          if (isMarked) {
            stateCls = isFree
              ? "bg-sky-500 text-white shadow-sm"
              : "bg-emerald-600 text-white shadow-sm";
            if (isWinCell) stateCls += " jb-cell-win-line";
          } else if (isNearWin) {
            stateCls = "bg-amber-50 text-amber-900 font-black jb-cell-near-win";
          }
          cell.className = `bingo-cell ${cellHeight} rounded font-extrabold flex items-center justify-center tabular-nums ${stateCls}`;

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
    autoDaub = true;
    applyTranslations();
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
  function setProfileSubTab(tab) {
    const isHist = tab === "history";
    el("prof-tab-account").classList.toggle("hidden", isHist);
    el("prof-tab-history").classList.toggle("hidden", !isHist);
    el("btn-prof-account").setAttribute("data-active", String(!isHist));
    el("btn-prof-history").setAttribute("data-active", String(isHist));
    if (isHist) loadProfileStats();
  }
  el("btn-prof-account").onclick = () => setProfileSubTab("account");
  el("btn-prof-history").onclick = () => setProfileSubTab("history");
  el("btn-prof-banner-history").onclick = () => setProfileSubTab("history");
  el("btn-back-to-profile").onclick = () => setProfileSubTab("account");
  el("btn-copy-share").onclick = () => {
    navigator.clipboard.writeText(el("p-share-link").value);
    showToast("Referral link copied!", false);
  };

  // Wallet Deposit / Withdraw Modals
  let paymentMethodsCache = null;
  function selectDepositMethod(method) {
    el("dep-method").value = method;
    document.querySelectorAll(".dep-method-btn").forEach((btn) => {
      const active = btn.dataset.method === method;
      btn.setAttribute("aria-checked", String(active));
      if (active) {
        btn.classList.add("bg-white", "text-slate-900", "shadow-md", "border-sky-400");
        btn.classList.remove("jb-card-inset", "jb-text-secondary", "jb-border");
      } else {
        btn.classList.remove("bg-white", "text-slate-900", "shadow-md", "border-sky-400");
        btn.classList.add("jb-card-inset", "jb-text-secondary", "jb-border");
      }
    });
    if (paymentMethodsCache && paymentMethodsCache.methods[method]) {
      const m = paymentMethodsCache.methods[method];
      el("dep-agent-name").textContent = m.name;
      el("dep-agent-acc").textContent = m.account;
    }
  }
  document.querySelectorAll(".dep-method-btn").forEach((btn) => {
    btn.onclick = () => selectDepositMethod(btn.dataset.method);
  });
  el("btn-copy-agent").onclick = () => {
    navigator.clipboard.writeText(el("dep-agent-acc").textContent);
    showToast("Account copied!", false);
  };
  function showDepositFeedback(msg, isError) {
    const fb = el("dep-feedback");
    if (!fb) return;
    if (!msg) {
      fb.classList.add("hidden");
      fb.textContent = "";
      return;
    }
    fb.textContent = msg;
    fb.className = isError
      ? "rounded-xl px-3 py-2 text-[11px] font-bold bg-rose-500/15 text-rose-400 border border-rose-500/40"
      : "rounded-xl px-3 py-2 text-[11px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/40";
    fb.classList.remove("hidden");
  }
  el("btn-open-deposit").onclick = async () => {
    const res = await fetch("/api/payment-methods");
    paymentMethodsCache = await res.json();
    selectDepositMethod(el("dep-method").value || "telebirr");
    showDepositFeedback("", false);
    el("modal-deposit").classList.remove("hidden");
  };
  el("form-deposit").onsubmit = async (e) => {
    e.preventDefault();
    const submitBtn = el("btn-dep-submit");
    const procBox = el("dep-processing");
    const origLabel = submitBtn ? submitBtn.textContent : "";
    showDepositFeedback("", false);
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "⏳ በማረጋገጥ ላይ... (Verifying...)";
    }
    if (procBox) procBox.classList.remove("hidden");
    try {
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
      if (!res.ok) {
        const errMsg = `❌ ${data.detail || "Deposit verification failed"}`;
        showDepositFeedback(errMsg, true);
        showToast(errMsg, true);
        return;
      }
      const okMsg = `✅ ${data.message || "Deposit verified & credited!"}`;
      showDepositFeedback(okMsg, false);
      showToast(okMsg, false);
      loadUser();
      loadWallet();
      setTimeout(() => {
        el("modal-deposit").classList.add("hidden");
        el("form-deposit").reset();
        selectDepositMethod("telebirr");
        showDepositFeedback("", false);
      }, 1500);
    } catch (_err) {
      showDepositFeedback("❌ Network error while verifying deposit. Please try again.", true);
    } finally {
      if (procBox) procBox.classList.add("hidden");
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = origLabel;
      }
    }
  };

  function selectWithdrawMethod(method) {
    el("wd-method").value = method;
    document.querySelectorAll(".wd-method-btn").forEach((btn) => {
      const active = btn.dataset.method === method;
      btn.setAttribute("aria-checked", String(active));
      if (active) {
        btn.classList.add("bg-white", "text-slate-900", "shadow-md", "border-amber-400");
        btn.classList.remove("jb-card-inset", "jb-text-secondary", "jb-border");
      } else {
        btn.classList.remove("bg-white", "text-slate-900", "shadow-md", "border-amber-400");
        btn.classList.add("jb-card-inset", "jb-text-secondary", "jb-border");
      }
    });
  }
  document.querySelectorAll(".wd-method-btn").forEach((btn) => {
    btn.onclick = () => selectWithdrawMethod(btn.dataset.method);
  });
  function showWithdrawFeedback(msg, isError) {
    const fb = el("wd-feedback");
    if (!fb) return;
    if (!msg) {
      fb.classList.add("hidden");
      fb.textContent = "";
      return;
    }
    fb.textContent = msg;
    fb.className = isError
      ? "rounded-xl px-3 py-2 text-[11px] font-bold bg-rose-500/15 text-rose-400 border border-rose-500/40"
      : "rounded-xl px-3 py-2 text-[11px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/40";
    fb.classList.remove("hidden");
  }
  function formatLocalEthPhone(raw) {
    const d = (raw || "").replace(/\D+/g, "");
    if (d.startsWith("251") && d.length === 12) return "0" + d.slice(3);
    if (d.length === 9 && d.startsWith("9")) return "0" + d;
    return d || (raw || "").trim();
  }
  el("btn-open-withdraw").onclick = async () => {
    showWithdrawFeedback("", false);
    selectWithdrawMethod(el("wd-method").value || "telebirr");
    const [pmRes, meRes] = await Promise.all([
      fetch("/api/payment-methods"),
      fetch("/api/me", { headers: authHeaders() }),
    ]);
    const pm = await pmRes.json();
    const me = meRes.ok ? await meRes.json() : currentUser;
    const winBal = Number((me && me.withdrawable_balance) || 0);
    el("wd-withdrawable-bal").textContent = `${winBal.toFixed(2)} ETB`;
    if (pm.min_withdraw) el("wd-amount").min = String(pm.min_withdraw);
    if (me && me.full_name && !el("wd-name").value) el("wd-name").value = me.full_name;

    const regPhone = formatLocalEthPhone((me && me.phone_number) || "");
    const locked = Boolean(pm.withdraw_registered_phone_only);
    const accInput = el("wd-account");
    const lockNotice = el("wd-phone-lock-notice");
    if (locked) {
      if (lockNotice) lockNotice.classList.remove("hidden");
      accInput.value = regPhone;
      accInput.readOnly = true;
      accInput.classList.add("opacity-75", "cursor-not-allowed");
    } else {
      if (lockNotice) lockNotice.classList.add("hidden");
      accInput.readOnly = false;
      accInput.classList.remove("opacity-75", "cursor-not-allowed");
      if (!accInput.value && regPhone) accInput.value = regPhone;
    }
    el("modal-withdraw").classList.remove("hidden");
  };
  el("form-withdraw").onsubmit = async (e) => {
    e.preventDefault();
    const submitBtn = el("btn-wd-submit");
    const procBox = el("wd-processing");
    const origLabel = submitBtn ? submitBtn.textContent : "";
    showWithdrawFeedback("", false);
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "⏳ በማስገባት ላይ... (Submitting...)";
    }
    if (procBox) procBox.classList.remove("hidden");
    try {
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
      if (!res.ok) {
        const errMsg = `❌ ${data.detail || "Withdrawal failed"}`;
        showWithdrawFeedback(errMsg, true);
        showToast(errMsg, true);
        return;
      }
      const okMsg = `✅ ${data.message || "Withdrawal request submitted!"}`;
      showWithdrawFeedback(okMsg, false);
      showToast(okMsg, false);
      loadUser();
      loadWallet();
      setTimeout(() => {
        el("modal-withdraw").classList.add("hidden");
        el("form-withdraw").reset();
        showWithdrawFeedback("", false);
      }, 1400);
    } catch (_err) {
      showWithdrawFeedback("❌ Network error while submitting withdrawal.", true);
    } finally {
      if (procBox) procBox.classList.add("hidden");
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = origLabel;
      }
    }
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

  el("btn-open-edit-name").onclick = () => {
    const fb = el("edit-name-feedback");
    if (fb) {
      fb.classList.add("hidden");
      fb.textContent = "";
    }
    el("edit-name-input").value = (el("p-name").textContent || "").trim();
    el("modal-edit-name").classList.remove("hidden");
    setTimeout(() => el("edit-name-input").focus(), 50);
  };
  el("form-edit-name").onsubmit = async (e) => {
    e.preventDefault();
    const fb = el("edit-name-feedback");
    const btn = el("btn-save-name");
    if (btn) btn.disabled = true;
    try {
      const res = await fetch("/api/profile/name", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({ full_name: el("edit-name-input").value }),
      });
      const data = await res.json();
      if (!res.ok) {
        if (fb) {
          fb.textContent = `❌ ${data.detail || "Failed to update name"}`;
          fb.className = "rounded-xl px-3 py-2 text-[11px] font-bold bg-rose-500/15 text-rose-400 border border-rose-500/40";
          fb.classList.remove("hidden");
        }
        return;
      }
      el("modal-edit-name").classList.add("hidden");
      showToast("✅ Name updated!", false);
      loadUser();
    } finally {
      if (btn) btn.disabled = false;
    }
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
            cells += `<div class="w-3.5 h-3.5 rounded-sm ${on ? "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]" : "jb-board-cell"}" style="${on ? "" : "border: 1px solid var(--jb-border-subtle);"}"></div>`;
          }
        }
        return `<div class="flex flex-col items-center gap-1.5">
          <div class="text-[10px] font-bold jb-text-secondary">${p.label}</div>
          <div class="grid grid-cols-5 gap-0.5 p-1.5 rounded-lg jb-card-inset">${cells}</div>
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

  // Telegram Add to Home Screen (Bot API 8.0+)
  if (tg && typeof tg.addToHomeScreen === "function") {
    const hsBtn = el("btn-add-homescreen");
    if (hsBtn) {
      hsBtn.classList.remove("hidden");
      hsBtn.onclick = () => {
        try {
          tg.addToHomeScreen();
        } catch (_) {}
      };
    }
  }

  loadUser().then((u) => {
    if (u) connectRoom(10);
  });
})();

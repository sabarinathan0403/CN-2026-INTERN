/* VolunteerConnect - Live Polling, Stale/Disconnect Guard, Idempotent Actions & Theme Toggle */

(function () {
  "use strict";

  // 1. Theme Toggle
  const root = document.documentElement;
  const savedTheme = localStorage.getItem("vc_theme") || "light";
  root.setAttribute("data-theme", savedTheme);

  const themeBtn = document.getElementById("theme-toggle-btn");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      localStorage.setItem("vc_theme", next);
    });
  }

  // 2. Toast helper
  window.vcToast = function (message, level = "info") {
    const stack = document.getElementById("toast-stack");
    if (!stack) return;
    const item = document.createElement("div");
    item.className = `vc-toast ${level}`;
    item.innerHTML = `<span>${escapeHtml(message)}</span>`;
    stack.appendChild(item);
    setTimeout(() => {
      item.style.opacity = "0";
      item.style.transform = "translateY(8px)";
      item.style.transition = "all 0.25s ease";
      setTimeout(() => item.remove(), 260);
    }, 4400);
  };

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str ?? "";
    return div.innerHTML;
  }

  function getCookie(name) {
    const match = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
    return match ? decodeURIComponent(match[2]) : "";
  }

  // 3. Live Polling & Connection Health Monitor
  const livePill = document.getElementById("live-status-pill");
  const liveLabel = document.getElementById("live-status-text");
  const connBanner = document.getElementById("connection-banner");
  const pollInterval = Number(document.body.dataset.pollInterval || "2500");
  const liveApiUrl = document.body.dataset.liveApiUrl;

  let consecutiveFailures = 0;
  let lastSuccessTime = Date.now();
  let simulatedOffline = false;

  const simOfflineBtn = document.getElementById("simulate-offline-btn");
  if (simOfflineBtn) {
    simOfflineBtn.addEventListener("click", () => {
      simulatedOffline = !simulatedOffline;
      simOfflineBtn.textContent = simulatedOffline ? "Reconnect Live Sync" : "Simulate Offline";
      if (simulatedOffline) {
        setConnectionState("disconnected", "Disconnected (Offline Mode)");
      } else {
        pollLiveState();
      }
    });
  }

  function setConnectionState(state, text) {
    if (!livePill || !liveLabel) return;
    livePill.classList.remove("stale", "disconnected");
    if (state === "stale") {
      livePill.classList.add("stale");
      liveLabel.textContent = text;
      if (connBanner) connBanner.classList.remove("visible");
    } else if (state === "disconnected") {
      livePill.classList.add("disconnected");
      liveLabel.textContent = text;
      if (connBanner) connBanner.classList.add("visible");
    } else {
      liveLabel.textContent = text;
      if (connBanner) connBanner.classList.remove("visible");
    }
    toggleLiveActionButtons(state === "disconnected");
  }

  function toggleLiveActionButtons(disabled) {
    document.querySelectorAll("[data-live-action]").forEach((btn) => {
      btn.disabled = disabled;
    });
  }

  function buildFilterQuery() {
    const form = document.getElementById("shift-filter-form");
    if (!form) return "";
    const params = new URLSearchParams(new FormData(form));
    return "?" + params.toString();
  }

  async function pollLiveState() {
    if (!liveApiUrl || simulatedOffline) return;

    try {
      const res = await fetch(liveApiUrl + buildFilterQuery(), {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();

      consecutiveFailures = 0;
      lastSuccessTime = Date.now();
      setConnectionState("live", `LIVE • Synced ${data.server_time}`);

      updateDashboardDom(data);
    } catch (err) {
      consecutiveFailures += 1;
      const elapsedSec = Math.floor((Date.now() - lastSuccessTime) / 1000);
      if (consecutiveFailures >= 2 || elapsedSec > 7) {
        setConnectionState("disconnected", `DISCONNECTED (${elapsedSec}s ago)`);
      } else {
        setConnectionState("stale", "STALE • Reconnecting...");
      }
    }
  }

  function updateDashboardDom(data) {
    // Update KPI counters
    if (data.metrics) {
      setText("kpi-total-shifts", data.metrics.total_shifts);
      setText("kpi-open-shifts", data.metrics.open_shifts);
      setText("kpi-total-vacancies", data.metrics.total_vacancies);
      setText("kpi-my-confirmed", data.metrics.my_confirmed);
    }

    // Update each shift card live occupancy & button state
    if (Array.isArray(data.shifts)) {
      data.shifts.forEach((s) => {
        const card = document.querySelector(`[data-shift-card="${s.id}"]`);
        if (!card) return;

        const capText = card.querySelector("[data-shift-occupancy]");
        if (capText) {
          capText.textContent = `${s.confirmed} / ${s.capacity} filled (${s.vacancies} left)`;
        }

        const fillBar = card.querySelector("[data-shift-bar]");
        if (fillBar) {
          fillBar.style.width = `${s.fill_pct}%`;
          fillBar.classList.toggle("full", s.vacancies === 0);
        }

        const badge = card.querySelector("[data-shift-status-badge]");
        if (badge) {
          badge.textContent = s.status_label;
          badge.className = "vc-badge " + statusBadgeClass(s.status);
        }

        const actionWrap = card.querySelector("[data-shift-action-wrap]");
        if (actionWrap) {
          renderShiftActionButton(actionWrap, s);
        }
      });
    }

    // Update live announcements feed
    const annBox = document.getElementById("live-announcements-list");
    if (annBox && Array.isArray(data.announcements)) {
      if (data.announcements.length === 0) {
        annBox.innerHTML = `<p style="color:var(--text-soft);font-size:0.88rem;">No live notices yet.</p>`;
      } else {
        annBox.innerHTML = data.announcements
          .map(
            (a) => `
          <div style="padding:12px;border-radius:12px;background:var(--bg-subtle);border:1px solid var(--border);margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px;">
              <span class="vc-badge ${a.priority === "URGENT" ? "badge-closed" : a.priority === "SCHEDULE_CHANGE" ? "badge-full" : "badge-info"}">${escapeHtml(a.priority_label)}</span>
              <span class="mono" style="font-size:0.74rem;color:var(--text-soft);">${escapeHtml(a.created_at)}</span>
            </div>
            <div style="font-weight:700;font-size:0.9rem;">${escapeHtml(a.title)}</div>
            <div style="font-size:0.83rem;color:var(--text-muted);margin-top:3px;">${escapeHtml(a.message)}</div>
          </div>`
          )
          .join("");
      }
    }
  }

  function statusBadgeClass(status) {
    if (status === "OPEN") return "badge-open";
    if (status === "FULL") return "badge-full";
    return "badge-closed";
  }

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el && val !== undefined) el.textContent = String(val);
  }

  function renderShiftActionButton(wrap, shift) {
    const signupUrl = wrap.dataset.signupUrl;
    const withdrawUrl = wrap.dataset.withdrawUrl;
    if (!signupUrl || !withdrawUrl) return;

    if (shift.is_signed_up) {
      wrap.innerHTML = `
        <button type="button" class="vc-btn vc-btn-danger vc-btn-sm" data-live-action
          onclick="window.vcShiftAction('${withdrawUrl}', 'withdraw', ${shift.id})">
          Withdraw Seat
        </button>`;
    } else if (shift.status === "OPEN" && shift.vacancies > 0) {
      wrap.innerHTML = `
        <button type="button" class="vc-btn vc-btn-emerald vc-btn-sm" data-live-action
          onclick="window.vcShiftAction('${signupUrl}', 'signup', ${shift.id})">
          Sign Up Live
        </button>`;
    } else {
      wrap.innerHTML = `
        <button type="button" class="vc-btn vc-btn-ghost vc-btn-sm" disabled>
          ${escapeHtml(shift.status_label)}
        </button>`;
    }
  }

  // 4. Idempotent AJAX Shift Action
  window.vcShiftAction = async function (url, actionType, shiftId) {
    if (simulatedOffline) {
      window.vcToast("Action paused while disconnected. Reconnect live sync first.", "error");
      return;
    }
    const idempotencyKey = `${actionType}-${shiftId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const body = new URLSearchParams();
    body.append("idempotency_key", idempotencyKey);

    try {
      const res = await fetch(url, {
        method: "POST",
        headers: {
          "X-CSRFToken": getCookie("csrftoken"),
          "X-Requested-With": "XMLHttpRequest",
          Accept: "application/json",
        },
        body,
      });
      const payload = await res.json();
      if (payload.ok) {
        window.vcToast(payload.message, "success");
        await pollLiveState();
      } else {
        window.vcToast(payload.message || "Action blocked.", "error");
        await pollLiveState();
      }
    } catch (err) {
      window.vcToast("Network error while updating shift.", "error");
      setConnectionState("disconnected", "DISCONNECTED");
    }
  };

  if (liveApiUrl) {
    setInterval(pollLiveState, pollInterval);
  }
})();

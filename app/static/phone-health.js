// DS-25: Apple Health on the phone (M5 #53). Loaded only when the phone app has
// Apple Health. Syncs when the app opens or comes back to the screen (the
// server spaces those out), on Sync now, and on a pull at the top of Today or
// Activities. New workouts appear by themselves if you're at the top; further
// down, the status line offers to show them instead of moving the page. On
// More, a sync that fails (or recovers) reloads it, so the error details show.
(function () {
  const lines = () => document.querySelectorAll("[data-health-status]");
  let polling = false;

  function show(status) {
    lines().forEach((el) => {
      el.textContent = status.label;
      el.classList.toggle("is-running", status.running);
    });
  }

  function post(auto) {
    const body = new URLSearchParams(auto ? { auto: "1" } : {});
    return fetch("/health/sync", { method: "POST", body }).then((r) => r.json());
  }

  function finished(before, beforeError, status) {
    document.querySelectorAll("[data-health-sync]").forEach((b) => {
      b.disabled = false;
      b.textContent = "Sync now";
    });
    if (document.querySelector(".p-health-row") && status.last_error !== beforeError) {
      location.reload();
      return;
    }
    const isNew = status.last_sync_at && status.last_sync_at !== before;
    if (!isNew || !status.last_added) return;
    const atTop = window.scrollY < 10 && !document.querySelector("input:focus, textarea:focus, select:focus");
    if (atTop) {
      location.reload();
      return;
    }
    lines().forEach((el) => {
      el.textContent = `${status.last_added} new workout${status.last_added === 1 ? "" : "s"} · `;
      const link = document.createElement("a");
      link.href = location.href;
      link.className = "p-link";
      link.textContent = "Show";
      el.appendChild(link);
    });
  }

  async function sync(auto) {
    if (polling) return;
    polling = true;
    try {
      let status = await fetch("/health/status").then((r) => r.json());
      if (!status.connected) return;
      const before = status.last_sync_at;
      const beforeError = status.last_error;
      status = await post(auto);
      if (!status.started && !status.running) return;
      show({ ...status, running: true, label: "Apple Health · syncing…" });
      while (status.running || status.started) {
        await new Promise((done) => setTimeout(done, 800));
        status = await fetch("/health/status").then((r) => r.json());
        show(status);
      }
      finished(before, beforeError, status);
    } catch (e) {
      // Offline server or a page being left: the next opening tries again.
    } finally {
      polling = false;
      document.querySelectorAll("[data-health-sync]").forEach((b) => {
        b.disabled = false;
        b.textContent = "Sync now";
      });
    }
  }

  // Sync now (More) ----------------------------------------------------------
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-health-sync]");
    if (!button) return;
    button.disabled = true;
    button.textContent = "Syncing…";
    sync(false);
  });

  // Copy details (More, after a failed sync) ----------------------------------
  // The clipboard API first; where the web view refuses it, the old way, from
  // the opened text box.
  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy-health-detail]");
    if (!button) return;
    const box = document.querySelector("[data-health-detail]");
    try {
      await navigator.clipboard.writeText(box.value);
    } catch (e) {
      box.closest("details").open = true;
      box.select();
      if (!document.execCommand("copy")) {
        button.textContent = "Select the text above to copy";
        return;
      }
    }
    button.textContent = "Copied";
  });

  // Opening the app, and coming back to it ------------------------------------
  sync(true);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") sync(true);
  });

  // Pull to sync (Today, Activities) ------------------------------------------
  const pull = document.querySelector("[data-pull]");
  const pullText = pull && pull.querySelector("[data-pull-text]");
  const PULL_TRIGGER = 70;
  let startY = null;
  let distance = 0;

  function pullable() {
    return document.querySelector(".p-health-line") && window.scrollY <= 0;
  }

  document.addEventListener("touchstart", (event) => {
    startY = pullable() && event.touches.length === 1 ? event.touches[0].clientY : null;
    distance = 0;
  }, { passive: true });

  document.addEventListener("touchmove", (event) => {
    if (startY === null || !pull) return;
    distance = Math.max(0, event.touches[0].clientY - startY);
    pull.style.setProperty("--pull", `${Math.min(distance, 110)}px`);
    pull.classList.toggle("is-pulling", distance > 8);
    pull.classList.toggle("is-ready", distance >= PULL_TRIGGER);
    pullText.textContent = distance >= PULL_TRIGGER ? "Release to sync" : "Pull to sync";
  }, { passive: true });

  document.addEventListener("touchend", () => {
    if (startY === null || !pull) return;
    const go = distance >= PULL_TRIGGER;
    startY = null;
    pull.classList.remove("is-pulling", "is-ready");
    pull.style.removeProperty("--pull");
    if (!go) return;
    pull.classList.add("is-syncing");
    pullText.textContent = "Syncing with Apple Health…";
    sync(false).finally(() => pull.classList.remove("is-syncing"));
  });
})();

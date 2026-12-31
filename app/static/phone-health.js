// DS-25: Apple Health on the phone (M5 #53). Loaded only when the phone app has
// Apple Health. Syncs when the app opens or comes back to the screen (the
// server spaces those out), on Sync now, and on a pull at the top of Today or
// Activities. New workouts appear by themselves if you're at the top; further
// down, the status line offers to show them instead of moving the page. On
// More, a sync that fails (or recovers) reloads it, so the error details show.
(function () {
  const lines = () => document.querySelectorAll("[data-health-status]");
  let polling = false;
  // What this page shows. More workouts than this means some arrived while it
  // was cut off or the app was in the background.
  const line = document.querySelector("[data-health-status]");
  // A page without the status line doesn't say how many it shows: it starts from the first answer.
  let seen = { workouts: line ? Number(line.dataset.workouts) : undefined, error: undefined };

  const RETRIES = 5;
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));

  // iOS cuts the page's connections when you leave the app, and can leave one
  // hanging: each question has a time limit and is asked again a few times.
  // The limit is just over the phone's own 30 s one, so its answer comes first.
  async function ask(url, options = {}) {
    const cut = new AbortController();
    const timer = setTimeout(() => cut.abort(), 35000);
    try {
      const response = await fetch(url, { ...options, signal: cut.signal });
      if (!response.ok) throw new Error(`${url} failed: ${response.status}`);
      return await response.json();
    } finally {
      clearTimeout(timer);
    }
  }

  async function askStatus() {
    for (let left = RETRIES; ; left -= 1) {
      try {
        return await ask("/health/status");
      } catch (e) {
        if (left <= 0) throw e;
        await wait(800);
      }
    }
  }

  function show(status) {
    lines().forEach((el) => {
      el.textContent = status.label;
      el.classList.toggle("is-running", status.running);
    });
  }

  function post(auto) {
    const body = new URLSearchParams(auto ? { auto: "1" } : {});
    return ask("/health/sync", { method: "POST", body });
  }

  function finished(status) {
    const added = status.workouts - seen.workouts;
    const beforeError = seen.error;
    seen = { workouts: status.workouts, error: status.last_error };
    document.querySelectorAll("[data-health-sync]").forEach((b) => {
      b.disabled = false;
      b.textContent = "Sync now";
    });
    if (document.querySelector(".p-health-row") && status.last_error !== beforeError) {
      location.reload();
      return;
    }
    if (added <= 0) return;
    const atTop = window.scrollY < 10 && !document.querySelector("input:focus, textarea:focus, select:focus");
    if (atTop) {
      location.reload();
      return;
    }
    lines().forEach((el) => {
      el.textContent = `${added} new workout${added === 1 ? "" : "s"} · `;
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
      let status = await askStatus();
      if (!status.connected) return;
      if (seen.error === undefined) seen.error = status.last_error;
      if (seen.workouts === undefined) seen.workouts = status.workouts;
      status = await post(auto);
      if (!status.started && !status.running) {
        show(status);
        finished(status);
        return;
      }
      show({ ...status, running: true, label: "Apple Health · syncing…" });
      while (status.running || status.started) {
        await wait(800);
        status = await askStatus();
        show(status);
      }
      finished(status);
    } catch (e) {
      // A page being left, or no answer after several tries: say so rather than
      // leave "syncing…". The next opening asks again.
      lines().forEach((el) => {
        el.textContent = "Apple Health · couldn't check, pull to try again";
        el.classList.remove("is-running");
      });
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
  // iOS can load the page while the app is off screen; showing it syncs then.
  if (document.visibilityState === "visible") sync(true);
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

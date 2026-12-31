// Drag a session card onto another day column. The card moves immediately and
// shows a saving state; the board re-renders from the server once the move is
// stored, or the card snaps back if the save fails.
function initCoachBoard() {
  const grid = document.getElementById("week-grid");
  const errorBanner = document.getElementById("move-error");
  if (!grid) return;

  let dragged = null;
  let origin = null;

  function clearTargets() {
    grid.querySelectorAll(".drop-target").forEach((col) => col.classList.remove("drop-target"));
  }

  grid.addEventListener("dragstart", (event) => {
    const card = event.target.closest("[data-move-url]");
    if (!card) return;
    dragged = card;
    origin = card.parentElement;
    card.classList.add("dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", card.dataset.moveUrl);
  });

  grid.addEventListener("dragend", () => {
    if (dragged) dragged.classList.remove("dragging");
    clearTargets();
  });

  grid.addEventListener("dragover", (event) => {
    const column = event.target.closest(".day-col");
    if (!column || !dragged) return;
    event.preventDefault();
    if (!column.classList.contains("drop-target")) {
      clearTargets();
      column.classList.add("drop-target");
    }
  });

  grid.addEventListener("drop", async (event) => {
    const column = event.target.closest(".day-col");
    if (!column || !dragged) return;
    event.preventDefault();
    clearTargets();

    const card = dragged;
    dragged = null;
    if (column.contains(origin)) return;

    column.querySelector(".day-sessions").appendChild(card);
    card.classList.add("is-saving");
    errorBanner.hidden = true;

    const body = new FormData();
    body.append("day_index", column.dataset.day);
    try {
      const response = await fetch(card.dataset.moveUrl, {
        method: "POST",
        body,
        headers: { "X-Requested-With": "fetch" },
      });
      if (!response.ok) throw new Error(`move failed: ${response.status}`);
      const page = await fetch(window.location.href);
      swapCoachLayout(await page.text(), page.url);
    } catch (error) {
      origin.appendChild(card);
      card.classList.remove("is-saving");
      errorBanner.hidden = false;
    }
  });
}

// Replaces the board and the Coach panel with a fresh render, keeping the
// page (and the left bar, scroll position, open panels) where it was.
function swapCoachLayout(html, url, { scrollThread = false } = {}) {
  const fresh = new DOMParser().parseFromString(html, "text/html").querySelector(".coach-layout");
  const current = document.querySelector(".coach-layout");
  if (!fresh || !current) {
    window.location.assign(url);
    return;
  }
  const boardScroll = current.querySelector(".coach-board").scrollTop;
  const oldPanel = current.querySelector(".coach-panel-body");
  const panelScroll = oldPanel ? oldPanel.scrollTop : 0;
  // A few pixels of slack: fractional layouts rarely end on a whole pixel.
  const wasAtEnd = oldPanel && oldPanel.scrollHeight - panelScroll - oldPanel.clientHeight < 8;
  current.replaceWith(fresh);
  fresh.querySelector(".coach-board").scrollTop = boardScroll;
  const panelBody = fresh.querySelector(".coach-panel-body");
  // The next setup question sits at the end of the panel, like a new message.
  const atEnd = scrollThread || wasAtEnd || (panelBody && panelBody.querySelector(".goal-setup"));
  if (panelBody) panelBody.scrollTop = atEnd ? panelBody.scrollHeight : panelScroll;
  history.replaceState(null, "", url);
  initCoachBoard();
  restoreDraft();
  watchWorking();
  if (window.syncCollapsibles) window.syncCollapsibles();
}

// The question appears in the thread at once, with the coach visibly working,
// so a slow model never looks like a frozen page. A question is typed, or comes
// from a button that carries its own message (an answer, or "Plan this week").
function showPendingMessage(form) {
  const textarea = form.querySelector("textarea");
  const text = form.elements.message.value.trim();
  const panelBody = document.querySelector(".coach-panel-body");
  let thread = panelBody.querySelector(".coach-thread");
  if (!thread) {
    thread = document.createElement("div");
    thread.className = "coach-thread";
    panelBody.appendChild(thread);
  }

  const question = document.createElement("div");
  question.className = "msg user";
  const input = form.querySelector("input[type=file]");
  const file = input && input.files[0];
  // The same words the saved message will have.
  question.textContent = file ? `${text || "Import this plan"}\n\nAttached: ${file.name}` : text;
  if (file) document.querySelector("[data-composer-file]").hidden = true;
  const thinking = document.createElement("div");
  thinking.className = "msg coach thinking";
  const who = document.createElement("span");
  who.className = "who";
  who.textContent = "COACH";
  // DS-08: the coach's steps list above its answer as they happen.
  const steps = document.createElement("ul");
  steps.className = "msg-live-steps";
  steps.hidden = true;
  // DS-09: the coach's own to-do list (update_plan), redrawn whole each time it
  // changes; gone once the answer is saved, since it is only the loading state.
  const plan = document.createElement("ol");
  plan.className = "msg-live-plan";
  plan.hidden = true;
  const live = document.createElement("span");
  live.textContent = "Coach is thinking…";
  thinking.append(who, plan, steps, live);
  thread.append(question, thinking);
  if (textarea) {
    textarea.value = "";
    saveDraft("");
    growComposer(textarea);
  }
  // Already answered: one question takes one answer.
  const options = document.querySelector(".ask-options");
  if (options) options.hidden = true;
  panelBody.scrollTop = panelBody.scrollHeight;
  let answering = false;

  return {
    // One server-sent event from the coach (#43): a step, a checked sentence, or a reset.
    show(event) {
      if (event.type === "step") {
        const item = document.createElement("li");
        item.textContent = event.text;
        steps.append(item);
        steps.hidden = false;
      } else if (event.type === "plan") {
        plan.replaceChildren(
          ...event.steps.map((step) => {
            const item = document.createElement("li");
            item.textContent = step.text;
            item.classList.toggle("done", step.done);
            return item;
          }),
        );
        plan.hidden = false;
      } else if (event.type === "text") {
        if (!answering) {
          answering = true;
          thinking.classList.remove("thinking");
          live.textContent = "";
        }
        live.textContent += event.text;
      } else if (event.type === "reset") {
        // The answer went back to the coach for a correction: back to waiting.
        answering = false;
        thinking.classList.add("thinking");
        live.textContent = "Coach is thinking…";
      }
      panelBody.scrollTop = panelBody.scrollHeight;
    },
    fail(busy) {
      question.remove();
      thinking.remove();
      const note = document.createElement("span");
      note.className = "msg-note";
      const next = textarea ? "Your message is back in the box." : "Tap it again to retry.";
      note.textContent = busy
        ? `The coach is still working on your last request. ${next}`
        : `Couldn't reach the coach. Nothing changed. ${next}`;
      thread.appendChild(note);
      if (options) options.hidden = false;
      panelBody.scrollTop = panelBody.scrollHeight;
      if (!textarea) return;
      if (file) showAttachment(input);
      textarea.value = text;
      saveDraft(text);
      growComposer(textarea);
    },
  };
}

// A chat reads from its latest message, so a reload opens there, not at the top.
function scrollThreadToEnd() {
  const panelBody = document.querySelector(".coach-panel-body");
  if (!panelBody || !panelBody.querySelector(".coach-thread, .goal-setup")) return;
  panelBody.scrollTop = panelBody.scrollHeight;
  // Text reflows when the font arrives, which would leave the end a few pixels short.
  if (document.fonts && !scrollThreadToEnd.waited) {
    scrollThreadToEnd.waited = true;
    document.fonts.ready.then(scrollThreadToEnd);
  }
}

// A half-written message survives dragging a session, changing week or opening
// another page: everything but the text around it re-renders or reloads.
const DRAFT_KEY = "coach-draft";

function saveDraft(text) {
  try {
    if (text) sessionStorage.setItem(DRAFT_KEY, text);
    else sessionStorage.removeItem(DRAFT_KEY);
  } catch (error) {
    // Storage can be blocked; the box then simply starts empty.
  }
}

function restoreDraft() {
  const textarea = document.querySelector(".composer textarea");
  if (!textarea || textarea.value) return;
  let draft = "";
  try {
    draft = sessionStorage.getItem(DRAFT_KEY) || "";
  } catch (error) {
    return;
  }
  if (draft) {
    textarea.value = draft;
    growComposer(textarea);
  }
}

// DS-07: the message box fits what's typed; the CSS max-height caps it at about
// 8 lines, after which it scrolls inside.
function growComposer(textarea) {
  textarea.style.height = "auto";
  textarea.style.height = `${textarea.scrollHeight}px`;
}

// #43: asks the coach over server-sent events, showing each step and checked
// sentence as it arrives, then swaps in the saved board when the coach is done.
async function askStreaming(form, body, pending) {
  const response = await fetch(form.action, { method: "POST", body, headers: { Accept: "text/event-stream" } });
  if (response.status === 409) throw new Error("busy");
  if (!response.ok || !(response.headers.get("content-type") || "").includes("text/event-stream")) {
    throw new Error(`ask failed: ${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let doneUrl = null;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const frame = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      if (!frame.startsWith("data: ")) continue;
      const event = JSON.parse(frame.slice("data: ".length));
      if (event.type === "done") doneUrl = event.url;
      else pending.show(event);
    }
  }
  if (!doneUrl) throw new Error("the stream ended before the coach was done");
  try {
    const page = await fetch(doneUrl);
    swapCoachLayout(await page.text(), page.url, { scrollThread: true });
  } catch (error) {
    // The answer is already saved; a plain load still shows it.
    window.location.assign(doneUrl);
  }
}

// Forms marked data-live-form post in the background and re-render the board
// and panel in place instead of reloading the whole page.
function initLiveForms() {
  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("[data-live-form]");
    if (!form) return;
    event.preventDefault();
    if (form.classList.contains("is-saving")) return;

    const body = new FormData(form);
    const isQuestion = form.matches("[data-ask]");
    const pending = isQuestion ? showPendingMessage(form) : null;
    const button = event.submitter || form.querySelector("button[type=submit]");
    // innerHTML, not text: icon buttons (send, new chat) must come back intact.
    const label = button.innerHTML;
    form.classList.add("is-saving");
    button.disabled = true;
    // An empty busy label keeps the button as it is: the thread shows the wait.
    if (form.dataset.busyLabel !== "") button.textContent = form.dataset.busyLabel || "Saving…";

    try {
      if (isQuestion) {
        await askStreaming(form, body, pending);
      } else {
        const response = await fetch(form.action, { method: "POST", body });
        if (!response.ok) throw new Error(`save failed: ${response.status}`);
        swapCoachLayout(await response.text(), response.url, { scrollThread: false });
      }
    } catch (error) {
      form.classList.remove("is-saving");
      button.disabled = false;
      button.innerHTML = label;
      if (pending) pending.fail(error.message === "busy");
      else document.getElementById("move-error").hidden = false;
    }
  });

  // DS-07, as in Claude and ChatGPT: Enter sends, Shift+Enter makes a new line.
  // Not while an input method is still composing a character.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    const form = event.target.closest(".composer[data-live-form]");
    if (!form) return;
    event.preventDefault();
    form.requestSubmit();
  });

  document.addEventListener("input", (event) => {
    if (!event.target.matches(".composer textarea")) return;
    growComposer(event.target);
    saveDraft(event.target.value);
  });

  // DS-34: the chosen file's name shows above the box, and the file is enough to send.
  document.addEventListener("change", (event) => {
    if (event.target.matches(".composer input[type=file]")) showAttachment(event.target);
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest("[data-file-clear]")) return;
    const input = document.querySelector(".composer input[type=file]");
    input.value = "";
    showAttachment(input);
  });

  restoreDraft();
}

function showAttachment(input) {
  const line = document.querySelector("[data-composer-file]");
  const file = input.files[0];
  line.hidden = !file;
  line.querySelector("span").textContent = file ? file.name : "";
  input.form.querySelector("textarea").required = !file;
}

// Coming back to the page while the coach works: follow its steps, then show
// the saved answer, without a reload.
let workingTimer = null;
function watchWorking() {
  clearTimeout(workingTimer);
  const box = document.querySelector("[data-coach-working]");
  if (!box) return;
  workingTimer = setTimeout(async () => {
    try {
      const state = await (await fetch(box.dataset.workingUrl)).json();
      if (!state.working) {
        const page = await fetch(window.location.href);
        swapCoachLayout(await page.text(), page.url, { scrollThread: true });
        return;
      }
      const steps = box.querySelector(".msg-live-steps");
      steps.replaceChildren(...state.steps.map((text) => Object.assign(document.createElement("li"), { textContent: text })));
      steps.hidden = state.steps.length === 0;
      const plan = box.querySelector(".msg-live-plan");
      plan.replaceChildren(
        ...state.plan.map((step) => {
          const item = Object.assign(document.createElement("li"), { textContent: step.text });
          item.classList.toggle("done", step.done);
          return item;
        }),
      );
      plan.hidden = state.plan.length === 0;
    } catch (error) {
      // A missed check is retried; the answer is saved either way.
    }
    watchWorking();
  }, 1500);
}

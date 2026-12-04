// Phone Activities: older workouts load as you scroll (M5). The server still
// serves pages; this fetches the next one and appends its weeks, so the list
// grows in place instead of asking you to page.
(function () {
  const weeks = document.querySelector("[data-weeks]");
  if (!weeks) return;

  let loading = false;

  function appendWeeks(fromDoc) {
    fromDoc.querySelectorAll("[data-weeks] > [data-week]").forEach((section) => {
      const last = weeks.lastElementChild;
      // A page can end mid-week; that week's remaining rows join the group
      // already on screen instead of repeating its heading.
      if (last && last.dataset.week === section.dataset.week) {
        const rows = last.querySelector(".p-rows");
        section.querySelectorAll(".p-rows > .p-row").forEach((row) => rows.appendChild(row));
      } else {
        weeks.appendChild(document.adoptNode(section));
      }
    });
  }

  async function loadMore(link) {
    if (loading) return;
    loading = true;
    link.textContent = "Loading…";
    link.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(link.href, { headers: { Accept: "text/html" } });
      if (!response.ok) throw new Error(response.status);
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      appendWeeks(doc);
      const next = doc.querySelector("[data-load-more]");
      if (next) {
        link.href = next.getAttribute("href");
        link.textContent = "Older workouts";
        link.removeAttribute("aria-busy");
      } else {
        link.remove();
      }
    } catch (e) {
      // Left as a plain link: tapping it still opens the next page.
      link.textContent = "Couldn't load more — tap to try again";
      link.removeAttribute("aria-busy");
    } finally {
      loading = false;
    }
    // A short page may leave the link on screen; keep going until it isn't.
    if (link.isConnected && nearView(link)) loadMore(link);
  }

  function nearView(el) {
    return el.getBoundingClientRect().top < window.innerHeight + 600;
  }

  const link = document.querySelector("[data-load-more]");
  if (!link || !("IntersectionObserver" in window)) return;
  link.addEventListener("click", (event) => {
    event.preventDefault();
    loadMore(link);
  });
  new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) loadMore(link);
  }, { rootMargin: "0px 0px 600px 0px" }).observe(link);
})();

// ComfyUI Video Creator — Technical Guide behaviour.
// Plain DOM, no dependencies: sidebar built from the headings, active-section
// highlighting, a filter box for the sidebar and the config table, and a copy
// button on every code block.
(function () {
  "use strict";

  // ---- sidebar from h2/h3 ------------------------------------------
  const nav = document.querySelector("nav ol");
  const headings = Array.from(document.querySelectorAll("main h2, main h3"));
  headings.forEach((h, i) => {
    if (!h.id) h.id = "s" + i + "-" + h.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
    const li = document.createElement("li");
    if (h.tagName === "H3") li.className = "sub";
    const a = document.createElement("a");
    a.href = "#" + h.id;
    const num = h.querySelector(".num");
    const label = num ? h.textContent.slice(num.textContent.length) : h.textContent;
    a.textContent = (num ? num.textContent.trim() + ".  " : "") + label.trim();
    li.appendChild(a);
    nav.appendChild(li);
  });

  // ---- active section ----------------------------------------------
  const links = Array.from(nav.querySelectorAll("a"));
  const byId = new Map(links.map((a) => [a.getAttribute("href").slice(1), a]));
  let current = null;
  const io = new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) {
        if (current) current.classList.remove("active");
        current = byId.get(e.target.id);
        if (current) {
          current.classList.add("active");
          const r = current.getBoundingClientRect();
          const n = nav.parentElement.getBoundingClientRect();
          if (r.top < n.top + 40 || r.bottom > n.bottom - 40) current.scrollIntoView({ block: "center" });
        }
      }
    });
  }, { rootMargin: "-10% 0px -80% 0px", threshold: 0 });
  headings.forEach((h) => io.observe(h));

  // ---- sidebar filter ----------------------------------------------
  const filter = document.querySelector("nav input.filter");
  if (filter) {
    filter.addEventListener("input", () => {
      const q = filter.value.trim().toLowerCase();
      nav.querySelectorAll("li").forEach((li) => {
        li.classList.toggle("hidden", q && !li.textContent.toLowerCase().includes(q));
      });
    });
  }

  // ---- table filters (any <input data-filter="#tableId">) -----------
  document.querySelectorAll("input[data-filter]").forEach((box) => {
    const table = document.querySelector(box.dataset.filter);
    if (!table) return;
    const rows = Array.from(table.querySelectorAll("tbody tr"));
    const count = document.querySelector(box.dataset.count || "#none");
    box.addEventListener("input", () => {
      const words = box.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      let shown = 0;
      rows.forEach((tr) => {
        const text = tr.textContent.toLowerCase();
        const ok = words.every((w) => text.includes(w));
        tr.classList.toggle("hidden", !ok);
        if (ok) shown++;
      });
      if (count) count.textContent = words.length ? shown + " of " + rows.length + " keys" : rows.length + " keys";
    });
    if (count) count.textContent = rows.length + " keys";
  });

  // ---- copy buttons --------------------------------------------------
  document.querySelectorAll("pre").forEach((pre) => {
    const btn = document.createElement("button");
    btn.className = "copy";
    btn.type = "button";
    btn.textContent = "Copy";
    btn.addEventListener("click", async () => {
      const text = pre.querySelector("code") ? pre.querySelector("code").innerText : pre.innerText;
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied";
      } catch (_e) {
        const ta = document.createElement("textarea");
        ta.value = text; document.body.appendChild(ta); ta.select();
        document.execCommand("copy"); ta.remove();
        btn.textContent = "Copied";
      }
      setTimeout(() => (btn.textContent = "Copy"), 1200);
    });
    pre.appendChild(btn);
  });

  // ---- back to top ---------------------------------------------------
  const top = document.querySelector(".toc-top");
  if (top) top.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
})();

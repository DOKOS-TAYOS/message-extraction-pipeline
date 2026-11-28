/* Same-origin progressive enhancement; no credentials or order data in storage. */
(() => {
  const root = document.documentElement;
  const theme = document.getElementById("theme-toggle");
  function setTheme(value) {
    root.dataset.theme = value;
    theme.textContent = value === "dark" ? "Modo claro" : "Modo oscuro";
  }
  try { setTheme(localStorage.getItem("mep-theme") === "light" ? "light" : "dark"); }
  catch { setTheme("dark"); }
  theme.addEventListener("click", () => {
    setTheme(root.dataset.theme === "dark" ? "light" : "dark");
    try { localStorage.setItem("mep-theme", root.dataset.theme); } catch { /* optional */ }
  });
  const sidebar = document.getElementById("sidebar-toggle");
  function setSidebar(collapsed) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    sidebar.setAttribute("aria-expanded", String(!collapsed));
    sidebar.setAttribute("aria-label", collapsed ? "Expandir menú" : "Contraer menú");
  }
  try { setSidebar(localStorage.getItem("mep-sidebar") === "collapsed"); }
  catch { setSidebar(false); }
  sidebar.addEventListener("click", () => {
    const collapsed = !document.body.classList.contains("sidebar-collapsed");
    setSidebar(collapsed);
    try { localStorage.setItem("mep-sidebar", collapsed ? "collapsed" : "expanded"); } catch { /* optional */ }
  });
  const search = document.getElementById("job-search");
  function filterJobs() {
    const query = search?.value.trim().toLocaleLowerCase("es") ?? "";
    document.querySelectorAll(".job-row").forEach(row => {
      row.hidden = !row.dataset.search.toLocaleLowerCase("es").includes(query);
    });
  }
  search?.addEventListener("input", filterJobs);
  document.querySelectorAll(".sidebar nav a").forEach(link => {
    const path = new URL(link.href).pathname;
    if (location.pathname === path || (path !== "/" && location.pathname.startsWith(path + "/"))) {
      link.setAttribute("aria-current", "page");
    }
  });

  const toggle = document.getElementById("live-toggle");
  const refresh = document.getElementById("live-refresh");
  const status = document.getElementById("live-status");
  if (!toggle || !refresh || !status) return;
  let busy = false;
  async function update() {
    if (busy) return;
    busy = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(location.pathname + location.search, {
        cache: "no-store", credentials: "same-origin", signal: controller.signal
      });
      if (!response.ok) throw new Error("Unavailable");
      const next = new DOMParser().parseFromString(await response.text(), "text/html");
      const replacement = next.getElementById("live-flow");
      const current = document.getElementById("live-flow");
      if (!replacement || !current) throw new Error("Invalid view");
      const open = new Set([...current.querySelectorAll("details[open]")].map(el => el.dataset.key));
      replacement.querySelectorAll("details").forEach(el => { el.open = open.has(el.dataset.key); });
      const scrollTop = current.querySelector(".job-list")?.scrollTop ?? 0;
      current.replaceWith(replacement);
      filterJobs();
      const list = replacement.querySelector(".job-list");
      if (list) list.scrollTop = scrollTop;
      status.textContent = "Actualizado a las " + new Date().toLocaleTimeString("es-ES");
      status.className = "ok";
    } catch {
      status.textContent = "Sin conexión o sesión no válida. Datos anteriores; vuelve a intentar.";
      status.className = "danger";
    } finally {
      clearTimeout(timer);
      busy = false;
    }
  }
  refresh.addEventListener("click", update);
  async function poll() {
    if (toggle.checked && !document.hidden && !document.getElementById("live-flow")?.contains(document.activeElement)) {
      await update();
    }
    setTimeout(poll, 2500);
  }
  setTimeout(poll, 2500);
})();

const API = "";
let searchTimer = null;
let currentService = null;

const fmt = (n) => Number(n).toLocaleString("ru-KZ") + " ₸";

async function apiFetch(path) {
  const res = await fetch(API + path);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

// --- Stats ---
async function loadStats() {
  try {
    const s = await apiFetch("/api/stats");
    document.getElementById("s-clinics").textContent = s.clinics;
    document.getElementById("s-services").textContent = s.services;
    document.getElementById("s-cities").textContent = s.cities;
    document.getElementById("s-items").textContent = s.price_items.toLocaleString("ru-KZ");
  } catch (e) { console.error("Stats:", e); }
}

// --- Filters ---
async function loadFilters() {
  try {
    const [cities, cats] = await Promise.all([apiFetch("/api/cities"), apiFetch("/api/categories")]);
    const cityEl = document.getElementById("cityFilter");
    cities.forEach(c => {
      const o = document.createElement("option");
      o.value = c; o.textContent = c;
      cityEl.appendChild(o);
    });
    const catEl = document.getElementById("categoryFilter");
    const catLabels = { лаборатория: "Лаборатория", диагностика: "Диагностика", консультация: "Консультация", процедура: "Процедура" };
    cats.forEach(c => {
      const o = document.createElement("option");
      o.value = c; o.textContent = catLabels[c] || c;
      catEl.appendChild(o);
    });
  } catch (e) { console.error("Filters:", e); }
}

// --- Search ---
async function doSearch() {
  const q = document.getElementById("searchInput").value.trim();
  const city = document.getElementById("cityFilter").value;
  const category = document.getElementById("categoryFilter").value;

  if (!q && !city && !category) {
    showEmptyState();
    return;
  }

  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (city) params.set("city", city);
  if (category) params.set("category", category);

  const listEl = document.getElementById("serviceList");
  listEl.innerHTML = `<div class="text-center py-4"><div class="spinner-border text-success" role="status"></div></div>`;
  closeDetail();

  try {
    const results = await apiFetch(`/api/search?${params}`);
    renderServiceList(results);
  } catch (e) {
    listEl.innerHTML = `<div class="alert alert-danger">Ошибка поиска: ${e.message}</div>`;
  }
}

function renderServiceList(results) {
  const listEl = document.getElementById("serviceList");
  if (!results.length) {
    listEl.innerHTML = `<div class="empty-state"><i class="bi bi-search d-block mb-2"></i>Ничего не найдено<br><small class="text-muted">Попробуйте другое название</small></div>`;
    return;
  }

  const html = results.map(r => `
    <div class="service-card mb-2 d-flex align-items-center justify-content-between gap-3"
         onclick="selectService(this, '${escapeAttr(r.service_name)}')">
      <div>
        <div class="service-name">${escHtml(r.service_name)}</div>
        <div class="service-meta"><i class="bi bi-hospital me-1"></i>${r.clinic_count} клин.</div>
      </div>
      <div class="text-end">
        <div class="price-badge">от ${fmt(r.min_price)}</div>
      </div>
    </div>`).join("");

  listEl.innerHTML = html;
}

function escHtml(s) {
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}
function escapeAttr(s) {
  return String(s).replace(/'/g, "\\'");
}

// --- Select service ---
async function selectService(el, serviceName) {
  document.querySelectorAll(".service-card").forEach(c => c.classList.remove("active"));
  el.classList.add("active");
  currentService = serviceName;

  const city = document.getElementById("cityFilter").value;
  const params = new URLSearchParams({ service: serviceName });
  if (city) params.set("city", city);

  const detail = document.getElementById("detailSection");
  detail.classList.remove("d-none");
  document.getElementById("detailTitle").textContent = serviceName;
  document.getElementById("priceTableBody").innerHTML =
    `<tr><td colspan="6" class="text-center py-3"><div class="spinner-border spinner-border-sm text-success"></div></td></tr>`;
  document.getElementById("compareBox").classList.add("d-none");

  try {
    const [prices, cmp] = await Promise.all([
      apiFetch(`/api/prices?${params}`),
      apiFetch(`/api/compare?service=${encodeURIComponent(serviceName)}`).catch(() => null),
    ]);

    renderPriceTable(prices);
    if (cmp) renderCompare(cmp);
    detail.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    document.getElementById("priceTableBody").innerHTML =
      `<tr><td colspan="6" class="text-danger">Ошибка загрузки цен</td></tr>`;
  }
}

function renderPriceTable(prices) {
  const tbody = document.getElementById("priceTableBody");
  if (!prices.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="text-center text-muted py-3">Нет данных</td></tr>`;
    return;
  }

  const minPrice = Math.min(...prices.map(p => p.price_kzt));

  tbody.innerHTML = prices.map((p, i) => {
    const best = p.price_kzt === minPrice
      ? `<span class="badge-best ms-2"><i class="bi bi-star-fill"></i> Выгодно</span>`
      : "";
    const priceCell = p.price_kzt === minPrice
      ? `<td class="fw-bold text-success">${fmt(p.price_kzt)}${best}</td>`
      : `<td>${fmt(p.price_kzt)}</td>`;
    const typeLabel = p.price_type === "от" ? `<span class="badge bg-warning text-dark">от</span>` : `<span class="badge bg-light text-dark border">фикс</span>`;
    return `<tr>
      <td class="text-muted">${i + 1}</td>
      <td class="fw-semibold">${escHtml(p.clinic_name)}</td>
      <td>${escHtml(p.city)}</td>
      ${priceCell}
      <td>${typeLabel}</td>
      <td class="text-muted small">${escHtml(p.service_name_raw)}</td>
    </tr>`;
  }).join("");
}

function renderCompare(cmp) {
  const box = document.getElementById("compareBox");
  box.classList.remove("d-none");

  document.getElementById("cMin").textContent = fmt(cmp.min.price);
  document.getElementById("cMinClinic").textContent = cmp.min.clinic;
  document.getElementById("cAvg").textContent = fmt(cmp.avg_price);
  document.getElementById("cMax").textContent = fmt(cmp.max.price);
  document.getElementById("cMaxClinic").textContent = cmp.max.clinic;

  const banner = document.getElementById("savingsBanner");
  if (cmp.savings > 0) {
    banner.classList.remove("d-none");
    document.getElementById("savingsAmt").textContent = cmp.savings.toLocaleString("ru-KZ");
  } else {
    banner.classList.add("d-none");
  }
}

function closeDetail() {
  document.getElementById("detailSection").classList.add("d-none");
  document.querySelectorAll(".service-card").forEach(c => c.classList.remove("active"));
  currentService = null;
}

function showEmptyState() {
  document.getElementById("serviceList").innerHTML = `
    <div class="empty-state">
      <i class="bi bi-clipboard2-pulse d-block mb-2"></i>
      Введите название услуги для поиска<br>
      <small class="text-muted">Например: анализ крови, УЗИ, приём кардиолога</small>
    </div>`;
  closeDetail();
}

// --- Upload ---
document.getElementById("uploadBtn").addEventListener("click", async () => {
  const fileInput = document.getElementById("uploadFile");
  const resultEl = document.getElementById("uploadResult");

  if (!fileInput.files.length) {
    resultEl.className = "alert alert-warning";
    resultEl.textContent = "Выберите файл";
    resultEl.classList.remove("d-none");
    return;
  }

  const btn = document.getElementById("uploadBtn");
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span>Загрузка...`;
  resultEl.classList.add("d-none");

  try {
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    const res = await fetch("/api/upload", { method: "POST", body: fd });
    const data = await res.json();

    if (!res.ok) throw new Error(data.detail || "Ошибка");

    resultEl.className = "alert alert-success";
    resultEl.innerHTML = `
      <strong>${escHtml(data.clinic_name)}</strong><br>
      Обработано: <strong>${data.parsed}</strong> услуг<br>
      Нормализовано: <strong>${data.matched}</strong> &nbsp;|&nbsp; Без совпадения: <strong>${data.unmatched}</strong>`;
    resultEl.classList.remove("d-none");
    loadStats();
  } catch (e) {
    resultEl.className = "alert alert-danger";
    resultEl.textContent = "Ошибка: " + e.message;
    resultEl.classList.remove("d-none");
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<i class="bi bi-upload me-1"></i>Загрузить`;
  }
});

// --- Events ---
document.getElementById("searchBtn").addEventListener("click", doSearch);
document.getElementById("searchInput").addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
document.getElementById("searchInput").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(doSearch, 400);
});
document.getElementById("closeDetail").addEventListener("click", closeDetail);

// --- Init ---
loadStats();
loadFilters();

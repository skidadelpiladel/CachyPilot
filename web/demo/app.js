import { getTotal, samplePackages, sampleSnapshot } from "./sample-data.js";

const $ = (selector) => document.querySelector(selector);
const state = { snapshot: sampleSnapshot, checking: false };

function render() {
  const total = getTotal(state.snapshot);
  $("#total").textContent = state.checking ? "···" : String(total);
  $("#analysis").textContent = state.checking ? "Checking sample sources…"
    : "Sample update results are ready for review.";
  $("#volume-count").textContent = String(total);
  $("#volume-label").textContent = total >= 100 ? "Review recommended" : "Normal volume";
  $("#meter-fill").style.width = `${Math.min(total / 200 * 100, 100)}%`;
  $("#last-time").textContent = state.checking ? "Checking…" : state.snapshot.checkedAt;
  $("#check-state").textContent = state.checking ? "Checking sample sources" : "Sample check complete";
  $("#sources").innerHTML = state.snapshot.sources.map((source) => `<article class="card source-card">
    <div class="source-top"><h3>${source.label}</h3><span class="source-state ${source.status === "unavailable" ? "warn" : ""}">${source.status.toUpperCase()}</span></div>
    <div class="source-count">${source.count}</div><div class="source-meta">${source.reason ?? "updates available"}</div></article>`).join("");
  $("#check-button").setAttribute("aria-disabled", String(state.checking));
  $("#check-button").textContent = state.checking ? "Checking…" : "Simulate check";
}

function renderPackages() {
  const filter = $("#package-source").value;
  const source = sampleSnapshot.sources.find((item) => item.id === filter);
  const rows = samplePackages.filter((row) => !filter || row.source === filter);

  $("#package-status").textContent = rows.length
    ? `Showing ${rows.length} of ${getTotal(sampleSnapshot)} fictional updates.`
    : source?.status === "unavailable"
      ? `${source.label} is unavailable in this sample. Choose another source to see examples.`
      : "No example updates match this source.";
  $("#package-list").innerHTML = rows.map((row) =>
    `<li><strong>${row.name}</strong><span>${row.label} · ${row.installed} → ${row.available}</span></li>`
  ).join("");
}

function navigate() {
  const target = location.hash.slice(1);
  const page = ["packages", "review", "history"].includes(target) ? target : "dashboard";
  const isDashboard = page === "dashboard";
  $("#dashboard-page").hidden = !isDashboard;
  const isPackages = page === "packages";
  $("#packages-page").hidden = !isPackages;
  $("#history-page").hidden = page !== "history";
  $("#placeholder").hidden = page !== "review";
  if (isPackages) renderPackages();
  $("#page-title").textContent = isDashboard ? "Dashboard" : page[0].toUpperCase() + page.slice(1);
  $("#placeholder-title").textContent = isDashboard ? "Dashboard" : page[0].toUpperCase() + page.slice(1);
  document.querySelectorAll("nav a").forEach((link) => {
    const current = link.dataset.page === page;
    link.classList.toggle("active", current);
    if (current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

$("#check-button").addEventListener("click", () => {
  if (state.checking) return;
  state.checking = true;
  render();
  window.setTimeout(() => {
    state.checking = false;
    state.snapshot = { ...sampleSnapshot, checkedAt: "Just now · simulated" };
    render();
    $("#history-latest").textContent =
      `Completed at ${new Date().toLocaleTimeString()} · ${getTotal(state.snapshot)} fictional updates`;
  }, 650);
});
$("#package-source").addEventListener("change", renderPackages);
window.addEventListener("hashchange", navigate);
navigate();
render();

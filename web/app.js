import { getTotal, sampleSnapshot } from "./sample-data.js";

const $ = (selector) => document.querySelector(selector);
const state = { snapshot: sampleSnapshot, checking: false, failed: false };

function render() {
  const total = getTotal(state.snapshot);
  $("#total").textContent = state.checking ? "···" : String(total);
  $("#analysis").textContent = state.checking ? "Checking sample sources…" : state.failed
    ? "Sample check failed. Try again."
    : "Sample update results are ready for review.";
  $("#volume-count").textContent = String(total);
  $("#volume-label").textContent = total >= 100 ? "Review recommended" : "Normal volume";
  $("#meter-fill").style.width = `${Math.min(total / 200 * 100, 100)}%`;
  $("#last-time").textContent = state.checking ? "Checking…" : state.snapshot.checkedAt;
  $("#check-state").textContent = state.failed ? "Sample error state" : "Deterministic sample check";
  $("#sources").innerHTML = state.snapshot.sources.map((source) => `<article class="card source-card">
    <div class="source-top"><h3>${source.label}</h3><span class="source-state ${source.status === "unavailable" ? "warn" : ""}">${source.status.toUpperCase()}</span></div>
    <div class="source-count">${source.count}</div><div class="source-meta">${source.reason ?? "updates available"}</div></article>`).join("");
  $("#check-button").disabled = state.checking;
  $("#check-button").innerHTML = state.checking ? "Checking…" : "<span aria-hidden=\"true\">↻</span> Simulate check";
}

function navigate() {
  const page = location.hash.slice(1) || "dashboard";
  const isDashboard = page === "dashboard";
  $("#dashboard-page").hidden = !isDashboard;
  $("#placeholder").hidden = isDashboard;
  $("#page-title").textContent = isDashboard ? "Dashboard" : page[0].toUpperCase() + page.slice(1);
  $("#placeholder-title").textContent = isDashboard ? "Dashboard" : page[0].toUpperCase() + page.slice(1);
  document.querySelectorAll("nav a").forEach((link) => link.classList.toggle("active", link.dataset.page === page));
}

$("#check-button").addEventListener("click", () => {
  if (state.checking) return;
  state.checking = true;
  state.failed = false;
  render();
  window.setTimeout(() => {
    state.checking = false;
    state.snapshot = { ...sampleSnapshot, checkedAt: "Just now · simulated" };
    render();
  }, 650);
});
window.addEventListener("hashchange", navigate);
navigate();
render();

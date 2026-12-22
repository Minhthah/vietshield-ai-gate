const ROLES = {
  accountant: { user_id: "nv_ketoan_04", department: "Finance" },
  developer: { user_id: "nv_laptrinh_07", department: "Engineering" },
  hr: { user_id: "nv_nhansu_02", department: "HR" },
  legal: { user_id: "nv_phapche_05", department: "Legal" },
};

const $ = (id) => document.getElementById(id);

function renderStatus(on) {
  $("enabled").checked = on;
  $("hero").classList.toggle("off", !on);
  $("heroTitle").textContent = on ? "ZERO-TRUST" : "TẠM DỪNG";
  $("status").textContent = on ? "BẢO VỆ CHỦ ĐỘNG" : "LÁ CHẮN ĐÃ TẮT";
}

function renderRole(roleKey) {
  const info = ROLES[roleKey] || ROLES.accountant;
  $("role").value = roleKey;
  $("userMeta").textContent = `ID: ${info.user_id} • ${info.department}`;
}

function renderCounters(data) {
  $("masked").textContent = data.masked || 0;
  $("blocked").textContent = data.blocked || 0;
  $("rerouted").textContent = data.rerouted || 0;
}

(async () => {
  const cfg = await chrome.storage.local.get(["enabled", "department"]);
  renderStatus(cfg.enabled !== false);
  const roleKey =
    Object.keys(ROLES).find((k) => ROLES[k].department === cfg.department) || "accountant";
  renderRole(roleKey);
  const counters = await chrome.storage.session.get(["masked", "blocked", "rerouted"]);
  renderCounters(counters);
})();

$("enabled").addEventListener("change", (e) => {
  renderStatus(e.target.checked);
  chrome.storage.local.set({ enabled: e.target.checked });
});

$("role").addEventListener("change", (e) => {
  const info = ROLES[e.target.value];
  if (!info) return;
  renderRole(e.target.value);
  chrome.storage.local.set(info);
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "session") return;
  if (changes.masked) $("masked").textContent = changes.masked.newValue || 0;
  if (changes.blocked) $("blocked").textContent = changes.blocked.newValue || 0;
  if (changes.rerouted) $("rerouted").textContent = changes.rerouted.newValue || 0;
});

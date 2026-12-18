const ROLES = {
  accountant: { user_id: "nv_ketoan_04", department: "Finance" },
  developer: { user_id: "nv_laptrinh_07", department: "Engineering" },
  hr: { user_id: "nv_nhansu_02", department: "HR" },
};

const $ = (id) => document.getElementById(id);

function renderStatus(on) {
  $("enabled").checked = on;
  $("status").textContent = on ? "Đang bảo vệ" : "Đã tắt";
  $("status").style.color = on ? "#4ade80" : "#f87171";
}

(async () => {
  const cfg = await chrome.storage.local.get(["enabled", "department"]);
  renderStatus(cfg.enabled !== false);
  $("role").value =
    Object.keys(ROLES).find((k) => ROLES[k].department === cfg.department) || "accountant";
  const { prevented = 0 } = await chrome.storage.session.get("prevented");
  $("count").textContent = prevented;
})();

$("enabled").addEventListener("change", (e) => {
  renderStatus(e.target.checked);
  chrome.storage.local.set({ enabled: e.target.checked });
});

$("role").addEventListener("change", (e) => {
  chrome.storage.local.set(ROLES[e.target.value]);
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.prevented) $("count").textContent = changes.prevented.newValue || 0;
});

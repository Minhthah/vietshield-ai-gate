(() => {
  "use strict";

  const SEND_SELECTORS = {
    "chatgpt.com": 'button[data-testid="send-button"], #composer-submit-button',
    "claude.ai": 'button[aria-label="Send message" i], button[aria-label="Send Message" i]',
    "gemini.google.com":
      'button.send-button, button[aria-label="Send message" i], button[aria-label="Gửi tin nhắn" i]',
    "chat.deepseek.com": 'button[type="submit"]',
  };
  const HOST = location.hostname;
  const SEND_SEL = SEND_SELECTORS[HOST] || 'button[type="submit"]';
  const BLOCKED_FILE_RE = /(^|\/)\.env(\..*)?$|\.(env|pem|sql|xlsx|pdf)$/i;
  const TOKEN_RE =
    /\[(?:PERSON|VN_ID|PHONE|BANK_CARD|BANK|ORG|TAX_ID|MEDICAL|ADDRESS|FINANCIAL|EMAIL|DOB)_\d+\]/g;

  let enabled = true;
  let busy = false;      // đang inspect hoặc đang mở modal
  let approved = null;   // { text, until }: nội dung duy nhất được phép gửi
  let lastComposer = null;

  chrome.storage.local.get("enabled").then((d) => { enabled = d.enabled !== false; });
  chrome.storage.onChanged.addListener((c, area) => {
    if (area === "local" && c.enabled) enabled = c.enabled.newValue !== false;
  });

  const call = async (msg) => {
    let res;
    try {
      res = await chrome.runtime.sendMessage(msg);
    } catch {
      throw new Error("Mất kết nối với extension. Hãy tải lại trang (F5).");
    }
    if (!res?.ok) throw new Error(res?.error || "Lỗi không xác định");
    return res;
  };

  /* ---------- Ô nhập ---------- */

  const norm = (s) => (s || "").replace(/[\s\u200b\ufeff]+/g, "");
  const readText = (el) => (el.tagName === "TEXTAREA" ? el.value : el.innerText || "");

  function composerFrom(node) {
    if (!(node instanceof Element)) return null;
    const ta = node.closest("textarea");
    if (ta) return ta;
    let el = node.closest('[contenteditable=""], [contenteditable="true"], [contenteditable="plaintext-only"]');
    while (el?.parentElement?.isContentEditable) el = el.parentElement;
    return el;
  }

  function findComposer() {
    if (lastComposer?.isConnected) return lastComposer;
    return [...document.querySelectorAll('textarea, [contenteditable="true"]')]
      .find((e) => e.getClientRects().length) || null;
  }

  function writeText(el, text) {
    el.focus();
    if (el.tagName === "TEXTAREA") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      setter.call(el, text);
      el.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    const sel = getSelection();
    const range = document.createRange();
    range.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(range);
    document.execCommand("insertText", false, text);
  }

  function insertAtCaret(el, text) {
    el.focus();
    if (el.tagName === "TEXTAREA") {
      el.setRangeText(text, el.selectionStart, el.selectionEnd, "end");
      el.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      document.execCommand("insertText", false, text);
    }
  }

  function textAfterPaste(el, pasted) {
    if (el.tagName === "TEXTAREA") {
      return el.value.slice(0, el.selectionStart) + pasted + el.value.slice(el.selectionEnd);
    }
    const cur = readText(el);
    const selected = String(getSelection());
    if (selected && norm(selected) === norm(cur)) return pasted;
    return cur.trim() ? cur + "\n" + pasted : pasted;
  }

  const isApproved = (text) =>
    approved && Date.now() < approved.until && norm(text) === norm(approved.text);

  /* ---------- UI (closed Shadow DOM) ---------- */

  let root = null;
  function ui() {
    if (root?.host.isConnected) return root;
    const host = document.createElement("div");
    host.style.cssText = "all:initial;position:fixed;z-index:2147483647;top:0;left:0";
    root = host.attachShadow({ mode: "closed" });
    root.innerHTML = `<style>
      * { box-sizing: border-box; font-family: system-ui, "Segoe UI", sans-serif; }
      .overlay { position: fixed; inset: 0; background: rgba(8,15,30,.55);
        display: flex; align-items: center; justify-content: center; padding: 16px; }
      .card { width: min(520px, 100%); max-height: 85vh; overflow: auto; background: #fff;
        color: #0f172a; border-radius: 16px; padding: 22px; box-shadow: 0 20px 60px rgba(0,0,0,.35);
        border-top: 5px solid var(--c); }
      h2 { margin: 0 0 8px; font-size: 17px; color: var(--c); }
      p { margin: 0 0 14px; font-size: 13.5px; line-height: 1.5; }
      .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
      .chip { background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 999px;
        padding: 4px 10px; font: 600 11.5px ui-monospace, monospace; }
      pre { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px;
        font: 12px/1.5 ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere;
        max-height: 40vh; overflow: auto; margin: 0 0 14px; }
      .row { display: flex; gap: 8px; justify-content: flex-end; }
      button { border: 0; border-radius: 10px; padding: 9px 16px; font-size: 13px;
        font-weight: 600; cursor: pointer; background: #f1f5f9; color: #334155; }
      button.primary { background: var(--c); color: #fff; }
      button:disabled { opacity: .5; cursor: wait; }
      .banner { position: fixed; top: 16px; left: 50%; transform: translateX(-50%);
        width: min(560px, calc(100vw - 32px)); color: #fff; border-radius: 12px; padding: 13px 16px;
        font-size: 13.5px; line-height: 1.45; box-shadow: 0 10px 30px rgba(0,0,0,.3);
        display: flex; gap: 12px; align-items: flex-start; }
      .banner b { display: block; margin-bottom: 2px; }
      .banner button { background: transparent; color: #fff; padding: 0 4px; font-size: 18px;
        margin-left: auto; }
    </style><div id="modal"></div><div id="banner"></div>`;
    document.documentElement.appendChild(host);
    return root;
  }

  function el(tag, props = {}, children = []) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }

  let bannerTimer = 0;
  function banner(title, message, color = "#b91c1c", ms = 8000) {
    const slot = ui().getElementById("banner");
    const close = el("button", { textContent: "×", onclick: () => slot.replaceChildren() });
    const box = el("div", { className: "banner" }, [
      el("div", {}, [el("b", { textContent: title }), el("span", { textContent: message })]),
      close,
    ]);
    box.style.background = color;
    slot.replaceChildren(box);
    clearTimeout(bannerTimer);
    if (ms) bannerTimer = setTimeout(() => slot.replaceChildren(), ms);
  }

  function modal({ color, title, message, types, confirmLabel, preview }) {
    return new Promise((resolve) => {
      const slot = ui().getElementById("modal");
      const done = (v) => { slot.replaceChildren(); resolve(v); };
      const card = el("div", { className: "card" }, [
        el("h2", { textContent: title }),
        el("p", { textContent: message }),
        el("div", { className: "chips" },
          (types || []).map((t) => el("span", { className: "chip", textContent: t }))),
        ...(preview ? [el("pre", { textContent: preview })] : []),
        el("div", { className: "row" }, [
          ...(confirmLabel ? [el("button", { textContent: "Hủy", onclick: () => done(false) })] : []),
          el("button", {
            className: "primary",
            textContent: confirmLabel || "Đóng",
            onclick: (e) => { if (e.isTrusted) done(true); },
          }),
        ]),
      ]);
      card.style.setProperty("--c", color);
      slot.replaceChildren(el("div", { className: "overlay" }, [card]));
    });
  }

  /* ---------- Luồng kiểm tra & gửi ---------- */

  function trigger(composer, button) {
    const target = button?.isConnected ? button : document.querySelector(SEND_SEL);
    if (target) { target.click(); return; }
    composer.dispatchEvent(new KeyboardEvent("keydown", {
      key: "Enter", code: "Enter", keyCode: 13, which: 13,
      bubbles: true, cancelable: true, composed: true,
    }));
  }

  async function approveAndSend(composer, text, button) {
    approved = { text, until: Date.now() + 8000 };
    await new Promise((r) => setTimeout(r, 180)); // chờ editor cập nhật state, bật nút gửi
    if (!isApproved(readText(composer))) {
      approved = null;
      banner("Đã dừng gửi", "Nội dung trong ô chat không khớp với bản đã kiểm duyệt.");
      return false;
    }
    trigger(composer, button);
    return true;
  }

  async function review(composer, text, { fromPaste = false, pasted = "", button = null } = {}) {
    busy = true;
    approved = null;
    const before = readText(composer);
    try {
      const res = await call({ type: "INSPECT", text });
      if (readText(composer) !== before) {
        banner("Nội dung vừa thay đổi", "Hãy bấm gửi lại để VietShield quét bản mới.", "#b45309");
        return;
      }
      switch (res.action) {
        case "ALLOW":
          if (fromPaste) insertAtCaret(composer, pasted);
          else await approveAndSend(composer, text, button);
          break;

        case "BLOCK":
          banner("VietShield đã chặn: vi phạm chính sách bảo mật",
            (res.reason || "Phát hiện API Key hoặc Prompt Injection.") +
            (res.types.length ? ` [${res.types.join(", ")}]` : ""), "#b91c1c", 12000);
          break;

        case "MASK_AND_ALLOW": {
          const yes = await modal({
            color: "#1d4ed8",
            title: "Phát hiện dữ liệu cá nhân",
            message: "Đây là nội dung sẽ được gửi sang " + HOST + ". Hãy kiểm tra lại trước khi gửi.",
            types: res.types,
            preview: res.sanitized,
            confirmLabel: "Ẩn danh & Gửi an toàn",
          });
          if (!yes) return;
          writeText(composer, res.sanitized);
          if (await approveAndSend(composer, res.sanitized, button)) {
            call({ type: "MASK_SENT" }).catch(() => {});
          }
          break;
        }

        case "REROUTE_LOCAL": {
          const yes = await modal({
            color: "#047857",
            title: "Phát hiện mã nguồn nội bộ",
            message: "Nội dung này không được gửi sang " + HOST +
              ". Bạn có thể hỏi mô hình AI chạy nội bộ thay thế.",
            types: res.types,
            confirmLabel: "Hỏi AI nội bộ (Ollama)",
          });
          if (!yes) return;
          banner("Đang hỏi AI nội bộ…", "Có thể mất vài chục giây.", "#047857", 0);
          const { answer } = await call({ type: "LOCAL_CHAT", text });
          ui().getElementById("banner").replaceChildren();
          await modal({ color: "#047857", title: "Trả lời từ AI nội bộ",
            message: "Xử lý qua Gateway, định tuyến về Ollama.", preview: answer });
          break;
        }
      }
    } catch (err) {
      banner("VietShield đã tạm chặn (fail-closed)", err.message);
    } finally {
      busy = false;
    }
  }

  function stop(e) {
    e.preventDefault();
    e.stopImmediatePropagation();
  }

  /* ---------- Bắt sự kiện ---------- */

  window.addEventListener("focusin", (e) => {
    const c = composerFrom(e.target);
    if (c) lastComposer = c;
  }, true);

  window.addEventListener("paste", (e) => {
    if (!enabled) return;
    const files = [...(e.clipboardData?.files || [])];
    if (files.some((f) => BLOCKED_FILE_RE.test(f.name))) {
      stop(e);
      fileBlocked(files);
      return;
    }
    const composer = composerFrom(e.target);
    const pasted = e.clipboardData?.getData("text/plain");
    if (!composer || !pasted?.trim()) return;
    stop(e);
    if (busy) return;
    lastComposer = composer;
    review(composer, textAfterPaste(composer, pasted), { fromPaste: true, pasted });
  }, true);

  window.addEventListener("keydown", (e) => {
    if (!enabled || e.key !== "Enter" || e.shiftKey) return;
    if (e.isComposing || e.keyCode === 229) return; // bộ gõ đang soạn
    const composer = composerFrom(e.target);
    if (!composer) return;
    lastComposer = composer;
    const text = readText(composer);
    if (isApproved(text)) return;
    if (busy) { stop(e); return; }
    if (!text.trim()) return;
    stop(e);
    review(composer, text);
  }, true);

  window.addEventListener("click", (e) => {
    if (!enabled || !(e.target instanceof Element)) return;
    const button = e.target.closest(SEND_SEL) || deepseekButton(e.target);
    if (!button) return;
    const composer = findComposer();
    if (!composer) return;
    const text = readText(composer);
    if (isApproved(text)) return;
    if (busy) { stop(e); return; }
    if (!text.trim()) return;
    stop(e);
    review(composer, text, { button });
  }, true);

  // DeepSeek dùng div[role=button] cho nút gửi: bắt các nút chỉ có icon nằm cạnh ô nhập.
  function deepseekButton(target) {
    if (HOST !== "chat.deepseek.com") return null;
    const b = target.closest('[role="button"], button');
    if (!b || b.textContent.trim() || !b.querySelector("svg") || !lastComposer) return null;
    let box = lastComposer;
    for (let i = 0; i < 4 && box.parentElement; i++) box = box.parentElement;
    return box.contains(b) ? b : null;
  }

  window.addEventListener("submit", (e) => {
    if (!enabled) return;
    const composer = e.target.querySelector?.('textarea, [contenteditable="true"]');
    if (!composer) return;
    const text = readText(composer);
    if (isApproved(text)) return;
    if (busy) { stop(e); return; }
    if (!text.trim()) return;
    stop(e);
    review(composer, text);
  }, true);

  /* ---------- File ---------- */

  function fileBlocked(files) {
    const names = files.filter((f) => BLOCKED_FILE_RE.test(f.name)).map((f) => f.name);
    banner("VietShield đã chặn tải tệp",
      `Loại tệp này không được phép đưa lên AI công cộng: ${names.join(", ")}`, "#b91c1c", 10000);
    call({ type: "COUNT" }).catch(() => {});
  }

  const rejectedInputs = new WeakSet(); // để chặn cả sự kiện change đi sau input
  function onFileInput(e) {
    const t = e.target;
    if (!enabled || !(t instanceof HTMLInputElement) || t.type !== "file") return;
    const files = [...(t.files || [])];
    if (e.type === "change" && !files.length && rejectedInputs.delete(t)) {
      e.stopImmediatePropagation();
      return;
    }
    rejectedInputs.delete(t);
    if (!files.some((f) => BLOCKED_FILE_RE.test(f.name))) return;
    e.stopImmediatePropagation();
    t.value = "";
    if (e.type === "input") rejectedInputs.add(t);
    fileBlocked(files);
  }
  window.addEventListener("input", onFileInput, true);
  window.addEventListener("change", onFileInput, true);

  window.addEventListener("drop", (e) => {
    if (!enabled) return;
    const files = [...(e.dataTransfer?.files || [])];
    if (files.some((f) => BLOCKED_FILE_RE.test(f.name))) {
      stop(e);
      fileBlocked(files);
      return;
    }
    const composer = composerFrom(e.target);
    if (composer && e.dataTransfer?.getData("text/plain")?.trim()) {
      stop(e);
      banner("VietShield đã chặn kéo-thả văn bản", "Hãy dùng Ctrl+V để nội dung được quét.", "#b45309");
    }
  }, true);

  /* ---------- Unmask câu trả lời ---------- */

  const known = new Map();   // token -> giá trị gốc, chỉ nằm trong RAM của tab
  const retryAt = new Map(); // token tra không ra -> thời điểm được thử lại
  let scanTimer = 0;
  let scanning = false;

  function tokenNodes() {
    const out = [];
    if (!document.body) return out;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      TOKEN_RE.lastIndex = 0;
      if (!TOKEN_RE.test(n.data)) continue;
      // Không bao giờ điền dữ liệu thật vào ô nhập.
      if (n.parentElement?.closest('textarea, script, style, [contenteditable]:not([contenteditable="false"])')) continue;
      out.push(n);
    }
    return out;
  }

  async function scan() {
    if (!enabled || scanning) return schedule();
    scanning = true;
    try {
      const nodes = tokenNodes();
      const need = new Set();
      const now = Date.now();
      for (const n of nodes) {
        for (const t of n.data.match(TOKEN_RE) || []) {
          if (!known.has(t) && !(retryAt.get(t) > now)) need.add(t);
        }
      }
      if (need.size) {
        const { values } = await call({ type: "UNMASK", tokens: [...need] });
        for (const t of need) {
          if (values[t]) known.set(t, values[t]);
          else retryAt.set(t, now + 15000);
        }
      }
      for (const n of nodes) {
        if (!n.isConnected) continue;
        const next = n.data.replace(TOKEN_RE, (t) => known.get(t) ?? t);
        if (next !== n.data) {
          n.data = next;
          n.parentElement?.classList.add("vietshield-unmasked");
        }
      }
    } catch {
      // Unmask lỗi thì giữ nguyên token trên màn hình.
    } finally {
      scanning = false;
    }
  }

  function schedule() {
    if (scanTimer) return; // throttle: vẫn chạy đều khi AI đang stream
    scanTimer = setTimeout(() => { scanTimer = 0; scan(); }, 500);
  }

  new MutationObserver(schedule).observe(document, {
    childList: true, subtree: true, characterData: true,
  });
})();

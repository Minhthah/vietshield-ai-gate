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
  let busy = false;
  let approved = null;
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

  let root = null;
  function ui() {
    if (root?.host.isConnected) return root;
    const host = document.createElement("div");
    host.style.cssText = "all:initial;position:fixed;z-index:2147483647;top:0;left:0";
    root = host.attachShadow({ mode: "closed" });
    root.innerHTML = `<style>
      * { box-sizing: border-box; font-family: system-ui, "Segoe UI", sans-serif; }
      .overlay { position: fixed; inset: 0; background: rgba(3, 8, 18, 0.72); backdrop-filter: blur(4px);
        display: flex; align-items: center; justify-content: center; padding: 16px; }
      .card { width: min(680px, 100%); max-height: 88vh; overflow: auto; background: #0a1426;
        color: #e2e8f0; border-radius: 16px; padding: 18px 20px;
        border: 1px solid rgba(56, 189, 248, 0.42);
        box-shadow: 0 24px 64px rgba(0,0,0,.65), inset 0 1px 0 rgba(148, 197, 255, 0.12); }
      .head { display: flex; align-items: center; justify-content: space-between; gap: 10px;
        padding-bottom: 10px; border-bottom: 1px solid rgba(56, 97, 148, 0.35); }
      .title { font-size: 13.5px; font-weight: 700; letter-spacing: .04em; color: #7dd3fc; }
      .ttl { padding: 3px 8px; border-radius: 6px; font: 700 10.5px ui-monospace, monospace;
        background: rgba(245, 158, 11, 0.15); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.45); }
      .meta { margin: 8px 0 12px; font: 600 11.5px ui-monospace, monospace; color: #fbbf24; }
      .diff { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
      @media (max-width: 600px) { .diff { grid-template-columns: 1fr; } }
      .pane { background: #050b16; border: 1px solid rgba(56, 97, 148, 0.35); border-radius: 10px; padding: 10px; }
      .pane.safe { border-color: rgba(16, 185, 129, 0.35); }
      .mb12 { margin-bottom: 12px; }
      .pane-title { font-size: 10.5px; font-weight: 700; color: #94a3b8; margin-bottom: 6px; }
      .pane.safe .pane-title { color: #6ee7b7; }
      .pane-body { font: 11.5px/1.55 ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere;
        max-height: 26vh; overflow: auto; color: #e2e8f0; }
      .pane.safe .pane-body { color: #a7f3d0; }
      mark { border-radius: 4px; padding: 0 3px; font-weight: 700; }
      mark.m-sec { background: rgba(239,68,68,.28); color: #fecaca; border: 1px solid rgba(239,68,68,.55); }
      mark.m-id { background: rgba(6,182,212,.25); color: #cffafe; border: 1px solid rgba(6,182,212,.5); }
      mark.m-pii { background: rgba(56,189,248,.22); color: #e0f2fe; border: 1px solid rgba(56,189,248,.48); }
      .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
      .chip { border-radius: 6px; padding: 3px 8px; font: 600 10.5px ui-monospace, monospace;
        border: 1px solid rgba(56,189,248,.4); background: rgba(56,189,248,.14); color: #bae6fd; }
      .chip.sec { border-color: rgba(239,68,68,.5); background: rgba(239,68,68,.18); color: #fecaca; }
      .chip.id { border-color: rgba(6,182,212,.48); background: rgba(6,182,212,.15); color: #a5f3fc; }
      .msg { font-size: 12.5px; line-height: 1.5; color: #cbd5e1; margin: 0 0 12px; }
      .actions { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
      button { border: 1px solid transparent; border-radius: 10px; padding: 9px 10px; font-size: 11.5px;
        font-weight: 700; cursor: pointer; transition: .15s; text-align: center; }
      button.mask { background: #059669; border-color: #34d399; color: #fff; }
      button.local { background: #d97706; border-color: #fbbf24; color: #fff; }
      button.block { background: #dc2626; border-color: #f87171; color: #fff; }
      button.ghost { background: #1e293b; border-color: #334155; color: #cbd5e1; }
      button:disabled { opacity: .35; cursor: not-allowed; }
      .banner { position: fixed; top: 16px; left: 50%; transform: translateX(-50%);
        width: min(580px, calc(100vw - 32px)); color: #fff; border-radius: 12px; padding: 13px 16px;
        font-size: 13px; line-height: 1.45; box-shadow: 0 12px 32px rgba(0,0,0,.45);
        border: 1px solid rgba(255,255,255,.22); display: flex; gap: 12px; align-items: flex-start; }
      .banner b { display: block; margin-bottom: 2px; }
      .banner button { background: transparent; color: #fff; padding: 0 4px; font-size: 18px;
        margin-left: auto; border: 0; }
    </style><div id="modal"></div><div id="banner"></div>`;
    document.documentElement.appendChild(host);
    return root;
  }

  function el(tag, props = {}, children = []) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }

  function renderHighlighted(text, entities) {
    const wrap = el("div", { className: "pane-body" });
    const chars = Array.from(text || "");
    const spans = (entities || [])
      .filter((e) => typeof e.start === "number" && typeof e.end === "number" && e.end > e.start)
      .sort((a, b) => a.start - b.start);
    let cursor = 0;
    for (const sp of spans) {
      const s = Math.max(cursor, sp.start);
      const e = Math.min(chars.length, sp.end);
      if (s > cursor) wrap.append(document.createTextNode(chars.slice(cursor, s).join("")));
      const cls =
        sp.type === "SECRET_KEY" || sp.type === "PROMPT_INJECTION"
          ? "m-sec"
          : sp.type === "VN_CCCD" || sp.type === "VN_PHONE" || sp.type === "BANK_CARD"
          ? "m-id"
          : "m-pii";
      wrap.append(el("mark", { className: cls, textContent: chars.slice(s, e).join("") }));
      cursor = e;
    }
    if (cursor < chars.length) wrap.append(document.createTextNode(chars.slice(cursor).join("")));
    return wrap;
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

  function xrayModal({ action, rawText, sanitizedText, entities, reason, riskScore, latencyMs, ttlSec = 600 }) {
    return new Promise((resolve) => {
      const slot = ui().getElementById("modal");
      let remain = ttlSec;
      const ttlBadge = el("span", { className: "ttl", textContent: "AES-256-GCM • TTL 10:00" });
      const tick = setInterval(() => {
        remain = Math.max(0, remain - 1);
        const mm = String(Math.floor(remain / 60)).padStart(2, "0");
        const ss = String(remain % 60).padStart(2, "0");
        ttlBadge.textContent = `AES-256-GCM • TTL ${mm}:${ss}`;
      }, 1000);

      const done = (choice) => {
        clearInterval(tick);
        slot.replaceChildren();
        resolve(choice);
      };

      const chips = (entities || []).map((e) => {
        const isSec = e.type === "SECRET_KEY" || e.type === "PROMPT_INJECTION";
        const isId = e.type === "VN_CCCD" || e.type === "VN_PHONE" || e.type === "BANK_CARD";
        const cls = isSec ? "chip sec" : isId ? "chip id" : "chip";
        const suffix = isSec ? " - Chặn" : "";
        return el("span", { className: cls, textContent: `${e.type} [${e.tier || "DLP"}${suffix}]` });
      });

      const isMask = action === "MASK_AND_ALLOW";
      const isLocal = action === "REROUTE_LOCAL";
      const isBlock = action === "BLOCK";

      const diffNodes = sanitizedText !== undefined
        ? [el("div", { className: "diff" }, [
            el("div", { className: "pane" }, [
              el("div", { className: "pane-title", textContent: "Văn bản gốc (Chỉ xử lý cục bộ)" }),
              renderHighlighted(rawText, entities),
            ]),
            el("div", { className: "pane safe" }, [
              el("div", { className: "pane-title", textContent: isBlock ? "Bản xem trước đã cách ly" : "Văn bản ẩn danh (Gửi lên AI)" }),
              el("div", { className: "pane-body", textContent: sanitizedText || "[ĐÃ CHẶN - KHÔNG GỬI]" }),
            ]),
          ])]
        : [];

      const card = el("div", { className: "card" }, [
        el("div", { className: "head" }, [
          el("span", { className: "title", textContent: "🛡 X-RAY INTERCEPT • PHÁT HIỆN DỮ LIỆU NHẠY CẢM" }),
          ttlBadge,
        ]),
        el("div", {
          className: "meta",
          textContent: `Luật 91/2025/QH15 • Risk: ${riskScore || 0} • ${(Number(latencyMs) || 0).toFixed(1)} ms`,
        }),
        ...(reason ? [el("p", { className: "msg", textContent: reason })] : []),
        ...diffNodes,
        el("div", { className: "chips" }, chips),
        el("div", { className: "actions" }, [
          el("button", {
            className: "mask",
            disabled: !isMask,
            textContent: "Ẩn danh & Gửi an toàn",
            title: isMask ? "Thay dữ liệu cá nhân bằng token và gửi" : "Chính sách không cho phép gửi Cloud AI",
            onclick: (e) => { if (e.isTrusted && isMask) done("mask"); },
          }),
          el("button", {
            className: "local",
            disabled: !isLocal,
            textContent: "Chuyển AI nội bộ (Ollama)",
            title: isLocal ? "Điều hướng về mô hình Ollama nội địa" : "Chỉ kích hoạt khi phát hiện mã nguồn nội bộ",
            onclick: (e) => { if (e.isTrusted && isLocal) done("local"); },
          }),
          el("button", {
            className: isBlock ? "block" : "ghost",
            textContent: isBlock ? "Đã chặn hoàn toàn (Đóng)" : "Hủy & Chặn gửi",
            onclick: (e) => { if (e.isTrusted) done("cancel"); },
          }),
        ]),
      ]);
      slot.replaceChildren(el("div", { className: "overlay" }, [card]));
    });
  }

  function localAnswerModal(answer) {
    return new Promise((resolve) => {
      const slot = ui().getElementById("modal");
      const done = () => { slot.replaceChildren(); resolve(true); };
      const card = el("div", { className: "card" }, [
        el("div", { className: "head" }, [
          el("span", { className: "title", textContent: "✓ TRẢ LỜI TỪ AI NỘI BỘ (OLLAMA VN)" }),
          el("span", { className: "ttl", textContent: "SOVEREIGN LOCAL" }),
        ]),
        el("p", { className: "msg", textContent: "Xử lý an toàn qua Gateway, dữ liệu không rời hạ tầng nội địa." }),
        el("div", { className: "pane safe mb12" }, [
          el("div", { className: "pane-body", textContent: answer }),
        ]),
        el("button", { className: "mask", textContent: "Đóng", onclick: done }),
      ]);
      slot.replaceChildren(el("div", { className: "overlay" }, [card]));
    });
  }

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
    await new Promise((r) => setTimeout(r, 180));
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
          await xrayModal({
            action: "BLOCK",
            rawText: text,
            sanitizedText: res.sanitized || "[ĐÃ CHẶN THEO CHÍNH SÁCH BẢO MẬT]",
            entities: res.entities,
            reason: res.reason || "Phát hiện API Key hoặc Prompt Injection (HTTP 403).",
            riskScore: res.riskScore,
            latencyMs: res.latencyMs,
          });
          break;

        case "MASK_AND_ALLOW": {
          const choice = await xrayModal({
            action: "MASK_AND_ALLOW",
            rawText: text,
            sanitizedText: res.sanitized,
            entities: res.entities,
            reason: res.reason || `Dữ liệu cá nhân sẽ được ẩn danh trước khi gửi tới ${HOST}.`,
            riskScore: res.riskScore,
            latencyMs: res.latencyMs,
          });
          if (choice !== "mask") return;
          writeText(composer, res.sanitized);
          if (await approveAndSend(composer, res.sanitized, button)) {
            call({ type: "MASK_SENT" }).catch(() => {});
          }
          break;
        }

        case "REROUTE_LOCAL": {
          const choice = await xrayModal({
            action: "REROUTE_LOCAL",
            rawText: text,
            sanitizedText: "→ Điều hướng sang mô hình nội địa Ollama (qwen2.5-coder:7b)",
            entities: res.entities,
            reason: res.reason || `Không gửi mã nguồn nội bộ sang ${HOST}.`,
            riskScore: res.riskScore,
            latencyMs: res.latencyMs,
          });
          if (choice !== "local") return;
          banner("Đang hỏi AI nội bộ…", "Có thể mất vài chục giây.", "#047857", 0);
          const { answer } = await call({ type: "LOCAL_CHAT", text });
          ui().getElementById("banner").replaceChildren();
          await localAnswerModal(answer);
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
    if (e.isComposing || e.keyCode === 229) return;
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

  function fileBlocked(files) {
    const names = files.filter((f) => BLOCKED_FILE_RE.test(f.name)).map((f) => f.name);
    banner("VietShield đã chặn tải tệp",
      `Loại tệp này không được phép đưa lên AI công cộng: ${names.join(", ")}`, "#b91c1c", 10000);
    call({ type: "COUNT" }).catch(() => {});
  }

  const rejectedInputs = new WeakSet();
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

  const known = new Map();
  const retryAt = new Map();
  let scanTimer = 0;
  let scanning = false;

  function tokenNodes() {
    const out = [];
    if (!document.body) return out;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      TOKEN_RE.lastIndex = 0;
      if (!TOKEN_RE.test(n.data)) continue;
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
    } catch {} finally {
      scanning = false;
    }
  }

  function schedule() {
    if (scanTimer) return;
    scanTimer = setTimeout(() => { scanTimer = 0; scan(); }, 500);
  }

  new MutationObserver(schedule).observe(document, {
    childList: true, subtree: true, characterData: true,
  });
})();

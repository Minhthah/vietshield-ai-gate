const GATEWAY = "http://localhost:8000";
const LOCAL_MODEL = "qwen2.5-coder:7b";
const ACTIONS = new Set(["ALLOW", "MASK_AND_ALLOW", "REROUTE_LOCAL", "BLOCK"]);
const TOKEN_RE =
  /\[(PERSON|VN_ID|PHONE|BANK_CARD|BANK|ORG|TAX_ID|MEDICAL|ADDRESS|FINANCIAL|EMAIL|DOB)_(\d+)\]/g;
const STRIDE = 1000;
const MAX_STORED_REQUESTS = 500;

const DEFAULTS = {
  enabled: true,
  user_id: "nv_ketoan_04",
  department: "Finance",
};

chrome.runtime.onInstalled.addListener(async () => {
  const current = await chrome.storage.local.get(Object.keys(DEFAULTS));
  await chrome.storage.local.set({ ...DEFAULTS, ...current });
});

let queue = Promise.resolve();
function serial(fn) {
  const run = queue.then(fn, fn);
  queue = run.catch(() => {});
  return run;
}

async function post(path, body, timeoutMs) {
  const keepAlive = setInterval(() => chrome.runtime.getPlatformInfo(), 20000);
  try {
    const res = await fetch(GATEWAY + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    let data = null;
    try { data = await res.json(); } catch {}
    return { status: res.status, ok: res.ok, data };
  } finally {
    clearInterval(keepAlive);
  }
}

function bump(key) {
  return serial(async () => {
    const data = await chrome.storage.session.get(key);
    await chrome.storage.session.set({ [key]: (data[key] || 0) + 1 });
  });
}

function registerRequest(requestId, host) {
  return serial(async () => {
    const { seq = 0, requests = {} } = await chrome.storage.local.get(["seq", "requests"]);
    const next = seq + 1;
    requests[next] = { requestId, host };
    delete requests[next - MAX_STORED_REQUESTS];
    await chrome.storage.local.set({ seq: next, requests });
    return next;
  });
}

async function inspect(text, host) {
  const cfg = { ...DEFAULTS, ...(await chrome.storage.local.get(Object.keys(DEFAULTS))) };
  const requestId = "req_" + crypto.randomUUID();
  const { status, ok, data } = await post("/v1/inspect", {
    request_id: requestId,
    user_id: cfg.user_id,
    department: cfg.department,
    target_ai: host,
    prompt_text: text,
    mode: "reversible_mask",
  }, 15000);

  if (!ok && !(status === 403 && data?.action === "BLOCK")) {
    throw new Error(`Gateway trả về HTTP ${status}`);
  }
  if (!ACTIONS.has(data?.action)) throw new Error("Phản hồi của Gateway sai API contract");

  const entities = (data.detected_entities || []).map((e) => ({
    type: String(e.type || ""),
    tier: String(e.tier || ""),
    token: String(e.token || ""),
    start: typeof e.start === "number" ? e.start : null,
    end: typeof e.end === "number" ? e.end : null,
  }));
  const types = [...new Set(entities.map((e) => e.type).filter(Boolean))];
  const out = {
    action: data.action,
    types,
    entities,
    reason: String(data.reason || ""),
    riskScore: Number(data.risk_score) || 0,
    latencyMs: Number(data.latency_ms) || 0,
    complianceTags: Array.isArray(data.compliance_tags) ? data.compliance_tags.map(String) : [],
  };

  if (data.action === "MASK_AND_ALLOW") {
    if (typeof data.sanitized_text !== "string" || !data.sanitized_text.trim()) {
      throw new Error("Gateway không trả về sanitized_text");
    }
    const seq = await registerRequest(data.request_id || requestId, host);
    out.sanitized = data.sanitized_text.replace(TOKEN_RE, (m, type, k) => {
      if (Number(k) >= STRIDE) return m;
      return `[${type}_${seq * STRIDE + Number(k)}]`;
    });
  }
  if (data.action === "BLOCK") {
    out.sanitized = typeof data.sanitized_text === "string" ? data.sanitized_text : "";
    await bump("prevented");
    await bump("blocked");
  }
  if (data.action === "REROUTE_LOCAL") {
    await bump("prevented");
    await bump("rerouted");
  }
  return out;
}

async function unmask(tokens, host) {
  const { requests = {} } = await chrome.storage.local.get("requests");
  const values = {};
  await Promise.all(tokens.slice(0, 100).map(async (token) => {
    const m = /^\[([A-Z_]+)_(\d+)\]$/.exec(token);
    if (!m) return;
    const n = Number(m[2]);
    const entry = requests[Math.floor(n / STRIDE)];
    if (!entry || entry.host !== host) return;
    const original = `[${m[1]}_${n % STRIDE}]`;
    try {
      const { ok, data } = await post("/v1/unmask", {
        request_id: entry.requestId,
        response_text: original,
      }, 8000);
      const value = data?.unmasked_text;
      if (ok && typeof value === "string" && value && value !== original) values[token] = value;
    } catch {}
  }));
  return { values };
}

async function localChat(text) {
  const { ok, status, data } = await post("/v1/chat/completions", {
    model: LOCAL_MODEL,
    messages: [{ role: "user", content: text }],
    stream: false,
  }, 180000);
  if (!ok) throw new Error(`AI nội bộ trả về HTTP ${status}`);
  const answer = data?.choices?.[0]?.message?.content;
  if (typeof answer !== "string") throw new Error("AI nội bộ trả về sai định dạng");
  if (answer.startsWith("Mô phỏng offline:")) {
    throw new Error("Gateway không kết nối được Ollama. Kiểm tra Ollama và OLLAMA_URL.");
  }
  return { answer };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) return;
  let host = "";
  try { host = new URL(sender.url).hostname; } catch {}

  let task;
  switch (msg?.type) {
    case "INSPECT": task = inspect(String(msg.text), host); break;
    case "UNMASK": task = unmask(Array.isArray(msg.tokens) ? msg.tokens : [], host); break;
    case "LOCAL_CHAT": task = localChat(String(msg.text)); break;
    case "COUNT": task = Promise.all([bump("prevented"), bump("blocked")]).then(() => ({})); break;
    case "MASK_SENT": task = Promise.all([bump("prevented"), bump("masked")]).then(() => ({})); break;
    default: return;
  }
  task.then(
    (result) => sendResponse({ ok: true, ...result }),
    (err) => sendResponse({ ok: false, error: String(err?.message || err) }),
  );
  return true;
});

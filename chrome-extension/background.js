// Bot buyruqlarini chrome.debugger orqali FAQAT o'zi ochgan tabda bajaradi.
let tabId = null;

async function ensureOffscreen() {
  try {
    if (await chrome.offscreen.hasDocument()) return;
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["WORKERS"],
      justification: "Bilet bot bilan ulanishni ushlab turish",
    });
  } catch (e) {
    // bir vaqtda ikki marta chaqirilsa xato beradi — e'tiborsiz
  }
}

chrome.runtime.onInstalled.addListener(ensureOffscreen);
chrome.runtime.onStartup.addListener(ensureOffscreen);
chrome.alarms.create("keepalive", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener(ensureOffscreen);
ensureOffscreen();

function emit(payload) {
  chrome.runtime.sendMessage({ type: "event", payload }).catch(() => {});
}

async function detach() {
  if (tabId === null) return;
  const id = tabId;
  tabId = null;
  try { await chrome.debugger.detach({ tabId: id }); } catch (e) {}
}

async function handle(method, params) {
  switch (method) {
    case "attachToTab": {
      await detach();
      const win = await chrome.windows.getLastFocused().catch(() => null);
      const tab = await chrome.tabs.create({ url: "about:blank", active: true, ...(win ? { windowId: win.id } : {}) });
      await chrome.debugger.attach({ tabId: tab.id }, "1.3");
      tabId = tab.id;
      const { targetInfo } = await chrome.debugger.sendCommand({ tabId }, "Target.getTargetInfo");
      return { targetInfo };
    }
    case "forwardCDPCommand": {
      if (tabId === null) throw new Error("Tab ulangan emas");
      const debuggee = { tabId };
      if (params.sessionId) debuggee.sessionId = params.sessionId;
      return (await chrome.debugger.sendCommand(debuggee, params.method, params.params || {})) || {};
    }
    case "closeTab": {
      // Tabni yopamiz: onDetach o'zi ishlaydi va bot sahifa yopilganini biladi
      if (tabId !== null) await chrome.tabs.remove(tabId).catch(() => {});
      return {};
    }
    default:
      throw new Error("Noma'lum buyruq: " + method);
  }
}

chrome.runtime.onMessage.addListener((m, _sender, sendResponse) => {
  if (m.type === "cmd") {
    const { id, method, params } = m.msg;
    handle(method, params || {}).then(
      (result) => sendResponse({ id, result }),
      (e) => sendResponse({ id, error: String((e && e.message) || e) }),
    );
    return true; // javob asinxron
  }
  if (m.type === "relayClosed") detach();
});

chrome.debugger.onEvent.addListener((source, method, params) => {
  if (source.tabId !== tabId) return;
  emit({ method: "forwardCDPEvent", params: { sessionId: source.sessionId, method, params } });
});

chrome.debugger.onDetach.addListener((source, reason) => {
  if (source.tabId !== tabId) return;
  tabId = null;
  emit({ method: "detached", params: { reason } });
});

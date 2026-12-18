// Doimiy yashaydigan sahifa: bot (ws://127.0.0.1:9333) bilan ulanishni ushlab turadi.
// Service worker 30 s jimlikdan keyin uxlab qoladi, offscreen hujjat esa yo'q.
const RELAY_URL = "ws://127.0.0.1:9333/extension";
let ws = null;

function connect() {
  ws = new WebSocket(RELAY_URL);
  ws.onmessage = async (ev) => {
    const msg = JSON.parse(ev.data);
    let reply;
    try {
      reply = await chrome.runtime.sendMessage({ type: "cmd", msg });
    } catch (e) {
      reply = { id: msg.id, error: String((e && e.message) || e) };
    }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(reply));
  };
  ws.onclose = () => {
    ws = null;
    chrome.runtime.sendMessage({ type: "relayClosed" }).catch(() => {});
    setTimeout(connect, 1000); // bot ishga tushishini kutamiz
  };
  ws.onerror = () => {};
}

chrome.runtime.onMessage.addListener((m) => {
  if (m.type === "event" && ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m.payload));
});

connect();

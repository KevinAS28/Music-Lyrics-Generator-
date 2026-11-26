const SERVER_URL = "http://127.0.0.1:8765";

const statusPill = document.getElementById("statusPill");
const trackName = document.getElementById("trackName");
const trackSub = document.getElementById("trackSub");
const genCurrentBtn = document.getElementById("genCurrentBtn");
const openUiBtn = document.getElementById("openUiBtn");
const hint = document.getElementById("hint");

let detectedVideoId = null;

async function checkServer() {
  try {
    const resp = await fetch(`${SERVER_URL}/api/health`, { cache: "no-store" });
    if (!resp.ok) throw new Error("not ok");
    const data = await resp.json();
    statusPill.className = "pill ok";
    statusPill.innerHTML = `<span class="dot"></span>Online`;
    if (data.cached_models && data.cached_models.length > 0) {
      hint.textContent = `Ready · Cached local models: ${data.cached_models.join(", ")}`;
    }
  } catch {
    statusPill.className = "pill err";
    statusPill.innerHTML = `<span class="dot"></span>Offline`;
    hint.textContent = "Background service offline. Run scripts/install-service.sh or `uv run lyrics-gen serve`.";
  }
}

async function detectTrack() {
  // Check active tab first; fall back to any open YouTube Music tab
  const [activeTab] = await chrome.tabs.query({ active: true, currentWindow: true });
  let ytmTab = activeTab && activeTab.url && activeTab.url.includes("music.youtube.com") ? activeTab : null;
  if (!ytmTab) {
    const tabs = await chrome.tabs.query({ url: "*://music.youtube.com/*" });
    ytmTab = tabs[0] || null;
  }
  if (!ytmTab) return;

  try {
    const res = await chrome.tabs.sendMessage(ytmTab.id, { type: "BLG_GET_TRACK" });
    if (res && res.videoId) {
      detectedVideoId = res.videoId;
      trackName.textContent = res.title || `Track (${res.videoId})`;
      trackSub.textContent = res.byline || `music.youtube.com/watch?v=${res.videoId}`;
      genCurrentBtn.disabled = false;
      return;
    }
  } catch {
    // Fallback: parse directly from tab URL if content script wasn't injected yet
    const m = (ytmTab.url || "").match(/[?&]v=([A-Za-z0-9_-]{11})/);
    if (m) {
      detectedVideoId = m[1];
      trackName.textContent = (ytmTab.title || "").replace(/\s*-\s*YouTube Music$/, "") || m[1];
      trackSub.textContent = `music.youtube.com/watch?v=${m[1]}`;
      genCurrentBtn.disabled = false;
    }
  }
}

genCurrentBtn.addEventListener("click", () => {
  if (!detectedVideoId) return;
  const target = `${SERVER_URL}/?url=${encodeURIComponent(
    `https://music.youtube.com/watch?v=${detectedVideoId}`
  )}&autostart=1`;
  chrome.tabs.create({ url: target });
  window.close();
});

openUiBtn.addEventListener("click", () => {
  chrome.tabs.create({ url: SERVER_URL });
  window.close();
});

checkServer();
detectTrack();

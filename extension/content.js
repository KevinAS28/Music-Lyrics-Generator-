(() => {
  const SERVER_URL = "http://127.0.0.1:8765";

  function extractVideoId() {
    // 1. Check current URL query parameter (?v=...)
    const urlId = new URLSearchParams(window.location.search).get("v");
    if (urlId && /^[A-Za-z0-9_-]{11}$/.test(urlId)) return urlId;

    // 2. Check YouTube player title link or video thumbnail URL in player bar
    const titleLink = document.querySelector("a.ytp-title-link[href*='v=']");
    if (titleLink) {
      const m = titleLink.href.match(/[?&]v=([A-Za-z0-9_-]{11})/);
      if (m) return m[1];
    }

    // 3. Check player bar thumbnail image (i.ytimg.com/vi/<id>/...)
    const thumb = document.querySelector("ytmusic-player-bar img.image");
    if (thumb && thumb.src) {
      const m = thumb.src.match(/\/vi\/([A-Za-z0-9_-]{11})\//);
      if (m) return m[1];
    }

    // 4. Check share/watch links inside the player bar or queue selected item
    const activeItem = document.querySelector(
      "ytmusic-player-queue-item[selected] a[href*='watch?v='], ytmusic-player-bar a[href*='watch?v=']"
    );
    if (activeItem) {
      const m = activeItem.href.match(/[?&]v=([A-Za-z0-9_-]{11})/);
      if (m) return m[1];
    }

    return null;
  }

  function getTrackTitle() {
    const title = document.querySelector("ytmusic-player-bar .title")?.textContent?.trim() || "";
    const byline = document.querySelector("ytmusic-player-bar .byline")?.textContent?.trim() || "";
    return { title, byline };
  }

  function openGenerator() {
    const videoId = extractVideoId();
    const target = videoId
      ? `${SERVER_URL}/?url=${encodeURIComponent(`https://music.youtube.com/watch?v=${videoId}`)}&autostart=1`
      : SERVER_URL;
    window.open(target, "better-lyrics-generator");
  }

  function ensurePlayerBarButton() {
    if (document.getElementById("blg-player-bar-btn")) return;
    const rightControls = document.querySelector("ytmusic-player-bar .right-controls-buttons");
    if (!rightControls) return;

    const btn = document.createElement("button");
    btn.id = "blg-player-bar-btn";
    btn.type = "button";
    btn.className = "blg-bar-btn";
    btn.title = "Generate synced LRC lyrics for the current track";
    btn.textContent = "✨ Gen Lyrics";
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openGenerator();
    });
    rightControls.prepend(btn);
  }

  function ensureNoLyricsButton() {
    const noLyricsContainer = document.querySelector(
      "#blyrics-wrapper .blyrics-no-lyrics-button-container, #blyrics-wrapper .blyrics-container[data-no-lyrics='true']"
    );
    if (!noLyricsContainer) return;
    if (noLyricsContainer.querySelector("#blg-nolyrics-btn")) return;

    const btn = document.createElement("button");
    btn.id = "blg-nolyrics-btn";
    btn.type = "button";
    btn.className = "blg-nolyrics-btn";
    btn.textContent = "✨ Generate Synced Lyrics (Local AI)";
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openGenerator();
    });
    noLyricsContainer.appendChild(btn);
  }

  // Respond to popup queries for the currently playing track
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg && msg.type === "BLG_GET_TRACK") {
      sendResponse({
        videoId: extractVideoId(),
        ...getTrackTitle(),
      });
    }
  });

  const observer = new MutationObserver(() => {
    ensurePlayerBarButton();
    ensureNoLyricsButton();
  });

  observer.observe(document.documentElement, { childList: true, subtree: true });
  ensurePlayerBarButton();
  ensureNoLyricsButton();
})();

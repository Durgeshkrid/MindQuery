let assistantWindowId = null;

chrome.action.onClicked.addListener(async () => {
  if (assistantWindowId !== null) {
    try {
      const existing = await chrome.windows.get(assistantWindowId);
      if (existing && existing.id !== undefined) {
        await chrome.windows.update(assistantWindowId, { focused: true });
        return;
      }
    } catch {
      assistantWindowId = null;
    }
  }

  const created = await chrome.windows.create({
    url: chrome.runtime.getURL("popup.html"),
    type: "popup",
    width: 800,
    height: 680,
    focused: true
  });
  assistantWindowId = created.id ?? null;
});

chrome.windows.onRemoved.addListener((windowId) => {
  if (windowId === assistantWindowId) assistantWindowId = null;
});

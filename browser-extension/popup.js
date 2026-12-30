const serviceUrl = localStorage.getItem('querymind_url') || 'http://localhost:3000';
const frame = document.getElementById('assistant');

try {
  const base = new URL(serviceUrl);
  if (!['http:', 'https:'].includes(base.protocol)) throw new Error('Invalid URL');
  frame.src = new URL('assistant?embed=1', base.href.replace(/\/?$/, '/')).href;
} catch {
  frame.hidden = true;
  document.getElementById('error').hidden = false;
}

document.getElementById('settings').addEventListener('click', () => {
  const browserApi = globalThis.browser || globalThis.chrome;
  browserApi.runtime.openOptionsPage();
});

document.getElementById('close').addEventListener('click', () => {
  const browserApi = globalThis.browser || globalThis.chrome;
  browserApi.windows.getCurrent((currentWindow) => {
    if (currentWindow?.id !== undefined) browserApi.windows.remove(currentWindow.id);
  });
});

const BRIDGE = 'http://127.0.0.1:17831';

async function sendUrl(url) {
  if (!url) return { ok: false, error: 'no url' };
  try {
    const reply = await fetch(BRIDGE + '/add', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    return await reply.json();
  } catch (err) {
    try {
      await chrome.tabs.create({ url: 'ultra-downloader://add?url=' + encodeURIComponent(url) });
    } catch (_) {}
    return { ok: false, error: String(err) };
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: 'ultra-download',
    title: 'تحميل بـ Ultra Downloader',
    contexts: ['page', 'link', 'video']
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const url = info.linkUrl || info.srcUrl || info.pageUrl || (tab && tab.url) || '';
  sendUrl(url);
});

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === 'send') {
    sendUrl(msg.url).then(reply);
    return true;
  }
  if (msg && msg.type === 'ping') {
    fetch(BRIDGE + '/ping').then(r => r.json()).then(reply).catch(() => reply({ ok: false }));
    return true;
  }
});

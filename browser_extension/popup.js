async function currentUrl() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return (tabs[0] && tabs[0].url) || '';
}

document.addEventListener('DOMContentLoaded', async () => {
  const url = await currentUrl();
  document.getElementById('url').textContent = url || 'لا يوجد رابط';
  chrome.runtime.sendMessage({ type: 'ping' }, (reply) => {
    document.getElementById('status').textContent = reply && reply.ok
      ? 'التطبيق متصل'
      : 'افتح Ultra Downloader أولًا';
  });
  document.getElementById('send').onclick = () => {
    chrome.runtime.sendMessage({ type: 'send', url }, (reply) => {
      document.getElementById('status').textContent = reply && reply.ok
        ? 'اتبعت الرابط للتطبيق'
        : 'تعذّر الإرسال. تأكد أن البرنامج مفتوح.';
    });
  };
});

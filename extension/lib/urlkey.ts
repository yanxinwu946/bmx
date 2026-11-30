// 与 bmx.py 的 url_key 保持同一套规则：host 小写去 www、去尾斜杠、剥跟踪参数、忽略端口。
const TRACKING = new Set(['spm', 'vd_source', 'gclid', 'fbclid']);

export function urlKey(raw: string): string {
  const u = (raw || '').trim();
  if (!u) return '';
  try {
    const parsed = new URL(u);
    let host = parsed.hostname.toLowerCase();
    if (host.startsWith('www.')) host = host.slice(4);
    const path = parsed.pathname.replace(/\/+$/, '');
    const kept: [string, string][] = [];
    for (const [k, v] of parsed.searchParams.entries()) {
      const lk = k.toLowerCase();
      if (lk.startsWith('utm_') || TRACKING.has(lk)) continue;
      kept.push([k, v]);
    }
    const query = new URLSearchParams(kept).toString();
    return host + path + (query ? '?' + query : '');
  } catch {
    return u.toLowerCase();
  }
}

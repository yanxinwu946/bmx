import { browser } from 'wxt/browser';

/** 把用户随手填的地址规范成不带尾斜杠的绝对地址；填不出 http(s) 就抛错。 */
export function normalizeUrl(raw: string): string {
  const text = raw.trim();
  if (!text) throw new Error('地址不能为空');
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `http://${text}`;
  let u: URL;
  try {
    u = new URL(withScheme);
  } catch {
    throw new Error('地址格式不对，例如 http://127.0.0.1:18765');
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') throw new Error('只支持 http / https 地址');
  return (u.origin + u.pathname).replace(/\/+$/, '');
}

export function isLocalUrl(url: string): boolean {
  const u = new URL(url);
  return u.hostname === '127.0.0.1' || u.hostname === 'localhost' || u.hostname === '::1';
}

/** 'http://192.168.1.9:18765' → 'http://192.168.1.9/*' */
export function originPattern(url: string): string {
  const u = new URL(url);
  return `${u.protocol}//${u.host}/*`;
}

/**
 * 本机地址在 manifest 里已经声明，直接用；
 * 其它地址属于可选权限，必须由用户在点击时授权（此刻确实在用户手势内）。
 */
export async function hasHostAccess(url: string): Promise<boolean> {
  if (isLocalUrl(url)) return true;
  try {
    return await browser.permissions.contains({ origins: [originPattern(url)] });
  } catch {
    return false;
  }
}

export async function ensureHostAccess(url: string): Promise<boolean> {
  if (await hasHostAccess(url)) return true;
  try {
    return await browser.permissions.request({ origins: [originPattern(url)] });
  } catch {
    return false;
  }
}

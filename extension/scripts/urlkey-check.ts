// 校验 TS 版 urlKey 与 Python 版 url_key 是否一致（同一批样例）。
import { urlKey } from '../lib/urlkey.ts';

const cases = [
  'https://www.GitHub.com/',
  'https://github.com/?utm_source=x&a=1',
  'http://example.com:8080/path/?spm=1.2&q=hi',
  'https://www.kali.org/docs/#intro',
  'https://x.com/a/b?gclid=abc&fbclid=zz',
  'magnet:?xt=urn:btih:abc',
  'not a url',
];

for (const c of cases) console.log(JSON.stringify([c, urlKey(c)]));

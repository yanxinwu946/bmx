import { useEffect, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import { Icon } from '../../components/Icon';
import { ping } from '../../lib/api';
import { DEFAULT_URL, getCfg, saveCfg, type Cfg } from '../../lib/config';
import { ensureHostAccess, isLocalUrl, normalizeUrl } from '../../lib/host';

type Tone = 'idle' | 'ok' | 'bad';

export function App() {
  const [loaded, setLoaded] = useState(false);
  const [initial, setInitial] = useState<Cfg | null>(null);
  const [url, setUrl] = useState(DEFAULT_URL);
  const [token, setToken] = useState('');
  const [autoSync, setAutoSync] = useState(true);
  const [tone, setTone] = useState<Tone>('idle');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void getCfg().then((cfg) => {
      setUrl(cfg.url);
      setToken(cfg.token);
      setAutoSync(cfg.autoSync);
      setInitial(cfg);
      setLoaded(true);
    });
  }, []);

  const dirty =
    loaded && initial !== null && (url !== initial.url || token !== initial.token || autoSync !== initial.autoSync);

  function say(kind: Tone, text: string) {
    setTone(kind);
    setMessage(text);
  }

  /** 校验 + 权限 + 落盘，返回整理后的配置；失败抛出可读的错误。 */
  async function persist(): Promise<Cfg> {
    const normalized = normalizeUrl(url);
    if (!token.trim()) throw new Error('还没有填配对令牌');
    if (!(await ensureHostAccess(normalized))) {
      throw new Error(`需要授权访问 ${normalized}，否则扩展读不到这个地址`);
    }
    const saved = await saveCfg({ url: normalized, token: token.trim(), autoSync });
    setUrl(saved.url);
    setToken(saved.token);
    return saved;
  }

  async function onSave() {
    setBusy(true);
    try {
      await persist();
      say('ok', '已保存');
    } catch (e) {
      say('bad', (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onTest() {
    setBusy(true);
    try {
      await persist();
      const res = await ping();
      say('ok', `已连接 · bmx ${res.version} · ${res.url}`);
    } catch (e) {
      say('bad', (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const local = (() => {
    try {
      return isLocalUrl(normalizeUrl(url));
    } catch {
      return true;
    }
  })();

  return (
    <main class="page">
      <header class="page__head">
        <span class="brand__mark" />
        <h1>bmx 书签助手</h1>
      </header>

      <p class="lead">扩展只和本机的 bmx 库通信。数据留在这台机器上，不发往任何外部服务。</p>

      <section class="field">
        <label for="url">服务地址</label>
        <input
          id="url"
          class="input"
          value={url}
          spellcheck={false}
          placeholder={DEFAULT_URL}
          onInput={(e) => setUrl((e.currentTarget as HTMLInputElement).value)}
        />
        <p class="hint">
          本机运行 <code>python bmx.py serve</code> 时的地址；换端口就改这里。
          {!local ? ' 非本机地址保存时会申请一次网络权限。' : ''}
        </p>
      </section>

      <section class="field">
        <label for="token">配对令牌</label>
        <input
          id="token"
          class="input"
          value={token}
          spellcheck={false}
          placeholder="粘贴令牌"
          onInput={(e) => setToken((e.currentTarget as HTMLInputElement).value)}
        />
        <p class="hint">
          在 bmx 网页「设置 → 浏览器扩展」复制，或运行 <code>python bmx.py token</code>。
        </p>
      </section>

      <section class="field field--row">
        <label class="switch">
          <input type="checkbox" checked={autoSync} onChange={(e) => setAutoSync((e.currentTarget as HTMLInputElement).checked)} />
          <span class="switch__track">
            <i />
          </span>
          <span class="switch__text">
            书签有增改时自动同步进库
            <em>关闭则只在你点「导入」时同步</em>
          </span>
        </label>
      </section>

      <div class="actions">
        <button type="button" class="btn" disabled={busy} onClick={() => void onTest()}>
          {busy ? '处理中…' : '测试连接'}
        </button>
        <button type="button" class="btn btn--primary" disabled={busy} onClick={() => void onSave()}>
          保存
        </button>
      </div>

      {message ? (
        <p class={`status status--${tone}`} role="status" aria-live="polite">
          {tone === 'ok' ? <Icon name="check" size={13} /> : null}
          {tone === 'bad' ? <Icon name="alert" size={13} /> : null}
          {message}
        </p>
      ) : null}

      {dirty ? <p class="hint">有未保存的改动。</p> : null}

      <footer class="page__foot">
        <span class="faint">bmx · MIT · 数据只在本机</span>
        <button
          type="button"
          class="link"
          onClick={() => void browser.tabs.create({ url: url.startsWith('http') ? url : DEFAULT_URL })}
        >
          打开网页端
        </button>
      </footer>
    </main>
  );
}

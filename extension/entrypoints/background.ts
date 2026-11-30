import { browser } from 'wxt/browser';
import { storage } from 'wxt/utils/storage';
import { getCfg } from '../lib/config';
import { countSubtree, isLooseId, LOOSE_PREFIX } from '../lib/bookmarks';
import { importChunk, ping, type Item } from '../lib/api';
import { isStale, jobItem, type Job } from '../lib/job';
import { onMessage } from '../lib/messaging';

/** 待同步的书签 id：写进 session，后台被回收再唤醒也不会丢。 */
const pendingItem = storage.defineItem<string[]>('session:bmx:pending', { fallback: [] });

let job: Job | null = null;

const running = () => job?.state === 'running' && !isStale(job);

async function setJob(patch: Partial<Job>) {
  job = {
    kind: 'import',
    state: 'running',
    phase: '',
    done: 0,
    total: 0,
    added: 0,
    updated: 0,
    skipped: 0,
    startedAt: Date.now(),
    ...(job || {}),
    ...patch,
  };
  await jobItem.setValue(job);
}

function fail(message: unknown) {
  return setJob({
    state: 'error',
    message: String((message as Error)?.message || message),
    finishedAt: Date.now(),
  });
}

function browserName(): string {
  const ua = navigator.userAgent;
  if (ua.includes('Edg/')) return 'edge';
  if (ua.includes('OPR/')) return 'opera';
  if (ua.includes('Firefox/')) return 'firefox';
  if (ua.includes('Chrome/')) return 'chrome';
  return 'browser';
}

function flatten(node: any, base: string[] = []): Item[] {
  const out: Item[] = [];
  const walk = (n: any, p: string[]) => {
    if (!n) return;
    if (n.url) {
      // Chrome 的 dateAdded 是毫秒，库里的 added_at 是秒
      const sec = n.dateAdded ? Math.floor(n.dateAdded / 1000) : 0;
      out.push({ title: n.title || n.url, url: n.url, folder: p, added_at: sec });
      return;
    }
    const next = n.title ? [...p, n.title] : p;
    for (const c of n.children || []) walk(c, next);
  };
  walk(node, base);
  return out;
}

/** 旧版「回写」留下的「其他书签 / bmx」子树不再回收，免得同一批书签在库里再长一棵镜像目录。 */
const isLegacyPush = (it: Item) => it.folder[1] === 'bmx';

async function runImport() {
  const startedAt = Date.now();
  job = null;
  await setJob({ kind: 'import', state: 'running', phase: '验证连接', startedAt });
  await ping();
  await setJob({ phase: '读取书签树' });

  const tree = await browser.bookmarks.getTree();
  const items = flatten(tree[0]).filter((it) => !isLegacyPush(it));
  await setJob({ phase: `摊平 ${items.length} 条`, total: items.length });

  const chunk = 400;
  let added = 0;
  let updated = 0;
  let skipped = 0;

  for (let i = 0; i < items.length; i += chunk) {
    const part = items.slice(i, i + chunk);
    const st = await importChunk({ items: part, last: i + chunk >= items.length, browser: browserName() });
    added += st.added;
    updated += st.updated;
    skipped += st.skipped;
    await setJob({ done: Math.min(i + part.length, items.length), added, updated, skipped });
  }

  await setJob({
    state: 'done',
    phase: items.length ? '已收进库' : '浏览器里没有书签',
    done: items.length,
    total: items.length,
    finishedAt: Date.now(),
  });
}

/** 「待分类」是虚拟行：只删该根容器下直接挂着的书签，不动文件夹。 */
async function removeLoose(looseId: string): Promise<number> {
  const rootId = looseId.slice(LOOSE_PREFIX.length);
  const tree = await browser.bookmarks.getTree();
  const root = (tree[0]?.children || []).find((r: any) => r.id === rootId);
  if (!root) return 0;
  let n = 0;
  for (const c of root.children || []) {
    if (!c.url) continue;
    try {
      await browser.bookmarks.remove(c.id);
      n++;
    } catch {
      // 已经被删掉：跳过
    }
  }
  return n;
}

/** 勾选的文件夹整棵删掉；只动浏览器，库里的书签不受影响。 */
async function runDelete(ids: string[]) {
  const startedAt = Date.now();
  job = null;
  const total = ids.length;
  await setJob({ kind: 'delete', state: 'running', phase: '准备删除', total, startedAt });

  let folders = 0;
  let marks = 0;

  for (const [i, id] of ids.entries()) {
    if (isLooseId(id)) {
      marks += await removeLoose(id);
    } else {
      try {
        const st = await countSubtree(id);
        await browser.bookmarks.removeTree(id);
        folders += 1 + st.folders;
        marks += st.marks;
      } catch {
        // 已经被删掉、或 id 变了：跳过
      }
    }
    await setJob({ done: i + 1, folders, marks });
  }

  await setJob({
    state: 'done',
    phase: '删除完成',
    done: total,
    total,
    folders,
    marks,
    finishedAt: Date.now(),
  });
}

// ---------- 增量同步：书签增改后去抖，推给本机 ----------

let timer: ReturnType<typeof setTimeout> | null = null;

function scheduleFlush(delay = 4000) {
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => {
    timer = null;
    void flushPending();
  }, delay);
}

async function queueSync(id: string) {
  const ids = await pendingItem.getValue();
  if (ids.includes(id)) return;
  await pendingItem.setValue([...ids, id]);
  scheduleFlush();
}

async function pathOf(node: any): Promise<string[]> {
  const parts: string[] = [];
  let cur = node;
  let guard = 0;
  while (cur?.parentId && guard++ < 12) {
    try {
      const [p] = await browser.bookmarks.get(cur.parentId);
      if (!p) break;
      if (p.title) parts.unshift(p.title);
      cur = p;
    } catch {
      break;
    }
  }
  // 根节点 id=0 的标题本就是空串，上面已自然跳过；
  // 这里不能再削掉一层，否则「收藏夹栏 / 其他收藏夹」会和全量导入的路径对不上。
  return parts;
}

async function flushPending() {
  const ids = await pendingItem.getValue();
  if (!ids.length || running()) return;
  await pendingItem.setValue([]);

  const cfg = await getCfg();
  if (!cfg.autoSync || !cfg.token) return;

  const items: Item[] = [];
  for (const id of ids) {
    try {
      const nodes = await browser.bookmarks.getSubTree(id);
      if (nodes?.[0]) items.push(...flatten(nodes[0], await pathOf(nodes[0])));
    } catch {
      // 节点已被删除，忽略
    }
  }

  const fresh = items.filter((it) => !isLegacyPush(it));
  if (!fresh.length) return;

  try {
    await importChunk({ items: fresh, last: false, browser: browserName(), source: '浏览器扩展·增量' });
  } catch {
    // 本机服务没开：不打扰用户，等下次全量导入补齐
  }
}

export default defineBackground(() => {
  void jobItem.getValue().then((saved) => {
    if (saved) job = saved;
    if (isStale(saved)) {
      void fail('上次的任务没跑完（后台被回收了），可以再点一次');
      return;
    }
    // 后台被回收前可能还留着待同步的书签，醒来先补一次
    void pendingItem.getValue().then((ids) => {
      if (ids.length) scheduleFlush(1500);
    });
  });

  browser.bookmarks.onCreated.addListener((id: string) => void queueSync(id));
  browser.bookmarks.onChanged.addListener((id: string) => void queueSync(id));

  onMessage('startImport', () => {
    if (running()) return { ok: false, error: '上一个任务还没结束' };
    void runImport().catch(fail);
    return { ok: true };
  });

  onMessage('startDelete', (message) => {
    if (running()) return { ok: false, error: '上一个任务还没结束' };
    const ids = message.data || [];
    if (!ids.length) return { ok: false, error: '还没有选中文件夹' };
    void runDelete(ids).catch(fail);
    return { ok: true };
  });

  onMessage('getJob', () => job);

  onMessage('clearJob', () => {
    job = null;
    void jobItem.setValue(null);
  });

  onMessage('openOptions', () => {
    void browser.runtime.openOptionsPage();
  });
});

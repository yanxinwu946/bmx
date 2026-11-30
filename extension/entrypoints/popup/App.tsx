import { useEffect, useRef, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import { EmptyState } from '../../components/EmptyState';
import { FolderPanel } from '../../components/FolderPanel';
import { HitList } from '../../components/HitList';
import { Icon } from '../../components/Icon';
import { JobCard } from '../../components/JobCard';
import { Pill } from '../../components/Pill';
import { SearchBox } from '../../components/SearchBox';
import { search, summary, type Hit, type Summary } from '../../lib/api';
import { listBrowserFolders, type BrowserFolder } from '../../lib/bookmarks';
import { getCfg } from '../../lib/config';
import { isStale, jobItem, type Job } from '../../lib/job';
import { sendMessage } from '../../lib/messaging';

type Status = 'checking' | 'on' | 'unpaired' | 'offline';

const fmt = (n: number) => (n || 0).toLocaleString('en-US');

function shortDate(ts: number): string {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function App() {
  const [status, setStatus] = useState<Status>('checking');
  const [stats, setStats] = useState<Summary | null>(null);
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<Hit[]>([]);
  const [total, setTotal] = useState(0);
  const [took, setTook] = useState<number | null>(null);
  const [cursor, setCursor] = useState(0);
  const [job, setJob] = useState<Job | null>(null);
  const [panel, setPanel] = useState(false);
  const [folders, setFolders] = useState<BrowserFolder[] | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const searchSeq = useRef(0);

  const busy = job?.state === 'running' && !isStale(job);

  async function runSearch(term: string) {
    const mine = ++searchSeq.current;
    try {
      const res = await search(term, 25);
      if (mine !== searchSeq.current) return;
      setHits(res.items);
      setTotal(res.total);
      setTook(res.took_ms);
      setCursor(0);
    } catch {
      if (mine !== searchSeq.current) return;
      setHits([]);
      setTotal(0);
      setTook(null);
      setStatus('offline');
    }
  }

  async function refreshSummary() {
    try {
      setStats(await summary());
      setStatus('on');
    } catch {
      setStatus('offline');
    }
  }

  // 启动：先看有没有配对，再取概览与首屏结果
  useEffect(() => {
    let alive = true;
    (async () => {
      const cfg = await getCfg();
      if (!alive) return;
      if (!cfg.token) {
        setStatus('unpaired');
        return;
      }
      await refreshSummary();
      if (alive && status !== 'offline') await runSearch('');
    })();
    return () => {
      alive = false;
    };
  }, []);

  // 输入即搜，260ms 防抖
  useEffect(() => {
    if (status !== 'on') return;
    const t = setTimeout(() => void runSearch(query.trim()), 260);
    return () => clearTimeout(t);
  }, [query, status]);

  // 任务进度跟随存储变化
  useEffect(() => {
    const unwatch = jobItem.watch((next) => setJob(next));
    void jobItem.getValue().then((saved) => {
      if (saved && !isStale(saved)) setJob(saved);
    });
    return unwatch;
  }, []);

  // 任务结束：刷新一次概览，完成态 12 秒后自动收起
  useEffect(() => {
    if (!job || job.state === 'running') return;
    if (job.state === 'done') void refreshSummary();
    const t = setTimeout(() => void sendMessage('clearJob').then(() => setJob(null)), 12_000);
    return () => clearTimeout(t);
  }, [job?.finishedAt, job?.state]);

  function openHit(hit: Hit) {
    void browser.tabs.create({ url: hit.url });
    try {
      window.close();
    } catch {
      /* 在标签页里打开时不关 */
    }
  }

  async function startImport() {
    setNotice(null);
    const res = await sendMessage('startImport').catch(() => null);
    if (!res?.ok) setNotice(res?.error || '后台没有响应，试试刷新扩展');
  }

  function openFolders() {
    setPanel(true);
    setFolders(null);
    setPanelError(null);
    listBrowserFolders()
      .then(setFolders)
      .catch((e: Error) => setPanelError(e.message || '读取浏览器书签失败'));
  }

  async function startDelete(ids: string[]) {
    setPanel(false);
    setNotice(null);
    const res = await sendMessage('startDelete', ids).catch(() => null);
    if (!res?.ok) setNotice(res?.error || '后台没有响应，试试刷新扩展');
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      if (panel) setPanel(false);
      else if (query) setQuery('');
      return;
    }
    if (!hits.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setCursor((c) => Math.min(c + 1, hits.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setCursor((c) => Math.max(c - 1, 0));
    } else if (e.key === 'Enter' && hits[cursor]) {
      openHit(hits[cursor]);
    }
  }

  const meta = stats
    ? [`${fmt(stats.total)} 条`, `${fmt(stats.folders)} 目录`, stats.last_import_at ? `上次导入 ${shortDate(stats.last_import_at)}` : '']
        .filter(Boolean)
        .join(' · ')
    : '—';

  return (
    <div class="app" onKeyDown={onKeyDown}>
      <header class="head">
        <div class="brand">
          <span class="brand__mark" />
          <span class="brand__name">bmx</span>
          <span class="brand__tag">本地书签库</span>
        </div>
        {status === 'checking' ? <Pill kind="off">检查连接</Pill> : null}
        {status === 'on' ? <Pill kind="on">已连接</Pill> : null}
        {status === 'unpaired' ? <Pill kind="off">未配对</Pill> : null}
        {status === 'offline' ? <Pill kind="bad">未连接</Pill> : null}
        <button
          type="button"
          class="icon-btn"
          aria-label="设置"
          title="设置"
          onClick={() => void browser.runtime.openOptionsPage()}
        >
          <Icon name="gear" />
        </button>
      </header>

      <SearchBox value={query} onInput={setQuery} onClear={() => setQuery('')} />

      <div class="meta">
        <span>{meta}</span>
        <span class="meta__right faint">
          {took !== null ? (total > hits.length ? `${fmt(total)} 命中` : `${took} ms`) : ''}
        </span>
      </div>

      <div class="body">
        {hits.length ? <HitList hits={hits} cursor={cursor} onPick={openHit} /> : null}

        {!hits.length ? (
          status === 'unpaired' ? (
            <EmptyState
              title="还没连上本机库"
              detail="在设置里填入服务地址和配对令牌，令牌可用 python bmx.py token 获取。"
              action={{ label: '打开设置', onClick: () => void browser.runtime.openOptionsPage() }}
            />
          ) : status === 'offline' ? (
            <EmptyState
              title="连不上本机服务"
              detail="先在本机运行 python bmx.py serve，再回来。"
              action={{ label: '重试', onClick: () => void refreshSummary() }}
            />
          ) : query ? (
            <EmptyState title="没有匹配的书签" detail="换个关键词，或先把浏览器书签导入库。" />
          ) : status === 'on' ? (
            <EmptyState title="库里还没有书签" detail="点下面的「导入浏览器书签」，把当前浏览器收进来。" />
          ) : null
        ) : null}

        {job ? <JobCard job={job} /> : null}
        {notice ? <p class="notice">{notice}</p> : null}

        {panel ? (
          <FolderPanel
            folders={folders}
            error={panelError}
            busy={busy}
            onDelete={(ids) => void startDelete(ids)}
            onClose={() => setPanel(false)}
          />
        ) : null}
      </div>

      <footer class="foot">
        <button type="button" class="btn btn--primary" disabled={status !== 'on' || busy} onClick={() => void startImport()}>
          导入浏览器书签
        </button>
        <button type="button" class="btn" disabled={busy} onClick={openFolders}>
          批量删文件夹
        </button>
      </footer>
    </div>
  );
}

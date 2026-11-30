import { useMemo, useState } from 'preact/hooks';
import type { BrowserFolder } from '../lib/bookmarks';
import { Icon } from './Icon';

const fmt = (n: number) => (n || 0).toLocaleString('en-US');

/** 一次性最多渲染这么多行，再多就靠筛选缩小范围。 */
const LIMIT = 200;

export function FolderPanel({
  folders,
  error,
  busy,
  onDelete,
  onClose,
}: {
  folders: BrowserFolder[] | null;
  error: string | null;
  busy: boolean;
  onDelete: (ids: string[]) => void;
  onClose: () => void;
}) {
  const [q, setQ] = useState('');
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState<'pick' | 'all' | null>(null);

  const rows = folders || [];
  const byId = useMemo(() => new Map(rows.map((f) => [f.id, f])), [rows]);

  /** 一键清空：各根的顶层文件夹（整棵覆盖子目录）+ 各根的待分类行。 */
  const wipe = useMemo(() => {
    const tops = rows.filter((f) => !f.loose && f.depth === 1);
    const loose = rows.filter((f) => f.loose);
    return {
      ids: [...tops, ...loose].map((f) => f.id),
      folders: tops.reduce((n, f) => n + 1 + f.folders, 0),
      marks: [...tops, ...loose].reduce((n, f) => n + f.marks, 0),
    };
  }, [rows]);

  /** 自己或某一级祖辈被勾选时，这一行会随祖辈一起删，不必再勾。 */
  const covered = (id: string) => {
    let cur = byId.get(id);
    while (cur?.parentId) {
      if (sel.has(cur.parentId)) return true;
      cur = byId.get(cur.parentId);
    }
    return false;
  };

  /** id 是否是 ancestorId 的后代（含任意层级）。 */
  const descends = (id: string, ancestorId: string) => {
    let cur = byId.get(id);
    while (cur?.parentId) {
      if (cur.parentId === ancestorId) return true;
      cur = byId.get(cur.parentId);
    }
    return false;
  };

  const picked = rows.filter((f) => sel.has(f.id));
  const marks = picked.reduce((n, f) => n + f.marks, 0);
  const pickedFolders = picked.reduce((n, f) => n + (f.loose ? 0 : 1 + f.folders), 0);
  const looseOnly = picked.length > 0 && picked.every((f) => f.loose);

  function toggle(f: BrowserFolder, on: boolean) {
    setConfirm(null);
    setSel((prev) => {
      const next = new Set(prev);
      if (!on) {
        next.delete(f.id);
        return next;
      }
      next.add(f.id);
      // 勾了父目录，就把已在选中的子孙去掉，避免重复计数
      for (const r of rows) {
        if (r.id !== f.id && next.has(r.id) && descends(r.id, f.id)) next.delete(r.id);
      }
      return next;
    });
  }

  /** 一键清空不依赖当前筛选：全部顶层文件夹 + 全部待分类行一起清。 */
  function askClear() {
    setSel(new Set(wipe.ids));
    setConfirm('all');
  }

  const needle = q.trim().toLowerCase();
  const matched = needle ? rows.filter((f) => f.path.toLowerCase().includes(needle)) : rows;
  const shown = matched.slice(0, LIMIT);

  return (
    <div class="panel" role="dialog" aria-modal="true" aria-label="批量删除浏览器文件夹">
      <div class="panel__head">
        <b>批量删除浏览器文件夹</b>
        <div class="panel__head-act">
          <button
            type="button"
            class="panel__wipe"
            disabled={!wipe.ids.length || busy}
            onClick={askClear}
          >
            一键清空
          </button>
          <button type="button" class="icon-btn" onClick={onClose} aria-label="关闭">
            <Icon name="close" size={13} />
          </button>
        </div>
      </div>
      <p class="panel__note">
        整棵删除，删了不可恢复；只删浏览器里的副本，bmx 库不受影响。勾父目录会连子目录一起删。各根目录（收藏夹栏 / 其他收藏夹等）上没归文件夹的书签单独列出「待分类」；「一键清空」会删掉浏览器里的全部书签和文件夹。
      </p>

      <input
        class="input panel__search"
        value={q}
        spellcheck={false}
        placeholder="筛选文件夹名或路径"
        onInput={(e) => setQ((e.currentTarget as HTMLInputElement).value)}
      />

      {error ? (
        <p class="panel__err">{error}</p>
      ) : folders === null ? (
        <p class="panel__note">读取书签树…</p>
      ) : rows.length === 0 ? (
        <p class="panel__note">浏览器里没有可删的文件夹。</p>
      ) : (
        <div class="panel__list">
          {shown.map((f) => {
            const off = covered(f.id);
            return (
              <label
                class={`folder${off ? ' folder--off' : ''}`}
                key={f.id}
                style={{ paddingLeft: `${(f.depth - 1) * 12 + 6}px` }}
                title={f.path}
              >
                <input
                  type="checkbox"
                  checked={sel.has(f.id)}
                  disabled={off || busy}
                  onChange={(e) => toggle(f, (e.currentTarget as HTMLInputElement).checked)}
                />
                <span class="folder__name">{f.title}</span>
                <span class="faint folder__n">{fmt(f.marks)} 条</span>
              </label>
            );
          })}
          {!shown.length ? <p class="panel__note">没有匹配的文件夹。</p> : null}
        </div>
      )}

      {folders && matched.length > LIMIT ? (
        <p class="panel__note">共 {fmt(matched.length)} 个，先显示前 {LIMIT} 个；输入关键词缩小范围。</p>
      ) : null}

      {confirm === 'all' ? (
        <p class="panel__err">
          确认清空浏览器里的全部书签？会删掉 {fmt(wipe.folders)} 个文件夹、{fmt(wipe.marks)} 条书签（含各根目录上的待分类），只保留根容器，不可恢复。
        </p>
      ) : confirm === 'pick' ? (
        <p class="panel__err">
          {looseOnly
            ? `确认清掉各根目录上的 ${fmt(marks)} 条待分类书签？删了就找不回来了。`
            : `确认删除 ${fmt(pickedFolders)} 个文件夹、共 ${fmt(marks)} 条书签？删了就找不回来了。`}
        </p>
      ) : null}

      <div class="panel__foot">
        <span class="faint">
          {confirm === 'all'
            ? `全部 · ${fmt(wipe.folders)} 个文件夹 · ${fmt(wipe.marks)} 条`
            : `已选 ${sel.size} 项 · ${fmt(marks)} 条`}
        </span>
        {confirm ? (
          <>
            <button type="button" class="btn" onClick={() => setConfirm(null)}>
              取消
            </button>
            <button
              type="button"
              class="btn btn--danger"
              disabled={busy}
              onClick={() => onDelete(confirm === 'all' ? wipe.ids : [...sel])}
            >
              {confirm === 'all' ? '确认清空' : '确认删除'}
            </button>
          </>
        ) : (
          <button
            type="button"
            class="btn btn--danger"
            disabled={!sel.size || busy}
            onClick={() => setConfirm('pick')}
          >
            删除
          </button>
        )}
      </div>
    </div>
  );
}

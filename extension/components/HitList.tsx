import type { Hit } from '../lib/api';

function hostColor(host: string): string {
  let h = 0;
  for (let i = 0; i < host.length; i++) h = (h * 31 + host.charCodeAt(i)) % 360;
  return `hsl(${h} 42% 45%)`;
}

function folderTail(folder: string): string {
  return (folder || '').split(' / ').slice(-2).join(' / ');
}

export function HitList({
  hits,
  cursor,
  onPick,
}: {
  hits: Hit[];
  cursor: number;
  onPick: (hit: Hit) => void;
}) {
  return (
    <div class="hit-list" role="listbox" aria-label="搜索结果">
      {hits.map((hit, i) => (
        <button
          type="button"
          role="option"
          aria-selected={i === cursor}
          class={`hit${i === cursor ? ' hit--active' : ''}`}
          key={hit.id}
          title={hit.url}
          onMouseEnter={() => {}}
          onClick={() => onPick(hit)}
        >
          <span class="hit__dot" style={{ background: hostColor(hit.host || '') }}>
            {(hit.host || '?').slice(0, 1)}
          </span>
          <span class="hit__text">
            <span class="hit__title">{hit.title}</span>
            <span class="hit__sub">{[hit.host, folderTail(hit.folder)].filter(Boolean).join(' · ')}</span>
          </span>
        </button>
      ))}
    </div>
  );
}

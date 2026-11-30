import type { Job } from '../lib/job';

const fmt = (n?: number) => (n || 0).toLocaleString('en-US');

export function JobCard({ job }: { job: Job }) {
  const pct = job.total
    ? Math.min(100, Math.round((job.done / job.total) * 100))
    : job.state === 'done'
      ? 100
      : 0;

  const head =
    job.state === 'error' ? '出错了' : job.state === 'done' ? '完成' : job.phase || '进行中';

  const sub =
    job.state === 'error'
      ? job.message || '未知错误'
      : job.state === 'done'
        ? job.kind === 'import'
          ? `新增 ${fmt(job.added)}，合并 ${fmt(job.updated)}，跳过 ${fmt(job.skipped)}`
          : job.folders
            ? `删掉 ${fmt(job.folders)} 个文件夹 · ${fmt(job.marks)} 条书签`
            : `清掉 ${fmt(job.marks)} 条待分类书签`
        : job.phase;

  return (
    <div class={`job${job.state === 'error' ? ' job--err' : ''}`} role="status" aria-live="polite">
      <div class="job__head">
        <span>{head}</span>
        <span class="faint">{job.total ? `${fmt(job.done)} / ${fmt(job.total)}` : ''}</span>
      </div>
      <div class="job__bar">
        <i style={{ width: `${pct}%` }} />
      </div>
      <div class="job__sub">{sub}</div>
    </div>
  );
}

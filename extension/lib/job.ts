import { storage } from 'wxt/utils/storage';

export type JobKind = 'import' | 'delete';
export type JobState = 'running' | 'done' | 'error';

export type Job = {
  kind: JobKind;
  state: JobState;
  phase: string;
  done: number;
  total: number;
  added: number;
  updated: number;
  skipped: number;
  /** 删除任务：删掉的文件夹个数 / 书签条数 */
  folders?: number;
  marks?: number;
  message?: string;
  startedAt: number;
  finishedAt?: number;
};

/** 任务进度放在 local：面板关掉再打开、后台被回收，都能接着看。 */
export const jobItem = storage.defineItem<Job | null>('local:bmx:job', { fallback: null });

/** MV3 的后台随时会被回收，重启后残留的 running 要当成已经断掉的旧任务。 */
export function isStale(job: Job | null, now = Date.now()): boolean {
  if (!job || job.state !== 'running') return false;
  return now - job.startedAt > 2 * 60 * 1000;
}

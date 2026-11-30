import { getCfg } from './config';

export type Summary = {
  version: string;
  total: number;
  folders: number;
  groups: number;
  db_mb: number;
  last_import_at: number;
  last_import_count: number;
  last_browser: string;
};

export type Hit = {
  id: number;
  title: string;
  url: string;
  host: string;
  folder: string;
  folders: string[];
  date: string;
  seen: number;
};

export type Item = { title: string; url: string; folder: string[]; added_at: number };

export type ImportStat = {
  received: number;
  added: number;
  updated: number;
  skipped: number;
  total: number;
  seconds: number;
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const cfg = await getCfg();
  if (!cfg.token) throw new ApiError('还没有填配对令牌', 401);

  let res: Response;
  try {
    res = await fetch(cfg.url + path, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        'X-BMX-Token': cfg.token,
        ...(init.headers || {}),
      },
    });
  } catch {
    throw new ApiError(`连不上 ${cfg.url}，先在本机运行 python bmx.py serve`);
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const err = (data as { error?: string } | null)?.error;
    throw new ApiError(err || `HTTP ${res.status}`, res.status);
  }
  return data as T;
}

export const ping = () => call<{ ok: boolean; version: string; url: string }>('/api/ext/ping');
export const summary = () => call<Summary>('/api/ext/summary');

export function search(q: string, limit = 25): Promise<{ items: Hit[]; total: number; took_ms: number }> {
  const qs = new URLSearchParams({ q, limit: String(limit) });
  return call('/api/search?' + qs.toString());
}

export const importChunk = (body: { items: Item[]; last: boolean; browser: string; source?: string }) =>
  call<ImportStat>('/api/ext/import', { method: 'POST', body: JSON.stringify(body) });

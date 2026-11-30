import { storage } from 'wxt/utils/storage';

export const DEFAULT_URL = 'http://127.0.0.1:18765';

export type Cfg = { url: string; token: string; autoSync: boolean };

export const DEFAULT_CFG: Cfg = { url: DEFAULT_URL, token: '', autoSync: true };

/** 配置只用这一个 item 落盘；缺字段的老数据在读取时统一补默认值。 */
export const cfgItem = storage.defineItem<Cfg>('local:bmx:cfg', { fallback: DEFAULT_CFG });

export async function getCfg(): Promise<Cfg> {
  const raw = await cfgItem.getValue();
  return {
    url: String(raw?.url || DEFAULT_URL).replace(/\/+$/, ''),
    token: String(raw?.token || '').trim(),
    autoSync: raw?.autoSync !== false,
  };
}

export async function saveCfg(patch: Partial<Cfg>): Promise<Cfg> {
  const cur = await getCfg();
  const next: Cfg = {
    url: (patch.url ?? cur.url).replace(/\/+$/, ''),
    token: (patch.token ?? cur.token).trim(),
    autoSync: patch.autoSync ?? cur.autoSync,
  };
  await cfgItem.setValue(next);
  return next;
}

import { defineExtensionMessaging } from '@webext-core/messaging';
import type { Job } from './job';

export type Ack = { ok: boolean; error?: string };

/** 面板 ↔ 后台的唯一通道：类型化，改协议时编译期就能发现调用方漏改。 */
interface BmxProtocol {
  startImport(): Ack;
  startDelete(ids: string[]): Ack;
  getJob(): Job | null;
  clearJob(): void;
  openOptions(): void;
}

export const { sendMessage, onMessage } = defineExtensionMessaging<BmxProtocol>();

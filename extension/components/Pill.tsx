import type { ComponentChildren } from 'preact';
import { Icon } from './Icon';

export type PillKind = 'on' | 'off' | 'bad';

export function Pill({ kind, children }: { kind: PillKind; children: ComponentChildren }) {
  const cls = `pill${kind === 'on' ? '' : ` pill--${kind}`}`;
  return (
    <span class={cls}>
      {kind === 'bad' ? <Icon name="alert" size={12} /> : null}
      {children}
    </span>
  );
}

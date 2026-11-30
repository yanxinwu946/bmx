import type { ComponentChildren } from 'preact';

export function EmptyState({
  title,
  detail,
  action,
}: {
  title: string;
  detail?: ComponentChildren;
  action?: { label: string; onClick: () => void };
}) {
  return (
    <div class="empty">
      <b>{title}</b>
      {detail ? <span>{detail}</span> : null}
      {action ? (
        <button type="button" class="empty__action" onClick={action.onClick}>
          {action.label}
        </button>
      ) : null}
    </div>
  );
}

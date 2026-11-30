type IconName = 'search' | 'gear' | 'close' | 'chevron' | 'alert' | 'check' | 'arrow-up' | 'arrow-down';

const PATHS: Record<IconName, { d: string; extra?: string }> = {
  search: { d: 'M11 4.4a6.6 6.6 0 1 0 0 13.2 6.6 6.6 0 0 0 0-13.2Z', extra: 'M20 20l-4.2-4.2' },
  gear: {
    d: 'M12 8.8a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4Z',
    extra: 'M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4',
  },
  close: { d: 'M6 6l12 12M18 6 6 18' },
  chevron: { d: 'M8 5l7 7-7 7' },
  alert: { d: 'M12 4 21 20H3L12 4Z', extra: 'M12 10v5M12 17.4v.4' },
  check: { d: 'M5 12.5 9.5 17 19 7' },
  'arrow-up': { d: 'M12 19V6M6 11.5 12 5.5 18 11.5' },
  'arrow-down': { d: 'M12 5v13M6 12.5 12 18.5 18 12.5' },
};

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  const p = PATHS[name];
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linecap="round"
      stroke-linejoin="round"
    >
      <path d={p.d} />
      {p.extra ? <path d={p.extra} /> : null}
    </svg>
  );
}

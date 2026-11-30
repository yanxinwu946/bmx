import { useEffect, useRef } from 'preact/hooks';
import { Icon } from './Icon';

export function SearchBox({
  value,
  onInput,
  onClear,
}: {
  value: string;
  onInput: (v: string) => void;
  onClear: () => void;
}) {
  const ref = useRef<HTMLInputElement>(null);

  useEffect(() => {
    ref.current?.focus();
  }, []);

  return (
    <div class="search">
      <Icon name="search" size={14} />
      <input
        ref={ref}
        class="search__input"
        value={value}
        placeholder="搜标题、网址、目录"
        autocomplete="off"
        spellcheck={false}
        aria-label="搜索本机书签库"
        onInput={(e) => onInput((e.currentTarget as HTMLInputElement).value)}
      />
      {value ? (
        <button type="button" class="icon-btn search__clear" onClick={onClear} aria-label="清空">
          <Icon name="close" size={13} />
        </button>
      ) : null}
    </div>
  );
}

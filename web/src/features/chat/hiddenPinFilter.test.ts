import { describe, expect, it } from 'vitest';
import {
  HIDDEN_PIN_FILTER_STORAGE_KEY,
  clearHiddenPinFilter,
  readHiddenPinFilter,
  writeHiddenPinFilter,
  type HiddenPinFilterStorage,
} from './hiddenPinFilter';

function memoryStorage(initial: Record<string, string> = {}): HiddenPinFilterStorage & {
  values: Map<string, string>;
} {
  const values = new Map(Object.entries(initial));
  return {
    values,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}

describe('hiddenPinFilter', () => {
  it('默认回「全部」，非法值读取时删除', () => {
    expect(readHiddenPinFilter(memoryStorage())).toBeNull();
    const storage = memoryStorage({ [HIDDEN_PIN_FILTER_STORAGE_KEY]: 'maybe' });
    expect(readHiddenPinFilter(storage)).toBeNull();
    expect(storage.values.has(HIDDEN_PIN_FILTER_STORAGE_KEY)).toBe(false);
  });

  it('写 true/false 后可读，写 null 删除', () => {
    const storage = memoryStorage();
    writeHiddenPinFilter(true, storage);
    expect(readHiddenPinFilter(storage)).toBe(true);
    writeHiddenPinFilter(false, storage);
    expect(readHiddenPinFilter(storage)).toBe(false);
    writeHiddenPinFilter(null, storage);
    expect(storage.values.has(HIDDEN_PIN_FILTER_STORAGE_KEY)).toBe(false);
  });

  it('存储不可用时静默回退', () => {
    const broken: HiddenPinFilterStorage = {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => {
        throw new Error('denied');
      },
      removeItem: () => {
        throw new Error('denied');
      },
    };
    expect(readHiddenPinFilter(broken)).toBeNull();
    expect(() => writeHiddenPinFilter(true, broken)).not.toThrow();
    expect(() => clearHiddenPinFilter(broken)).not.toThrow();
  });
});

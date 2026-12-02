import { describe, expect, it } from 'vitest';
import {
  TOOL_HISTORY_FILTER_STORAGE_KEY,
  clearToolHistoryFilterMemory,
  readToolHistoryFilterMemory,
  writeToolHistoryFilterMemory,
} from './toolHistoryFilterMemory';

function storageOf(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
    clear: () => data.clear(),
    key: (index: number) => [...data.keys()][index] ?? null,
    get length() {
      return data.size;
    },
  } satisfies Storage;
}

describe('toolHistoryFilterMemory', () => {
  it('roundtrips trimmed filters', () => {
    const storage = storageOf();
    writeToolHistoryFilterMemory(
      {
        changedFrom: ' 2026-01-01 ',
        changedTo: '2026-01-02',
        changedBy: ' admin ',
        source: 'matrix',
        order: 'earliest',
      },
      storage,
    );
    expect(readToolHistoryFilterMemory(storage)).toEqual({
      changedFrom: '2026-01-01',
      changedTo: '2026-01-02',
      changedBy: 'admin',
      source: 'matrix',
      order: 'earliest',
    });
  });

  it('drops invalid or one-sided dates and defaults order', () => {
    const storage = storageOf();
    writeToolHistoryFilterMemory(
      { changedFrom: '2026-01-01', changedTo: '', changedBy: '', source: '', order: 'earliest' },
      storage,
    );
    expect(readToolHistoryFilterMemory(storage)).toEqual({ order: 'earliest' });
  });

  it('removes the key when nothing remains', () => {
    const storage = storageOf({ [TOOL_HISTORY_FILTER_STORAGE_KEY]: '{}' });
    expect(readToolHistoryFilterMemory(storage)).toBeNull();
    expect(storage.getItem(TOOL_HISTORY_FILTER_STORAGE_KEY)).toBeNull();
  });

  it('ignores corrupt or unavailable storage', () => {
    const broken = storageOf({ [TOOL_HISTORY_FILTER_STORAGE_KEY]: '{' });
    expect(readToolHistoryFilterMemory(broken)).toBeNull();
    const throwing = {
      ...storageOf(),
      getItem: () => {
        throw new Error('unavailable');
      },
    } as unknown as Storage;
    expect(readToolHistoryFilterMemory(throwing)).toBeNull();
    expect(() => clearToolHistoryFilterMemory(throwing)).not.toThrow();
  });
});

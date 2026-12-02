import { describe, expect, it } from 'vitest';
import {
  TOOL_HISTORY_FILTER_MAX_TOOLS,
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
  it('roundtrips trimmed filters per tool', () => {
    const storage = storageOf();
    writeToolHistoryFilterMemory(
      'query_cmdb',
      {
        changedFrom: ' 2026-01-01 ',
        changedTo: '2026-01-02',
        changedBy: ' admin ',
        source: 'matrix',
        order: 'earliest',
      },
      storage,
    );
    expect(readToolHistoryFilterMemory('query_cmdb', storage)).toEqual({
      changedFrom: '2026-01-01',
      changedTo: '2026-01-02',
      changedBy: 'admin',
      source: 'matrix',
      order: 'earliest',
    });
    expect(readToolHistoryFilterMemory('create_ticket', storage)).toBeNull();
  });

  it('drops invalid or one-sided dates and defaults order', () => {
    const storage = storageOf();
    writeToolHistoryFilterMemory(
      'query_cmdb',
      { changedFrom: '2026-01-01', changedTo: '', changedBy: '', source: '', order: 'earliest' },
      storage,
    );
    expect(readToolHistoryFilterMemory('query_cmdb', storage)).toEqual({ order: 'earliest' });
  });

  it('removes the tool entry when nothing remains', () => {
    const storage = storageOf({ [TOOL_HISTORY_FILTER_STORAGE_KEY]: '{}' });
    writeToolHistoryFilterMemory('query_cmdb', {}, storage);
    expect(readToolHistoryFilterMemory('query_cmdb', storage)).toBeNull();
    expect(storage.getItem(TOOL_HISTORY_FILTER_STORAGE_KEY)).toBeNull();
  });

  it('ignores corrupt or unavailable storage', () => {
    const broken = storageOf({ [TOOL_HISTORY_FILTER_STORAGE_KEY]: '{' });
    expect(readToolHistoryFilterMemory('query_cmdb', broken)).toBeNull();
    const throwing = {
      ...storageOf(),
      getItem: () => {
        throw new Error('unavailable');
      },
    } as unknown as Storage;
    expect(readToolHistoryFilterMemory('query_cmdb', throwing)).toBeNull();
    expect(() => clearToolHistoryFilterMemory(throwing)).not.toThrow();
  });

  it('keeps only the most recent tools', () => {
    const storage = storageOf();
    for (let index = 0; index < TOOL_HISTORY_FILTER_MAX_TOOLS + 1; index += 1) {
      writeToolHistoryFilterMemory(`tool_${index}`, { order: 'earliest' }, storage);
    }
    expect(readToolHistoryFilterMemory('tool_0', storage)).toBeNull();
    expect(readToolHistoryFilterMemory(`tool_${TOOL_HISTORY_FILTER_MAX_TOOLS}`, storage)).toEqual({
      order: 'earliest',
    });
  });

  it('clears every tool at once', () => {
    const storage = storageOf();
    writeToolHistoryFilterMemory('query_cmdb', { order: 'earliest' }, storage);
    writeToolHistoryFilterMemory('create_ticket', { changedBy: 'admin' }, storage);
    clearToolHistoryFilterMemory(storage);
    expect(readToolHistoryFilterMemory('query_cmdb', storage)).toBeNull();
    expect(readToolHistoryFilterMemory('create_ticket', storage)).toBeNull();
  });
});

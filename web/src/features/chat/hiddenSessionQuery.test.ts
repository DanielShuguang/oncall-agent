import { describe, expect, it } from 'vitest';
import {
  clearHiddenSessionQuery,
  HIDDEN_SESSION_QUERY_MAX_LENGTH,
  HIDDEN_SESSION_QUERY_STORAGE_KEY,
  readHiddenSessionQuery,
  writeHiddenSessionQuery,
} from './hiddenSessionQuery';

class MemoryStorage {
  private readonly values = new Map<string, string>();

  getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value);
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }
}

describe('hiddenSessionQuery', () => {
  it('读取时 trim 并截断到后端上限', () => {
    const storage = new MemoryStorage();
    storage.setItem(HIDDEN_SESSION_QUERY_STORAGE_KEY, `  vpn${'x'.repeat(200)}  `);

    expect(readHiddenSessionQuery(storage)).toHaveLength(HIDDEN_SESSION_QUERY_MAX_LENGTH);
    expect(readHiddenSessionQuery(storage).startsWith('vpn')).toBe(true);
  });

  it('空搜索删除 key，非空写 trim 后的值', () => {
    const storage = new MemoryStorage();

    writeHiddenSessionQuery('  vpn  ', storage);
    expect(storage.getItem(HIDDEN_SESSION_QUERY_STORAGE_KEY)).toBe('vpn');

    writeHiddenSessionQuery('   ', storage);
    expect(storage.getItem(HIDDEN_SESSION_QUERY_STORAGE_KEY)).toBeNull();
  });

  it('清除与存储不可用时静默回退', () => {
    const storage = new MemoryStorage();
    writeHiddenSessionQuery('vpn', storage);
    clearHiddenSessionQuery(storage);
    expect(storage.getItem(HIDDEN_SESSION_QUERY_STORAGE_KEY)).toBeNull();

    const broken: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
      removeItem: () => {
        throw new Error('blocked');
      },
    };
    expect(readHiddenSessionQuery(broken)).toBe('');
    expect(() => writeHiddenSessionQuery('vpn', broken)).not.toThrow();
    expect(() => clearHiddenSessionQuery(broken)).not.toThrow();
  });
});

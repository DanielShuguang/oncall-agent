import type { ToolHistoryOrder } from '@/api/tools';

export const TOOL_HISTORY_FILTER_STORAGE_KEY = 'oncall.tool-history-filters.v1';

export type ToolHistorySource = '' | 'tool' | 'matrix' | 'rollback';

export interface ToolHistoryFilterMemory {
  changedFrom?: string;
  changedTo?: string;
  changedBy?: string;
  source?: ToolHistorySource;
  order?: ToolHistoryOrder;
}

type FilterStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function defaultStorage(): FilterStorage | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function cleanId(value: unknown, max = 64): string {
  if (typeof value !== 'string') return '';
  const next = value.trim();
  return next.length > 0 && next.length <= max ? next : '';
}

function cleanDate(value: unknown): string {
  if (typeof value !== 'string') return '';
  const next = value.trim();
  return /^\d{4}-\d{2}-\d{2}$/.test(next) ? next : '';
}

function normalize(value: unknown): ToolHistoryFilterMemory {
  if (typeof value !== 'object' || value === null) return {};
  const record = value as Record<string, unknown>;
  let changedFrom = cleanDate(record.changedFrom);
  let changedTo = cleanDate(record.changedTo);
  // 单端日期不做记忆：下次打开时重新筛选，避免把半个窗口当成有效过滤。
  if (!changedFrom || !changedTo || changedFrom > changedTo) {
    changedFrom = '';
    changedTo = '';
  }
  const changedBy = cleanId(record.changedBy);
  const source =
    record.source === 'tool' || record.source === 'matrix' || record.source === 'rollback'
      ? record.source
      : '';
  const order = record.order === 'earliest' ? 'earliest' : 'latest';
  return {
    ...(changedFrom ? { changedFrom } : {}),
    ...(changedTo ? { changedTo } : {}),
    ...(changedBy ? { changedBy } : {}),
    ...(source ? { source } : {}),
    ...(order === 'earliest' ? { order } : {}),
  };
}

function isEmpty(value: ToolHistoryFilterMemory): boolean {
  return (
    !value.changedFrom && !value.changedTo && !value.changedBy && !value.source && !value.order
  );
}

export function readToolHistoryFilterMemory(
  storage = defaultStorage(),
): ToolHistoryFilterMemory | null {
  if (!storage) return null;
  let raw: string | null = null;
  try {
    raw = storage.getItem(TOOL_HISTORY_FILTER_STORAGE_KEY);
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const value = normalize(JSON.parse(raw));
    if (!isEmpty(value)) return value;
  } catch {
    // fall through to cleanup
  }
  try {
    storage.removeItem(TOOL_HISTORY_FILTER_STORAGE_KEY);
  } catch {
    // storage unavailable: nothing else to do
  }
  return null;
}

export function writeToolHistoryFilterMemory(
  value: ToolHistoryFilterMemory,
  storage = defaultStorage(),
): void {
  if (!storage) return;
  const next = normalize(value);
  try {
    if (isEmpty(next)) {
      storage.removeItem(TOOL_HISTORY_FILTER_STORAGE_KEY);
      return;
    }
    storage.setItem(TOOL_HISTORY_FILTER_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // storage unavailable: preference is optional
  }
}

export function clearToolHistoryFilterMemory(storage = defaultStorage()): void {
  if (!storage) return;
  try {
    storage.removeItem(TOOL_HISTORY_FILTER_STORAGE_KEY);
  } catch {
    // storage unavailable: nothing to clear
  }
}

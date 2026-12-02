import type { ToolHistoryOrder } from '@/api/tools';

export const TOOL_HISTORY_FILTER_STORAGE_KEY = 'oncall.tool-history-filters.v1';
export const TOOL_HISTORY_FILTER_MAX_TOOLS = 20;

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

type FilterStore = Record<string, ToolHistoryFilterMemory>;

function readStore(storage: FilterStorage): FilterStore {
  let raw: string | null = null;
  try {
    raw = storage.getItem(TOOL_HISTORY_FILTER_STORAGE_KEY);
  } catch {
    return {};
  }
  if (!raw) return {};
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) return {};
    const store: FilterStore = {};
    for (const [tool, value] of Object.entries(parsed)) {
      if (!tool || tool.length > 64) continue;
      const memory = normalize(value);
      if (!isEmpty(memory)) store[tool] = memory;
    }
    return store;
  } catch {
    return {};
  }
}

export function readToolHistoryFilterMemory(
  tool: string,
  storage = defaultStorage(),
): ToolHistoryFilterMemory | null {
  if (!storage || !tool) return null;
  return readStore(storage)[tool] ?? null;
}

export function writeToolHistoryFilterMemory(
  tool: string,
  value: ToolHistoryFilterMemory,
  storage = defaultStorage(),
): void {
  if (!storage || !tool) return;
  const next = normalize(value);
  const store = readStore(storage);
  // 删除后重新插入，让当前工具排到末尾，超过上限时淘汰最久未用的工具。
  delete store[tool];
  if (!isEmpty(next)) store[tool] = next;
  const tools = Object.keys(store);
  while (tools.length > TOOL_HISTORY_FILTER_MAX_TOOLS) {
    const oldest = tools.shift();
    if (oldest) delete store[oldest];
  }
  try {
    if (Object.keys(store).length === 0) storage.removeItem(TOOL_HISTORY_FILTER_STORAGE_KEY);
    else storage.setItem(TOOL_HISTORY_FILTER_STORAGE_KEY, JSON.stringify(store));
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

/**
 * 已移除会话搜索词的本地记忆（ADR-0147）。
 *
 * 与「按移除时是否置顶」过滤一样，搜索词也是查已移除会话时的浏览偏好：
 * 刷新、收起折叠区、隐藏其他会话后都应保留；只有用户主动清空搜索、或切换
 * 登录账号时才删除。
 */

export const HIDDEN_SESSION_QUERY_STORAGE_KEY = 'oncall.hidden-session-query.v1';

export const HIDDEN_SESSION_QUERY_MAX_LENGTH = 100;

export type QueryStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function normalize(value: string): string {
  return value.trim().slice(0, HIDDEN_SESSION_QUERY_MAX_LENGTH);
}

export function readHiddenSessionQuery(storage: QueryStorage | null = defaultStorage()): string {
  if (!storage) return '';
  try {
    return normalize(storage.getItem(HIDDEN_SESSION_QUERY_STORAGE_KEY) ?? '');
  } catch {
    return '';
  }
}

export function writeHiddenSessionQuery(
  value: string,
  storage: QueryStorage | null = defaultStorage(),
): void {
  if (!storage) return;
  const normalized = normalize(value);
  try {
    if (!normalized) storage.removeItem(HIDDEN_SESSION_QUERY_STORAGE_KEY);
    else storage.setItem(HIDDEN_SESSION_QUERY_STORAGE_KEY, normalized);
  } catch {
    // 本地偏好不可用时的静默回退：搜索仍然可以按当前输入工作。
  }
}

export function clearHiddenSessionQuery(storage: QueryStorage | null = defaultStorage()): void {
  if (!storage) return;
  try {
    storage.removeItem(HIDDEN_SESSION_QUERY_STORAGE_KEY);
  } catch {
    // 同上。
  }
}

function defaultStorage(): QueryStorage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

/** 已移除会话折叠区的「移除时是否置顶」过滤记忆（ADR-0142）。 */
export const HIDDEN_PIN_FILTER_STORAGE_KEY = 'oncall.hidden-pin-filter.v1';

export type HiddenPinFilterStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

/** 只把 true/false 当成有效偏好；缺失/损坏/其他值回退「全部」。 */
export function readHiddenPinFilter(
  storage: HiddenPinFilterStorage | null = defaultStorage(),
): boolean | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(HIDDEN_PIN_FILTER_STORAGE_KEY);
    if (raw === 'true') return true;
    if (raw === 'false') return false;
    if (raw !== null) storage.removeItem(HIDDEN_PIN_FILTER_STORAGE_KEY);
    return null;
  } catch {
    return null;
  }
}

export function writeHiddenPinFilter(
  value: boolean | null,
  storage: HiddenPinFilterStorage | null = defaultStorage(),
): void {
  if (!storage) return;
  try {
    if (value === null) {
      storage.removeItem(HIDDEN_PIN_FILTER_STORAGE_KEY);
      return;
    }
    storage.setItem(HIDDEN_PIN_FILTER_STORAGE_KEY, value ? 'true' : 'false');
  } catch {
    // 隐私模式/配额满时静默：过滤仍在本页生效。
  }
}

export function clearHiddenPinFilter(
  storage: HiddenPinFilterStorage | null = defaultStorage(),
): void {
  if (!storage) return;
  try {
    storage.removeItem(HIDDEN_PIN_FILTER_STORAGE_KEY);
  } catch {
    // 忽略存储不可用。
  }
}

function defaultStorage(): HiddenPinFilterStorage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

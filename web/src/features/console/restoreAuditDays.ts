/** 恢复审计统计卡的活动日表：默认只看最近 7 个活动日（ADR-0145）。 */

export const RESTORE_ACTIVE_DAYS = 7;

export function visibleRestoreDays<T>(days: readonly T[], expanded: boolean): T[] {
  return expanded ? [...days] : days.slice(-RESTORE_ACTIVE_DAYS);
}

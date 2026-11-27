import { describe, expect, it } from 'vitest';
import { RESTORE_ACTIVE_DAYS, visibleRestoreDays } from './restoreAuditDays';

const days = Array.from({ length: 10 }, (_, index) => ({ day: `2026-01-${index + 1}` }));

describe('visibleRestoreDays', () => {
  it('默认只返回最近 7 个活动日', () => {
    expect(visibleRestoreDays(days, false).map((item) => item.day)).toEqual(
      days.slice(-RESTORE_ACTIVE_DAYS).map((item) => item.day),
    );
  });

  it('展开后返回全部活动日', () => {
    expect(visibleRestoreDays(days, true)).toEqual(days);
  });

  it('不足 7 个活动日时全部显示', () => {
    expect(visibleRestoreDays(days.slice(0, 3), false)).toEqual(days.slice(0, 3));
    expect(visibleRestoreDays([], false)).toEqual([]);
  });
});

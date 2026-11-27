/** 恢复审计统计的派生值（ADR-0111）。 */

import type { SessionRestoreAuditStats } from '@/api/sessionAudits';

/**
 * 统计窗口内「恢复了但没有置顶」的会话数。
 *
 * 优先使用 ADR-0137 的服务端 `unrestored` 汇总，避免前端再从
 * `sessions - repinned` 派生一次；旧后端缺字段时才回退到派生值。
 */
export function countUnrestoredPins(
  stats: Pick<SessionRestoreAuditStats, 'sessions' | 'repinned'> & {
    unrestored?: number | null;
  },
): number {
  if (typeof stats.unrestored === 'number' && Number.isFinite(stats.unrestored)) {
    return Math.max(0, stats.unrestored);
  }
  return Math.max(0, stats.sessions - stats.repinned);
}

/** 恢复审计顶部统计卡（ADR-0065/0066/0067/0070）。 */

import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import type { SessionRestoreAuditFilters, SessionRestoreAuditStats } from '@/api/sessionAudits';
import { AUDIT_STATS_DAYS, type AuditStatsDays } from './auditFilterMemory';
import { countUnrestoredPins } from './restoreAuditStats';
import { RESTORE_ACTIVE_DAYS, visibleRestoreDays } from './restoreAuditDays';

interface AuditStatsCardProps {
  stats: SessionRestoreAuditStats | null;
  loading: boolean;
  error: string | null;
  days: AuditStatsDays;
  hasDateRange: boolean;
  filters: SessionRestoreAuditFilters;
  exporting: boolean;
  message: { text: string; failed: boolean } | null;
  onChangeDays: (days: AuditStatsDays) => void;
  onExport: () => void;
}

export function AuditStatsCard({
  stats,
  loading,
  error,
  days,
  hasDateRange,
  filters,
  exporting,
  message,
  onChangeDays,
  onExport,
}: AuditStatsCardProps) {
  const [expandedDays, setExpandedDays] = useState(false);
  const unrestoredPins = stats ? countUnrestoredPins(stats) : 0;
  const canExpandDays = Boolean(stats && stats.daily.length > RESTORE_ACTIVE_DAYS);
  const showAllDays = expandedDays && canExpandDays;
  const visibleDays = stats ? visibleRestoreDays(stats.daily, showAllDays) : [];
  return (
    <Card className="py-0">
      <CardContent className="space-y-3 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="text-xs font-medium">
            {filters.userId || filters.sessionId || hasDateRange
              ? '恢复活动 · 当前过滤'
              : '恢复活动 · 全部用户'}
          </div>
          <div className="ml-auto flex items-center gap-1">
            {hasDateRange ? (
              <span className="text-[11px] text-muted-foreground">
                {filters.restoredFrom} ~ {filters.restoredTo}
              </span>
            ) : (
              AUDIT_STATS_DAYS.map((value) => (
                <Button
                  key={value}
                  variant={days === value ? 'default' : 'ghost'}
                  size="sm"
                  className="h-7 px-2 text-xs"
                  aria-pressed={days === value}
                  onClick={() => onChangeDays(value)}
                >
                  近 {value} 天
                </Button>
              ))
            )}
            {stats && !loading && !error && (
              <Button
                variant="outline"
                size="sm"
                className="h-7 px-2 text-xs"
                disabled={exporting}
                onClick={onExport}
              >
                {exporting ? '导出中…' : '导出统计'}
              </Button>
            )}
          </div>
        </div>
        {loading ? (
          <p className="text-xs text-muted-foreground">统计加载中…</p>
        ) : error ? (
          <p className="text-xs text-danger">统计暂不可用：{error}</p>
        ) : stats ? (
          <div className="grid gap-3 sm:grid-cols-5">
            <div>
              <div className="text-[11px] text-muted-foreground">恢复操作</div>
              <div className="text-lg font-semibold text-foreground">{stats.restores}</div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">涉及用户</div>
              <div className="text-lg font-semibold text-foreground">{stats.users}</div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">恢复会话</div>
              <div className="text-lg font-semibold text-foreground">{stats.sessions}</div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">恢复置顶</div>
              <div className="text-lg font-semibold text-foreground">{stats.repinned}</div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">未恢复置顶</div>
              <div className="text-lg font-semibold text-foreground">{unrestoredPins}</div>
            </div>
          </div>
        ) : null}
        {stats && !loading && !error && unrestoredPins > 0 ? (
          <p className="text-[11px] text-muted-foreground">
            未恢复置顶包含原本未置顶与置顶容量不足（ADR-0108/0109）。
          </p>
        ) : null}
        {stats && !loading && !error ? (
          <div className="space-y-1">
            <p className="text-[11px] text-muted-foreground">
              UTC 日期；{stats.daily.length} 个日期有恢复记录。统计跟随下方已应用的过滤。
            </p>
            {stats.daily.length > 0 ? (
              <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-[11px] text-muted-foreground sm:grid-cols-5">
                <span className="font-medium text-foreground">
                  {showAllDays
                    ? `全部 ${stats.daily.length} 个活动日`
                    : `最近 ${Math.min(RESTORE_ACTIVE_DAYS, stats.daily.length)} 个活动日`}
                </span>
                <span>恢复</span>
                <span>会话</span>
                <span>置顶</span>
                <span>未恢复</span>
                {visibleDays.map((day) => (
                  <div key={day.day} className="contents">
                    <span className="font-mono">{day.day.slice(5)}</span>
                    <span>{day.restores}</span>
                    <span>{day.sessions}</span>
                    <span>{day.repinned}</span>
                    <span>{day.unrestored}</span>
                  </div>
                ))}
              </div>
            ) : null}
            {canExpandDays ? (
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0 text-[11px]"
                aria-expanded={showAllDays}
                onClick={() => setExpandedDays((value) => !value)}
              >
                {showAllDays ? '只看最近 7 个活动日' : `查看全部 ${stats.daily.length} 个活动日`}
              </Button>
            ) : null}
          </div>
        ) : null}
        {message ? (
          <p className={message.failed ? 'text-xs text-danger' : 'text-xs text-ok'}>
            {message.text}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

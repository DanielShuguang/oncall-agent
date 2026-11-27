import { describe, expect, it } from 'vitest';
import { countUnrestoredPins } from './restoreAuditStats';

describe('countUnrestoredPins', () => {
  it('返回恢复会话中未恢复置顶的数量', () => {
    expect(countUnrestoredPins({ sessions: 5, repinned: 3 })).toBe(2);
  });

  it('全部恢复置顶时为 0', () => {
    expect(countUnrestoredPins({ sessions: 3, repinned: 3 })).toBe(0);
  });

  it('异常的大 repinned 值不会产生负数', () => {
    expect(countUnrestoredPins({ sessions: 2, repinned: 3 })).toBe(0);
  });

  it('优先使用服务端 unrestored 汇总', () => {
    expect(countUnrestoredPins({ sessions: 100, repinned: 0, unrestored: 4 })).toBe(4);
  });

  it('服务端字段异常时回退到派生值', () => {
    expect(countUnrestoredPins({ sessions: 5, repinned: 3, unrestored: Number.NaN })).toBe(2);
  });
});

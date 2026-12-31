/**
 * 错题角标（错题驱动学习闭环，设计方案 4.3 节）。
 *
 * 公共图谱节点数据保持不变，这里只把「当前学生的个人错题状态」映射为
 * 渲染层样式，由 useGraph 叠加到节点上：
 *
 * - 红角标「错」= 未订正
 * - 橙光圈      = 重复错且尚未巩固
 * - 黄角标「复」= 已订正待复测
 * - 绿角标「✓」= 已巩固
 */
import type { NodeWrongState } from '@/types/graph'

export interface WrongBadgeMeta {
  /** 角标文字（单字，保证小尺寸下可读） */
  text: string
  /** 角标背景色 */
  fill: string
}

export const WRONG_BADGE_META: Record<string, WrongBadgeMeta> = {
  unresolved: { text: '错', fill: '#EF4444' },
  retest: { text: '复', fill: '#F59E0B' },
  consolidated: { text: '✓', fill: '#22C55E' },
}

/** 重复错光圈颜色（与图例保持一致） */
export const WRONG_HALO_COLOR = '#FB923C'

/** 生成 G6 节点徽标配置；无错题状态时返回空数组（节点不渲染角标）。 */
export function buildWrongBadges(state?: NodeWrongState | null): Record<string, unknown>[] {
  const meta = state ? WRONG_BADGE_META[state.level] : undefined
  if (!meta) return []
  return [{
    text: meta.text,
    placement: 'right-top',
    backgroundFill: meta.fill,
    fill: '#FFFFFF',
    fontSize: 12,
    fontWeight: 700,
    padding: [1, 4, 1, 4],
    lineWidth: 0,
    pointerEvents: 'none',
  }]
}

/** 是否叠加「重复错」橙色光圈。 */
export function needsWrongHalo(state?: NodeWrongState | null): boolean {
  return Boolean(state?.halo)
}

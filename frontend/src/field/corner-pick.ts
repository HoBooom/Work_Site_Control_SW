import { create } from 'zustand';

/**
 * 화면에서 고른 용접 구역(코너, ADR 0044·0045). 승인 전에는 서버에 보내지 않고 화면에만 둔다:
 * 왼쪽 패널(② 로봇이 보는 화면)에서 고르면 오른쪽 트윈이 같은 연결부를 칠한다. 승인하면 서버가 task/state.corner로 알린다.
 * 작업(task_id)이 바뀌면 옛 선택은 쓰지 않는다(읽는 쪽이 task_id를 맞춰 본다).
 */
export const useCornerPick = create<{
  picks: Record<string, { task: string | null; id: string }>;
  pick: (cell: string, task: string | null, id: string) => void;
}>((set) => ({
  picks: {},
  pick: (cell, task, id) => set((s) => ({ picks: { ...s.picks, [cell]: { task, id } } })),
}));

/** 이 셀·작업에서 고른 코너(없으면 null) */
export function pickedFor(picks: Record<string, { task: string | null; id: string }>, cell: string | null | undefined, task: string | null | undefined): string | null {
  const p = cell ? picks[cell] : undefined;
  return p && p.task === (task ?? null) ? p.id : null;
}

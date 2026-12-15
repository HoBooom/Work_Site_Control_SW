import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

/**
 * 화면에서 고른 용접 구역(코너, ADR 0044·0045). 승인 전에는 서버에 보내지 않고 화면에만 둔다:
 * 왼쪽 패널(② 로봇이 보는 화면)에서 고르면 오른쪽 트윈이 같은 연결부를 칠한다. 승인하면 서버가 task/state.corner로 알린다.
 * 작업(task_id)이 바뀌면 옛 선택은 쓰지 않는다(읽는 쪽이 task_id를 맞춰 본다).
 * 작업 화면 ↔ 코너 용접 화면은 페이지를 새로 여므로, 같은 탭 안에서는 sessionStorage로 이어 간다.
 */
type Pick = { task: string | null; id: string; ids?: string[] };

export const useCornerPick = create<{
  /** id = 마지막으로 누른 구역(트윈이 칠한다), ids = 고른 구역 전부를 고른 순서로(이어서 용접, ADR 0046) */
  picks: Record<string, Pick>;
  pick: (cell: string, task: string | null, id: string) => void;
  /** 누르면 넣고, 다시 누르면 뺀다. 고른 순서가 용접 순서다 */
  toggle: (cell: string, task: string | null, id: string) => void;
  /** 사람이 고친 이음새(task_id → 코너·사진 픽셀). 서버에 cmd/drag로 보낸 것. 카드에 '수정됨'과 고친 선을 그린다 */
  edits: Record<string, { corner: string; path_px: [number, number][] }>;
  edited: (task: string, corner: string, path_px: [number, number][]) => void;
}>()(
  persist(
    (set) => ({
  picks: {},
  pick: (cell, task, id) => set((s) => ({ picks: { ...s.picks, [cell]: { task, id, ids: [id] } } })),
  toggle: (cell, task, id) =>
    set((s) => {
      const p = s.picks[cell];
      const was = p && p.task === task ? idsOf(p) : [];
      const ids = was.includes(id) ? was.filter((x) => x !== id) : [...was, id];
      const picks = { ...s.picks };
      if (ids.length) picks[cell] = { task, id: was.includes(id) ? ids[ids.length - 1] : id, ids };
      else delete picks[cell];
      return { picks };
    }),
  edits: {},
  edited: (task, corner, path_px) => set((s) => ({ edits: { ...s.edits, [task]: { corner, path_px } } })),
    }),
    { name: 'corner-pick', storage: createJSONStorage(() => sessionStorage) },
  ),
);

const idsOf = (p: Pick): string[] => p.ids ?? (p.id ? [p.id] : []);

/** 이 셀·작업에서 마지막으로 고른 코너(없으면 null). 트윈이 칠하는 것 */
export function pickedFor(picks: Record<string, Pick>, cell: string | null | undefined, task: string | null | undefined): string | null {
  const p = cell ? picks[cell] : undefined;
  return p && p.task === (task ?? null) ? p.id : null;
}

/** 이 셀·작업에서 고른 코너 전부(고른 순서 = 용접 순서, ADR 0046) */
export function pickedListFor(picks: Record<string, Pick>, cell: string | null | undefined, task: string | null | undefined): string[] {
  const p = cell ? picks[cell] : undefined;
  return p && p.task === (task ?? null) ? idsOf(p) : [];
}

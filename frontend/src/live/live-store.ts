import { create } from "zustand";
import type { LiveFeed } from "./use-live-feed";

/**
 * 실물 인식 피드를 관제 화면(/)의 패널과 3D 트윈이 함께 읽는 곳(ADR 0042).
 * 피드는 화면에 하나만 붙인다(LiveFeedBridge). 트윈의 Canvas 안에서는 React context가 닿지 않아 store로 둔다.
 */
export const useLiveStore = create<{ feed: LiveFeed | null; set: (f: LiveFeed | null) => void }>((set) => ({
  feed: null,
  set: (feed) => set({ feed }),
}));

/**
 * 이 셀에 팔(실물 또는 시연 재생)이 붙어 있나: 지도·팔 상태·손목 카메라 가운데 하나라도 받았다.
 * 지도가 없어도 참일 수 있다(첫 둘러보기 전). 팔 없는 Mock에서는 셋 다 오지 않는다
 */
export const armAttached = (s: { feed: LiveFeed | null }, cellId: string | null | undefined) =>
  !!cellId && s.feed?.cell === cellId && (!!s.feed.scene || s.feed.armPhase != null || !!s.feed.frameUrl);

/** 이 셀이 실물 팔인가: 그 셀의 둘러보기 지도(world)를 받았다. Mock·시연에는 world가 없어 예전 그대로다 */
export const realAround = (s: { feed: LiveFeed | null }, cellId: string) => (s.feed?.cell === cellId ? (s.feed.around ?? null) : null);

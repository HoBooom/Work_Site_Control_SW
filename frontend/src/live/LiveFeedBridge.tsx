import { useEffect } from "react";
import { useLiveStore } from "./live-store";
import { useLiveFeed } from "./use-live-feed";

/** 실물 인식 피드를 한 번 붙여 store에 둔다(그리는 것은 없다). 관제 화면이 패널의 인지 맵과 트윈의 실물 팔에 쓴다 */
export function LiveFeedBridge() {
  // 관제 화면은 미리 만든 지도만 그린다: 실시간 지도(map)를 받지 않아 카메라 영상이 늦지 않게(2026-12-15)
  const feed = useLiveFeed({ liveMap: false });
  const set = useLiveStore((s) => s.set);
  useEffect(() => set(feed));
  useEffect(() => () => set(null), [set]);
  return null;
}

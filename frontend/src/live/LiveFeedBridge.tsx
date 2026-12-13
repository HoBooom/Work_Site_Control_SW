import { useEffect } from "react";
import { useLiveStore } from "./live-store";
import { useLiveFeed } from "./use-live-feed";

/** 실물 인식 피드를 한 번 붙여 store에 둔다(그리는 것은 없다). 관제 화면이 패널의 인지 맵과 트윈의 실물 팔에 쓴다 */
export function LiveFeedBridge() {
  const feed = useLiveFeed();
  const set = useLiveStore((s) => s.set);
  useEffect(() => set(feed));
  useEffect(() => () => set(null), [set]);
  return null;
}

import { Canvas } from "@react-three/fiber";
import { useState } from "react";
import { VIEW_KO, type Look, type ViewMode } from "../live/live-look";
import { LiveWorld3D } from "../live/LiveWorld3D";
import { useLiveStore } from "../live/live-store";
import { prescanArm, usePrescan } from "../live/use-prescan";
import { cellVisualState } from "../scene/cell-view";
import { cellKey, useTwinStore } from "../store/twin-store";
import { stepView } from "./field-steps";
import "./work-pane.css";

/** 패널 안에서 고르는 보는 방향: 돌려 보기(마우스로 돌리고 확대, 기본) · 위에서 · 뒤 위에서 */
const VIEWS: ViewMode[] = ["free", "top", "chase"];

/**
 * 관제 화면 왼쪽 패널의 작업 화면(ADR 0042): 로봇이 본 인지 맵을 3D로.
 * 바탕은 사전 스캔 스플랫(있으면), 그 위에 로봇이 찾은 각재·마디와 관절 각으로 움직이는 팔 모델. 마우스로 돌리고 휠로 확대한다.
 * 인식은 /live와 같은 피드(live-store), 작업 상태는 관제와 같은 twin-store. 단계는 서버가 보낸 상태로만 바뀐다.
 */
export function WorkPane({ steps = true }: { steps?: boolean }) {
  const feed = useLiveStore((s) => s.feed);
  const [view, setView] = useState<ViewMode>("free");
  const [preOn, setPreOn] = useState(true);
  const pre = usePrescan(preOn);
  const c = useTwinStore((s) => (feed?.cell ? s.cells[cellKey(feed.site, feed.cell)] : undefined));
  if (!feed?.scene) return null;
  const task = cellVisualState(c);
  const target = feed.objs.find((o) => o.kind === "target") ?? null;
  const sv = stepView({
    task,
    armPhase: feed.armPhase,
    armStep: feed.armStep.step,
    hasWorld: !!feed.around,
    hasTarget: !!target || (feed.scene.seams.length ?? 0) > 0,
    targetLost: feed.targetLost,
  });
  const splat = pre.splat ?? feed.splat;
  const look: Look = pre.splat ? "splat" : feed.photo || feed.splat ? "hybrid" : "shape";
  const canScan = feed.conn === "connected" && !feed.scanning && task !== "running" && task !== "estopped";
  const stale = feed.stale;
  return (
    <div className="work-pane" data-testid="work-pane">
      <div className="work-stage">
        <Canvas shadows camera={{ fov: 45, near: 0.002, far: 5, position: [0.25, -0.25, 0.2] }} dpr={[1, 2]}>
          <LiveWorld3D
            world={feed.scene}
            mode={view}
            around={feed.around}
            showLive={!!feed.world}
            look={look}
            photo={feed.photo}
            splat={splat}
            seen={pre.splat ? 0 : undefined}
            frameStyle={pre.splat ? "wire" : "solid"}
            prescanArm={prescanArm(pre.splat)}
            armYawDeg={feed.yawDeg}
            armJoints={feed.armJoints}
            rewatch={feed.rewatch}
            rewatchLive={feed.rewatchLive}
          />
        </Canvas>
        <div className="work-badge" data-stale={stale ? "1" : "0"}>
          {stale ? "지도만 · 지금 화면 없음" : `실시간 · ${feed.fps ? feed.fps.toFixed(1) + "장/초" : "받는 중"}`}
        </div>
        <aside className="work-inset">
          {feed.frameUrl ? <img src={feed.frameUrl} alt="팔 카메라 영상" /> : <div>카메라 영상 없음</div>}
          <span>팔 카메라</span>
        </aside>
        <div className="work-tools">
          <div className="work-seg" role="group" aria-label="보는 방향">
            {VIEWS.map((v) => (
              <button key={v} type="button" aria-pressed={view === v} data-testid={`work-view-${v}`} onClick={() => setView(v)}>
                {VIEW_KO[v]}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="work-toggle"
            aria-pressed={!!pre.splat}
            disabled={pre.state === "missing"}
            title="폰으로 미리 찍어 만든 사진 같은 바탕(연구자 대시보드 › 사전 스캔에서 만든다)"
            data-testid="work-prescan"
            onClick={() => setPreOn((v) => !v)}
          >
            {pre.state === "loading" ? "사전 스캔 읽는 중…" : pre.state === "missing" ? "사전 스캔 없음" : "사전 스캔"}
          </button>
        </div>
        {view === "free" && <div className="work-tip">끌어서 돌리기 · 휠로 확대 · 오른쪽 단추로 옮기기</div>}
      </div>
      {steps && (
        <div className="work-foot">
          <ol className="work-steps" aria-label="작업 단계" data-testid="work-steps">
            {sv.steps.map((s, k) => (
              <li key={s.id} data-status={s.status} title={s.desc}>
                <i>{s.status === "done" ? "✓" : k + 1}</i>
                {s.title}
              </li>
            ))}
          </ol>
          <div className="work-now">
            <span className="work-now-text" data-halted={sv.halted ?? ""}>
              {sv.headline}
            </span>
            <button type="button" className="btn btn-secondary" disabled={!canScan} onClick={feed.scan} data-testid="work-btn-scan">
              {feed.looking ? "대상 바라보는 중…" : feed.scanning ? `둘러보는 중 ${feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) + "%" : ""}` : "주변 둘러보기"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

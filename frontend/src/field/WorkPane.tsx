import { Canvas } from "@react-three/fiber";
import { useState } from "react";
import { VIEW_KO, type Look, type ViewMode } from "../live/live-look";
import { LiveWorld3D } from "../live/LiveWorld3D";
import { useLiveStore } from "../live/live-store";
import { prescanArm, usePrescan } from "../live/use-prescan";
import { cellVisualState } from "../scene/cell-view";
import { cellKey, useTwinStore } from "../store/twin-store";
import { stepView } from "./field-steps";
import { jointDemoFor, jointWork, JOINT_PHASE_KO } from "../scene/joint-demo";
import { approachPose, ARM_REST } from "../live/live-arm";
import type { V3 } from "../scene/frame";
import "./work-pane.css";

/** 다가가기·물러나기 구간(작업 진행률): 이 앞은 쉬는 자세 → 연결부, 뒤는 연결부 → 쉬는 자세 */
const REACH = [0.27, 0.87] as const;

/**
 * 실물 팔의 관절 각이 오지 않을 때(떠 둔 화면으로 하는 시연) 화면의 팔을 고른 연결부로 보낸다. 실물 관절 각이 오면 늘 그것을 쓴다.
 * 손목 카메라가 연결부 위에서 내려다보는 자세(approachPose)로 갔다가 돌아온다
 */
function demoArm(around: { base: V3 | null; frame: { joints: { id: string; at: V3 }[] } | null } | null, yawDeg: number, pick: string | null, p: number): number[] | null {
  const at = pick ? around?.frame?.joints.find((j) => j.id === `${pick}-top`)?.at : null;
  if (!around?.base || !at || p <= 0) return null;
  const goal = approachPose(around.base, yawDeg, at).q;
  const s = (x: number) => x * x * (3 - 2 * x);
  const k = p < REACH[0] ? s(p / REACH[0]) : p > REACH[1] ? s(Math.max(0, 1 - (p - REACH[1]) / (1 - REACH[1]))) : 1;
  return ARM_REST.map((r, i) => r + (goal[i] - r) * k);
}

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
  // 프레임 연결부 작업(ADR 0043): 서버가 고른 연결부와 용접 진행
  const progress = c?.progress?.task_id === c?.task?.task_id ? (c?.progress?.progress ?? 0) : 0;
  const work = jointWork(c?.proposal, c?.task, progress, jointDemoFor(feed.site, feed.cell ?? "")?.weld_window);
  const armJoints = feed.armJoints ?? demoArm(feed.around, feed.yawDeg, work?.id ?? null, work?.phase === "running" ? progress : work?.phase === "done" ? 1 : 0);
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
            armJoints={armJoints}
            jointWork={work}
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
        {work && (
          <div className="work-job" data-phase={work.phase} data-testid="work-job">
            <b>연결부 {work.id}</b>
            <span>{JOINT_PHASE_KO[work.phase]}{work.phase === "running" ? ` · ${Math.round(work.seam * 100)}%` : ""}</span>
            {work.phase === "proposed" && work.reason && <small>{work.reason}</small>}
            <span className="work-job-cands">{work.candidates.map((x) => <i key={x} data-on={x === work.id ? "1" : "0"}>{x}</i>)}</span>
          </div>
        )}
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

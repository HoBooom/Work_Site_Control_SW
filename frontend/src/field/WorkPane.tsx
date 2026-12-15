import { Canvas } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import { VIEW_KO, type Look, type ViewMode } from "../live/live-look";
import { LiveWorld3D } from "../live/LiveWorld3D";
import { useLiveStore } from "../live/live-store";
import { prescanArm, usePrescan, usePrescanPref } from "../live/use-prescan";
import { cellVisualState } from "../scene/cell-view";
import { cellKey, useTwinStore } from "../store/twin-store";
import { stepView } from "./field-steps";
import { AT_KO, CORNER_PHASE_KO, jointDemoFor, jointStrokes, jointWork, JOINT_PHASE_KO, type JointPhase, type JointWork } from "../scene/joint-demo";
import type { LiveWorld } from "../live/live-world";
import { approachPose, ARM_REST } from "../live/live-arm";
import { pickedFor, useCornerPick } from "./corner-pick";
import { frameNames, renameFrame } from "./corner-zones";
import "./work-pane.css";

/**
 * 실물 팔의 관절 각이 오지 않을 때(떠 둔 화면으로 하는 시연) 화면의 팔을 고른 연결부로 보낸다. 실물 관절 각이 오면 늘 그것을 쓴다.
 * 첫 용접선 조금 앞까지 다가가고(손목 카메라가 모서리를 내려다보는 자세, approachPose), 마지막 용접선 뒤에 돌아온다
 */
function demoArm(around: LiveWorld | null, yawDeg: number, work: JointWork | null, p: number, windows: [number, number][]): number[] | null {
  const corner = work && around?.frame ? jointStrokes(around.frame, work.id, work.at, around.base)?.[0]?.[0] : null;
  if (!around?.base || !corner || p <= 0 || !windows.length) return null;
  const goal = approachPose(around.base, yawDeg, corner).q;
  const s = (x: number) => x * x * (3 - 2 * x);
  const r0 = Math.max(0.05, windows[0][0] - 0.06);
  const r1 = Math.min(0.97, windows[windows.length - 1][1] + 0.04);
  const k = p < r0 ? s(p / r0) : p > r1 ? s(Math.max(0, 1 - (p - r1) / (1 - r1))) : 1;
  return ARM_REST.map((r, i) => r + (goal[i] - r) * k);
}

/**
 * 현장 용접 영상의 팔 카메라 쪽(make_joint_demo.py가 잘라 둔 것)을 작업 진행에 맞춰 튼다: 제안 = 첫 장면, 용접 중 = 진행률 × 길이, 끝 = 마지막 장면.
 * 진행률은 서버가 보낸 값이다(0.5초쯤마다): 그 사이는 영상이 제 속도로 흐르고, 0.8초 넘게 어긋나면 맞춘다
 */
function DemoVideo({ url, duration, phase, progress }: { url: string; duration: number; phase: JointPhase; progress: number }) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const v = ref.current;
    if (!v) return;
    const want = phase === "done" ? duration - 0.05 : phase === "running" || phase === "paused" ? progress * duration : 0;
    if (Math.abs(v.currentTime - want) > 0.8) v.currentTime = want;
    if (phase === "running" && v.paused) void v.play().catch(() => undefined);
    if (phase !== "running" && !v.paused) v.pause();
  }, [phase, progress, duration]);
  return <video ref={ref} src={url} muted playsInline preload="auto" data-testid="work-video" />;
}

/** 사전 스캔 바탕이 없어도 팔이 관절 각을 보내면 팔 모델을 그린다(밑동 원판 대신). 색은 실물 팔의 흰 몸통 */
const ARM_SHAPE = { rgb: [0.9, 0.9, 0.92] as [number, number, number] };

/** 지도 위 물체 이름·실측 높이·바뀐 곳은 현장 화면에서 그리지 않는다. 인식을 따질 때만 주소에 ?measures=1 (/live에는 늘 있다) */
const MEASURES = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("measures") === "1";

/** 패널 안에서 고르는 보는 방향: 돌려 보기(마우스로 돌리고 확대, 기본) · 위에서 · 뒤 위에서 */
const VIEWS: ViewMode[] = ["free", "top", "chase"];

/**
 * 관제 화면 왼쪽 패널의 작업 화면(ADR 0042): 로봇이 본 인지 맵을 3D로.
 * 바탕은 사전 스캔 스플랫(있으면), 그 위에 로봇이 찾은 각재·마디와 관절 각으로 움직이는 팔 모델. 마우스로 돌리고 휠로 확대한다.
 * 인식은 /live와 같은 피드(live-store), 작업 상태는 관제와 같은 twin-store. 단계는 서버가 보낸 상태로만 바뀐다.
 */
export function WorkPane({ steps = true, inset = true }: { steps?: boolean; inset?: boolean }) {
  const feed = useLiveStore((s) => s.feed);
  const [view, setView] = useState<ViewMode>("free");
  // 사진 같은 바탕을 쓸지는 설정에 남는다(/settings와 같은 값, ADR 0053): 다시 둘러봐도 · 화면을 새로 열어도 그대로
  const preOn = usePrescanPref((s) => s.on);
  const setPreOn = usePrescanPref((s) => s.set);
  const pre = usePrescan(preOn);
  const c = useTwinStore((s) => (feed?.cell ? s.cells[cellKey(feed.site, feed.cell)] : undefined));
  // 지도 프레임의 기둥 이름을 코너 찾기 이름(A·B·C)에 맞춘다: 고른 구역과 지도에 칠하는 자리가 같게
  const map = feed?.worldRx?.map;
  const corners = feed?.cornersRx && feed.cornersRx.map_id === map?.map_id ? feed.cornersRx.corners : null;
  const around = useMemo(() => {
    const a = feed?.around ?? null;
    return a?.frame ? { ...a, frame: renameFrame(a.frame, frameNames(map?.frame?.joints, corners)) } : a;
  }, [feed?.around, map, corners]);
  const picked = useCornerPick((s) => pickedFor(s.picks, feed?.cell, c?.task?.task_id)); // 훅은 아래 return null보다 먼저(피드가 잠깐 비면 훅 순서가 바뀌어 죽었다)
  if (!feed?.scene) return null;
  const task = cellVisualState(c);
  // 프레임 연결부 작업(ADR 0043): 서버가 고른 연결부와 용접 진행
  const progress = c?.progress?.task_id === c?.task?.task_id ? (c?.progress?.progress ?? 0) : 0;
  const demo = jointDemoFor(feed.site, feed.cell ?? "");
  const work = jointWork(c?.proposal, c?.task, progress, demo?.weld_windows, picked);
  const armJoints = feed.armJoints ?? demoArm(around, feed.yawDeg, work, work?.phase === "running" ? progress : work?.phase === "done" ? 1 : 0, demo?.weld_windows ?? []);
  const video = work && demo?.video ? demo.video : null;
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
            world={feed.scene === feed.around && around ? around : feed.scene}
            mode={view}
            around={around}
            showLive={!!feed.world}
            look={look}
            photo={feed.photo}
            splat={splat}
            seen={pre.splat ? 0 : undefined}
            frameStyle={pre.splat ? "wire" : "solid"}
            prescanArm={prescanArm(pre.splat) ?? (feed.armJoints ? ARM_SHAPE : null)}
            armYawDeg={feed.yawDeg}
            armJoints={armJoints}
            jointWork={work}
            measures={MEASURES}
            rewatch={feed.rewatch}
            rewatchLive={feed.rewatchLive}
          />
        </Canvas>
        <div className="work-badge" data-stale={stale ? "1" : "0"}>
          {stale ? (feed.armJoints ? "미리 만든 지도 · 팔은 실시간" : "지도만 · 지금 화면 없음") : `실시간 · ${feed.fps ? feed.fps.toFixed(1) + "장/초" : "받는 중"}`}
        </div>
        {inset && (
        <aside className="work-inset" data-video={video ? "1" : "0"}>
          {video && work ? (
            <DemoVideo url={video.url} duration={video.duration_s} phase={work.phase} progress={progress} />
          ) : feed.frameUrl ? (
            <img src={feed.frameUrl} alt="팔 카메라 영상" />
          ) : (
            <div>카메라 영상 없음</div>
          )}
          <span>{video ? "팔 카메라 · 현장 녹화" : "팔 카메라"}</span>
        </aside>
        )}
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
            title="폰으로 미리 찍어 만든 사진 같은 바탕(주위 인지 · 사전 준비 › 외부 영상 추가에서 만든다)"
            data-testid="work-prescan"
            onClick={() => setPreOn(!preOn)}
          >
            {pre.state === "loading" ? "사전 스캔 읽는 중…" : pre.state === "missing" ? "사전 스캔 없음" : "사전 스캔"}
          </button>
        </div>
        {view === "free" && <div className="work-tip">끌어서 돌리기 · 휠로 확대 · 오른쪽 단추로 옮기기</div>}
        {work?.id && (
          <div className="work-job" data-phase={work.phase} data-testid="work-job">
            <b>{work.corners ? `구역 ${work.id}` : `연결부 ${work.id} · ${AT_KO[work.at]}`}</b>
            <span>{(work.by === "operator" ? CORNER_PHASE_KO : JOINT_PHASE_KO)[work.phase]}{work.phase === "running" ? ` · ${Math.round(work.seam * 100)}%` : ""}</span>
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
            <button type="button" className="btn btn-secondary" disabled={!canScan} onClick={() => feed.scan("around")} data-testid="work-btn-scan">
              {feed.looking ? "대상 바라보는 중…" : feed.scanning ? `둘러보는 중 ${feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) + "%" : ""}` : "주변 둘러보기"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

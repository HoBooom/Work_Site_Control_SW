import { Canvas } from "@react-three/fiber";
import { useState } from "react";
import { TOPIC_PREFIX, type WorldPhoto } from "../contracts/messages.gen";
import {
  type Look,
  LOOK_KO,
  LOOKS,
  parseLook,
  parseView,
  pickLook,
  SUPPORT_KO,
  SUPPORT_PAINT,
  type SupportKind,
  VIEW_KO,
  type ViewMode,
} from "./live-look";
import { armTool } from "./live-arm";
import { prescanArm, usePrescan } from "./use-prescan";
import { useLiveFeed } from "./use-live-feed";
import { ModeNav } from "../app/ModeNav";
import { CHANGE_COLORS, COLORS, LiveWorld3D } from "./LiveWorld3D";
import { changeSummary, POSE_KO, REWATCH_STATUS_KO } from "./live-rewatch";
import "./live.css";

/**
 * 실시간 인식 화면(/live, ADR 0018). 테슬라 자율주행 화면처럼 실제 카메라가 인지한 세계를 그대로 보여 준다.
 * 받는 것: innoworks/{site}/{cell}/map(지금 장면, Spark의 reality/live.py), world(작업 전 둘러보기 지도, reality/world.py, ADR 0019),
 * arm/frame(원본 영상), arm/status(팔 단계), alarm(명령 거부).
 * 보내는 것은 '주변 둘러보기'(cmd/scan) 하나다. 서버에만 보내고, 화면은 팔·지도가 보낸 것을 받은 뒤에 바뀐다.
 *   /live                     기본 사이트의 첫 셀. 실물은 MIC 브로커에 붙은 개발 서버(VITE_BROKER_URL)로 연다
 *   /live?site=…&cell=…       다른 셀. 시연(가상 팔)의 지도도 같은 토픽이라 그대로 그린다
 */

const PHASE_KO: Record<string, string> = {
  live: "실시간 인식",
  world: "주변 지도",
  scanning: "훑는 중",
  tracking: "작업 중",
  ready: "지도 완성",
};
const ARM_KO: Record<string, string> = {
  searching: "선 찾는 중",
  waiting: "승인 대기",
  running: "용접 중",
  idle: "대기",
  scanning: "둘러보는 중",
};
const SCALE_KO: Record<string, string> = {
  laser: "레이저 삼각측량",
  plane: "작업대까지 거리(관절 자세)",
  model: "모델 그대로(믿기 어렵다)",
  sim: "가상 렌더러",
  arm: "팔 길이(관절 자세 + 작업대)",
};

const LOOK_TIP: Record<Look, string> = {
  shape: "인식한 점과 덩어리를 그대로 그린다",
  photo: "둘러보며 찍은 실제 사진을 인식한 형태 위에 입힌다",
  splat:
    "둘러보며 찍은 사진으로 학습한 가우시안 스플랫을 그린다(형태가 인식과 다를 수 있다)",
  hybrid:
    "책상은 사진, 물체는 인식한 덩어리와 책상 위로 솟은 스플랫, 우리 팔은 모델로 그린다. 표식과 숫자는 인식 값 그대로다",
};
const LOOK_WAIT =
  "이 지도의 것이 아직 오지 않았다(둘러보기가 끝난 뒤 만들어진다)";

export default function LivePage() {
  const {
    site,
    cell,
    yawDeg,
    rx,
    armJoints,
    armStep,
    notice,
    frameUrl,
    frameAt,
    armPhase,
    conn,
    now,
    brokerUrl,
    around,
    aligned,
    world,
    scene,
    photo,
    splat,
    scanning,
    looking,
    look: lookPose,
    scan,
    lat,
    stale,
    fps,
    targets,
    others,
    namedText,
    targetName,
    rewatch,
    rewatchLive,
    targetState,
    targetLost,
  } = useLiveFeed();
  // 화각 칸 다시 보기(ADR 0028): 기본으로 켠다. ?fov=0 이면 예전 화면(지도를 제 색으로)
  const [fov, setFov] = useState(
    () => new URLSearchParams(window.location.search).get("fov") !== "0",
  );
  const rw = fov ? rewatch : null;
  // 출처 겹(ADR 0025): 주소 ?trust=1 또는 버튼
  const [trust, setTrust] = useState(
    () => new URLSearchParams(window.location.search).get("trust") === "1",
  );
  // 작업 자세 미리 보기(ADR 0025): 주소 ?preview=1 또는 버튼. 보는 방법 '미리 보기'는 그 손목 카메라로 본다
  const [ghost, setGhost] = useState(
    () => new URLSearchParams(window.location.search).get("preview") === "1",
  );
  const [look, setLook] = useState<Look>(() =>
    parseLook(new URLSearchParams(window.location.search).get("look")),
  );
  const [mode, setMode] = useState<ViewMode>(() => {
    // 주소로 보는 방법을 정할 수 있다(?view=top): 같은 자리에서 모습만 바꿔 견줄 때
    const q = new URLSearchParams(window.location.search);
    return parseView(q.get("view"), parseLook(q.get("look")));
  });
  // 사전 스캔 바탕(ADR 0040): 켜면 로봇의 스플랫 대신 바깥에서 찍어 만든 스플랫을 그린다. 주소 ?prescan=1
  const [prescanOn, setPrescanOn] = useState(() => new URLSearchParams(window.location.search).get("prescan") === "1");
  const pre = usePrescan(prescanOn);
  const shownSplat = pre.splat ?? splat;
  const shownLook = pickLook(look, { photo: !!photo, splat: !!shownSplat });

  return (
    <>
      <div className="live-nav">
        <ModeNav current="live" />
      </div>
      <div className="live has-nav" data-testid="live-page">
        <div className="live-canvas">
          {trust && photo?.support_png && shownLook !== "shape" && (
            <SupportLegend photo={photo} />
          )}
          {scene ? (
            <Canvas
              shadows
              camera={{
                fov: 45,
                near: 0.002,
                far: 5,
                position: [0.25, -0.25, 0.2],
              }}
              dpr={[1, 2]}
            >
              <LiveWorld3D
                world={scene}
                mode={mode}
                around={around}
                showLive={!!world}
                look={shownLook}
                photo={photo}
                splat={shownSplat}
                seen={pre.splat ? 0 : undefined}
                frameStyle={pre.splat ? "wire" : "solid"}
                prescanArm={prescanArm(pre.splat)}
                armYawDeg={yawDeg}
                armJoints={armJoints}
                trust={trust}
                preview={ghost || mode === "preview"}
                rewatch={rw}
                rewatchLive={fov && rewatchLive}
              />
            </Canvas>
          ) : (
            <div className="live-empty">
              <div className="live-empty-title">인식 결과를 기다린다</div>
              <div className="live-empty-sub">
                {conn === "connected"
                  ? `${TOPIC_PREFIX}/${site}/${cell}/map 이 아직 오지 않았다. Spark에서 reality/live.py가 도는지 본다`
                  : `브로커에 붙는 중: ${brokerUrl}`}
              </div>
            </div>
          )}
        </div>

        <header className="live-top">
          <div>
            <div className="live-title">
              {looking
                ? "대상 바라보는 자세로"
                : scanning
                ? "주변 둘러보는 중"
                : world
                  ? (PHASE_KO[world.phase] ?? world.phase)
                  : around
                    ? PHASE_KO.world
                    : "실시간 인식"}
            </div>
            <div className="live-sub">
              {site} · {cell}
              {armPhase ? ` · 팔 ${ARM_KO[armPhase] ?? armPhase}` : ""}
            </div>
          </div>
          <div className="live-pills">
            <span
              className={`live-pill ${conn === "connected" ? "ok" : "warn"}`}
            >
              {conn === "connected" ? "연결됨" : "연결 중"}
            </span>
            <span className="live-pill">
              {fps ? `${fps.toFixed(1)} 장/초` : "— 장/초"}
            </span>
            {scanning && (
              <span className="live-pill ok">
                {looking ? "바라보기 자세로 가는 중" : `둘러보기 ${armStep.step ?? ""}`}
                {armStep.progress != null
                  ? ` · ${Math.round(armStep.progress * 100)}%`
                  : ""}
              </span>
            )}
            {lookPose && !scanning && (
              <span
                className={`live-pill ${lookPose.status === "ok" ? "" : "warn"}`}
                data-testid="live-look"
                title={lookPose.message ?? undefined}
              >
                {lookPose.status === "ok"
                  ? `${lookPose.label ?? "대상"} 바라보기 자세 · ${Math.round(lookPose.distance_mm ?? 0)}mm`
                  : lookPose.status === "no_target"
                    ? "바라볼 대상 없음 · 시작 자세에 둔다"
                    : "대상이 팔 범위 밖 · 시작 자세에 둔다"}
              </span>
            )}
            {targetLost && (
              <span
                className="live-pill warn"
                data-testid="live-target-lost"
                title="지도의 대상이 있던 자리가 비었다. 서버가 팔이 쉴 때 스스로 다시 둘러보기를 시킨다(ADR 0031)"
              >
                {targetState?.label ?? targetName ?? "대상"} 사라짐 ·{" "}
                {scanning ? "다시 둘러보는 중" : "다시 둘러보기 대기"}
              </span>
            )}
            {around && !scanning && (
              <span className="live-pill">
                주변 지도 {around.viewPoses.length}곳
                {aligned ? "" : world ? "" : " · 지금 장면은 팔이 움직여 따로"}
              </span>
            )}
            {rw && (
              <span
                className={`live-pill ${rw.status === "ok" && rewatchLive ? "ok" : "warn"}`}
                data-testid="live-rewatch"
                title={rw.message ?? undefined}
              >
                {rewatchLive || rw.status !== "ok"
                  ? REWATCH_STATUS_KO[rw.status]
                  : "화각 멈춤"}
                {rw.poseSource ? ` · ${POSE_KO[rw.poseSource]}` : ""}
                {rw.stats.judged === false ? " · 깊이 흔들림(판단 쉼)" : ""}
                {` · ${changeSummary(rw)}`}
              </span>
            )}
            <span className="live-pill">
              지연{" "}
              {lat?.latencyMs != null
                ? `${(lat.latencyMs / 1000).toFixed(2)} s`
                : "—"}
            </span>
          </div>
        </header>

        {notice && now - notice.at < 6000 && (
          <div className="live-notice" role="status">
            {notice.text}
          </div>
        )}

        {rx && stale && !scanning && (
          <div className="live-stale" role="alert">
            인식이 멈췄다 · 마지막 장면 {Math.round((lat?.ageMs ?? 0) / 1000)}초
            전
          </div>
        )}

        <aside className="live-inset">
          {frameUrl ? (
            <img src={frameUrl} alt="팔 카메라 원본 영상" />
          ) : (
            <div className="live-inset-empty">영상 없음</div>
          )}
          <div className="live-inset-label">
            팔 카메라 원본
            {frameAt
              ? ` · ${Math.max(0, (now - frameAt) / 1000).toFixed(1)} s 전`
              : ""}
          </div>
        </aside>

        <footer className="live-bottom">
          <div className="live-legend">
            <span>
              <i style={{ background: COLORS.seam }} />
              용접할 자리
            </span>
            <span>
              <i style={{ background: COLORS.target }} />
              대상 {targets}
              {targetName ? ` (${targetName})` : ""}
            </span>
            <span>
              <i style={{ background: COLORS.object }} />
              주변 물체 {others}
              {namedText ? ` (${namedText})` : ""}
            </span>
            {/* 실물 팔은 막대 끝단이다(ADR 0034): 레이저는 가상 팔 시연이거나 레이저 점이 보일 때만 알린다 */}
            {armTool(around ?? world ?? null, new URLSearchParams(window.location.search).get("tool")) === "laser" || world?.laser ? (
              <span>
                <i style={{ background: COLORS.laser }} />
                레이저{world?.laser ? "" : " (안 보임)"}
              </span>
            ) : (
              <span data-testid="live-tool-rod">
                <i style={{ background: COLORS.laser }} />
                막대 끝
              </span>
            )}
            {rw && (
              <>
                <span>
                  <i className="live-chip-fov" />
                  지금 화각 · 지도(본 곳만 스플랫)
                </span>
                <span>
                  <i style={{ background: CHANGE_COLORS.added }} />
                  새로 생김
                </span>
                <span>
                  <i
                    className="live-chip-dash"
                    style={{ borderColor: CHANGE_COLORS.removed }}
                  />
                  없어짐
                </span>
              </>
            )}
          </div>
          <div className="live-facts">
            {world?.cameraHeightMm != null && (
              <span>카메라 높이 {world.cameraHeightMm} mm</span>
            )}
            {world?.scaleSource && (
              <span>
                배율 {SCALE_KO[world.scaleSource] ?? world.scaleSource}
              </span>
            )}
            {world?.modelVersion && (
              <span>깊이 {world.modelVersion.split("/").pop()}</span>
            )}
            {around?.scaleSource && (
              <span>
                주변 지도 배율{" "}
                {SCALE_KO[around.scaleSource] ?? around.scaleSource}
                {around.depthSource ? ` · ${around.depthSource}` : ""}
              </span>
            )}
          </div>
          <button
            type="button"
            className="live-scan"
            disabled={conn !== "connected" || scanning || !cell}
            onClick={() => scan()}
            title="팔을 여러 방향으로 돌려 주위를 찍고 주변 지도를 만든다(작업 중이 아닐 때만)"
          >
            {looking ? "바라보기 자세로…" : scanning ? "둘러보는 중…" : "주변 둘러보기"}
          </button>
          {around && (
            <div className="live-modes" role="group" aria-label="보이는 모습">
              {LOOKS.map((l) => {
                // 혼합은 재료가 덜 와도 온 것만으로 그린다(사진만, 또는 덩어리만)
                const ready =
                  l === "shape" ||
                  l === "hybrid" ||
                  (l === "photo" ? !!photo : !!shownSplat);
                return (
                  <button
                    key={l}
                    type="button"
                    className={shownLook === l ? "on" : ""}
                    disabled={!ready}
                    onClick={() => setLook(l)}
                    title={ready ? LOOK_TIP[l] : LOOK_WAIT}
                  >
                    {LOOK_KO[l]}
                  </button>
                );
              })}
            </div>
          )}
          {around && (
            <div className="live-modes" role="group" aria-label="바탕">
              <button
                type="button"
                className={prescanOn ? "on" : ""}
                data-testid="live-prescan"
                onClick={() => {
                  // 스플랫을 그리는 모습이 아니면 스플랫으로 바꿔 준다(인식 그대로·사진 입히기는 스플랫을 그리지 않는다)
                  if (!prescanOn && (shownLook === "shape" || shownLook === "photo")) setLook("splat");
                  setPrescanOn(!prescanOn);
                }}
                title="바깥에서 폰으로 한 번 돌며 찍어 만든 스플랫을 바탕으로 깐다(ADR 0040). 각재·마디·숫자는 로봇 지도의 값 그대로다"
              >
                {pre.state === "loading" ? "사전 스캔 읽는 중…" : pre.state === "missing" ? "사전 스캔 없음" : "사전 스캔"}
              </button>
            </div>
          )}
          {around && shownLook === "hybrid" && targets > 0 && (
            <div className="live-modes" role="group" aria-label="작업 자세">
              <button
                type="button"
                className={ghost ? "on" : ""}
                aria-pressed={ghost}
                onClick={() => setGhost((g) => !g)}
                title="대상 위로 갈 팔 자세를 파랗게 비쳐 그린다(팔은 움직이지 않는다). '미리 보기'로 그 손목 카메라가 볼 것을 본다"
              >
                작업 자세
              </button>
            </div>
          )}
          {around && photo?.support_png && shownLook !== "shape" && (
            <div className="live-modes" role="group" aria-label="출처">
              <button
                type="button"
                className={trust ? "on" : ""}
                aria-pressed={trust}
                onClick={() => setTrust((t) => !t)}
                title="책상 위에 둘러보기가 덜 본 곳·메운 곳·생성한 곳·못 본 곳을 칠한다. 칠하지 않은 곳은 세 시점 넘게 본 곳이다"
              >
                출처 표시
              </button>
            </div>
          )}
          {around && (
            <div className="live-modes" role="group" aria-label="실시간 화각">
              <button
                type="button"
                className={fov ? "on" : ""}
                aria-pressed={fov}
                onClick={() => setFov((f) => !f)}
                title="손목 카메라가 지금 보는 칸을 지금 색으로 지도 위에 얹어 다시 본다(지도는 제 색, 예전 회색은 ?grey=1). 지도와 달라진 곳(새로 생김·없어짐)을 표시한다"
              >
                실시간 화각
              </button>
            </div>
          )}
          <div className="live-modes" role="group" aria-label="보는 방법">
            {(["follow", "chase", "top", "free", "preview"] as ViewMode[]).map(
              (m) => (
                <button
                  key={m}
                  type="button"
                  className={mode === m ? "on" : ""}
                  // 뒤 위에서 보기는 팔 밑동을 알아야 한다(둘러보기 지도가 있을 때)
                  disabled={
                    (m === "chase" && !around?.base) ||
                    (m === "preview" &&
                      !(around?.base && shownLook === "hybrid" && targets > 0))
                  }
                  onClick={() => setMode(m)}
                  title={
                    m === "chase"
                      ? "팔 밑동 뒤 위에서 팔 너머로 작업 자리를 내려다본다"
                      : m === "preview"
                        ? "작업 자세에서 손목 카메라가 볼 것을 지도로 그린다(생성 없음: 찍은 것과 인식만). 출처 표시와 함께 보면 못 본 곳을 안다"
                        : undefined
                  }
                >
                  {VIEW_KO[m]}
                </button>
              ),
            )}
          </div>
        </footer>
      </div>
    </>
  );
}

/** 출처 겹의 범례(ADR 0025): 종류마다 색 견본 + 이름 + 사진 네모 안의 몫. 색만이 아니라 빗금과 이름으로도 가른다 */
function SupportLegend({ photo }: { photo: WorldPhoto }) {
  const seen3 = photo.seen3_pct ?? 0;
  const seen = photo.seen_pct ?? 0;
  const filled = photo.filled_pct ?? 0;
  const generated = photo.generated_pct ?? 0;
  const rows: [SupportKind, number][] = [
    ["seen", seen3],
    ["few", Math.max(0, seen - seen3)],
    ["filled", filled],
    ["generated", generated],
    ["none", Math.max(0, 100 - seen - filled - generated)],
  ];
  return (
    <div className="live-trust" data-testid="live-trust" aria-label="출처 범례">
      <div className="live-trust-title">책상 면의 출처</div>
      {rows.map(([k, v]) => {
        const p = k === "seen" ? null : SUPPORT_PAINT[k];
        return (
          <div key={k} className="live-trust-row">
            <span
              className={`live-trust-chip${p?.stripes ? " striped" : ""}`}
              style={
                p
                  ? {
                      backgroundColor: `rgba(${p.rgb.join(",")},${Math.min(1, p.alpha + 0.3)})`,
                    }
                  : undefined
              }
            />
            <span className="live-trust-name">{SUPPORT_KO[k]}</span>
            <span className="live-trust-pct">{v.toFixed(1)}%</span>
          </div>
        );
      })}
      <div className="live-trust-note">
        {generated > 0
          ? "생성한 곳은 그럴듯하게 지어 낸 모습이다. 대상·이음선·높이는 어느 경우에나 인식 값이다"
          : "생성한 곳 없음: 보이는 것은 모두 찍은 사진과 인식에서 왔다"}
      </div>
    </div>
  );
}

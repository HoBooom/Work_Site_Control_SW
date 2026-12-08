import { Canvas } from "@react-three/fiber";
import mqtt from "mqtt";
import { useEffect, useMemo, useRef, useState } from "react";
import { TOPIC_PREFIX, type LiveMap } from "../contracts/messages.gen";
import { defaultBrokerUrl } from "../bus/mqtt-bus";
import { defaultSite, loadSiteConfig } from "../scene/site-configs";
import { validatePayload } from "../bus/validate";
import { decodeMap } from "../scene/live-map";
import {
  alignToCamera,
  buildWorld,
  latency,
  STALE_MS,
  worldBase,
} from "./live-world";
import { COLORS, LiveWorld3D, type ViewMode } from "./LiveWorld3D";
import "./live.css";

/**
 * 실시간 인식 화면(/live, ADR 0018). 테슬라 자율주행 화면처럼 실제 카메라가 인지한 세계를 그대로 보여 준다.
 * 받는 것: innoworks/{site}/{cell}/map(지금 장면, Spark의 reality/live.py), world(작업 전 둘러보기 지도, reality/world.py, ADR 0019),
 * arm/frame(원본 영상), arm/status(팔 단계), alarm(명령 거부).
 * 보내는 것은 '주변 둘러보기'(cmd/scan) 하나다. 서버에만 보내고, 화면은 팔·지도가 보낸 것을 받은 뒤에 바뀐다.
 *   /live                     기본 사이트의 첫 셀. 실물은 MIC 브로커에 붙은 개발 서버(VITE_BROKER_URL)로 연다
 *   /live?site=…&cell=…       다른 셀. 시연(가상 팔)의 지도도 같은 토픽이라 그대로 그린다
 */
interface Received {
  map: LiveMap;
  at: number;
}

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

/** ?site=&cell= . 없으면 기본 사이트와 그 첫 셀(site-config에서 읽는다) */
function useParams(): { site: string; cell: string | null } {
  const q = useMemo(() => new URLSearchParams(window.location.search), []);
  const site = q.get("site") ?? defaultSite() ?? "";
  const [cell, setCell] = useState<string | null>(q.get("cell"));
  useEffect(() => {
    if (cell || !site) return;
    loadSiteConfig(site)
      .then((c) => setCell(c.cells[0]?.id ?? null))
      .catch(() => setCell(null));
  }, [site, cell]);
  return { site, cell };
}

export default function LivePage() {
  const { site, cell } = useParams();
  const [rx, setRx] = useState<Received | null>(null);
  const [worldRx, setWorldRx] = useState<Received | null>(null);
  const [armStep, setArmStep] = useState<{
    progress: number | null;
    step: string | null;
  }>({ progress: null, step: null });
  const [notice, setNotice] = useState<{ text: string; at: number } | null>(
    null,
  );
  const lastMove = useRef(0);
  const client = useRef<mqtt.MqttClient | null>(null);
  const operator = useMemo(
    () => `op-live-${Math.random().toString(16).slice(2, 8)}`,
    [],
  );
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [frameAt, setFrameAt] = useState(0);
  const [armPhase, setArmPhase] = useState<string | null>(null);
  const [conn, setConn] = useState<"connecting" | "connected" | "reconnecting">(
    "connecting",
  );
  const [mode, setMode] = useState<ViewMode>("chase");
  const [now, setNow] = useState(Date.now());
  const rate = useRef<number[]>([]);
  const lastUrl = useRef<string | null>(null);
  const brokerUrl = useMemo(defaultBrokerUrl, []);

  useEffect(() => {
    if (!cell) return;
    const base = `${TOPIC_PREFIX}/${site}/${cell}/`;
    const c = mqtt.connect(brokerUrl, {
      clientId: `live-web-${Math.random().toString(16).slice(2, 10)}`,
      reconnectPeriod: 1000,
      connectTimeout: 5000,
    });
    c.on("connect", () => {
      setConn("connected");
      c.subscribe(
        [
          base + "map",
          base + "world",
          base + "arm/frame",
          base + "arm/status",
          base + "alarm",
        ],
        {
          qos: 0,
        },
      );
    });
    c.on("reconnect", () => setConn("reconnecting"));
    client.current = c;
    c.on("message", (topic, buf) => {
      const name = topic.slice(base.length);
      const at = Date.now();
      if (name === "arm/frame") {
        const url = URL.createObjectURL(
          new Blob([buf as BlobPart], { type: "image/jpeg" }),
        );
        if (lastUrl.current) URL.revokeObjectURL(lastUrl.current);
        lastUrl.current = url;
        setFrameUrl(url);
        setFrameAt(at);
        return;
      }
      if (!buf.length) return;
      let p: unknown;
      try {
        p = JSON.parse(new TextDecoder().decode(buf));
      } catch {
        return;
      }
      if (name === "map" || name === "world") {
        const err = validatePayload(name, p);
        if (err) {
          console.warn(`[live] ${name} 형식 오류 → 버림:`, err);
          return;
        }
        if (name === "world") {
          setWorldRx({ map: p as LiveMap, at });
          return;
        }
        rate.current = [...rate.current.filter((t) => at - t < 5000), at];
        setRx({ map: p as LiveMap, at });
      } else if (name === "arm/status") {
        const st = p as { phase?: string; progress?: number; step?: string };
        // 팔이 움직이면(용접·둘러보기) 지금 장면의 카메라는 둘러보기 시작 자세가 아니다
        if (st.phase === "running" || st.phase === "scanning")
          lastMove.current = at;
        setArmPhase(st.phase ?? null);
        setArmStep({ progress: st.progress ?? null, step: st.step ?? null });
      } else if (name === "alarm") {
        const al = p as { code?: string; message?: string };
        if (al.code === "CMD_REJECTED" && al.message?.startsWith("scan"))
          setNotice({ text: al.message, at });
      }
    });
    return () => {
      client.current = null;
      c.end(true);
      if (lastUrl.current) URL.revokeObjectURL(lastUrl.current);
    };
  }, [brokerUrl, site, cell]);

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, []);

  // 둘러보기 지도(ADR 0019)가 있으면 그것을 바탕으로 깔고, 팔 밑동을 작업 자리 원점으로 둔다.
  // 둘러보기가 끝난 뒤 팔이 움직이지 않았으면 팔은 시작 자세에 있다: 지금 장면을 그 카메라에 맞춰 겹친다
  const around = useMemo(() => {
    if (!worldRx) return null;
    const b = worldBase(worldRx.map);
    return buildWorld(
      worldRx.map,
      decodeMap(worldRx.map),
      b ? { origin: b } : {},
    );
  }, [worldRx]);
  // 실물의 지금 장면(phase live)은 카메라 기준으로 놓인다(사이트 좌표의 셀 자리). 가상 팔 지도(scanning·tracking)는 이미 사이트 좌표다
  const camRelative = rx?.map.phase === "live";
  const aligned =
    !!worldRx &&
    !!rx &&
    camRelative &&
    worldRx.map.phase === "ready" &&
    lastMove.current < worldRx.at &&
    !!worldRx.map.camera &&
    !!rx.map.camera;
  const world = useMemo(() => {
    if (!rx) return null;
    if (!worldRx) return buildWorld(rx.map);
    const b = worldBase(worldRx.map) ?? undefined;
    const live = decodeMap(rx.map);
    if (!camRelative) return buildWorld(rx.map, live, { origin: b });
    if (!aligned) return null;
    const home = decodeMap(worldRx.map).camera;
    return buildWorld(rx.map, live, {
      origin: b,
      xf: live.camera && home ? alignToCamera(live.camera, home) : undefined,
    });
  }, [rx, worldRx, aligned, camRelative]);
  const scene = world ?? around;
  const scanning = armPhase === "scanning";
  const scan = () => {
    const c = client.current;
    if (!c || !cell) return;
    const cmd_id = crypto.randomUUID();
    c.publish(
      `${TOPIC_PREFIX}/${site}/${cell}/cmd/scan`,
      JSON.stringify({ v: 1, ts: Date.now(), cmd_id, operator }),
      { qos: 1 },
    );
    setNotice({ text: "둘러보기를 요청했다(서버 → 팔)", at: Date.now() });
  };
  const lat = rx ? latency(rx.map.ts, rx.at, now) : null;
  const stale = !rx || (lat?.ageMs ?? 0) > STALE_MS;
  const recent = rate.current.filter((t) => now - t < 5000);
  const fps =
    recent.length >= 2
      ? (recent.length - 1) / ((recent[recent.length - 1] - recent[0]) / 1000)
      : 0;
  const objs = [
    ...(around?.objects ?? []),
    ...(world && around ? [] : (world?.objects ?? [])),
  ];
  const targets = objs.filter((o) => o.kind === "target").length;
  const others = objs.length - targets;
  // 인식 모델이 이름을 붙인 물체(둘러보기 지도 2판): "의자 2 · 전선 1"처럼 모아 보여 준다
  const named = new Map<string, number>();
  for (const o of objs)
    if (o.label && o.kind !== "target")
      named.set(o.label, (named.get(o.label) ?? 0) + 1);
  const namedText = [...named].map(([k, v]) => `${k} ${v}`).join(" · ");
  const targetName = objs.find((o) => o.kind === "target")?.label ?? null;

  return (
    <div className="live" data-testid="live-page">
      <div className="live-canvas">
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
            {scanning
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
          <span className={`live-pill ${conn === "connected" ? "ok" : "warn"}`}>
            {conn === "connected" ? "연결됨" : "연결 중"}
          </span>
          <span className="live-pill">
            {fps ? `${fps.toFixed(1)} 장/초` : "— 장/초"}
          </span>
          {scanning && (
            <span className="live-pill ok">
              둘러보기 {armStep.step ?? ""}
              {armStep.progress != null
                ? ` · ${Math.round(armStep.progress * 100)}%`
                : ""}
            </span>
          )}
          {around && !scanning && (
            <span className="live-pill">
              주변 지도 {around.viewPoses.length}곳
              {aligned ? "" : world ? "" : " · 지금 장면은 팔이 움직여 따로"}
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
          <span>
            <i style={{ background: COLORS.laser }} />
            레이저{world?.laser ? "" : " (안 보임)"}
          </span>
        </div>
        <div className="live-facts">
          {world?.cameraHeightMm != null && (
            <span>카메라 높이 {world.cameraHeightMm} mm</span>
          )}
          {world?.scaleSource && (
            <span>배율 {SCALE_KO[world.scaleSource] ?? world.scaleSource}</span>
          )}
          {world?.modelVersion && (
            <span>깊이 {world.modelVersion.split("/").pop()}</span>
          )}
          {around?.scaleSource && (
            <span>
              주변 지도 배율 {SCALE_KO[around.scaleSource] ?? around.scaleSource}
              {around.depthSource ? ` · ${around.depthSource}` : ""}
            </span>
          )}
        </div>
        <button
          type="button"
          className="live-scan"
          disabled={conn !== "connected" || scanning || !cell}
          onClick={scan}
          title="팔을 여러 방향으로 돌려 주위를 찍고 주변 지도를 만든다(작업 중이 아닐 때만)"
        >
          {scanning ? "둘러보는 중…" : "주변 둘러보기"}
        </button>
        <div className="live-modes" role="group" aria-label="보는 방법">
          {(
            [
              ["chase", "따라 보기"],
              ["top", "위에서"],
              ["free", "돌려 보기"],
            ] as [ViewMode, string][]
          ).map(([m, label]) => (
            <button
              key={m}
              type="button"
              className={mode === m ? "on" : ""}
              onClick={() => setMode(m)}
            >
              {label}
            </button>
          ))}
        </div>
      </footer>
    </div>
  );
}

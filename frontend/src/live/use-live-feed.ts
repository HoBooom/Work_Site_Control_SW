import mqtt from "mqtt";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  TOPIC_PREFIX,
  type CmdScan,
  type LiveMap,
  type WorldPhoto,
  type WorldLive,
  type WorldLook,
  type WorldTarget,
  type WorldSplat,
  type WorldCorners,
} from "../contracts/messages.gen";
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
import { forMap } from "./live-look";
import { loadSnap, snapName } from "./snap";
import { statusJoints } from "./live-arm";
import { buildRewatch, viewLive } from "./live-rewatch";

/**
 * 실시간 인식 피드(ADR 0018~0026). /live(인식 실험)와 /field(현장 대시보드)가 같이 쓴다.
 * 받는 것: innoworks/{site}/{cell}/map(지금 장면), world(둘러보기 지도), world/photo·world/splat(보이는 모습),
 * world/live(화각 칸 다시 보기와 지도 바뀜, ADR 0028), world/look(대상 바라보기 자세, ADR 0029), arm/frame(원본 영상), arm/status(팔 단계), alarm(둘러보기 거부).
 * 보내는 것은 '주변 둘러보기'(cmd/scan) 하나다. 서버에만 보내고, 화면은 팔·지도가 보낸 것을 받은 뒤에 바뀐다.
 */
export interface Received {
  map: LiveMap;
  at: number;
}

/**
 * ?site=&cell= . 없으면 기본 사이트와 그 첫 셀(site-config에서 읽는다).
 * yawDeg: 그 셀이 사이트에서 돌아 있는 각(cell pose). 지도 쪽(reality/perceive.py SitePlace)이 팔 밑동 좌표를 이만큼 돌려 사이트에 놓는다
 */
export function useLiveParams(): {
  site: string;
  cell: string | null;
  yawDeg: number;
} {
  const q = useMemo(() => new URLSearchParams(window.location.search), []);
  const site = q.get("site") ?? defaultSite() ?? "";
  const [cell, setCell] = useState<string | null>(q.get("cell"));
  const [yawDeg, setYawDeg] = useState(0);
  useEffect(() => {
    if (!site) return;
    loadSiteConfig(site)
      .then((c) => {
        const mine = c.cells.find((x) => x.id === cell) ?? c.cells[0];
        if (!cell) setCell(mine?.id ?? null);
        setYawDeg(mine?.pose.yaw_deg ?? 0);
      })
      .catch(() => {
        if (!cell) setCell(null);
      });
  }, [site, cell]);
  return { site, cell, yawDeg };
}

/**
 * liveMap=false: 실시간 지도(map, Spark live.py 초당 몇 장 · 장마다 수백 KB)를 받지 않는다.
 * 관제 화면(/)은 미리 만든 둘러보기 지도(world)만 그린다. 실시간 지도를 받으면 같은 연결로 오는 카메라 영상이 그 뒤에 줄을 서
 * 2~3초 늦었다(2026-12-15 실물: map 1.5MB/s, arm/frame 0.28MB/s).
 */
export function useLiveFeed({ liveMap = true }: { liveMap?: boolean } = {}) {
  const { site, cell, yawDeg } = useLiveParams();
  // 떠 둔 화면(?snap=이름, ADR 0031): 브로커 대신 data/snaps의 한 벌을 읽는다(지도 비교 화면)
  const snap = useMemo(() => snapName(), []);
  const [rx, setRx] = useState<Received | null>(null);
  const [worldRx, setWorldRx] = useState<Received | null>(null);
  // 보이는 모습(ADR 0023): 지도 뒤에 따로 오는 사진 지도와 스플랫, 그리고 무엇으로 볼지
  const [photoRx, setPhotoRx] = useState<WorldPhoto | null>(null);
  const [splatRx, setSplatRx] = useState<WorldSplat | null>(null);
  // 화각 칸 다시 보기(ADR 0028)
  const [liveRx, setLiveRx] = useState<{ msg: WorldLive; at: number } | null>(
    null,
  );
  // 대상 바라보기 자세(ADR 0029): 지도가 낸 것. 팔에 보내는 것은 서버다(화면은 알리기만)
  const [lookRx, setLookRx] = useState<WorldLook | null>(null);
  // 지도의 용접 대상이 지금도 제자리에 있나(ADR 0031). lost면 서버가 스스로 다시 둘러보기를 시킨다(화면은 알리기만)
  const [targetRx, setTargetRx] = useState<WorldTarget | null>(null);
  // 둘러보기로 찾은 프레임 코너(world/corners, ADR 0044)
  const [cornersRx, setCornersRx] = useState<WorldCorners | null>(null);
  const [lostMap, setLostMap] = useState<string | null>(null);
  // 팔이 알려 준 관절 각(rad). 혼합 모습의 팔 모델에 쓴다. 쓸 수 없는 값이면 null(그러면 손목 카메라 자세에 맞춘다)
  const [armJoints, setArmJoints] = useState<number[] | null>(null);
  const jointsAt = useRef(0);
  const [armStep, setArmStep] = useState<{
    progress: number | null;
    step: string | null;
    message?: string | null;
  }>({ progress: null, step: null });
  const [asked, setAsked] = useState<CmdScan["preset"] | null>(null);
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
  const [now, setNow] = useState(Date.now());
  const rate = useRef<number[]>([]);
  const lastUrl = useRef<string | null>(null);
  const pendingFrame = useRef<{ buf: Uint8Array; at: number } | null>(null);
  const frameRaf = useRef<number | null>(null);
  // 주소의 ?broker= 가 먼저다(관제 화면과 같은 브로커에 붙는다)
  const brokerUrl = useMemo(() => new URLSearchParams(window.location.search).get("broker") ?? defaultBrokerUrl(), []);

  useEffect(() => {
    if (!cell) return;
    const base = `${TOPIC_PREFIX}/${site}/${cell}/`;
    // 토픽 하나를 화면 상태로 옮긴다(브로커에서 받은 것이든, 떠 둔 화면이든 같은 길)
    const handle = (name: string, buf: Uint8Array, at: number) => {
      if (name === "arm/frame") {
        // 화면이 그릴 수 있을 때 가장 새 장 하나만(밀린 장은 버린다): 화면이 바쁘면 영상이 쌓여 늦어지지 않게
        pendingFrame.current = { buf, at };
        if (frameRaf.current == null)
          frameRaf.current = requestAnimationFrame(() => {
            frameRaf.current = null;
            const f = pendingFrame.current;
            pendingFrame.current = null;
            if (!f) return;
            const url = URL.createObjectURL(new Blob([f.buf as BlobPart], { type: "image/jpeg" }));
            if (lastUrl.current) URL.revokeObjectURL(lastUrl.current);
            lastUrl.current = url;
            setFrameUrl(url);
            setFrameAt(f.at);
          });
        return;
      }
      if (!buf.length) return;
      let p: unknown;
      try {
        p = JSON.parse(new TextDecoder().decode(buf));
      } catch {
        return;
      }
      if (
        name === "map" ||
        name === "world" ||
        name === "world/photo" ||
        name === "world/splat" ||
        name === "world/live" ||
        name === "world/look" ||
        name === "world/target" ||
        name === "world/corners"
      ) {
        const err = validatePayload(name, p);
        if (err) {
          console.warn(`[live] ${name} 형식 오류 → 버림:`, err);
          return;
        }
        if (name === "world/photo") {
          setPhotoRx(p as WorldPhoto);
          return;
        }
        if (name === "world/splat") {
          setSplatRx(p as WorldSplat);
          return;
        }
        if (name === "world/live") {
          setLiveRx({ msg: p as WorldLive, at });
          return;
        }
        if (name === "world/corners") {
          setCornersRx(p as WorldCorners);
          return;
        }
        if (name === "world/look") {
          setLookRx(p as WorldLook);
          return;
        }
        if (name === "world/target") {
          const t = p as WorldTarget;
          setTargetRx(t);
          // 사라짐은 새 지도에서 다시 찾을 때(present)나 새 지도에 대상이 없을 때(no_target)까지 남긴다:
          // 다시 둘러보는 동안 반쯤 된 새 지도가 와도 '왜 둘러보는지'를 화면이 잃지 않게
          if (t.status === "lost") setLostMap(t.map_id);
          else if (t.status === "present" || t.status === "no_target")
            setLostMap(null);
          return;
        }
        if (name === "world") {
          setWorldRx({ map: p as LiveMap, at });
          return;
        }
        rate.current = [...rate.current.filter((t) => at - t < 5000), at];
        setRx({ map: p as LiveMap, at });
      } else if (name === "arm/joints") {
        // 서보를 읽을 때마다 오는 관절 각(초당 10번까지, ADR 0041): 화면의 팔이 이 값으로 움직인다
        const q = statusJoints((p as { joints_deg?: Record<string, number> }).joints_deg, "running");
        if (q) {
          jointsAt.current = at;
          setArmJoints(q);
        }
      } else if (name === "arm/status") {
        const st = p as {
          phase?: string;
          progress?: number;
          step?: string;
          message?: string;
          joints_deg?: Record<string, number>;
        };
        const q = statusJoints(st.joints_deg, st.phase);
        // 같은 자세가 0.5초마다 온다: 값이 바뀔 때만 새로 넣는다. arm/joints가 방금(1초 안) 왔으면 그쪽이 더 새 값이다
        if (at - jointsAt.current > 1000) setArmJoints((prev) =>
          q && prev && q.every((v, i) => Math.abs(v - prev[i]) < 1e-4)
            ? prev
            : q,
        );
        // 팔이 움직이면(용접·둘러보기) 지금 장면의 카메라는 둘러보기 시작 자세가 아니다
        if (st.phase === "running" || st.phase === "scanning")
          lastMove.current = at;
        setArmPhase(st.phase ?? null);
        setArmStep({ progress: st.progress ?? null, step: st.step ?? null, message: st.message ?? null });
      } else if (name === "alarm") {
        const al = p as { code?: string; message?: string };
        if (al.code === "CMD_REJECTED" && al.message?.startsWith("scan"))
          setNotice({ text: al.message, at });
      }
    };
    if (snap) {
      // 떠 둔 화면(ADR 0031): 브로커에 붙지 않고 그때 받은 값을 그대로 넣는다. 시각도 그때로 멈춘다
      let off = false;
      loadSnap(snap)
        .then(({ items, now: t }) => {
          if (off) return;
          setNow(t);
          for (const it of items) handle(it.topic, it.bytes, it.at);
          setConn("connected");
        })
        .catch((e) => setNotice({ text: String(e.message ?? e), at: Date.now() }));
      return () => {
        off = true;
        if (lastUrl.current) URL.revokeObjectURL(lastUrl.current);
      };
    }
    const c = mqtt.connect(brokerUrl, {
      clientId: `live-web-${Math.random().toString(16).slice(2, 10)}`,
      reconnectPeriod: 1000,
      connectTimeout: 5000,
    });
    c.on("connect", () => {
      setConn("connected");
      c.subscribe(
        [
          ...(liveMap ? [base + "map"] : []),
          base + "world",
          base + "world/photo",
          base + "world/splat",
          base + "world/live",
          base + "world/look",
          base + "world/target",
          base + "world/corners",
          base + "arm/frame",
          base + "arm/status",
          base + "arm/joints",
          base + "alarm",
        ],
        {
          qos: 0,
        },
      );
    });
    c.on("reconnect", () => setConn("reconnecting"));
    client.current = c;
    c.on("message", (topic, buf) =>
      handle(topic.slice(base.length), buf as Uint8Array, Date.now()),
    );
    return () => {
      client.current = null;
      c.end(true);
      if (lastUrl.current) URL.revokeObjectURL(lastUrl.current);
      if (frameRaf.current != null) cancelAnimationFrame(frameRaf.current);
      frameRaf.current = null;
    };
  }, [brokerUrl, site, cell, snap, liveMap]);

  useEffect(() => {
    if (snap) return;
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, [snap]);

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
  // 화각 칸 다시 보기: 지금 둘러보기 지도의 것만(map_id가 같을 때), 작업 자리 좌표로
  const rewatch = useMemo(
    () =>
      liveRx && around && worldRx && liveRx.msg.map_id === worldRx.map.map_id
        ? buildRewatch(liveRx.msg, around.origin)
        : null,
    [liveRx, around, worldRx],
  );
  const rewatchAt = liveRx?.at ?? 0;
  const photo = forMap(photoRx, worldRx?.map.map_id);
  const splat = forMap(splatRx, worldRx?.map.map_id);
  const scanning = armPhase === "scanning";
  // 둘러보기가 끝난 뒤 대상 바라보기 자세로 가는 중(arm/status step look, ADR 0029). 팔은 같은 scanning 단계로 알린다
  const looking = scanning && armStep.step === "look";
  const look = lookRx && worldRx && lookRx.map_id === worldRx.map.map_id ? lookRx : null;
  // 지금 화면의 지도에 대한 판단만 쓴다(새 지도가 오면 옛 지도의 '사라짐'은 버린다)
  const targetState =
    targetRx && worldRx && targetRx.map_id === worldRx.map.map_id ? targetRx : null;
  const targetLost = lostMap != null;
  /** 어디까지 둘러보나(ADR 0050): around = 하단부, frame_top = 프레임 상단부까지. 없으면 서버 기본 */
  const scan = (preset?: CmdScan["preset"]) => {
    const c = client.current;
    if (!c || !cell) return;
    const cmd_id = crypto.randomUUID();
    c.publish(
      `${TOPIC_PREFIX}/${site}/${cell}/cmd/scan`,
      JSON.stringify({ v: 1, ts: Date.now(), cmd_id, operator, ...(preset ? { preset } : {}) }),
      { qos: 1 },
    );
    setAsked(preset ?? null);
    setNotice({ text: `${preset === "zones" ? "용접 구역 확인을" : "둘러보기를"} 요청했다(서버 → 팔)`, at: Date.now() });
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

  return {
    cornersRx,
    rewatch,
    rewatchAt,
    rewatchLive: viewLive(rewatch, rewatchAt, now),
    targetState,
    targetLost,
    snap,
    site,
    cell,
    yawDeg,
    rx,
    worldRx,
    armJoints,
    armStep,
    /** 이 화면에서 마지막으로 시킨 둘러보기 */
    asked,
    notice,
    setNotice,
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
    look,
    scan,
    lat,
    stale,
    fps,
    objs,
    targets,
    others,
    namedText,
    targetName,
  };
}

export type LiveFeed = ReturnType<typeof useLiveFeed>;

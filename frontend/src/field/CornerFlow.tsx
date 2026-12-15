import { useEffect, useMemo, useRef, useState } from 'react';
import { useLiveStore } from '../live/live-store';
import type { LiveFeed } from '../live/use-live-feed';
import type { CellVisualState } from '../scene/cell-view';
import type { CellState } from '../store/twin-store';
import { WorkPane } from './WorkPane';
import { CORNER_STEPS, cornerSteps } from './corner-steps';
import { mergeZones, zoneTag, type Zone } from './corner-zones';
import { SeamEditor } from './SeamEditor';
import { scanBlock, scanReply } from './scan-block';
import './corner-flow.css';

/**
 * 로봇 트윈(/) 왼쪽 패널 안의 코너 용접 흐름(ADR 0044 7절). 실물 팔(스파이더 1)을 고르면 한 화면에서
 *   (주위 인지는 사전 준비 화면 /scan, ADR 0046) → 용접 구역 확인 → 관리자 승인 → 용접 진행 → 결과
 * 를 본다. 구역은 여러 개를 골라 고른 순서대로 이어서 용접한다(ADR 0046). ① 3D 인지 맵(관절값이 실시간으로 반영된 팔) ② 손목 카메라 실시간 영상(용접 중이면 아크광) ③ 구역 카드 A·B·C.
 * 카메라·지도·코너는 브로커에서 바로 받고(use-live-feed), 작업 상태·명령은 서버(twin-store)다.
 */

type Pt = [number, number];
/** frontend/public/corner/zones.json: 화면 그림용 정적 정보(계약 메시지가 아니다) */
interface ZoneExamples {
  zones?: Record<string, { arms_mm: number[]; taught?: boolean }>;
}

const STEP_KO: Record<string, string> = { look: '코너 바라보는 자세로', approach: '첫 점으로', weld: '이음새 따라가는 중', rest: '쉬는 자세로' };

/** 지금 작업의 구역 목록: 서버 제안(proposal.corners, 용접 가능 여부)에 코너 인식 결과(world/corners: 길이·사진)를 붙인다 */
export function cornerZones(feed: LiveFeed | null, c: CellState | undefined): { zones: Zone[]; worldReady: boolean; cornersReady: boolean } {
  const world = feed?.worldRx?.map ?? null;
  const cr = feed?.cornersRx && world && feed.cornersRx.map_id === world.map_id ? feed.cornersRx : null;
  const proposal = c?.proposal && c.proposal.task_id === c?.task?.task_id ? c.proposal : null;
  const zones = mergeZones(proposal?.corners, cr?.corners);
  return { zones, worldReady: world?.phase === 'ready', cornersReady: !!cr };
}

function useZoneExamples() {
  const [examples, setExamples] = useState<ZoneExamples | null>(null);
  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}corner/zones.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setExamples, () => setExamples(null));
  }, []);
  return examples;
}

/** ② 손목 카메라 실시간 영상. 카메라가 거꾸로 달려 180° 돌려 보인다. 용접 중이면 브리지가 아크광을 얹은 프레임이 온다 */
export function LiveCam({ zones = [], picked = null, showSeams = false }: { zones?: Zone[]; picked?: string | null; showSeams?: boolean }) {
  const feed = useLiveStore((s) => s.feed);
  if (!feed) return null;
  const running = feed.armPhase === 'running';
  const scanPct = feed.scanning && feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) : null;
  const fs: Pt = [960, 600];
  return (
    <div className="cf-cam" data-testid="live-cam">
      {feed.frameUrl ? (
        <>
          <img className="cf-cam-img" src={feed.frameUrl} alt="손목 카메라 실시간 영상" />
          {showSeams && !running && !feed.scanning && (
            <svg className="cf-cam-svg" viewBox={`0 0 ${fs[0]} ${fs[1]}`} preserveAspectRatio="xMidYMid slice">
              {zones.map((z) => {
                if (!z.path_px || z.path_px.length < 2) return null;
                const p = z.path_px.map(([x, y]) => [fs[0] - 1 - x, fs[1] - 1 - y]); // 영상과 같이 돌린다
                if (!p.some(([x, y]) => x >= 0 && y >= 0 && x < fs[0] && y < fs[1])) return null;
                const n = p[Math.min(1, p.length - 1)];
                return (
                  <g key={z.id} className={`cf-seam ${z.id === picked ? 'on' : ''} ${z.found ? '' : 'miss'}`}>
                    <polyline points={p.map((q) => q.join(',')).join(' ')} />
                    <circle cx={n[0]} cy={n[1]} r={9} />
                    <text x={n[0] + 14} y={n[1] - 12}>
                      {z.id}
                    </text>
                  </g>
                );
              })}
            </svg>
          )}
        </>
      ) : (
        <div className="cf-cam-empty">카메라 영상 기다리는 중</div>
      )}
      <span className="cf-cam-label">② 손목 카메라 · 실시간</span>
      {feed.scanning && <span className="cf-tag">{feed.looking ? '구역 돌아보는 중' : `둘러보기 ${scanPct != null ? `${scanPct}%` : ''}`}</span>}
      {running && <span className="cf-tag cf-tag-hot">용접 중 · {STEP_KO[feed.armStep.step ?? ''] ?? feed.armStep.step ?? ''}</span>}
    </div>
  );
}

/** 첫 둘러보기 전: 지도 자리 */
export function NoMap() {
  const scanning = useLiveStore((s) => !!s.feed?.scanning);
  return (
    <div className="cf-nomap" data-testid="corner-nomap">
      {scanning ? '지도를 쌓는 중…' : '아직 지도가 없다 · 주위 인지(사전 준비) 화면에서 미리 둘러본다'}
    </div>
  );
}

export function CornerFlow({
  task,
  c,
  picked,
  pickedList = picked ? [picked] : [],
  suggested = null,
  onPick,
  pending,
  edit,
  seam,
}: {
  task: CellVisualState;
  c: CellState | undefined;
  /** 마지막으로 고른(또는 지금 용접하는) 구역 */
  picked: string | null;
  /** 고른 구역 전부, 용접 순서 */
  pickedList?: string[];
  /** 서버가 순찰 뒤 제안한 구역이고 사람이 아직 바꾸지 않았다(ADR 0050): 카드에 'AI 제안' */
  suggested?: string | null;
  onPick: (id: string) => void;
  pending: boolean;
  /** 사람이 고친 이음새(이 작업). 그 구역 카드에 '✎ 수정됨'과 고친 선 */
  edit?: { corner: string; path_px: Pt[] };
  /** 경로를 고치는 중이면 초안: ② 자리에 구역 사진과 끌 수 있는 세 점을 보인다 */
  seam?: { path: Pt[]; size: Pt; onChange: (p: Pt[]) => void } | null;
}) {
  const feed = useLiveStore((s) => s.feed);
  const examples = useZoneExamples();
  const { zones, worldReady, cornersReady } = useMemo(() => cornerZones(feed, c), [feed, c]);
  // 순찰은 구역마다 잠깐 선다(팔 상태가 searching으로 돌아온다): 그 사이 단계가 1 ↔ 2로 깜박이지 않게 방금 움직였으면 이어서 '주위 인지'로 본다
  const lastLook = useRef(0);
  if (feed?.looking) lastLook.current = Date.now();
  if (!feed) return null;
  const patrolling = feed.looking || (task === 'idle' && Date.now() - lastLook.current < 2500);
  const steps = cornerSteps({ task, armPhase: patrolling ? 'scanning' : feed.armPhase, worldReady, cornersReady, suggested, looking: patrolling });
  // 주변 둘러보기(순찰, ADR 0050): 언제든 누른다. 서버가 하던 작업을 닫고 구역을 좌우로 돌아본 뒤 다음 구역을 제안한다
  const blocked = scanBlock(task);
  const reply = scanReply(feed.notice, feed.now, feed.armPhase);
  const doing = task === 'running' ? (c?.task?.corner ?? picked) : null;
  const doneN = task === 'running' || task === 'paused' || task === 'estopped' ? (c?.task?.corners_done ?? 0) : task === 'completed' ? pickedList.length : 0;
  // 작업할 용접선: 지금 용접하는(또는 고른 · 제안받은) 구역의 사진 위 이음새(초록). 코너 찾기가 그 둘러보기 사진에 그려 준 것
  const shot = doing ?? picked;
  const shotZone = shot ? zones.find((z) => z.id === shot) : undefined;
  const shotSrc = shot ? zoneSrc(shotZone, examples, shot) : '';
  const shotArms = shotZone?.arms?.length ? shotZone.arms.map((a) => Math.round(a.length_mm)) : ((shot && examples?.zones?.[shot]?.arms_mm) || []);
  const mapAt = feed.worldRx?.map?.phase === 'ready' ? new Date(feed.worldRx.map.ts).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' }) : null;
  return (
    <div className="cf" data-testid="corner-flow">
      <ol className="cf-steps" aria-label="작업 단계" data-testid="corner-steps">
        {CORNER_STEPS.map((s, k) =>
          k === 0 ? (
            // 주위 인지는 따로 둔 사전 준비 화면(ADR 0046): 시연은 오전에 미리 둘러본 지도로 2단계부터
            <li key={s.id} className="cf-step-pre" data-status={steps.current > 0 ? 'done' : 'active'}>
              <a href={`${import.meta.env.BASE_URL}scan`} data-testid="corner-prescan-link" title="주위 인지(사전 준비) 화면 열기">
                <i>{steps.current > 0 ? '✓' : 1}</i>
                <span>{s.title}</span>
                <small>{mapAt ? `사전 준비 · ${mapAt}` : '사전 준비 →'}</small>
              </a>
            </li>
          ) : (
            <li key={s.id} data-status={k < steps.current ? 'done' : k === steps.current ? 'active' : 'todo'}>
              <i>{k < steps.current ? '✓' : k + 1}</i>
              <span>{s.title}</span>
            </li>
          ),
        )}
      </ol>
      <div className="cf-now">
        <div className="cf-headline" data-halted={steps.halted ?? ''} data-testid="corner-headline">
          {steps.headline}
          {task === 'running' && pickedList.length > 1 && doing ? ` · ${doing} (${Math.min(doneN + 1, pickedList.length)}/${pickedList.length})` : ''}
        </div>
        <button type="button" className="cf-scan" disabled={feed.conn !== 'connected' || feed.scanning || !!blocked} title={blocked ?? '로봇이 구역을 좌우로 다시 돌아보고 다음 구역을 제안한다(지도는 그대로). 지도를 다시 만들려면 주위 인지 · 사전 준비'} onClick={() => feed.scan('patrol')} data-testid="corner-scan">
          {feed.scanning ? '둘러보는 중…' : '주변 둘러보기'}
        </button>
      </div>
      {reply && !feed.scanning && /못 했다|거절|않는다/.test(reply) && (
        <div className="cf-reply" role="status" data-testid="corner-scan-reply">
          {reply}
        </div>
      )}

      {/* 넓으면 왼쪽 ① 인지 맵 · 오른쪽 ② 손목 카메라와 고른 구역의 용접선 사진을 한눈에(ADR 0050). 좁으면 위아래로 */}
      <div className="cf-view">
        <div className="cf-view-map">
          <div className="cf-label">① 인지 맵 · 팔이 관절값대로 움직인다</div>
          {feed.scene ? <WorkPane steps={false} inset={false} /> : <NoMap />}
        </div>
        <div className="cf-view-side">
          <div className="cf-label">② 로봇이 보는 화면</div>
          {seam && picked ? (
            <>
              <div className="cf-cam" style={{ aspectRatio: `${seam.size[0]} / ${seam.size[1]}` }}>
                <SeamEditor src={zoneSrc(zones.find((z) => z.id === picked), examples, picked)} size={seam.size} path={seam.path} onChange={seam.onChange} alt={`구역 ${picked} 사진 · 이음새 고치기`} />
              </div>
              <p className="cf-note" data-testid="corner-edit-note">
                고친 선은 기록(사람 개입)으로 남는다. 실물 팔은 아직 가르친 경로 그대로 용접한다
              </p>
            </>
          ) : (
            <>
              <LiveCam zones={zones} picked={picked} showSeams />
              {shot && shotSrc && (
                <figure className="cf-seamshot" data-testid="corner-seam-shot">
                  <img src={shotSrc} alt={`구역 ${shot} 용접선`} />
                  <figcaption>
                    <b>구역 {shot}</b> 용접선(초록){shotArms.length ? ` · ${shotArms.map((L) => `${L}mm`).join(' / ')}` : ''}
                  </figcaption>
                </figure>
              )}
            </>
          )}
        </div>
      </div>

      <div className="cf-label">
        용접 구역 {zones.length > 0 ? `· ${zones.filter((z) => z.found).length}/${zones.length} 찾음` : ''}
      </div>
      <div className="cf-zones" data-testid="corner-zones">
        {zones.length === 0 && <p className="cf-empty">아직 찾은 구역이 없다 · 주변 둘러보기를 누르면 프레임 코너를 찾는다</p>}
        {zones.map((z) => {
          const selectable = task === 'proposed' && z.ready === true && !pending;
          const ex = examples?.zones?.[z.id];
          const arms = z.arms?.length ? z.arms.map((a) => Math.round(a.length_mm)) : (ex?.arms_mm ?? []);
          const mine = edit?.corner === z.id ? edit : null;
          const k = pickedList.indexOf(z.id);
          const order = k >= 0 ? (pickedList.length > 1 ? k + 1 : -1) : 0;
          const done = k >= 0 && k < doneN;
          const tag = (suggested === z.id && !done && doing !== z.id ? 'AI 제안 · ' : '') + zoneTag(z, { picked, doing: doing ?? '', selectable, order, done }) + (mine ? ' · ✎ 수정됨' : '');
          return (
            <button
              key={z.id}
              className={`cf-zc ${k >= 0 ? 'on' : ''} ${doing === z.id ? 'doing' : ''} ${done ? 'done' : ''}`}
              aria-pressed={k >= 0}
              data-state={!z.found ? 'miss' : z.ready === false ? 'noway' : 'ok'}
              disabled={!selectable}
              onClick={() => onPick(z.id)}
              data-testid={`corner-zone-${z.id}`}
            >
              <span className="cf-zc-img">
                {z.thumb ? (
                  <img src={`data:image/jpeg;base64,${z.thumb.jpg_b64}`} alt={`구역 ${z.id} 이음새 · 둘러보기 ${z.thumb.seq}번 시점`} />
                ) : ex ? (
                  <img src={`${import.meta.env.BASE_URL}corner/${z.id}.jpg`} alt={`구역 ${z.id} 이음새 예시`} />
                ) : (
                  <i>그림 없음</i>
                )}
                {!z.thumb && ex && <em className="cf-zc-note">예시</em>}
                {mine && (
                  <svg className="cf-zc-edit" viewBox={`0 0 ${(z.thumb?.size ?? [600, 400]).join(' ')}`} preserveAspectRatio="xMidYMid slice" aria-label="사람이 고친 이음새">
                    <polyline points={mine.path_px.map((q) => q.join(',')).join(' ')} />
                  </svg>
                )}
                <b className="cf-zc-id">{z.id}</b>
                {order > 0 && <b className="cf-zc-order">{order}</b>}
              </span>
              <span className="cf-zc-foot">
                <span className="cf-zc-s">{arms.length ? arms.map((L) => `${L}mm`).join(' / ') : '이음새 2줄'}</span>
                <span className="cf-zc-tag">{tag}</span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** 구역 사진: 이번 둘러보기 사진 → 예전 예시 그림 */
function zoneSrc(z: Zone | undefined, ex: ZoneExamples | null, id: string): string {
  if (z?.thumb) return `data:image/jpeg;base64,${z.thumb.jpg_b64}`;
  return ex?.zones?.[id] ? `${import.meta.env.BASE_URL}corner/${id}.jpg` : '';
}

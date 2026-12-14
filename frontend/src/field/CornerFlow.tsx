import { useEffect, useMemo, useState } from 'react';
import { useLiveStore } from '../live/live-store';
import type { LiveFeed } from '../live/use-live-feed';
import type { CellVisualState } from '../scene/cell-view';
import type { CellState } from '../store/twin-store';
import { WorkPane } from './WorkPane';
import { CORNER_STEPS, cornerSteps } from './corner-steps';
import './corner-flow.css';

/**
 * 로봇 트윈(/) 왼쪽 패널 안의 코너 용접 흐름(ADR 0044 7절). 실물 팔(스파이더 1)을 고르면 한 화면에서
 *   주위 인지 → 용접 구역 확인 → 관리자 승인 → 용접 진행 → 결과
 * 를 본다. ① 3D 인지 맵(관절값이 실시간으로 반영된 팔) ② 손목 카메라 실시간 영상(용접 중이면 아크광) ③ 구역 카드 A·B·C.
 * 카메라·지도·코너는 브로커에서 바로 받고(use-live-feed), 작업 상태·명령은 서버(twin-store)다.
 */

type Pt = [number, number];
export interface Zone {
  id: string;
  found: boolean;
  ready: boolean | null; // null = 서버가 아직 묻지 않음
  moved_mm?: number;
  node_mm?: number[];
  path_px?: Pt[];
  arms?: { length_mm: number; end_mm?: number[] }[];
  thumb?: { seq: number; jpg_b64: string };
}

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
  const fromMap = cr?.corners ?? [];
  const fromServer = proposal?.corners;
  const zones = fromServer?.length
    ? (fromServer.map((z) => {
        const m = fromMap.find((q) => q.id === z.id);
        return { ...z, ready: !!z.ready, arms: m?.arms, thumb: m?.thumb };
      }) as Zone[])
    : (fromMap.map((z) => ({ ...z, ready: null })) as Zone[]);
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
      {feed.scanning && <span className="cf-tag">둘러보기 {scanPct != null ? `${scanPct}%` : ''}</span>}
      {running && <span className="cf-tag cf-tag-hot">용접 중 · {STEP_KO[feed.armStep.step ?? ''] ?? feed.armStep.step ?? ''}</span>}
    </div>
  );
}

export function CornerFlow({
  task,
  c,
  picked,
  onPick,
  pending,
}: {
  task: CellVisualState;
  c: CellState | undefined;
  picked: string | null;
  onPick: (id: string) => void;
  pending: boolean;
}) {
  const feed = useLiveStore((s) => s.feed);
  const examples = useZoneExamples();
  const { zones, worldReady, cornersReady } = useMemo(() => cornerZones(feed, c), [feed, c]);
  if (!feed) return null;
  const steps = cornerSteps({ task, armPhase: feed.armPhase, worldReady, cornersReady });
  const canScan = feed.conn === 'connected' && !feed.scanning && (task === 'idle' || task === 'completed' || task === 'unknown');
  const doing = task === 'running' ? picked : null;
  return (
    <div className="cf" data-testid="corner-flow">
      <ol className="cf-steps" aria-label="작업 단계" data-testid="corner-steps">
        {CORNER_STEPS.map((s, k) => (
          <li key={s.id} data-status={k < steps.current ? 'done' : k === steps.current ? 'active' : 'todo'}>
            <i>{k < steps.current ? '✓' : k + 1}</i>
            <span>{s.title}</span>
          </li>
        ))}
      </ol>
      <div className="cf-now">
        <div className="cf-headline" data-halted={steps.halted ?? ''} data-testid="corner-headline">
          {steps.headline}
        </div>
        <button className="btn btn-secondary" disabled={!canScan} onClick={feed.scan} data-testid="corner-scan">
          {feed.scanning ? '둘러보는 중…' : '주변 둘러보기'}
        </button>
      </div>

      <div className="cf-label">① 인지 맵 · 팔이 관절값대로 움직인다</div>
      <WorkPane steps={false} inset={false} />
      <LiveCam zones={zones} picked={picked} showSeams />

      <div className="cf-label">
        용접 구역 {zones.length > 0 ? `· ${zones.filter((z) => z.found).length}/${zones.length} 찾음` : ''}
      </div>
      <div className="cf-zones" data-testid="corner-zones">
        {zones.length === 0 && <p className="cf-empty">아직 찾은 구역이 없다 · 주변 둘러보기를 누르면 프레임 코너를 찾는다</p>}
        {zones.map((z) => {
          const selectable = task === 'proposed' && z.ready === true && !pending;
          const ex = examples?.zones?.[z.id];
          const arms = z.arms?.length ? z.arms.map((a) => Math.round(a.length_mm)) : (ex?.arms_mm ?? []);
          const tag =
            z.id === picked && doing
              ? '용접 중'
              : z.id === picked
                ? '✓ 선택됨'
                : !z.found
                  ? '못 찾음'
                  : z.ready === false
                    ? '경로 없음'
                    : selectable
                      ? '선택'
                      : z.ready
                        ? '용접 가능'
                        : '확인 중';
          return (
            <button
              key={z.id}
              className={`cf-zc ${z.id === picked ? 'on' : ''} ${doing === z.id ? 'doing' : ''}`}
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
                <b className="cf-zc-id">{z.id}</b>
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

import { useEffect, useMemo, useState } from 'react';
import type { CommandSuffix, SiteConfig } from '../contracts/messages.gen';
import { ModeNav } from '../app/ModeNav';
import { useClock, useTaskBus } from '../field/FieldPage';
import { cellVisualState } from '../scene/cell-view';
import { loadSiteConfig } from '../scene/site-configs';
import { cellKey, useTwinStore } from '../store/twin-store';
import { useLiveFeed } from '../live/use-live-feed';
import { CORNER_STEPS, cornerSteps } from '../field/corner-steps';
import { pickedFor, useCornerPick } from '../field/corner-pick';
import { SEAM_START, SeamEditor } from './SeamEditor';
import './corner.css';

/**
 * 현장 대시보드 › 코너 용접 /corner (ADR 0044). 팔 하나(스파이더 1)로 프레임 코너를 용접하는 흐름:
 *   주위 인지(둘러보기) → 용접 구역 확인(world/corners) → 관리자 승인(코너를 골라 cmd/approve.corner) → 용접 진행 → 결과.
 * 카메라·지도·코너는 브로커에서 바로 받고(use-live-feed), 작업 상태·명령은 서버(twin-store)다. 단계·버튼은 받은 상태로만 바뀐다.
 */
const ARM_KO: Record<string, string> = {
  searching: '쉬는 중',
  waiting: '승인 대기',
  running: '용접 중',
  idle: '쉬는 중',
  scanning: '둘러보는 중',
  done: '끝남',
  failed: '실패',
  stopped: '멈춤',
};
const CONN_KO: Record<string, string> = { connecting: '연결 중', connected: '연결됨', reconnecting: '다시 연결 중', closed: '끊김' };
const STEP_KO: Record<string, string> = { look: '코너 바라보는 자세로', approach: '첫 점으로', weld: '이음새 따라가는 중', rest: '쉬는 자세로' };

type Pt = [number, number];
interface Zone {
  id: string;
  found: boolean;
  ready: boolean | null; // null = 서버가 아직 묻지 않음
  score?: number;
  moved_mm?: number;
  node_mm?: number[];
  path_px?: Pt[];
  arms?: { length_mm: number; end_mm?: number[] }[];
  thumb?: { seq: number; jpg_b64: string };
}

/** frontend/public/corner/zones.json: 화면 그림용 정적 정보(계약 메시지가 아니다) */
interface ZoneExamples {
  made_from?: string;
  zones?: Record<string, { arms_mm: number[]; taught?: boolean }>;
}

export default function CornerPage() {
  const feed = useLiveFeed();
  const { site, cell } = feed;
  const { bus, stats } = useTaskBus(site);
  const clock = useClock();
  const [config, setConfig] = useState<SiteConfig | null>(null);
  useEffect(() => {
    document.title = '코너 용접 · 현장 대시보드';
    if (site) loadSiteConfig(site).then(setConfig, () => setConfig(null));
  }, [site]);
  const c = useTwinStore((s) => (cell ? s.cells[cellKey(site, cell)] : undefined));
  const task = cellVisualState(c);
  const taskId = c?.task?.task_id ?? null;
  const connected = stats?.state === 'connected';
  const cellName = config?.cells.find((x) => x.id === cell)?.name ?? cell ?? '—';

  const world = feed.worldRx?.map ?? null;
  const worldReady = world?.phase === 'ready';
  const cr = feed.cornersRx && world && feed.cornersRx.map_id === world.map_id ? feed.cornersRx : null;
  const proposal = c?.proposal && c.proposal.task_id === taskId ? c.proposal : null;
  const zones: Zone[] = useMemo(() => {
    const fromServer = proposal?.corners;
    const fromMap = cr?.corners ?? [];
    if (fromServer?.length)
      return fromServer.map((z) => {
        const m = fromMap.find((q) => q.id === z.id);
        return { ...z, ready: !!z.ready, arms: m?.arms, thumb: m?.thumb };
      }) as Zone[];
    return fromMap.map((z) => ({ ...z, ready: null })) as Zone[];
  }, [proposal, cr]);
  const frameSize = (proposal?.frame_size ?? cr?.frame_size ?? [960, 600]) as Pt;

  const steps = cornerSteps({ task, armPhase: feed.armPhase, worldReady, cornersReady: !!cr });
  // 고른 코너: 화면에만 둔다(승인할 때 명령에 싣는다). 작업이 바뀌면 지운다
  // 작업 화면 왼쪽 패널과 같은 선택(corner-pick). 승인한 뒤에는 서버가 알린 코너(task/state.corner)
  const picks = useCornerPick((s) => s.picks);
  const setPick = useCornerPick((s) => s.pick);
  const picked = c?.task?.corner ?? pickedFor(picks, cell, taskId);
  // 경로 수정(ADR 0045): 고른 구역 사진 위의 이음새 초안. 보낸 것은 store(edits)에 남아 카드에 '수정됨'으로 보인다
  const edits = useCornerPick((s) => s.edits);
  const markEdited = useCornerPick((s) => s.edited);
  const myEdit = taskId && edits[taskId]?.corner === picked ? edits[taskId] : null;
  const [draft, setDraft] = useState<[number, number][] | null>(null);
  useEffect(() => {
    if (task !== 'editing') setDraft(null);
  }, [task]);
  const [pending, setPending] = useState<string | null>(null);
  useEffect(() => setPending(null), [c?.task?.state, taskId]);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => setPending(null), 5000);
    return () => clearTimeout(t);
  }, [pending]);
  // 구역 카드 예시 그림(둘러보기 사진 + 이음새 두 줄 + 마디, tools/demo-video/zone_cards.py가 만든 정적 파일)
  const [examples, setExamples] = useState<ZoneExamples | null>(null);
  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}corner/zones.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setExamples, () => setExamples(null));
  }, []);
  const rejectedAlarm = Object.values(c?.alarms ?? {}).find((a) => a.code === 'CMD_REJECTED');

  const cmd = <S extends CommandSuffix>(name: S, body: Parameters<NonNullable<typeof bus>['command']>[2] & object) => {
    if (!bus || !cell) return;
    setPending(bus.command(cell, name, body as never));
  };
  const approve = () => picked && taskId && cmd('cmd/approve', { task_id: taskId, corner: picked });
  const estop = () => bus && cell && bus.command(cell, 'cmd/estop', { reason: '코너 용접 화면 긴급정지' });
  const canScan = feed.conn === 'connected' && !feed.scanning && !!cell && (task === 'idle' || task === 'completed' || task === 'unknown');
  const running = task === 'running';
  const progress = running ? (feed.armStep.progress ?? c?.progress?.progress ?? 0) : task === 'completed' ? 1 : null;
  const scanPct = feed.scanning && feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) : null;
  const doing = running ? (picked ?? '') : '';

  return (
    <div className="cw" data-testid="corner-page" data-map={world?.map_id ?? ""} data-corners-map={feed.cornersRx?.map_id ?? ""}>
      <ModeNav
        current="corner"
        right={
          <>
            <a className="cw-back" href={`${import.meta.env.BASE_URL}${window.location.search}`} data-testid="corner-back" title="운영자 화면(작업 화면 · 로봇 트윈)으로">
              ← 작업 화면
            </a>
            <span className="cw-pill">{cellName} · 실물 팔</span>
            <span className="cw-conn" data-state={stats?.state ?? 'connecting'} title={stats?.url}>
              <i />
              {CONN_KO[stats?.state ?? 'connecting']}
            </span>
            <span className="cw-clock">{clock}</span>
          </>
        }
      />
      <ol className="cw-steps" aria-label="작업 단계" data-testid="corner-steps">
        {CORNER_STEPS.map((s, k) => (
          <li key={s.id} data-status={k < steps.current ? 'done' : k === steps.current ? 'active' : 'todo'}>
            <span className="cw-step-n">{k < steps.current ? '✓' : k + 1}</span>
            <span className="cw-step-t">{s.title}</span>
          </li>
        ))}
      </ol>

      <main className="cw-main">
        <section className="cw-stage">
          <header className="cw-stage-head">
            <b>손목 카메라</b>
            <span>{cellName}</span>
            <span className="cw-head-right">
              {feed.scanning && <span className="cw-tag">둘러보기 {scanPct != null ? `${scanPct}%` : ''}</span>}
              {running && <span className="cw-tag cw-tag-hot">용접 중 · {STEP_KO[feed.armStep.step ?? ''] ?? feed.armStep.step ?? ''}</span>}
            </span>
          </header>
          <div className="cw-cam">
            {task === 'editing' && picked ? (
              <SeamEditor
                src={zoneSrc(zones.find((z) => z.id === picked), examples, picked)}
                size={[600, 400]}
                path={draft ?? myEdit?.path_px ?? SEAM_START}
                onChange={setDraft}
                alt={`구역 ${picked} 사진 · 이음새 고치기`}
              />
            ) : feed.frameUrl ? (
              <>
                <img className="cw-cam-img" src={feed.frameUrl} alt="손목 카메라" />
                {!running && !feed.scanning && zones.length > 0 && (
                  <svg className="cw-cam-svg" viewBox={`0 0 ${frameSize[0]} ${frameSize[1]}`} preserveAspectRatio="xMidYMid slice">
                    {zones.map((z) => {
                      if (!z.path_px || z.path_px.length < 2) return null;
                      // 카메라가 거꾸로 달려 영상을 바로 세워 보여 준다: 원본 픽셀도 같이 돌린다
                      const p = z.path_px.map(([x, y]) => [frameSize[0] - 1 - x, frameSize[1] - 1 - y]);
                      const inside = p.some(([x, y]) => x >= 0 && y >= 0 && x < frameSize[0] && y < frameSize[1]);
                      if (!inside) return null;
                      const on = z.id === picked;
                      const n = p[Math.min(1, p.length - 1)];
                      return (
                        <g key={z.id} className={`cw-seam ${on ? 'on' : ''} ${z.found ? '' : 'miss'}`}>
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
              <div className="cw-cam-empty">카메라 영상 기다리는 중{feed.conn !== 'connected' ? ` · ${feed.brokerUrl}` : ''}</div>
            )}
            <div className="cw-headline" data-halted={steps.halted ?? ''} data-testid="corner-headline">
              <span>지금</span>
              {steps.headline}
            </div>
          </div>
          <div className="cw-zonecards" data-testid="corner-zones">
            {zones.length === 0 && <p className="cw-empty">아직 찾은 구역이 없다 · 주변 둘러보기를 누르면 프레임 코너를 찾는다</p>}
            {zones.map((z) => {
              const selectable = task === 'proposed' && z.ready === true && !pending;
              const ex = examples?.zones?.[z.id];
              const arms = z.arms?.length ? z.arms.map((a) => Math.round(a.length_mm)) : (ex?.arms_mm ?? []);
              const how = ex?.taught ? '티칭 경로' : 'AI 인식';
              const tag =
                z.id === picked
                  ? '✓ 선택됨'
                  : doing === z.id
                    ? '용접 중'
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
                  className={`cw-zc ${z.id === picked ? 'on' : ''} ${doing === z.id ? 'doing' : ''}`}
                  data-state={!z.found ? 'miss' : z.ready === false ? 'noway' : 'ok'}
                  disabled={!selectable}
                  onClick={() => cell && setPick(cell, taskId, z.id)}
                  data-testid={`corner-zone-${z.id}`}
                >
                  <span className="cw-zc-img">
                    {z.thumb ? (
                      // 이번 둘러보기에서 그 코너를 가장 잘 본 사진 + 이음새(world/corners.thumb)
                      <img src={`data:image/jpeg;base64,${z.thumb.jpg_b64}`} alt={`구역 ${z.id} 이음새 · 둘러보기 ${z.thumb.seq}번 시점`} />
                    ) : ex ? (
                      // 이번 그림이 없으면 예전 둘러보기의 예시 그림
                      <img src={`${import.meta.env.BASE_URL}corner/${z.id}.jpg`} alt={`구역 ${z.id} 이음새 예시`} />
                    ) : (
                      <i>그림 없음</i>
                    )}
                    {!z.thumb && ex && <em className="cw-zc-note">예시</em>}
                    {myEdit && myEdit.corner === z.id && (
                      <svg className="cw-zc-edit" viewBox="0 0 600 400" preserveAspectRatio="xMidYMid slice" aria-label="사람이 고친 이음새">
                        <polyline points={myEdit.path_px.map((q) => q.join(',')).join(' ')} />
                      </svg>
                    )}
                  </span>
                  <span className="cw-zc-foot">
                    <b className="cw-zc-id">{z.id}</b>
                    <span className="cw-zc-body">
                      <span className="cw-zc-t">이음새 {arms.length || 2}줄 · {how}</span>
                      <span className="cw-zc-s">
                        {arms.length ? arms.map((L) => `${L}mm`).join(' / ') : '—'}
                        {z.moved_mm != null ? ` · 기준에서 ${Math.round(z.moved_mm)}mm` : ''}
                      </span>
                    </span>
                    <span className="cw-zc-tag">{myEdit && myEdit.corner === z.id ? `${tag} · ✎ 수정됨` : tag}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        <aside className="cw-side">
          <div className="cw-card">
            <div className="cw-card-head">
              <b>용접 구역</b>
              <span>
                {cr
                  ? `${zones.filter((z) => z.found).length}/${zones.length} 찾음${cr.elapsed_ms != null ? ` · ${(cr.elapsed_ms / 1000).toFixed(1)}초` : ''}`
                  : worldReady
                    ? '코너 찾는 중…'
                    : '둘러본 뒤 찾는다'}
              </span>
            </div>
            <MiniMap zones={zones} picked={picked} />
          </div>

          <div className="cw-card cw-status">
            <div className="cw-ring" style={{ ['--p' as string]: `${Math.round((progress ?? 0) * 100)}` }}>
              <span>{progress != null ? `${Math.round(progress * 100)}%` : '—'}</span>
            </div>
            <dl>
              <dt>팔</dt>
              <dd>{feed.armPhase ? (ARM_KO[feed.armPhase] ?? feed.armPhase) : '소식 없음'}</dd>
              <dt>지도</dt>
              <dd>{world ? `${worldReady ? '완성' : '만드는 중'} · ${feed.around?.viewPoses.length ?? world.views ?? 0}곳` : '없음'}</dd>
              <dt>작업</dt>
              <dd>{taskId ?? '없음'}</dd>
            </dl>
          </div>

          <div className="cw-actions">
            {task === 'proposed' && (
              <>
                <button className="cw-btn primary" disabled={!picked || !!pending || !connected} onClick={approve} data-testid="corner-approve">
                  {picked ? `구역 ${picked} 승인 · 용접 시작` : '용접할 구역을 고른다'}
                </button>
                <button className="cw-btn" disabled={!picked || !!pending || !connected} onClick={() => taskId && cmd('cmd/edit_start', { task_id: taskId })} data-testid="corner-edit" title="AI가 낸 이음새가 틀렸으면 사진 위에서 고친다">
                  ✎ 경로 수정
                </button>
                <button className="cw-btn" disabled={!!pending || !connected} onClick={() => taskId && cmd('cmd/reject', { task_id: taskId })}>
                  거부
                </button>
              </>
            )}
            {task === 'editing' && (
              <>
                <button
                  className="cw-btn primary"
                  disabled={!!pending || !connected || !picked}
                  data-testid="corner-edit-send"
                  onClick={() => {
                    const p = draft ?? myEdit?.path_px ?? SEAM_START;
                    if (!taskId || !picked || !proposal?.frame_id) return;
                    markEdited(taskId, picked, p);
                    cmd('cmd/drag', { task_id: taskId, frame_id: proposal.frame_id, path_px: p });
                  }}
                >
                  이 경로로 맞춤
                </button>
                <button className="cw-btn" disabled={!!pending} onClick={() => taskId && cmd('cmd/edit_cancel', { task_id: taskId })} data-testid="corner-edit-cancel">
                  수정 취소
                </button>
                <p className="cw-note" data-testid="corner-edit-note">
                  시연: 고친 경로로 용접한다 · 실물 팔: 고친 것은 기록(사람 개입)으로 남고, 팔은 아직 가르친 경로로 간다(경로 반영은 팔 쪽 작업)
                </p>
              </>
            )}
            {task === 'completed' && (
              <>
                <button className="cw-btn primary" disabled={!!pending} onClick={() => taskId && cmd('cmd/confirm', { task_id: taskId, result: 'ok' })}>
                  검수 합격
                </button>
                <button className="cw-btn" disabled={!!pending} onClick={() => taskId && cmd('cmd/confirm', { task_id: taskId, result: 'fail' })}>
                  불합격
                </button>
              </>
            )}
            {task === 'paused' && (
              <button className="cw-btn primary" disabled={!!pending} onClick={() => cmd('cmd/resume', {})}>
                재개
              </button>
            )}
            <button className="cw-btn" disabled={!canScan} onClick={feed.scan} data-testid="corner-scan">
              {feed.scanning ? `둘러보는 중… ${scanPct != null ? scanPct + '%' : ''}` : '주변 둘러보기'}
            </button>
            {rejectedAlarm && <p className="cw-warn">{rejectedAlarm.message}</p>}
          </div>
          <button className="cw-estop" disabled={!bus || !cell} onClick={() => estop()} data-testid="corner-estop">
            긴급정지
          </button>
        </aside>
      </main>
    </div>
  );
}

/** 구역 사진: 이번 둘러보기 사진 → 예전 예시 그림 */
function zoneSrc(z: Zone | undefined, ex: ZoneExamples | null, id: string): string {
  if (z?.thumb) return `data:image/jpeg;base64,${z.thumb.jpg_b64}`;
  return ex?.zones?.[id] ? `${import.meta.env.BASE_URL}corner/${id}.jpg` : '';
}

/** 위에서 본 코너 자리(사이트 mm). 팔 밑동이 원점 */
function MiniMap({ zones, picked }: { zones: Zone[]; picked: string | null }) {
  const pts = zones.filter((z) => z.node_mm);
  if (!pts.length) return null;
  // 화면: 위 = 사이트 +x(팔 앞), 오른쪽 = 사이트 −y
  const all: Pt[] = [[0, 0]];
  for (const z of pts) {
    all.push([z.node_mm![0], z.node_mm![1]]);
    for (const a of z.arms ?? []) if (a.end_mm) all.push([a.end_mm[0], a.end_mm[1]]);
  }
  const xs = all.map((p) => -p[1]);
  const ys = all.map((p) => -p[0]);
  const pad = 40;
  const x0 = Math.min(...xs) - pad,
    x1 = Math.max(...xs) + pad,
    y0 = Math.min(...ys) - pad,
    y1 = Math.max(...ys) + pad;
  const m = (p: number[]) => [-p[1], -p[0]];
  return (
    <svg className="cw-map" viewBox={`${x0} ${y0} ${x1 - x0} ${y1 - y0}`} aria-label="위에서 본 구역 자리">
      <circle cx={0} cy={0} r={14} className="cw-map-base" />
      <text x={0} y={34} className="cw-map-label" textAnchor="middle">
        팔
      </text>
      {pts.map((z) => {
        const [nx, ny] = m(z.node_mm!);
        return (
          <g key={z.id} className={`cw-map-z ${z.id === picked ? 'on' : ''} ${z.found ? '' : 'miss'}`}>
            {(z.arms ?? []).map((a, k) => {
              if (!a.end_mm) return null;
              const [ex, ey] = m(a.end_mm);
              return <line key={k} x1={nx} y1={ny} x2={ex} y2={ey} />;
            })}
            <circle cx={nx} cy={ny} r={10} />
            <text x={nx + 16} y={ny + 6}>
              {z.id}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

import { Canvas } from '@react-three/fiber';
import { useEffect, useMemo, useState } from 'react';
import type { SiteConfig } from '../contracts/messages.gen';
import { connectBus, defaultBrokerUrl, type Bus, type BusStats } from '../bus/mqtt-bus';
import { ModeNav } from '../app/ModeNav';
import { operatorId } from '../app/operator';
import { controlsFor, HINT, type ControlId } from '../panel/controls';
import { cellVisualState } from '../scene/cell-view';
import { loadSiteConfig } from '../scene/site-configs';
import { cellKey, useTwinStore } from '../store/twin-store';
import { parseView, VIEW_KO, type Look, type ViewMode } from '../live/live-look';
import { CHANGE_COLORS, COLORS, LiveWorld3D } from '../live/LiveWorld3D';
import { changeSummary, REWATCH_STATUS_KO } from '../live/live-rewatch';
import { useLiveFeed } from '../live/use-live-feed';
import { WeldFxField } from '../weldfx/WeldFx';
import { stepView } from './field-steps';
import './field.css';

/**
 * 현장 대시보드 /field (ADR 0026). 태블릿 한 화면: 실제 주변 인식(둘러보기 지도·지금 장면) 위에서
 * 둘러보기 → 용접 자리 찾기 → 사람 승인 → 레이저 추종 → 결과 확인을 보여 주고 누른다.
 * 인식은 /live와 같은 피드(use-live-feed), 작업 상태와 명령은 관제와 같은 bus(twin-store)다.
 * 단계·버튼은 서버가 보낸 상태로만 바뀐다. 긴급정지는 늘 보인다.
 *   /field                       기본 사이트의 첫 셀(실물: ./init.sh edge, 개발 서버가 MIC 브로커에 붙는다)
 *   /field?site=weld-lab         시연(가상 팔, ./init.sh sim). 같은 토픽이라 그대로 돈다
 */
const ARM_KO: Record<string, string> = {
  searching: '선 찾는 중',
  waiting: '승인 대기',
  running: '용접 중',
  idle: '쉬는 중',
  scanning: '둘러보는 중',
  done: '끝남',
  failed: '실패',
  stopped: '멈춤',
};
const CONN_KO: Record<string, string> = {
  connecting: '연결 중',
  connected: '연결됨',
  reconnecting: '다시 연결 중',
  closed: '끊김',
};
const PENDING_TIMEOUT_MS = 5000;

export function useClock() {
  const fmt = () =>
    new Date().toLocaleTimeString('ko-KR', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
    });
  const [t, setT] = useState(fmt);
  useEffect(() => {
    const id = setInterval(() => setT(fmt()), 10_000);
    return () => clearInterval(id);
  }, []);
  return t;
}

/** 작업 상태·명령: 관제(/)와 같은 bus. 서버가 retained로 보낸 상태가 twin-store에 쌓인다 */
export function useTaskBus(site: string) {
  const brokerUrl = useMemo(() => new URLSearchParams(window.location.search).get('broker') ?? defaultBrokerUrl(), []);
  const operator = useMemo(operatorId, []);
  const [bus, setBus] = useState<Bus | null>(null);
  const [stats, setStats] = useState<BusStats | null>(null);
  useEffect(() => {
    if (!site) return;
    useTwinStore.getState().reset();
    let b: Bus | null = null;
    const timer = setTimeout(() => {
      b = connectBus({
        url: brokerUrl,
        site,
        operator,
        apply: (topic, payload, at) => useTwinStore.getState().apply(topic, payload, at),
        now: () => performance.now(),
        onChange: setStats,
      });
      setBus(b);
    }, 0);
    const beat = setInterval(() => b?.heartbeat(), 1000);
    return () => {
      clearTimeout(timer);
      clearInterval(beat);
      setBus(null);
      void b?.close();
    };
  }, [site, brokerUrl, operator]);
  return { bus, stats };
}

/** 현장 화면에서 고르는 보는 방향: 위에서(버드아이, 기본) · 뒤 위에서 */
const FIELD_VIEWS: ViewMode[] = ['top', 'chase'];

export default function FieldPage() {
  const feed = useLiveFeed();
  const [view, setView] = useState<ViewMode>(() => {
    const q = parseView(new URLSearchParams(window.location.search).get('view'), 'shape');
    return q === 'chase' ? 'chase' : 'top';
  });
  const { site, cell } = feed;
  const { bus, stats } = useTaskBus(site);
  const clock = useClock();
  const [config, setConfig] = useState<SiteConfig | null>(null);
  useEffect(() => {
    document.title = '현장 대시보드 · 용접 관제';
    if (site) loadSiteConfig(site).then(setConfig, () => setConfig(null));
  }, [site]);

  const c = useTwinStore((s) => (cell ? s.cells[cellKey(site, cell)] : undefined));
  const task = cellVisualState(c);
  const connected = stats?.state === 'connected';
  const [pending, setPending] = useState<{
    cmdId: string;
    task: unknown;
  } | null>(null);
  useEffect(() => {
    if (!pending) return;
    const rejected = Object.values(c?.alarms ?? {}).some((a) => a.cmd_id === pending.cmdId);
    if (c?.task !== pending.task || rejected) setPending(null);
  }, [c?.task, c?.alarms, pending]);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => setPending(null), PENDING_TIMEOUT_MS);
    return () => clearTimeout(t);
  }, [pending]);

  const target = feed.objs.find((o) => o.kind === 'target') ?? null;
  const steps = stepView({
    task,
    armPhase: feed.armPhase,
    armStep: feed.armStep.step,
    hasWorld: !!feed.around,
    hasTarget: !!target || (feed.scene?.seams.length ?? 0) > 0,
    targetLost: feed.targetLost,
  });

  // 보이는 모습: 사진·스플랫이 오면 혼합(ADR 0024), 아니면 인식 그대로.
  // 보기는 위에서(버드아이)가 기본이다(ADR 0037: 현장에서는 지금 지도가 한눈에 보여야 한다). 단추로 뒤 위에서와 오간다. 주소 ?view=top|chase
  const look: Look = feed.photo || feed.splat ? 'hybrid' : 'shape';
  const mode: ViewMode = view;
  const src = feed.rx?.map ?? feed.worldRx?.map ?? null;
  // 시연(가상 팔)은 렌더러가 깊이를 준다(depth_source sim-render) 또는 배율이 sim(가상 렌더러 지도)
  const source = !src ? null : src.scale_source === 'sim' || (src.depth_source ?? '').startsWith('sim') ? 'sim' : 'real';
  const seamCount = feed.scene?.seams.length ?? 0;
  const cellName = config?.cells.find((x) => x.id === cell)?.name ?? cell ?? '—';
  const armProgress = feed.armStep.progress ?? (c?.progress?.task_id === c?.task?.task_id ? (c?.progress?.progress ?? null) : null);
  const worldMap = feed.worldRx?.map ?? null;
  const worldAgeMin = feed.worldRx ? Math.max(0, Math.round((feed.now - (worldMap?.ts ?? feed.worldRx.at)) / 60000)) : null;

  const send = (id: ControlId) => {
    if (!bus || !cell) return;
    const task_id = c?.task?.task_id ?? '';
    let cmdId: string;
    switch (id) {
      case 'approve':
        cmdId = bus.command(cell, 'cmd/approve', { task_id });
        break;
      case 'reject':
        cmdId = bus.command(cell, 'cmd/reject', { task_id });
        break;
      case 'confirm-ok':
        cmdId = bus.command(cell, 'cmd/confirm', { task_id, result: 'ok' });
        break;
      case 'confirm-fail':
        cmdId = bus.command(cell, 'cmd/confirm', { task_id, result: 'fail' });
        break;
      case 'resume':
        cmdId = bus.command(cell, 'cmd/resume', {});
        break;
      default:
        return;
    }
    // 화면은 바꾸지 않는다: 서버의 task/state가 오면 바뀐다
    setPending({ cmdId, task: c?.task });
  };
  const estop = () => bus && cell && bus.command(cell, 'cmd/estop', { reason: '현장 대시보드 긴급정지' });
  // 경로 수정(그리기)은 로봇 트윈 화면에 둔다
  const controls = controlsFor(task, !!pending, connected).filter((b) => b.id !== 'estop' && b.id !== 'edit' && b.id !== 'edit-cancel');
  const [fxOpen, setFxOpen] = useState(false);
  const canScan = feed.conn === 'connected' && !feed.scanning && !!cell && task !== 'running' && task !== 'estopped';

  return (
    <div className="field" data-testid="field-page">
      <ModeNav
        current="field"
        right={
          <>
            <span className="field-source" data-kind={source ?? 'none'} data-testid="field-source">
              {source === 'sim' ? '시연 · 가상 팔' : source === 'real' ? '실물 · 우리 팔' : '자료 기다리는 중'}
            </span>
            <span className="field-conn" data-state={stats?.state ?? 'connecting'} title={stats?.url}>
              <i />
              {CONN_KO[stats?.state ?? 'connecting']}
            </span>
            <span className="field-clock">{clock}</span>
          </>
        }
      />
      <main className="field-main">
        <section className="field-stage" aria-label="실제 주변 인식">
          {feed.scene ? (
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
                world={feed.scene}
                mode={mode}
                around={feed.around}
                showLive={!!feed.world}
                look={look}
                photo={feed.photo}
                splat={feed.splat}
                armYawDeg={feed.yawDeg}
                armJoints={feed.armJoints}
                rewatch={feed.rewatch}
                rewatchLive={feed.rewatchLive}
              />
            </Canvas>
          ) : (
            <div className="field-empty">
              <div className="field-empty-title">아직 본 것이 없다</div>
              <div className="field-empty-sub">
                {feed.conn === 'connected' ? '오른쪽의 ‘주변 둘러보기’를 누르면 팔이 둘레를 찍어 3D 지도를 만든다' : `브로커에 붙는 중 · ${feed.brokerUrl}`}
              </div>
            </div>
          )}
          <div className="field-headline" data-halted={steps.halted ?? ''}>
            <div className="field-now">지금</div>
            <div className="field-headline-text" data-testid="field-headline">
              {steps.headline}
            </div>
            <div className="field-headline-sub">
              {cellName}
              {feed.armPhase ? ` · 팔 ${ARM_KO[feed.armPhase] ?? feed.armPhase}` : ''}
            </div>
          </div>
          <aside className="field-inset">
            {feed.frameUrl ? <img src={feed.frameUrl} alt="팔 카메라 영상" /> : <div className="field-inset-empty">카메라 영상 없음</div>}
            <span>팔 카메라</span>
          </aside>
          <div className="field-view" role="group" aria-label="보는 방향">
            {FIELD_VIEWS.map((v) => (
              <button key={v} type="button" aria-pressed={view === v} data-testid={`field-view-${v}`} onClick={() => setView(v)}>
                {VIEW_KO[v]}
              </button>
            ))}
          </div>
          <div className="field-legend" aria-label="보는 법">
            <span>
              <i style={{ background: COLORS.seam }} />
              용접할 자리
            </span>
            <span>
              <i className="field-legend-object" />
              주변 물체
            </span>
            <span>
              <i className="field-legend-arm" />
              우리 팔
            </span>
            {feed.around?.frame && (
              <span data-testid="field-frame">
                <i className="field-legend-frame" />
                프레임 · 마디 {feed.around.frame.joints.length}
              </span>
            )}
            {feed.rewatch && (
              <span data-testid="field-rewatch" title={feed.rewatch.message ?? undefined}>
                <i style={{ background: CHANGE_COLORS.added }} />
                {feed.rewatchLive ? '지금 화각 다시 보는 중' : REWATCH_STATUS_KO[feed.rewatch.status]} · {changeSummary(feed.rewatch)}
              </span>
            )}
            <span className="field-legend-facts">
              {feed.fps ? `${feed.fps.toFixed(1)}장/초` : ''}
              {feed.lat?.latencyMs != null ? ` · 지연 ${(feed.lat.latencyMs / 1000).toFixed(1)}초` : ''}
            </span>
          </div>
          {feed.notice && feed.now - feed.notice.at < 6000 && (
            <div className="field-notice" role="status">
              {feed.notice.text}
            </div>
          )}
        </section>

        <aside className="field-side">
          <ol className="field-steps" aria-label="작업 단계" data-testid="field-steps">
            {steps.steps.map((s, k) => (
              <li key={s.id} data-status={s.status} data-testid={`field-step-${s.id}`}>
                <span className="field-step-n">{s.status === 'done' ? '✓' : k + 1}</span>
                <span className="field-step-text">
                  <span className="field-step-title">{s.title}</span>
                  {s.status === 'active' && <span className="field-step-desc">{s.desc}</span>}
                </span>
              </li>
            ))}
          </ol>

          <div className="field-cards">
            <div className="field-card">
              <div className="field-card-k">팔</div>
              <div className="field-card-v">
                {feed.looking
                  ? '대상 바라보는 자세로'
                  : feed.targetLost && feed.scanning
                    ? '대상을 다시 찾는 중'
                    : feed.armPhase
                      ? (ARM_KO[feed.armPhase] ?? feed.armPhase)
                      : '소식 없음'}
              </div>
              {armProgress != null && (feed.scanning || task === 'running') && (
                <div className="field-bar" aria-label="진행">
                  <i style={{ width: `${Math.round(armProgress * 100)}%` }} />
                </div>
              )}
            </div>
            <div className="field-card">
              <div className="field-card-k">용접할 자리</div>
              <div className="field-card-v">{target ? (target.label ?? '작업물') : seamCount ? `용접선 ${seamCount}개` : '아직 없음'}</div>
              {!target && seamCount > 0 && <div className="field-card-s">지도에 ‘용접할 자리’ 색으로 그린 선이 AI가 찾은 용접선이다</div>}
              {target && (
                <div className="field-card-s">
                  높이 {Math.round(target.height * 1000)}mm
                  {target.seenViews ? ` · ${target.seenViews}시점에서 봄` : ''}
                </div>
              )}
            </div>
            <div className="field-card">
              <div className="field-card-k">주변 지도</div>
              <div className="field-card-v">{feed.around ? `${feed.objs.length}개 물체` : '없음'}</div>
              {feed.around && (
                <div className="field-card-s">
                  {feed.around.viewPoses.length}곳에서 찍음
                  {feed.photo?.seen3_pct != null ? ` · 셋 넘게 본 곳 ${Math.round(feed.photo.seen3_pct)}%` : ''}
                  {worldAgeMin != null ? ` · ${worldAgeMin}분 전` : ''}
                </div>
              )}
            </div>
          </div>

          <div className="field-actions">
            {controls.length > 0 ? (
              <div className="field-buttons">
                {controls.map((b) => (
                  <button
                    key={b.id}
                    className={`field-btn ${b.id === 'approve' || b.id === 'confirm-ok' || b.id === 'resume' ? 'primary' : ''}`}
                    disabled={!b.enabled}
                    onClick={() => send(b.id)}
                    data-testid={`field-btn-${b.id}`}
                  >
                    {b.label}
                  </button>
                ))}
              </div>
            ) : (
              <p className="field-hint">{HINT[task] ?? (connected ? '로봇 서버의 작업 상태를 기다리는 중' : '브로커에 붙는 중')}</p>
            )}
            <button className="field-btn field-btn-fx" onClick={() => setFxOpen(true)} data-testid="field-btn-weldfx">
              용접 외란 시연
            </button>
            <button className="field-btn" disabled={!canScan} onClick={() => feed.scan()} data-testid="field-btn-scan">
              {feed.looking
                ? '대상 바라보는 자세로…'
                : feed.scanning
                  ? `둘러보는 중… ${feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) + '%' : ''}`
                  : '주변 둘러보기'}
            </button>
          </div>

          <button className="field-estop" disabled={!bus || !cell} onClick={() => estop()} data-testid="field-estop">
            긴급정지
          </button>
        </aside>
      </main>
      {fxOpen && <WeldFxField onClose={() => setFxOpen(false)} />}
    </div>
  );
}

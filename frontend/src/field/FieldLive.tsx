import { useEffect, useMemo, useState } from 'react';
import type { CommandSuffix, CommandPayloads } from '../contracts/messages.gen';
import { useBus } from '../app/bus-context';
import { useLiveStore } from '../live/live-store';
import { cellVisualState } from '../scene/cell-view';
import { cellKey, useTwinStore } from '../store/twin-store';
import { CORNER_STEPS, cornerSteps } from './corner-steps';
import { mergeZones, zoneTag, type Zone } from './corner-zones';
import { pickedFor, useCornerPick } from './corner-pick';
import { WorkPane } from './WorkPane';
import './field-live.css';

/**
 * 관제 화면(작업 화면 · 로봇 트윈) 왼쪽 패널의 실물 팔 흐름(ADR 0042·0044). 오른쪽 3D 트윈을 보면서 여기서 고르고 승인한다.
 *   ① 주변 인지: 팔이 둘러보며 쌓는 3D 지도(둘러보기 중에는 점이 늘어난다). 마우스로 돌리고 휠로 확대
 *   ② 로봇이 보는 화면: 손목 카메라 + 찾은 코너 선, 구역 카드 A·B·C(그 둘러보기의 사진), 승인·거부·둘러보기
 * 화면은 받은 메시지로만 바뀐다: 카메라·지도·코너는 팔·지도·코너 찾기(브로커), 작업 상태·명령은 서버. 실물이든 시연 재생이든 같은 토픽이다.
 */
export function FieldLive({ cellName }: { cellName: string }) {
  const feed = useLiveStore((s) => s.feed);
  if (!feed?.cell) return null;
  const demo = feed.worldRx?.map.depth_source === 'demo-replay';
  return (
    <div className="fl" data-testid="field-live">
      <section className="fl-sec">
        <header className="fl-head">
          <b>① 주변 인지</b>
          <span>{cellName} 팔이 둘러보며 만든 3D 지도</span>
          {demo && <em className="fl-demo" title="실물 프레임 치수와 실물 둘러보기 사진으로 만든 재생(tools/mock/corner-demo.mjs)">시연 데이터</em>}
        </header>
        {feed.scene ? (
          <WorkPane steps={false} inset={false} />
        ) : (
          <div className="fl-empty fl-empty-map" data-testid="field-live-nomap">
            {feed.scanning ? '지도를 쌓는 중…' : '아직 지도가 없다 · ② 아래 ‘주변 둘러보기’를 누르면 팔이 돌며 지도를 만든다'}
          </div>
        )}
      </section>
      <CornerStage cellName={cellName} demo={demo} />
    </div>
  );
}

const STEP_KO: Record<string, string> = { look: '코너 바라보는 자세로', approach: '첫 점으로', weld: '이음새 따라가는 중', rest: '쉬는 자세로' };

function CornerStage({ cellName, demo }: { cellName: string; demo: boolean }) {
  const feed = useLiveStore((s) => s.feed)!;
  const bus = useBus();
  const { site, cell } = feed;
  const c = useTwinStore((s) => (cell ? s.cells[cellKey(site, cell)] : undefined));
  const task = cellVisualState(c);
  const taskId = c?.task?.task_id ?? null;
  const world = feed.worldRx?.map ?? null;
  const worldReady = world?.phase === 'ready';
  const cr = feed.cornersRx && world && feed.cornersRx.map_id === world.map_id ? feed.cornersRx : null;
  const proposal = c?.proposal && c.proposal.task_id === taskId ? c.proposal : null;
  const zones: Zone[] = useMemo(() => mergeZones(proposal?.corners, cr?.corners), [proposal, cr]);
  const frameSize = (proposal?.frame_size ?? cr?.frame_size ?? [960, 600]) as [number, number];
  const steps = cornerSteps({ task, armPhase: feed.armPhase, worldReady, cornersReady: !!cr });

  // 고른 코너는 화면에만 둔다(승인할 때 명령에 싣는다). 트윈도 같은 것을 칠한다(corner-pick). 승인한 뒤에는 서버가 알린 코너
  const picks = useCornerPick((s) => s.picks);
  const setPick = useCornerPick((s) => s.pick);
  const picked = c?.task?.corner ?? pickedFor(picks, cell, taskId);
  const myEdit = useCornerPick((s) => (taskId ? s.edits[taskId] : undefined));
  const [pending, setPending] = useState<string | null>(null);
  useEffect(() => setPending(null), [c?.task?.state, taskId]);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => setPending(null), 5000);
    return () => clearTimeout(t);
  }, [pending]);
  const rejected = Object.values(c?.alarms ?? {}).find((a) => a.code === 'CMD_REJECTED' && a.active);

  const cmd = <S extends CommandSuffix>(name: S, body: Omit<CommandPayloads[S], 'v' | 'ts' | 'cmd_id' | 'operator'>) => {
    if (!bus || !cell) return;
    setPending(bus.command(cell, name, body as never));
  };
  const connected = feed.conn === 'connected' && !!bus;
  const running = task === 'running';
  const canScan = connected && !feed.scanning && (task === 'idle' || task === 'completed' || task === 'unknown');
  const progress = running ? (feed.armStep.progress ?? c?.progress?.progress ?? 0) : null;
  const scanPct = feed.scanning && feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) : null;
  const doing = running ? (picked ?? '') : '';

  return (
    <section className="fl-sec" data-testid="field-live-stage">
      <header className="fl-head">
        <b>② 로봇이 보는 화면</b>
        <span>어디를 용접할지</span>
        {demo && <em className="fl-demo">시연 데이터</em>}
        <a className="fl-more" href={`${import.meta.env.BASE_URL}corner${window.location.search}`} data-testid="field-live-more" title="관객용 큰 화면 · 경로를 고칠 때">
          자세히 보기 · 경로 수정 →
        </a>
      </header>
      <ol className="fl-steps" aria-label="작업 단계" data-testid="field-live-steps">
        {CORNER_STEPS.map((s, k) => (
          <li key={s.id} data-status={k < steps.current ? 'done' : k === steps.current ? 'active' : 'todo'}>
            <i>{k < steps.current ? '✓' : k + 1}</i>
            {s.title}
          </li>
        ))}
      </ol>
      <div className="fl-cam">
        {feed.frameUrl ? (
          <>
            <img src={feed.frameUrl} alt={`${cellName} 손목 카메라`} />
            {!running && !feed.scanning && <SeamOverlay zones={zones} size={frameSize} picked={picked} />}
          </>
        ) : (
          <div className="fl-empty">카메라 영상 기다리는 중</div>
        )}
        <span className="fl-cam-tag">
          손목 카메라{feed.scanning ? ` · 둘러보기 ${scanPct != null ? `${scanPct}%` : ''}` : ''}
          {running ? ` · 용접 중 · ${STEP_KO[feed.armStep.step ?? ''] ?? feed.armStep.step ?? ''}` : ''}
        </span>
        <div className="fl-headline" data-halted={steps.halted ?? ''} data-testid="field-live-headline">
          {steps.headline}
          {running && progress != null ? ` · ${Math.round(progress * 100)}%` : ''}
        </div>
      </div>

      <div className="fl-zones" data-testid="field-live-zones">
        {zones.length === 0 && <p className="fl-empty fl-empty-zones">아직 찾은 용접 구역이 없다 · 둘러보면 프레임 코너(A·B·C)를 찾는다</p>}
        {zones.map((z) => {
          const selectable = task === 'proposed' && z.ready === true && !pending;
          return (
            <button
              key={z.id}
              className="fl-zone"
              data-on={z.id === picked ? '1' : '0'}
              data-doing={doing === z.id ? '1' : '0'}
              data-state={!z.found ? 'miss' : z.ready === false ? 'noway' : 'ok'}
              disabled={!selectable}
              onClick={() => cell && setPick(cell, taskId, z.id)}
              data-testid={`field-live-zone-${z.id}`}
            >
              <span className="fl-zone-img">
                {z.thumb ? <img src={`data:image/jpeg;base64,${z.thumb.jpg_b64}`} alt={`구역 ${z.id} 이음새 · 둘러보기 ${z.thumb.seq}번 시점`} /> : <i>그림 없음</i>}
              </span>
              <span className="fl-zone-foot">
                <b>{z.id}</b>
                <span>
                  {z.arms?.length ? z.arms.map((a) => `${Math.round(a.length_mm)}mm`).join(' / ') : '—'}
                </span>
                <em>
                  {zoneTag(z, { picked, doing, selectable })}
                  {myEdit?.corner === z.id ? ' · ✎ 수정됨' : ''}
                </em>
              </span>
            </button>
          );
        })}
      </div>

      <div className="fl-actions">
        {task === 'proposed' && (
          <>
            <button className="btn btn-primary" disabled={!picked || !!pending || !connected} onClick={() => picked && taskId && cmd('cmd/approve', { task_id: taskId, corner: picked })} data-testid="field-live-approve">
              {picked ? `구역 ${picked} 승인 · 용접 시작` : '용접할 구역을 고른다'}
            </button>
            <button className="btn btn-secondary" disabled={!!pending || !connected} onClick={() => taskId && cmd('cmd/reject', { task_id: taskId })}>
              거부
            </button>
          </>
        )}
        {task === 'completed' && (
          <>
            <button className="btn btn-primary" disabled={!!pending} onClick={() => taskId && cmd('cmd/confirm', { task_id: taskId, result: 'ok' })} data-testid="field-live-ok">
              검수 합격
            </button>
            <button className="btn btn-secondary" disabled={!!pending} onClick={() => taskId && cmd('cmd/confirm', { task_id: taskId, result: 'fail' })}>
              불합격
            </button>
          </>
        )}
        {task === 'editing' && (
          <a className="btn btn-primary fl-editlink" href={`${import.meta.env.BASE_URL}corner${window.location.search}`}>
            경로 수정 중 · 코너 용접 화면에서 고친다 →
          </a>
        )}
        {task === 'paused' && (
          <button className="btn btn-primary" disabled={!!pending} onClick={() => cmd('cmd/resume', {})}>
            재개
          </button>
        )}
        <button className="btn btn-secondary" disabled={!canScan} onClick={feed.scan} data-testid="field-live-scan">
          {feed.scanning ? `둘러보는 중… ${scanPct != null ? `${scanPct}%` : ''}` : '주변 둘러보기'}
        </button>
      </div>
      {rejected && <p className="fl-warn">{rejected.message}</p>}
    </section>
  );
}

/** 쉬는 자세 영상 위에 찾은 코너의 이음새(가지 끝 → 마디 → 가지 끝). 카메라가 거꾸로 달려 영상을 바로 세워 보여 주므로 원본 픽셀도 같이 돌린다 */
function SeamOverlay({ zones, size, picked }: { zones: Zone[]; size: [number, number]; picked: string | null }) {
  const lines = zones.filter((z) => z.path_px && z.path_px.length >= 2);
  if (!lines.length) return null;
  return (
    <svg className="fl-cam-svg" viewBox={`0 0 ${size[0]} ${size[1]}`} preserveAspectRatio="xMidYMid slice">
      {lines.map((z) => {
        const p = z.path_px!.map(([x, y]) => [size[0] - 1 - x, size[1] - 1 - y]);
        const n = p[Math.min(1, p.length - 1)];
        return (
          <g key={z.id} className="fl-seam" data-on={z.id === picked ? '1' : '0'} data-miss={z.found ? '0' : '1'}>
            <polyline points={p.map((q) => q.join(',')).join(' ')} />
            <circle cx={n[0]} cy={n[1]} r={9} />
            <text x={n[0] + 14} y={n[1] - 12}>
              {z.id}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

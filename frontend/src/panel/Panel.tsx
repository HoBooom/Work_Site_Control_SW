import { useEffect, useState } from 'react';
import { useShallow } from 'zustand/react/shallow';
import type { CommandPayloads, SiteConfig } from '../contracts/messages.gen';
import { useBus } from '../app/bus-context';
import { MetricTiles } from '../metrics/MetricTiles';
import { CameraView } from './CameraView';
import { HINT, controlsFor, type ControlId } from './controls';
import { cellVisualState } from '../scene/cell-view';
import { jobName, showsProgress, uiState } from './ui-state';
import { useSelection } from '../scene/selection';
import { cellKey, useTwinStore } from '../store/twin-store';
import { WorkPane } from '../field/WorkPane';
import { CornerFlow, LiveCam, NoMap } from '../field/CornerFlow';
import { pickedFor, pickedListFor, useCornerPick } from '../field/corner-pick';
import { SEAM_SIZE, seamStart } from '../field/SeamEditor';
import { armAttached, useLiveStore } from '../live/live-store';

/**
 * 사이드 패널(UI-01, UI-02). 로봇을 고르지 않았으면 로봇 목록, 고르면 그 로봇의 영상·작업·메트릭.
 * 작업 버튼은 서버 상태로만 활성화하고(UI-04), 명령을 보낸 뒤에는 서버 응답(상태 변화나 거부 알람)이 올 때까지 기다린다.
 */
export function Panel({ config }: { config: SiteConfig }) {
  const selected = useSelection((s) => s.selected);
  const cell = selected?.site === config.site ? config.cells.find((c) => c.id === selected.cell) : undefined;
  return cell ? <UnitPanel config={config} cellId={cell.id} name={cell.name} /> : <RobotList config={config} />;
}

/** 로봇을 고르지 않았을 때: 로봇 카드 목록. 하단 독에도 같은 로봇 버튼이 늘 있다 */
function RobotList({ config }: { config: SiteConfig }) {
  const select = useSelection((s) => s.select);
  const states = useTwinStore(useShallow((s) => config.cells.map((c) => cellVisualState(s.cells[cellKey(config.site, c.id)]))));
  const jobs = useTwinStore(useShallow((s) => config.cells.map((c) => s.cells[cellKey(config.site, c.id)]?.proposal?.surface ?? null)));
  // 구역 제안(ADR 0044·0050)이면 승인한 구역 → 서버가 제안한 구역
  const joints = useTwinStore(useShallow((s) => config.cells.map((c) => { const x = s.cells[cellKey(config.site, c.id)]; return (x?.proposal?.corners?.length ? x.task?.corner : null) ?? x?.proposal?.joint?.id ?? null; })));
  const zoned = useTwinStore(useShallow((s) => config.cells.map((c) => !!s.cells[cellKey(config.site, c.id)]?.proposal?.corners?.length)));
  // 실물 팔 흐름(ADR 0042·0044): 로봇 목록 아래에 ① 주변 인지(3D 지도) · ② 로봇이 보는 화면(손목 카메라 · 용접 구역 · 승인)
  const hasMap = useLiveStore((s) => !!s.feed?.scene);
  const liveName = useLiveStore((s) => (armAttached(s, s.feed?.cell) ? (config.cells.find((c) => c.id === s.feed?.cell)?.name ?? null) : null));
  return (
    <div className="panel-list" data-testid="robot-list">
      <div className="panel-list-head">
        <div className="panel-h1">로봇 {config.cells.length}대</div>
        <div className="panel-sub">로봇을 고르면 카메라 영상과 제안 경로가 뜬다</div>
      </div>
      <div className="panel-scroll">
        {config.cells.map((c, i) => {
          const st = uiState(states[i]);
          return (
            <button
              key={c.id}
              className="robot-card"
              data-testid={`robot-card-${c.id}`}
              data-state={states[i]}
              onClick={() => select({ site: config.site, cell: c.id, kind: 'robot', id: c.id })}
            >
              <span className="dot dot-lg" style={{ background: st.dot }} />
              <span className="robot-card-text">
                <span className="robot-card-name">{c.name}</span>
                <span className="panel-sub">{jobName(config, jobs[i], joints[i], zoned[i])}</span>
              </span>
              <span className="robot-card-state">{st.label}</span>
            </button>
          );
        })}
        {liveName && (
          <>
            <div className="panel-live-head">{liveName} · 로봇이 본 작업 화면</div>
            {/* ① 인지 맵(관절값대로 움직이는 팔) ② 손목 카메라 실시간(용접 중이면 아크광). 로봇을 누르면 그 작업 흐름 */}
            <div className="panel-live" data-testid="robot-list-live">
              {hasMap ? <WorkPane steps={false} inset={false} /> : <NoMap />}
              <LiveCam />
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/** 명령을 보낸 뒤 응답을 기다리는 최대 시간. 넘으면 버튼을 다시 연다(서버가 응답하지 않은 것) */
const PENDING_TIMEOUT_MS = 5000;

function UnitPanel({ config, cellId, name }: { config: SiteConfig; cellId: string; name: string }) {
  const site = config.site;
  const bus = useBus();
  const select = useSelection((s) => s.select);
  const c = useTwinStore((s) => s.cells[cellKey(site, cellId)]);
  const state = cellVisualState(c);
  const st = uiState(state);
  const progress = c?.progress?.task_id === c?.task?.task_id ? (c?.progress?.progress ?? 0) : 0;
  const [pending, setPending] = useState<{ cmdId: string; task: unknown; snap: unknown; kind: 'cmd' | 'drag' } | null>(null);
  // 실물 팔이면 코너 용접 흐름(ADR 0044 7절)을 이 패널에서 한다. 경로를 고칠 때(그리기)만 카메라 그리기 화면
  // 지도가 아직 없어도 팔이 붙어 있으면 연다: 첫 '주변 둘러보기'를 여기서 누른다
  const live = useLiveStore((s) => armAttached(s, cellId));
  // 고른 용접 구역: 화면에만 둔다(승인할 때 cmd/approve.corner로 싣는다). 오른쪽 트윈도 같은 것을 칠한다(corner-pick). 승인 뒤에는 서버가 알린 코너
  const picks = useCornerPick((s) => s.picks);
  const togglePick = useCornerPick((s) => s.toggle);
  const taskId = c?.task?.task_id ?? null;
  const corners = c?.proposal?.task_id === taskId ? (c?.proposal?.corners ?? null) : null;
  const needPick = !!corners?.length;
  // 서버가 순찰 뒤 제안한 구역(ADR 0053): 사람이 따로 고르지 않았으면 이것이 고른 구역이다(바로 승인할 수 있다). 다른 구역을 누르면 그것으로 바뀐다
  const suggested = needPick && c?.proposal?.joint && corners?.some((z) => z.id === c.proposal?.joint?.id && z.ready) ? c.proposal.joint : null;
  const mine = pickedListFor(picks, cellId, taskId);
  const bySuggestion = !!suggested && !mine.length && !c?.task?.corner;
  const picked = c?.task?.corner ?? pickedFor(picks, cellId, taskId) ?? suggested?.id ?? null;
  // 고른 구역 전부(고른 순서 = 용접 순서, ADR 0046). 승인 뒤에는 서버가 알린 것
  const pickedList = c?.task?.corners ?? (c?.task?.corner ? [c.task.corner] : mine.length ? mine : suggested ? [suggested.id] : []);
  // 경로 수정(ADR 0045): 고른 구역 사진 위 이음새 세 점의 초안. 보낸 것은 corner-pick(edits)에 남는다
  const edit = useCornerPick((s) => (taskId ? s.edits[taskId] : undefined));
  const markEdited = useCornerPick((s) => s.edited);
  const [draft, setDraft] = useState<[number, number][] | null>(null);
  useEffect(() => {
    if (state !== 'editing') setDraft(null);
  }, [state]);
  const seamEditing = live && needPick && state === 'editing' && !!picked;
  const photo = useLiveStore((s) => s.feed?.cornersRx?.corners.find((z) => z.id === picked)?.thumb?.size) as [number, number] | undefined;
  const seamSize = photo ?? SEAM_SIZE;
  const seam = draft ?? (edit && edit.corner === picked ? edit.path_px : seamStart(seamSize));

  // 서버 응답: 작업 상태가 바뀌었거나, 수렴 결과(task/snap)가 왔거나, 이 명령의 거부 알람이 왔으면 기다림을 끝낸다
  useEffect(() => {
    if (!pending) return;
    const rejected = Object.values(c?.alarms ?? {}).some((a) => a.cmd_id === pending.cmdId);
    if (c?.task !== pending.task || c?.snap !== pending.snap || rejected) setPending(null);
  }, [c?.task, c?.snap, c?.alarms, pending]);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => setPending(null), PENDING_TIMEOUT_MS);
    return () => clearTimeout(t);
  }, [pending]);

  const send = (id: ControlId) => {
    if (!bus) return;
    const task_id = c?.task?.task_id ?? '';
    let cmdId: string;
    switch (id) {
      case 'approve':
        if (needPick && !pickedList.length) return; // 구역을 골라야 승인한다
        cmdId = bus.command(
          cellId,
          'cmd/approve',
          needPick ? (pickedList.length > 1 ? { task_id, corner: pickedList[0], corners: pickedList as [string, ...string[]] } : { task_id, corner: pickedList[0] }) : { task_id },
        );
        break;
      case 'reject':
        cmdId = bus.command(cellId, 'cmd/reject', { task_id });
        break;
      case 'edit':
        cmdId = bus.command(cellId, 'cmd/edit_start', { task_id });
        break;
      case 'edit-cancel':
        cmdId = bus.command(cellId, 'cmd/edit_cancel', { task_id });
        break;
      case 'confirm-ok':
        cmdId = bus.command(cellId, 'cmd/confirm', { task_id, result: 'ok' });
        break;
      case 'confirm-fail':
        cmdId = bus.command(cellId, 'cmd/confirm', { task_id, result: 'fail' });
        break;
      case 'resume':
        cmdId = bus.command(cellId, 'cmd/resume', {});
        break;
      case 'estop':
        bus.command(cellId, 'cmd/estop', { reason: '로봇별 정지' });
        return; // 정지는 기다리지 않는다(언제나 다시 누를 수 있게)
    }
    // 화면은 바꾸지 않는다: 서버의 task/state가 오면 바뀐다(frontend 핵심 규칙)
    setPending({ cmdId, task: c?.task, snap: c?.snap, kind: 'cmd' });
  };

  /** UI-05: 손을 뗄 때 한 번. 그린 경로(원본 픽셀)를 서버가 용접선으로 수렴시킨다 */
  const sendDrag = (path_px: [number, number][], frame_id: string) => {
    if (!bus || !c?.task?.task_id || path_px.length < 2) return;
    const path = path_px as CommandPayloads['cmd/drag']['path_px']; // 계약: 2점 이상(위에서 확인)
    const cmdId = bus.command(cellId, 'cmd/drag', { task_id: c.task.task_id, frame_id, path_px: path });
    setPending({ cmdId, task: c.task, snap: c.snap, kind: 'drag' });
  };

  const sendSeam = () => {
    if (!taskId || !picked || !c?.proposal?.frame_id) return;
    markEdited(taskId, picked, seam);
    sendDrag(seam, c.proposal.frame_id);
  };

  const connected = !!bus && c?.online !== false;
  const all = controlsFor(state, !!pending, connected);
  const stop = all.find((b) => b.id === 'estop');
  const controls = all.filter((b) => b.id !== 'estop');
  // 주 동작(파랑)은 승인·합격. 재개는 어두운 버튼, 나머지는 흰 버튼(디자인 v3)
  const CLASS: Record<ControlId, string> = {
    edit: 'btn btn-secondary',
    'edit-cancel': 'btn btn-secondary',
    reject: 'btn btn-secondary',
    approve: 'btn btn-primary btn-wide',
    'confirm-fail': 'btn btn-secondary',
    'confirm-ok': 'btn btn-primary btn-wide',
    resume: 'btn btn-dark btn-wide',
    estop: 'btn btn-stop',
  };
  const progressShown = showsProgress(state);
  const scanning = useLiveStore((s) => live && !!s.feed?.scanning);
  const showFlow = live && (state !== 'editing' || seamEditing);
  const confidence = c?.proposal ? Math.round((c.proposal.confidence ?? 0) * 100) : null;
  const hint = !connected
    ? '서버와 연결이 끊겼다'
    : pending
      ? '서버 응답을 기다리는 중…'
      : seamEditing
        ? `구역 ${picked} 사진 위 점 세 개를 진짜 이음새에 맞춘다`
        : state === 'editing' && c?.snap?.ok === false && c.snap.task_id === c.task?.task_id
        ? '수렴 실패: 그린 선이 용접선에서 멀다. 빨간 점선 가까이 다시 그린다'
        : needPick && state === 'proposed'
          ? scanning
            ? '팔이 주변을 둘러보는 중이다. 끝나면 승인할 수 있다'
            : bySuggestion
            ? `AI 제안: 구역 ${suggested?.id}${suggested?.reason ? ` · ${suggested.reason}` : ''}. 로봇이 그 구역을 바라보며 기다린다 · 승인하거나 다른 구역을 눌러 바꾼다`
            : pickedList.length
            ? pickedList.length > 1
              ? `구역 ${pickedList.join(' → ')} 순서로 이어서 용접한다. 승인하면 시작한다`
              : `구역 ${pickedList[0]}를 골랐다. 더 고르면 이어서 용접한다`
            : '용접할 구역을 고른다(여러 개를 고르면 고른 순서대로 이어서 용접)'
          : c?.proposal?.joint && state === 'proposed'
          ? `AI가 연결부 ${c.proposal.joint.candidates.join('·')} 가운데 ${c.proposal.joint.id}를 골랐다. 확인하고 승인한다`
          : live && state === 'idle'
            ? scanning
              ? '로봇이 용접 구역을 돌아보는 중이다. 끝나면 용접할 구역을 제안한다'
              : '로봇의 제안을 기다리는 중 · 용접 구역 확인을 누르면 바로 다시 돌아본다'
            : (HINT[state] ?? '');
  return (
    <div className="unit" data-testid="unit-panel" data-cell={cellId} data-state={state} data-pending={pending ? '1' : '0'}>
      <div className="unit-head">
        <button className="btn btn-secondary btn-square" onClick={() => select(null)} aria-label="로봇 목록으로">
          ←
        </button>
        <div className="unit-title">
          <div className="panel-h1 ellipsis">{name}</div>
          <div className="panel-sub ellipsis">{jobName(config, c?.proposal?.surface, needPick ? (picked ?? null) : c?.proposal?.joint?.id, needPick)}</div>
        </div>
        {stop && (
          <button className={CLASS.estop} data-testid="btn-estop" disabled={!stop.enabled} onClick={() => send('estop')}>
            {stop.label}
          </button>
        )}
      </div>

      <div className="panel-scroll" data-testid="unit-work">
        <div className="unit-hero">
          <div className="hero-num" data-testid={progressShown ? 'unit-progress' : 'unit-hero'}>
            {progressShown ? Math.round(progress * 100) : (confidence ?? '–')}
            <span className="hero-unit">%</span>
          </div>
          <div className="hero-side">
            <div className="hero-row">
              <span className="hero-label">{progressShown ? '진행률' : 'AI 신뢰도'}</span>
              <span className="state-badge" data-testid="unit-state" style={{ background: st.dot }}>
                {st.label}
              </span>
            </div>
            <div className="meter">
              <div style={{ width: `${(progressShown ? progress : 0) * 100}%` }} />
            </div>
            <div className="panel-sub">
              작업 <span data-testid="unit-task">{c?.task?.task_id ?? '없음'}</span>
            </div>
          </div>
        </div>

        {showFlow ? (
          <CornerFlow task={state} c={c} picked={picked} pickedList={pickedList} suggested={bySuggestion ? (suggested?.id ?? null) : null} onPick={(id) => togglePick(cellId, taskId, id)} pending={!!pending} edit={edit} seam={seamEditing ? { path: seam, size: seamSize, onChange: setDraft } : null} />
        ) : (
          <CameraView site={site} cellId={cellId} name={name} onDraw={sendDrag} drawPending={pending?.kind === 'drag'} />
        )}

        <MetricTiles cell={c} />
      </div>

      <div className="unit-foot">
        <div className="hint-bar" data-testid="unit-hint">
          <span className="dot dot-ring" style={{ background: st.dot }} />
          <span>{hint}</span>
        </div>
        {controls.length > 0 && (
          <div className="controls">
            {controls.map((b) => (
              <button
                key={b.id}
                className={CLASS[b.id]}
                data-testid={`btn-${b.id}`}
                disabled={!b.enabled || (b.id === 'approve' && needPick && (!pickedList.length || scanning)) || (b.id === 'edit' && needPick && !picked)}
                onClick={() => send(b.id)}
              >
                {b.id === 'approve' && needPick ? (pickedList.length > 1 ? `구역 ${pickedList.join('·')} 승인 · 이어서 용접` : pickedList.length ? `구역 ${pickedList[0]} 승인 · 용접 시작` : '구역을 고른다') : b.id === 'edit' && needPick ? '✎ 경로 수정' : b.id === 'reject' && suggested ? '거부 · 다시 둘러보기' : b.label}
              </button>
            ))}
            {seamEditing && (
              <button className="btn btn-primary btn-wide" data-testid="btn-seam-send" disabled={!!pending || !connected} onClick={sendSeam}>
                이 경로로 맞춤
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// Mock 서버의 작업 상태 머신(셀 하나 = 로봇 하나). 순수 모듈: 시각(now)과 입력을 받아 보낼 메시지를 돌려준다.
// 규칙은 frontend/docs/spec.md 3절 표다. 서버 단계에서 server/docs/state-machine.md로 옮겨 같은 표를 따른다.
//
// 메시지는 { suffix, payload } (payload에 v·ts는 붙이지 않는다. 보내는 쪽이 붙인다).
import { snapToSeam, toMm } from './geometry.mjs';

export const RUN_MS = 8000; // Mock 용접 시간
export const PROGRESS_EVERY_MS = 500;
export const FAIL_STOP = 3; // 불합격이 이만큼 이어지면 그 로봇을 멈춘다(0이면 끔, ADR 0013)

/**
 * @param {{ cell: string, frame: { surface: string, seam_px: number[][], size: number[], H: number[] }, runMs?: number, failStop?: number }} opts
 */
export function createUnit({ cell, frame, runMs = RUN_MS, failStop = FAIL_STOP }) {
  return {
    cell,
    frame,
    runMs,
    failStop,
    failStreak: 0, // 이어진 불합격 수
    checksPending: 0, // 관리자의 현장 확인을 기다리는 불합격 수(Mock 서버에는 확인을 적는 길이 없다: 다시 띄우면 0)
    pauseCode: null, // 일시정지 까닭(재개할 때 그 알람을 푼다)
    state: 'idle',
    taskId: null,
    taskSeq: 0,
    frameSeq: 0,
    frameId: null,
    proposal: null, // { path, path_px, confidence }
    startedAt: 0,
    progress: 0,
    lastProgressAt: 0,
    resumeTo: null, // 정지 전에 하던 작업이 있으면 proposed
    alarmSeq: 0,
  };
}

const stateMsg = (u) => ({
  suffix: 'task/state',
  // 고른 코너(ADR 0045): 그 작업이 끝날 때까지 싣는다. 웹이 트윈에서 같은 연결부를 칠한다
  payload: { state: u.state, task_id: u.taskId, ...(u.corner && u.taskId && ['running', 'paused', 'estopped', 'completed'].includes(u.state) ? { corner: u.corner } : {}) },
});
const proposalMsg = (u) => ({
  suffix: 'task/proposal',
  payload: {
    task_id: u.taskId,
    surface: u.frame.surface,
    path: u.proposal.path,
    confidence: u.proposal.confidence,
    frame_id: u.frameId,
    frame_size: u.proposal.frameSize ?? u.frame.size,
    path_px: u.proposal.path_px,
    ...(u.proposal.corners ? { corners: u.proposal.corners } : {}),
  },
});
const alarm = (u, severity, code, message, active = true, extra = {}) => ({
  suffix: 'alarm',
  payload: { alarm_id: extra.alarm_id ?? `${u.cell}-${code.toLowerCase()}-${++u.alarmSeq}`, severity, code, message, active, ...(extra.cmd_id ? { cmd_id: extra.cmd_id } : {}) },
});

/** 수정 모드를 나가면 수렴 실패 알람을 푼다(없었으면 받는 쪽에서 무시한다) */
const snapCleared = (u) => alarm(u, 'info', 'SNAP_FAILED', '수정 끝', false, { alarm_id: `${u.cell}-snap` });

function newFrame(u) {
  u.frameId = `f-${u.cell}-${String(++u.frameSeq).padStart(5, '0')}`;
}

/** Mock 비전: 대기 중인 로봇에 용접선 전체를 제안한다 */
export function propose(u, now, confidence = 0.88) {
  if (u.state !== 'idle') return [];
  u.taskId = `t-${u.cell}-${String(++u.taskSeq).padStart(4, '0')}`;
  newFrame(u);
  const path_px = u.frame.seam_px.map((p) => [...p]);
  u.proposal = { path_px, path: toMm(u.frame.H, path_px), confidence };
  u.state = 'proposed';
  return [stateMsg(u), proposalMsg(u)];
}

/**
 * 코너 용접 시연(ADR 0044): 둘러보기로 찾은 코너 가운데 고를 수 있는 것을 제안한다. 승인할 때 corner를 꼭 싣는다
 * @param {{ id: string, found: boolean, ready?: boolean }[]} corners
 */
export function proposeCorners(u, corners) {
  if (u.state !== 'idle' && u.state !== 'completed') return [];
  u.taskId = `t-${u.cell}-${String(++u.taskSeq).padStart(4, '0')}`;
  newFrame(u);
  const path_px = u.frame.seam_px.map((p) => [...p]);
  u.proposal = { path_px, path: toMm(u.frame.H, path_px), confidence: 0.8, corners, edited: false };
  u.corner = null;
  u.state = 'proposed';
  return [stateMsg(u), proposalMsg(u)];
}

const reject = (u, cmd, payload, why) => ({
  accepted: false,
  out: [alarm(u, 'warning', 'CMD_REJECTED', `${cmd} 거부: ${why}`, true, { cmd_id: payload.cmd_id })],
});

/** 명령 하나. 받아들이면 상태를 바꾸고 보낼 메시지를, 아니면 거부 알람을 돌려준다 */
export function command(u, name, payload, now) {
  const needTask = ['edit_start', 'edit_cancel', 'drag', 'approve', 'reject', 'confirm'].includes(name);
  if (needTask && payload.task_id !== u.taskId) return reject(u, name, payload, `지금 작업(${u.taskId ?? '없음'})이 아니다`);
  switch (name) {
    case 'edit_start': {
      if (u.state !== 'proposed') return reject(u, name, payload, `${u.state} 상태`);
      u.state = 'editing';
      newFrame(u); // 지금 프레임을 멈춘다
      return { accepted: true, out: [stateMsg(u), proposalMsg(u)] };
    }
    case 'drag': {
      if (u.state !== 'editing') return reject(u, name, payload, `${u.state} 상태`);
      if (payload.frame_id !== u.frameId) return reject(u, name, payload, `멈춘 프레임(${u.frameId})이 아니다`);
      if (u.proposal?.corners) {
        // 코너 경로 수정(ADR 0045): 사람이 구역 사진 위에 다시 놓은 이음새(가지 끝 → 마디 → 가지 끝)를 그대로 받는다(시연은 맞춤 없음).
        // 고친 것은 기록(사람 개입)으로 남고, 승인하면 그 경로로 간다
        const path_px = payload.path_px.map((p) => [Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
        u.proposal = { ...u.proposal, path_px, frameSize: [600, 400], edited: true };
        u.state = 'proposed';
        const snap = { suffix: 'task/snap', payload: { task_id: u.taskId, ok: true, path: u.proposal.path, frame_id: u.frameId, frame_size: [600, 400], path_px } };
        return { accepted: true, out: [snap, stateMsg(u), proposalMsg(u), snapCleared(u)] };
      }
      const s = snapToSeam(u.frame.seam_px, payload.path_px);
      const snap = { suffix: 'task/snap', payload: { task_id: u.taskId, ok: s.ok, surface: u.frame.surface, path: toMm(u.frame.H, s.path_px), frame_id: u.frameId, frame_size: u.frame.size, path_px: s.path_px } };
      if (!s.ok) return { accepted: true, out: [snap, alarm(u, 'info', 'SNAP_FAILED', '그린 선이 용접선에서 멀다. 다시 그린다', true, { alarm_id: `${u.cell}-snap` })] };
      u.proposal = { path_px: s.path_px, path: snap.payload.path, confidence: 0.97 };
      u.state = 'proposed';
      return { accepted: true, out: [snap, stateMsg(u), proposalMsg(u), snapCleared(u)] };
    }
    case 'edit_cancel': {
      // 그린 선을 버리고 수정 전 제안으로 돌아간다(제안은 수정 중에 바뀌지 않았다)
      if (u.state !== 'editing') return reject(u, name, payload, `${u.state} 상태`);
      u.state = 'proposed';
      return { accepted: true, out: [stateMsg(u), proposalMsg(u), snapCleared(u)] };
    }
    case 'approve': {
      if (u.state !== 'proposed') return reject(u, name, payload, `${u.state} 상태`);
      if (u.proposal?.corners) {
        const c = u.proposal.corners.find((x) => x.id === payload.corner);
        if (!c) return reject(u, name, payload, '고른 코너가 없다(corner를 싣는다)');
        if (!c.ready) return reject(u, name, payload, `코너 ${c.id}는 용접할 수 없다`);
        u.corner = c.id;
      }
      u.state = 'running';
      u.startedAt = now;
      u.progress = 0;
      u.lastProgressAt = now;
      return { accepted: true, out: [stateMsg(u), { suffix: 'task/progress', payload: { task_id: u.taskId, progress: 0 } }] };
    }
    case 'reject': {
      // 제안 경로를 버리고 idle로(서버 task/machine.py와 같다). 잠시 뒤 새 제안
      if (u.state !== 'proposed' && u.state !== 'editing') return reject(u, name, payload, `${u.state} 상태`);
      const editing = u.state === 'editing';
      u.state = 'idle';
      u.taskId = null;
      u.proposal = null;
      return { accepted: true, out: [stateMsg(u), ...(editing ? [snapCleared(u)] : [])] };
    }
    case 'confirm': {
      if (u.state !== 'completed') return reject(u, name, payload, `${u.state} 상태`);
      u.state = 'idle';
      u.taskId = null;
      u.proposal = null;
      if (payload.result !== 'fail') {
        u.failStreak = 0;
        return { accepted: true, out: [stateMsg(u)] };
      }
      // 불합격: 같은 자리를 다시 제안하지 않는다. 현장 확인 대기로 쌓고 다음 작업으로. 이어지면 멈춘다(서버 task/machine.py와 같다)
      u.failStreak += 1;
      u.checksPending += 1;
      const check = alarm(u, 'warning', 'WELD_FAILED', `불합격 ${u.checksPending}건: 관리자 현장 확인 대기`, true, { alarm_id: `${u.cell}-check` });
      if (u.failStop && u.failStreak >= u.failStop) {
        u.state = 'paused';
        u.pauseCode = 'FAIL_STREAK';
        u.resumeTo = 'idle';
        const stop = alarm(u, 'warning', 'FAIL_STREAK', `불합격 연속 ${u.failStreak}건: 로봇을 멈췄다. 관리자 확인 뒤 재개한다`, true, { alarm_id: `${u.cell}-fail-streak` });
        return { accepted: true, out: [stateMsg(u), check, stop] };
      }
      return { accepted: true, out: [stateMsg(u), check] };
    }
    case 'estop': {
      if (u.state === 'estopped') return { accepted: true, out: [] };
      u.resumeTo = u.taskId ? 'proposed' : 'idle';
      u.state = 'estopped';
      return { accepted: true, out: [stateMsg(u), alarm(u, 'critical', 'ESTOP', payload.reason ? `긴급정지: ${payload.reason}` : '긴급정지', true, { alarm_id: `${u.cell}-estop` })] };
    }
    case 'resume': {
      if (u.state !== 'estopped' && u.state !== 'paused') return reject(u, name, payload, `${u.state} 상태`);
      const wasEstop = u.state === 'estopped';
      u.state = u.resumeTo ?? 'idle';
      if (u.state === 'idle') u.taskId = null;
      u.resumeTo = null;
      const out = [stateMsg(u)];
      if (u.state === 'proposed') out.push(proposalMsg(u));
      if (wasEstop) out.push(alarm(u, 'critical', 'ESTOP', '긴급정지 해제', false, { alarm_id: `${u.cell}-estop` }));
      const code = u.pauseCode ?? (wasEstop ? null : 'HEARTBEAT_LOST');
      if (code === 'FAIL_STREAK') {
        out.push(alarm(u, 'warning', code, '일시정지 해제', false, { alarm_id: `${u.cell}-fail-streak` }));
        u.failStreak = 0;
      } else if (code) out.push(alarm(u, 'warning', code, '일시정지 해제', false, { alarm_id: `${u.cell}-heartbeat` }));
      u.pauseCode = null;
      return { accepted: true, out };
    }
    case 'scan': // 작업 전 둘러보기(ADR 0019)는 실물·가상 팔(파이썬 서버의 ArmRobot)만 한다
      return reject(u, name, payload, '이 로봇은 둘러보기를 하지 않는다(실물·가상 팔만)');
    default:
      return reject(u, name, payload, '모르는 명령');
  }
}

/** 사람이 둘러보기를 눌렀다(ADR 0049): 어느 단계든 하던 작업을 닫고 처음으로(서버 task/machine.py supersede와 같다). 긴급정지면 null */
export function supersede(u) {
  if (u.state === 'estopped' || (u.state === 'paused' && u.pauseCode === 'FAIL_STREAK')) return null;
  const out = u.state === 'editing' ? [snapCleared(u)] : [];
  if (u.state === 'paused' && u.pauseCode) out.push(alarm(u, 'warning', u.pauseCode, '둘러보기로 작업을 닫았다', false, { alarm_id: `${u.cell}-heartbeat` }));
  if (u.proposal?.corners) u.corner = true; // 코너 시연 셀: 스스로 제안하지 않고 새 지도의 구역을 기다린다
  Object.assign(u, { state: 'idle', taskId: null, proposal: null, pauseCode: null, resumeTo: null, progress: 0 });
  return [stateMsg(u), ...out];
}

/** 웹 heartbeat가 끊기면 실행 중인 로봇을 일시정지한다 */
export function pause(u, why) {
  if (u.state !== 'running') return [];
  u.state = 'paused';
  u.pauseCode = 'HEARTBEAT_LOST';
  u.resumeTo = 'proposed';
  return [stateMsg(u), alarm(u, 'warning', 'HEARTBEAT_LOST', why, true, { alarm_id: `${u.cell}-heartbeat` })];
}

/** 시간 진행: 실행 중이면 진행률을 올리고 끝나면 completed */
export function tick(u, now) {
  if (u.state !== 'running') return [];
  u.progress = Math.min(1, (now - u.startedAt) / u.runMs);
  const out = [];
  if (now - u.lastProgressAt >= PROGRESS_EVERY_MS || u.progress >= 1) {
    u.lastProgressAt = now;
    out.push({ suffix: 'task/progress', payload: { task_id: u.taskId, progress: Math.round(u.progress * 10000) / 10000 } });
  }
  if (u.progress >= 1) {
    u.state = 'completed';
    out.push(stateMsg(u));
  }
  return out;
}

/** 처음 붙었을 때 보낼 retained 상태 */
export function snapshot(u) {
  const out = [stateMsg(u)];
  if (u.proposal) out.push(proposalMsg(u));
  return out;
}

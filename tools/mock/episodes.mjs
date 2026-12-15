// Mock 서버의 작업 기록(에피소드, ADR 0014). 파이썬 서버(server/episodes)처럼 작업마다 폴더 하나:
//   {dir}/{날짜}/{task_id}_{created_ts}/episode.json (+ events.jsonl)
// 연구실 서버(lab)가 이 폴더를 읽어 연구자 대시보드에 보인다. 제안 → (수정) → 승인 → 실행 → 확인/거부마다 episode.json을 고쳐 쓴다.
// 프레임 사진·trace는 남기지 않는다(시연용). 쓰기 전에 계약(episode.schema.json)으로 검사하고, 어기면 쓰지 않고 알린다.
import { appendFileSync, mkdirSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const day = (ts) => {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

/**
 * @param {{ dir: string, site: string, validate: (ep: object) => boolean, errors?: () => unknown, log?: (s: string) => void }} opts
 */
export function createEpisodeWriter({ dir, site, validate, errors = () => null, log = () => undefined }) {
  /** task_id → { ep, path } */
  const open = new Map();

  const write = (task) => {
    const r = open.get(task);
    if (!r) return;
    if (!validate(r.ep)) {
      log(`[episodes] 계약에 맞지 않아 쓰지 않음: ${task} ${JSON.stringify(errors())}`);
      return;
    }
    mkdirSync(r.path, { recursive: true });
    // 다 쓴 뒤 바꿔 끼운다: 연구실 서버가 반쯤 쓴 파일을 읽지 않게
    const tmp = join(r.path, 'episode.json.tmp');
    writeFileSync(tmp, JSON.stringify(r.ep, null, 1), 'utf8');
    renameSync(tmp, join(r.path, 'episode.json'));
  };
  const event = (task, ts, kind, detail = {}) => {
    const r = open.get(task);
    if (!r) return;
    mkdirSync(r.path, { recursive: true });
    appendFileSync(join(r.path, 'events.jsonl'), JSON.stringify({ ts, kind, detail }) + '\n', 'utf8');
  };

  return {
    /** 새 제안(작업이 열림) */
    proposed(u, now = Date.now()) {
      const p = u.proposal;
      const ep = {
        v: 1,
        episode_id: `${site}_${u.taskId}_${now}`,
        site,
        cell: u.cell,
        task_id: u.taskId,
        ...(u.frame.surface && !p.corners ? { surface: u.frame.surface } : {}),
        created_ts: now,
        outcome: 'open',
        model_version: p.corners ? 'frame-corners/demo' : 'mock-vision',
        frame_size: u.frame.size,
        proposal: { path_px: p.path_px, path: p.path, confidence: p.confidence },
        edits: [],
        env: { start: {} },
      };
      open.set(u.taskId, { ep, path: join(dir, day(now), `${u.taskId}_${now}`) });
      write(u.taskId);
      event(u.taskId, now, 'proposed', { confidence: p.confidence, ...(p.corners ? { corners: p.corners.map((c) => c.id) } : {}) });
    },
    /** 받아들인 명령. task = 명령 전의 task_id(확인·거부는 명령 뒤에 지워진다) */
    command(u, name, payload, task, now = Date.now()) {
      const r = open.get(task);
      if (!r) return;
      const ep = r.ep;
      if (name === 'drag') {
        ep.edits.push({ ts: now, ok: true, drawn_px: payload.path_px, path_px: u.proposal.path_px, score: 1 });
        event(task, now, 'edited', { ok: true });
      } else if (name === 'approve') {
        const p = u.proposal;
        ep.final = { ts: now, path_px: p.path_px, path: p.path, confidence: p.confidence, edited: !!p.edited || ep.edits.some((e) => e.ok), operator: payload.operator };
        ep.run = { started_ts: now, frames: 0, stops: [] };
        event(task, now, 'approved', { operator: payload.operator, edited: ep.final.edited, ...(payload.corner ? { corner: payload.corner } : {}) });
      } else if (name === 'estop' && ep.run && !ep.run.ended_ts) {
        ep.run.stops.push('ESTOP');
        event(task, now, 'stopped', { code: 'ESTOP' });
      } else if (name === 'reject') {
        ep.outcome = 'rejected';
        ep.ended_ts = now;
        ep.reject = { ts: now, operator: payload.operator, ...(payload.reason ? { reason: payload.reason } : {}) };
        event(task, now, 'rejected', {});
      } else if (name === 'confirm') {
        ep.outcome = payload.result === 'fail' ? 'fail' : 'ok';
        ep.ended_ts = now;
        ep.confirm = { ts: now, result: ep.outcome, operator: payload.operator };
        if (ep.outcome === 'fail') ep.check = { state: 'pending' };
        event(task, now, 'confirmed', { result: ep.outcome });
      } else return;
      write(task);
      if (ep.outcome !== 'open') open.delete(task);
    },
    /** 로봇이 끝났다(확인 대기) */
    ran(u, now = Date.now()) {
      const r = open.get(u.taskId);
      if (!r?.ep.run) return;
      r.ep.run.ended_ts = now;
      write(u.taskId);
      event(u.taskId, now, 'completed', {});
    },
    /** 멈춤(심장박동 끊김 등) */
    stopped(u, code, now = Date.now()) {
      const r = open.get(u.taskId);
      if (!r?.ep.run || r.ep.run.ended_ts) return;
      r.ep.run.stops.push(code);
      write(u.taskId);
    },
  };
}

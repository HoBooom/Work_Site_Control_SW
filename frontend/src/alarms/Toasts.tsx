import { useEffect, useRef, useState } from 'react';
import type { Alarm, SiteConfig, TaskState } from '../contracts/messages.gen';
import { useSelection } from '../scene/selection';
import { cellKey, useTwinStore } from '../store/twin-store';
import { SEVERITY_UI } from '../panel/ui-state';

/** 알림 한 건. tone은 색과 소리를 정한다 */
export interface Toast {
  id: number;
  cell: string;
  who: string;
  title: string;
  body: string;
  tone: 'attention' | 'success' | 'running' | 'stop' | 'info';
  /** true면 자동으로 닫지 않는다(사람 차례·멈춤·치명 알람) */
  sticky: boolean;
  /** state = 작업 상태 알림(그 로봇 상태가 바뀌면 닫힌다), alarm = 알람 알림 */
  kind: 'state' | 'alarm';
}

/** 상태가 바뀌어 들어올 때 띄우는 알림. 없는 상태(idle 등)는 띄우지 않는다. 사람 차례(승인·확인)와 멈춤은 처리될 때까지 남긴다 */
/** 연결부 작업의 알림 글(ADR 0043) */
/** 구역(코너) 제안(ADR 0053): 서버가 순찰 뒤 한 구역을 골랐다. 팔은 그 구역을 바라보며 기다린다 */
function zoneToast(state: TaskState['state'], id: string, reason: string | undefined): string | null {
  if (state === 'proposed') return `AI가 구역 ${id} 용접을 제안했다${reason ? `(${reason})` : ''}. 로봇이 그 구역을 바라보며 기다린다. 승인하거나 다른 구역을 고른다.`;
  if (state === 'running') return `구역 ${id} 용접 중이다.`;
  if (state === 'completed') return `구역 ${id} 용접이 끝났다. 결과를 확인하고 합격·불합격을 고른다.`;
  return null;
}

function jointToast(state: TaskState['state'], id: string, candidates: string[]): string | null {
  if (state === 'proposed') return `AI가 연결부 ${candidates.join('·')} 가운데 ${id}를 골랐다. 확인하고 승인한다.`;
  if (state === 'running') return `연결부 ${id} 용접 중이다.`;
  if (state === 'completed') return `연결부 ${id} 용접이 끝났다. 결과를 확인하고 합격·불합격을 고른다.`;
  return null;
}

const STATE_TOAST: Partial<Record<TaskState['state'], Pick<Toast, 'title' | 'body' | 'tone' | 'sticky'>>> = {
  proposed: { title: '용접 승인 대기', body: 'AI가 경로를 제안했다. 확인하고 승인한다.', tone: 'attention', sticky: true },
  running: { title: '용접 시작', body: '승인한 경로로 용접 중이다.', tone: 'running', sticky: false },
  completed: { title: '용접 완료', body: '결과를 확인하고 합격·불합격을 고른다.', tone: 'success', sticky: true },
  paused: { title: '일시정지', body: '로봇이 멈췄다. 확인 후 재개한다.', tone: 'stop', sticky: true },
  estopped: { title: '긴급정지', body: '로봇이 긴급정지했다.', tone: 'stop', sticky: true },
};

const ALARM_TONE: Record<Alarm['severity'], Toast['tone']> = { critical: 'stop', warning: 'attention', info: 'info' };

/** 이 시간보다 오래된 메시지(접속할 때 받은 retained 상태)는 알림으로 띄우지 않는다 */
const FRESH_MS = 15_000;
/** 자동으로 닫히는 시간 */
export const TOAST_MS = 8_000;
const MAX_TOASTS = 4;

/** 짧은 알림음(Web Audio). 브라우저가 아직 소리를 막고 있으면(사용자 조작 전) 조용히 넘어간다 */
let audio: AudioContext | null = null;
function chime(tone: Toast['tone']) {
  try {
    audio ??= new AudioContext();
    if (audio.state === 'suspended') void audio.resume();
    const notes = tone === 'stop' ? [880, 660, 880, 660] : tone === 'success' ? [660, 880] : tone === 'attention' ? [880, 880] : [740];
    const t0 = audio.currentTime;
    notes.forEach((f, i) => {
      const o = audio!.createOscillator();
      const g = audio!.createGain();
      o.type = 'sine';
      o.frequency.value = f;
      const t = t0 + i * 0.16;
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(0.18, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.14);
      o.connect(g).connect(audio!.destination);
      o.start(t);
      o.stop(t + 0.15);
    });
  } catch {
    // 소리를 못 내도 알림은 뜬다
  }
}

/**
 * 서버가 보낸 작업 상태 변화(승인 대기, 용접 시작, 용접 완료, 정지)와 새 알람을 큰 알림으로 띄운다.
 * 화면은 서버 상태를 받은 뒤에만 바뀐다(명령을 보낼 때가 아니라 task/state·alarm을 받을 때 띄운다).
 */
export function useToasts(config: SiteConfig) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);

  useEffect(() => {
    const lastState = new Map<string, string>();
    const seenAlarms = new Set<string>();
    const push = (t: Omit<Toast, 'id'>) => {
      const toast = { ...t, id: nextId.current++ };
      setToasts((xs) => [toast, ...xs].slice(0, MAX_TOASTS));
      chime(t.tone);
    };
    /** 그 로봇의 작업 상태 알림을 닫는다(상태가 바뀌면 지난 알림은 끝난 일이다) */
    const clearState = (cell: string) => setToasts((xs) => xs.filter((x) => x.kind !== 'state' || x.cell !== cell));
    const scan = (s: ReturnType<typeof useTwinStore.getState>, initial: boolean) => {
      const now = Date.now();
      for (const c of config.cells) {
        const cs = s.cells[cellKey(config.site, c.id)];
        const task = cs?.task;
        if (task) {
          const key = `${task.task_id}/${task.state}`;
          // 제안 상태와 제안 내용은 같은 순간에 따로 온다: 내용이 오기 전이면 다음 변화(내용 도착) 때 알린다(연결부 이름을 붙이려고, ADR 0043)
          const waitProposal = task.state === 'proposed' && cs?.proposal?.task_id !== task.task_id;
          if (lastState.get(c.id) !== key && !waitProposal) {
            lastState.set(c.id, key);
            if (!initial) {
              clearState(c.id);
              const def = STATE_TOAST[task.state];
              // 프레임 연결부 작업(ADR 0043)이면 어느 연결부인지 붙인다
              const j = cs?.proposal?.task_id === task.task_id ? cs.proposal.joint : undefined;
              const zone = cs?.proposal?.task_id === task.task_id && cs.proposal.corners?.length ? (task.corner ?? j?.id) : undefined;
              const body = zone && def ? (zoneToast(task.state, zone, task.corner ? undefined : j?.reason) ?? def.body) : j && def ? (jointToast(task.state, j.id, j.candidates) ?? def.body) : def?.body;
              if (def && body && now - task.ts < FRESH_MS) push({ cell: c.id, who: c.name, kind: 'state', ...def, body });
            }
          }
        }
        for (const a of Object.values(cs?.alarms ?? {})) {
          const key = `${c.id}/${a.alarm_id}/${a.ts}`;
          if (seenAlarms.has(key)) continue;
          seenAlarms.add(key);
          if (initial || now - a.ts >= FRESH_MS) continue;
          push({ cell: c.id, who: c.name, title: `${SEVERITY_UI[a.severity].label} 알람`, body: a.message, tone: ALARM_TONE[a.severity], sticky: a.severity === 'critical', kind: 'alarm' });
        }
      }
    };
    scan(useTwinStore.getState(), true);
    return useTwinStore.subscribe((s) => scan(s, false));
  }, [config]);

  // 고정(sticky)이 아닌 알림은 뜬 지 TOAST_MS 뒤에 닫는다(새 알림이 와도 앞 알림의 시간은 그대로)
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const live = new Set(toasts.map((t) => t.id));
    for (const [id, h] of timers.current) {
      if (!live.has(id)) {
        clearTimeout(h);
        timers.current.delete(id);
      }
    }
    for (const t of toasts) {
      if (t.sticky || timers.current.has(t.id)) continue;
      timers.current.set(
        t.id,
        setTimeout(() => setToasts((xs) => xs.filter((x) => x.id !== t.id)), TOAST_MS),
      );
    }
  }, [toasts]);
  useEffect(() => {
    const m = timers.current;
    return () => m.forEach(clearTimeout);
  }, []);

  const dismiss = (id: number) => setToasts((xs) => xs.filter((x) => x.id !== id));
  return { toasts, dismiss };
}

/** 트윈 위 알림 묶음. 누르면 그 로봇을 고르고 닫는다 */
export function ToastStack({ config, toasts, onDismiss }: { config: SiteConfig; toasts: Toast[]; onDismiss: (id: number) => void }) {
  const select = useSelection((s) => s.select);
  if (toasts.length === 0) return null;
  return (
    <div className="toasts" data-testid="toasts" role="status" aria-live="assertive">
      {toasts.map((t) => (
        <div key={t.id} className="toast" data-tone={t.tone} data-testid={`toast-${t.cell}`}>
          <button
            className="toast-main"
            onClick={() => {
              select({ site: config.site, cell: t.cell, kind: 'robot', id: t.cell });
              onDismiss(t.id);
            }}
          >
            <span className="toast-icon" aria-hidden="true" />
            <span className="toast-text">
              <span className="toast-title">
                {t.who} · {t.title}
              </span>
              <span className="toast-body">{t.body}</span>
            </span>
          </button>
          <button className="toast-close" aria-label="알림 닫기" onClick={() => onDismiss(t.id)}>
            ×
          </button>
          {!t.sticky && <span className="toast-timer" style={{ animationDuration: `${TOAST_MS}ms` }} />}
        </div>
      ))}
    </div>
  );
}

/** 한 건 다시 보기: 프레임 위에 AI 제안·사람이 그린 선·승인한 경로를 겹치고, 실행을 돌려 보고, 환경 값과 사건을 본다. 불합격이면 관리자 확인을 적는다. */
import { useEffect, useMemo, useState } from 'react';
import type { Episode } from '../contracts/messages.gen';
import { splitAt } from '../panel/overlay';
import { COLORS } from '../scene/cell-view';
import { frameUrl, getDetail, type Cause, type Detail as DetailData } from './api';
import { CheckForm } from './CheckForm';
import { CheckMark, Outcome } from './List';
import { CAUSE_LABEL, clock, dateTime, duration, envLines, envValue, eventText, frameAt, percent, shots, signals, type Shot } from './logic';

interface Props {
  dir: string;
  causes: Cause[];
  onBack: () => void;
  /** 관리자 확인을 적은 뒤: 목록·건수를 다시 읽게 한다 */
  onChanged: () => void;
}

type Layer = 'ai' | 'drawn' | 'final';
const LAYERS: { id: Layer; label: string; color: string; hint: string }[] = [
  { id: 'ai', label: 'AI 제안', color: '#ffffff', hint: '모델이 처음 낸 경로' },
  { id: 'drawn', label: '사람이 그린 선', color: '#ffd34e', hint: '실선은 그린 선, 점선은 수렴한 결과. 주황은 수렴 실패' },
  { id: 'final', label: '승인한 경로', color: COLORS.seamTodo, hint: '빨강은 남은 구간, 초록은 용접한 구간' },
];
const FAILED = '#f0883e';
/** 장면마다 겹쳐 볼 것: 제안은 AI와 승인한 경로를 견주고, 수정은 AI와 그때 그린 선, 실행·완료는 승인한 경로만 */
const SHOWN: Record<Shot['kind'], Layer[]> = { proposal: ['ai', 'final'], edit: ['ai', 'drawn'], run: ['final'], done: ['final'] };
const pts = (p: readonly (readonly number[])[]) => p.map(([x, y]) => `${x},${y}`).join(' ');

function Overlay({ ep, shot, progress, on }: { ep: Episode; shot: Shot; progress: number; on: Record<Layer, boolean> }) {
  const [w, h] = ep.frame_size;
  const show = (l: Layer) => on[l] && SHOWN[shot.kind].includes(l);
  const edits = shot.edit !== undefined ? [ep.edits[shot.edit]] : [];
  const split = ep.final ? splitAt(ep.final.path_px, progress) : null;
  return (
    <svg className="ad-overlay" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
      {show('ai') && <polyline points={pts(ep.proposal.path_px)} stroke="#ffffff" strokeDasharray={ep.final?.edited ? '10 7' : undefined} data-layer="ai" />}
      {show('drawn') &&
        edits.map((e) => (
          <g key={e.ts} data-layer="drawn">
            <polyline points={pts(e.drawn_px)} stroke={e.ok ? '#ffd34e' : FAILED} />
            {e.path_px && <polyline points={pts(e.path_px)} stroke={e.ok ? '#ffd34e' : FAILED} strokeDasharray="4 6" />}
          </g>
        ))}
      {show('final') && split && (
        <g data-layer="final">
          {split.todo.length > 1 && <polyline points={pts(split.todo)} stroke={COLORS.seamTodo} />}
          {split.done.length > 1 && <polyline points={pts(split.done)} stroke={COLORS.seamDone} />}
        </g>
      )}
    </svg>
  );
}

export function Detail({ dir, causes, onBack, onChanged }: Props) {
  const [got, setGot] = useState<{ data: DetailData | null; error: string | null }>({ data: null, error: null });
  const [shotKey, setShotKey] = useState('proposal');
  const [step, setStep] = useState(0);
  const [on, setOn] = useState<Record<Layer, boolean>>({ ai: true, drawn: true, final: true });
  const [again, setAgain] = useState(0);

  useEffect(() => {
    const ctl = new AbortController();
    getDetail(dir, ctl.signal)
      .then((data) => setGot({ data, error: null }))
      .catch((e: Error) => e.name !== 'AbortError' && setGot({ data: null, error: e.message }));
    return () => ctl.abort();
  }, [dir, again]);

  const d = got.data;
  const list = useMemo(() => (d ? shots(d.episode, d.frames) : []), [d]);
  if (!d) {
    return (
      <main className="ad-detail" data-testid="admin-detail">
        <button type="button" className="ad-btn" onClick={onBack}>
          ← 목록
        </button>
        <p className="ad-empty" data-testid="admin-error">
          {got.error ?? '읽는 중'}
        </p>
      </main>
    );
  }

  const { episode: ep, row, trace } = d;
  const shot = list.find((s) => s.key === shotKey) ?? list[0];
  const at = trace[Math.min(step, trace.length - 1)];
  const progress = shot.kind === 'done' ? 1 : shot.kind === 'run' ? (at?.progress ?? 0) : 0;
  const file = shot.kind === 'run' ? (frameAt(trace, step) ?? shot.file) : shot.file;
  const live = shot.kind === 'run' && trace.some((t) => t.frame);
  const joints = at?.robot?.joints ? Object.entries(at.robot.joints) : [];
  const env = envLines(ep.env);
  const times: [string, string][] = [['AI 제안', clock(ep.created_ts)]];
  if (ep.final) times.push(['승인', `+${duration(ep.final.ts - ep.created_ts)}`]);
  if (ep.run?.ended_ts) times.push(['실행', duration(ep.run.ended_ts - ep.run.started_ts)]);
  if (ep.confirm && ep.run?.ended_ts) times.push(['확인', `+${duration(ep.confirm.ts - ep.run.ended_ts)}`]);
  if (ep.reject) times.push(['거부', `+${duration(ep.reject.ts - ep.created_ts)}`]);

  return (
    <main className="ad-detail" data-testid="admin-detail" data-outcome={ep.outcome}>
      <div className="ad-detail-head">
        <button type="button" className="ad-btn" onClick={onBack} data-testid="admin-back">
          ← 목록
        </button>
        <div className="ad-title">
          <h2 data-testid="admin-task">{ep.task_id}</h2>
          <p className="ad-sub">
            {ep.site} · {ep.cell}
            {ep.surface ? ` · ${ep.surface}` : ''} · {dateTime(ep.created_ts)}
          </p>
        </div>
        <Outcome row={ep} />
        <CheckMark row={row} />
      </div>

      <div className="ad-cols">
        <section className="ad-view">
          <div className="ad-shots" role="tablist" aria-label="장면">
            {list.map((s) => (
              <button key={s.key} type="button" role="tab" className="ad-chip" aria-selected={s.key === shot.key} onClick={() => setShotKey(s.key)} data-testid={`admin-shot-${s.key}`}>
                {s.label}
              </button>
            ))}
          </div>
          <div className="ad-frame" style={{ aspectRatio: `${ep.frame_size[0]} / ${ep.frame_size[1]}` }} data-testid="admin-frame" data-shot={shot.key}>
            {file ? <img src={frameUrl(dir, file)} alt={`${shot.label} 프레임`} draggable={false} /> : <div className="ad-noframe">남긴 프레임이 없다</div>}
            <Overlay ep={ep} shot={shot} progress={progress} on={on} />
          </div>
          {shot.kind === 'run' && trace.length > 0 && (
            <div className="ad-scrub">
              <input type="range" min={0} max={trace.length - 1} value={Math.min(step, trace.length - 1)} onChange={(e) => setStep(Number(e.target.value))} aria-label="실행 시점" data-testid="admin-scrub" />
              <span className="ad-mono" data-testid="admin-progress">
                {at ? `+${duration(at.ts - trace[0].ts)} · 진행 ${percent(at.progress ?? 0)}` : ''}
              </span>
            </div>
          )}
          {shot.kind === 'run' && !live && <p className="ad-sub">실행 중 프레임을 남기지 않은 작업이다(바뀌지 않는 영상). 제안 프레임 위에 진행만 그린다.</p>}
          <div className="ad-legend">
            {LAYERS.filter((l) => SHOWN[shot.kind].includes(l.id) && (l.id !== 'final' || ep.final)).map((l) => (
              <button key={l.id} type="button" className="ad-chip" aria-pressed={on[l.id]} title={l.hint} onClick={() => setOn((v) => ({ ...v, [l.id]: !v[l.id] }))} data-testid={`admin-layer-${l.id}`}>
                <i style={{ background: l.color }} />
                {l.label}
              </button>
            ))}
          </div>
          {shot.kind === 'run' && joints.length > 0 && (
            <div className="ad-facts ad-joints" data-testid="admin-joints">
              {joints.map(([name, v]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd className="ad-mono">{Number(v).toFixed(1)}°</dd>
                </div>
              ))}
            </div>
          )}
        </section>

        <aside className="ad-side">
          <section className="ad-card">
            <h3>요약</h3>
            <dl className="ad-facts">
              <div>
                <dt>모델 버전</dt>
                <dd>{ep.model_version ?? '-'}</dd>
              </div>
              <div>
                <dt>신뢰도</dt>
                <dd className="ad-mono">
                  {percent(ep.proposal.confidence)}
                  {ep.final && ep.final.edited ? ` → ${percent(ep.final.confidence)} (고친 뒤)` : ''}
                </dd>
              </div>
              <div>
                <dt>작업자</dt>
                <dd>{row.operator ?? '-'}</dd>
              </div>
              {signals(row).length > 0 && (
                <div>
                  <dt>신호</dt>
                  <dd>{signals(row).join(', ')}</dd>
                </div>
              )}
              {ep.reject && (
                <div>
                  <dt>거부한 까닭</dt>
                  <dd>{ep.reject.reason ?? '적지 않음'}</dd>
                </div>
              )}
            </dl>
            <ol className="ad-times">
              {times.map(([k, v]) => (
                <li key={k}>
                  <span>{k}</span>
                  <b className="ad-mono">{v}</b>
                </li>
              ))}
            </ol>
          </section>

          {ep.outcome === 'fail' && (
            <section className="ad-card" data-testid="admin-check">
              <h3>관리자 현장 확인</h3>
              {ep.check?.state === 'done' ? (
                <dl className="ad-facts" data-testid="admin-check-done">
                  <div>
                    <dt>원인</dt>
                    <dd>{ep.check.cause ? CAUSE_LABEL[ep.check.cause] : '적지 않음'}</dd>
                  </div>
                  <div>
                    <dt>확인한 사람</dt>
                    <dd>
                      {ep.check.by ?? '-'}
                      {ep.check.ts ? ` · ${dateTime(ep.check.ts)}` : ''}
                    </dd>
                  </div>
                  {ep.check.note && (
                    <div>
                      <dt>메모</dt>
                      <dd>{ep.check.note}</dd>
                    </div>
                  )}
                </dl>
              ) : (
                <CheckForm
                  siteApi={d.site_api}
                  site={ep.site}
                  taskId={ep.task_id}
                  episodeId={ep.episode_id}
                  causes={causes}
                  onDone={() => {
                    setAgain((n) => n + 1);
                    onChanged();
                  }}
                />
              )}
            </section>
          )}

          <section className="ad-card">
            <h3>환경 값</h3>
            {env.length === 0 ? (
              <p className="ad-sub">남은 값이 없다</p>
            ) : (
              <table className="ad-env" data-testid="admin-env">
                <thead>
                  <tr>
                    <th>값</th>
                    <th>처음</th>
                    <th>끝</th>
                    <th>변화</th>
                  </tr>
                </thead>
                <tbody>
                  {env.map((l) => (
                    <tr key={`${l.source}/${l.name}`}>
                      <td>
                        {l.name}
                        <small>{l.source}</small>
                      </td>
                      <td className="ad-mono">{envValue(l.start)}</td>
                      <td className="ad-mono">{envValue(l.end)}</td>
                      <td className="ad-mono">{l.delta === undefined ? '' : `${l.delta > 0 ? '+' : ''}${l.delta}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="ad-card">
            <h3>사건</h3>
            <ol className="ad-events" data-testid="admin-events">
              {d.events.map((e, i) => (
                <li key={`${e.ts}-${i}`}>
                  <span className="ad-mono">{clock(e.ts)}</span>
                  {eventText(e)}
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>
    </main>
  );
}

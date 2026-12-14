/**
 * 분석(3단계, ADR 0016): /admin?view=analysis. 연구실 서버가 센 숫자(합격률, 날짜별, 모델 버전별, 원인, 요인, 눈여겨볼 것)와
 * 그 숫자를 옮긴 설명 문장을 보인다. 화면은 숫자를 새로 세지 않는다. 거르기(기간·사이트·로봇·모델)는 목록과 같은 주소 값을 쓴다.
 */
import { useEffect, useState } from 'react';
import { analysisQuery, getAnalysis, type Filters, type Meta } from './api';
import {
  ANALYSIS_CAUSE_LABEL,
  NOTABLE_LABEL,
  TEXT_SOURCE_LABEL,
  dateTime,
  notableText,
  num,
  pText,
  percent1,
  rateChart,
  interventionBars,
  interventionHalves,
  splitText,
  type Analysis as Data,
  type Factor,
  parseLine,
  TONE_LABEL,
} from './logic';

interface Props {
  filters: Filters;
  meta: Meta | null;
  tick: number;
  /** 자동 새로 고침(5초마다 바뀐다): 화면을 비우지 않고 조용히 다시 읽는다 */
  poll?: number;
  onFilters: (f: Filters, replace?: boolean) => void;
  /** 작업 기록으로 내려간다(지금 거르기에 patch를 더해) */
  onRecords: (patch: Partial<Filters>) => void;
}

// 현황 화면에서 그래프가 한 줄을 다 쓰므로 가로로 길게 그린다
const W = 1200;
const H = 260;

function RateChart({ a }: { a: Data }) {
  const c = rateChart(a.series, W, H);
  const bars = interventionBars(a.series, W, H);
  const drop = a.notable.find((n) => n.kind === 'drop_day')?.day;
  return (
    <svg className="an-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="날짜별 합격률과 사람 개입률" data-testid="an-chart" data-days={a.series.length}>
      {/* 사람 개입률 막대: 선 뒤에 옅게 */}
      {bars.map((b) => (
        <rect key={b.day} x={b.x} y={b.y} width={b.w} height={b.h} rx={3} className="an-iv-bar" data-testid="an-iv-bar" data-day={b.day} data-rate={b.rate}>
          <title>{`${b.day} 사람 개입률 ${percent1(b.rate)} · 작업 ${b.n}건 가운데 ${b.intervened}건`}</title>
        </rect>
      ))}
      {[0, 0.5, 1].map((r) => (
        <g key={r}>
          <line x1={44} x2={W - 12} y1={c.y(r)} y2={c.y(r)} className="an-grid" />
          <text x={36} y={c.y(r) + 4} textAnchor="end" className="an-axis">
            {r * 100}%
          </text>
        </g>
      ))}
      {a.totals.rate !== null && <line x1={44} x2={W - 12} y1={c.y(a.totals.rate)} y2={c.y(a.totals.rate)} className="an-avg" data-testid="an-avg" />}
      {c.segments.map((s) => (
        <polyline key={s} points={s} className="an-line" />
      ))}
      {c.points.map((p) => (
        <circle key={p.day} cx={p.x} cy={p.y} r={p.day === drop ? 6 : 4} className={p.day === drop ? 'an-dot an-dot-drop' : 'an-dot'} data-testid="an-point" data-day={p.day} data-rate={p.rate} data-judged={p.judged}>
          <title>{`${p.day} 합격률 ${percent1(p.rate)} · 판정 ${p.judged}건`}</title>
        </circle>
      ))}
      {c.ticks.map((t) => (
        <text key={t.day} x={t.x} y={H - 10} textAnchor="middle" className="an-axis">
          {t.label}
        </text>
      ))}
    </svg>
  );
}

/** 막대 한 줄: 이름, 비율 막대, 글자 */
function Bar({
  label,
  value,
  text,
  tone,
  testid,
  data,
  onClick,
  title,
}: {
  label: string;
  value: number | null;
  text: string;
  tone?: 'attention';
  testid: string;
  data: Record<string, string | number>;
  onClick?: () => void;
  title?: string;
}) {
  const attrs = Object.fromEntries(Object.entries(data).map(([k, v]) => [`data-${k}`, v]));
  const inner = (
    <>
      <span className="an-bar-label">{label}</span>
      <span className="an-bar-track">
        <i style={{ width: `${Math.max(0, Math.min(1, value ?? 0)) * 100}%` }} data-tone={tone} />
      </span>
      <span className="an-bar-text ad-mono">{text}</span>
    </>
  );
  return onClick ? (
    <button type="button" className="an-bar an-bar-link" data-testid={testid} {...attrs} onClick={onClick} title={title}>
      {inner}
    </button>
  ) : (
    <div className="an-bar" data-testid={testid} {...attrs}>
      {inner}
    </div>
  );
}

/** 경보 띠의 색: 확인 대기·연속 불합격은 바로 할 일, 나머지는 알림 */
const NOTABLE_TONE: Record<Data['notable'][number]['kind'], string> = {
  pending_checks: 'attention',
  fail_streak: 'fail',
  model_change: 'info',
  drop_day: 'info',
};
const NOTABLE_ORDER: Data['notable'][number]['kind'][] = ['pending_checks', 'fail_streak', 'model_change', 'drop_day'];

function FactorRow({ f }: { f: Factor }) {
  return (
    <tr data-testid="an-factor" data-key={f.key} data-flag={f.flag ? '1' : '0'} data-direction={f.direction ?? ''}>
      <td>
        {f.label}
        {f.unit && <small>{f.unit}</small>}
        {f.label !== f.key && <small>{f.key}</small>}
      </td>
      <td className="ad-num ad-mono">{f.kind === 'flag' ? percent1(f.mean_ok) : num(f.mean_ok)}</td>
      <td className="ad-num ad-mono">{f.kind === 'flag' ? percent1(f.mean_fail) : num(f.mean_fail)}</td>
      <td>
        <span className="an-bins" aria-label="구간별 불합격률">
          {f.bins.map((b, i) => (
            <span key={`${i}-${b.label}`} className="an-bin" title={`${b.label}: 불합격 ${b.fail}/${b.n}건(${percent1(b.n ? b.fail / b.n : null)}), 합격률 ${percent1(b.rate)}`}>
              <i style={{ height: `${b.n ? (b.fail / b.n) * 100 : 0}%` }} />
              <small>{b.label}</small>
            </span>
          ))}
        </span>
      </td>
      <td className="ad-mono">{splitText(f)}</td>
      <td className="ad-mono">{f.split ? pText(f.split.p) : '-'}</td>
      <td>
        {f.flag ? (
          <span className="ad-pill an-flag" data-testid="an-flag">
            차이 있음
          </span>
        ) : (
          <span className="an-none">-</span>
        )}
      </td>
    </tr>
  );
}

export function Analysis({ filters, meta, tick, poll = 0, onFilters, onRecords }: Props) {
  const key = `${analysisQuery(filters)}#${tick}`;
  const [got, setGot] = useState<{ key: string; data: Data | null; error: string | null }>({ key: '', data: null, error: null });

  useEffect(() => {
    const ctl = new AbortController();
    getAnalysis(filters, ctl.signal)
      .then((data) => setGot({ key, data, error: null }))
      .catch((e: Error) => e.name !== 'AbortError' && setGot({ key, data: null, error: e.message }));
    return () => ctl.abort();
    // key가 거르기와 tick을 모두 담는다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    if (!poll) return;
    const ctl = new AbortController();
    getAnalysis(filters, ctl.signal).then((data) => setGot((g) => (g.key === key ? { key, data, error: null } : g)), () => undefined);
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [poll]);

  const a = got.data;
  const loading = got.key !== key;
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, page: 1, ...patch });
  const filtered = (['site', 'cell', 'model', 'from', 'to'] as const).some((k) => filters[k]);
  const [first, last] = meta?.days.length ? meta.days : ['', ''];
  const t = a?.totals;
  const maxCause = a ? Math.max(1, ...a.causes.map((c) => c.n)) : 1;
  const halves = a ? interventionHalves(a.series) : null;

  return (
    <main className="an" data-testid="admin-analysis" data-loading={loading ? '1' : '0'}>
      <form className="ad-filters" onSubmit={(e) => e.preventDefault()}>
        <label>
          기간
          <span className="ad-range">
            <input type="date" value={filters.from} min={first} max={filters.to || last} onChange={(e) => set({ from: e.target.value })} data-testid="an-from" aria-label="시작 날짜" />
            <i>~</i>
            <input type="date" value={filters.to} min={filters.from || first} max={last} onChange={(e) => set({ to: e.target.value })} data-testid="an-to" aria-label="끝 날짜" />
          </span>
        </label>
        <label>
          사이트
          <select value={filters.site} onChange={(e) => set({ site: e.target.value })} data-testid="an-site">
            <option value="">전체</option>
            {meta?.sites.map((s) => (
              <option key={s.site} value={s.site}>
                {s.site}
              </option>
            ))}
          </select>
        </label>
        <label>
          로봇
          <select value={filters.cell} onChange={(e) => set({ cell: e.target.value })} data-testid="an-cell">
            <option value="">전체</option>
            {meta?.cells.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label>
          모델 버전
          <select value={filters.model} onChange={(e) => set({ model: e.target.value })} data-testid="an-model">
            <option value="">전체</option>
            {meta?.models.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <span className="ad-grow an-range-note">
          {a?.range.from ? `${a.range.from} ~ ${a.range.to}` : ''}
          {a ? ` · ${dateTime(a.generated_ts)}에 셈` : ''}
        </span>
        {filtered && (
          <button type="button" className="ad-btn" data-testid="an-clear" onClick={() => onFilters({ ...filters, site: '', cell: '', model: '', from: '', to: '', page: 1 })}>
            거르기 지우기
          </button>
        )}
      </form>

      {got.error && !loading ? (
        <p className="ad-empty" data-testid="admin-error">
          {got.error}
        </p>
      ) : !a || !t ? (
        <p className="ad-empty">세는 중</p>
      ) : t.n === 0 ? (
        <p className="ad-empty" data-testid="an-empty">
          {a.text[0]}
        </p>
      ) : (
        <>
          {/* ① 지금 할 일: 눈여겨볼 것을 맨 위 띠로 */}
          <section className="an-alerts" data-testid="an-alerts" data-empty={a.notable.length ? '0' : '1'}>
            {a.notable.length === 0 ? (
              <p className="an-alert" data-tone="ok">
                <span className="ad-pill">할 일 없음</span>
                확인 대기·연속 불합격·모델 교체 경보가 없다
              </p>
            ) : (
              // 바로 할 일(확인 대기 · 연속 불합격)을 먼저, 알림(모델 교체 · 떨어진 날)은 뒤에
              [...a.notable].sort((x, y) => NOTABLE_ORDER.indexOf(x.kind) - NOTABLE_ORDER.indexOf(y.kind)).map((n, i) => (
                <p key={i} className="an-alert" data-testid="an-notable" data-kind={n.kind} data-tone={NOTABLE_TONE[n.kind]}>
                  <span className="ad-pill" data-tone={n.kind === 'pending_checks' ? 'attention' : n.kind === 'fail_streak' ? 'fail' : undefined}>
                    {NOTABLE_LABEL[n.kind]}
                  </span>
                  <span className="an-alert-text">{notableText(n)}</span>
                  {n.kind === 'pending_checks' && (
                    <button type="button" className="ad-btn" onClick={() => onRecords({ tab: 'check' })} data-testid="an-go-check">
                      확인하러 가기
                    </button>
                  )}
                  {n.kind === 'fail_streak' && (
                    <button type="button" className="ad-btn" onClick={() => onRecords({ tab: 'fail', ...(n.cell ? { cell: n.cell } : {}) })}>
                      불합격 보기
                    </button>
                  )}
                </p>
              ))
            )}
          </section>

          {/* ② 숫자 넷 */}
          <section className="an-stats">
            <div className="ad-rate" data-testid="an-rate" data-rate={t.rate ?? ''} data-judged={t.judged}>
              <div className="ad-rate-num">{percent1(t.rate)}</div>
              <div className="ad-rate-text">
                합격률
                <span>{t.ci ? `95% 구간 ${percent1(t.ci[0])} ~ ${percent1(t.ci[1])}` : '판정이 난 작업이 없다'}</span>
              </div>
            </div>
            <button type="button" className="an-stat" data-testid="an-fail" data-tone="fail" onClick={() => onRecords({ tab: 'fail' })} title="불합격 작업 기록 보기">
              <span>불합격</span>
              <b>{t.fail.toLocaleString()}</b>
              <small data-testid="an-judged">
                판정 {t.judged.toLocaleString()}건 · 합격 {t.ok.toLocaleString()} · 눌러서 목록
              </small>
            </button>
            <button
              type="button"
              className="an-stat"
              data-testid="an-intervention"
              data-rate={t.intervention_rate ?? ''}
              onClick={() => onRecords({ tab: 'other' })}
              title="사람이 고침 · 거부 · 도중 정지 · 닫지 못함. 눌러서 '개입·중단' 작업 기록 보기"
            >
              <span>사람 개입률</span>
              <b>{t.intervention_rate === undefined ? '-' : percent1(t.intervention_rate)}</b>
              <small>{halves ? `앞 절반 ${percent1(halves[0])} → 뒤 절반 ${percent1(halves[1])}` : `작업 ${t.n.toLocaleString()}건 가운데 ${(t.intervened ?? 0).toLocaleString()}건`}</small>
            </button>
            <button
              type="button"
              className="an-stat"
              data-testid="an-pending"
              data-tone={t.check_pending ? 'attention' : undefined}
              onClick={() => onRecords({ tab: 'check' })}
              title="확인 대기 작업 기록 보기"
            >
              <span>확인 대기</span>
              <b>{t.check_pending.toLocaleString()}</b>
              <small>관리자 현장 확인 · 눌러서 목록</small>
            </button>
          </section>

          {/* ③ 추이 그래프 하나, 넓게 */}
          <section className="ad-card">
            <h3>날짜별 합격률 · 사람 개입률</h3>
            <RateChart a={a} />
            <p className="an-legend">
              <span>
                <i className="an-key-line" /> 그날 합격률
              </span>
              <span>
                <i className="an-key-avg" /> 기간 전체 {percent1(t.rate)}
              </span>
              <span>
                <i className="an-key-iv" /> 그날 사람 개입률(고침·거부·정지 ÷ 작업 수)
              </span>
              <span>판정이 없는 날은 선이 끊긴다. 큰 점은 가장 크게 떨어진 날</span>
            </p>
          </section>

          {/* ④ 카드 둘: 누르면 작업 기록이 그 조건으로 걸러진다 */}
          <div className="an-pair">
            <section className="ad-card">
              <h3>모델 버전별 합격률</h3>
              {a.models.map((m) => (
                <Bar
                  key={m.model}
                  label={m.model}
                  value={m.rate}
                  text={`${percent1(m.rate)} · 판정 ${m.judged}건`}
                  testid="an-model-row"
                  data={{ model: m.model, rate: m.rate ?? '', judged: m.judged }}
                  onClick={m.model && m.model !== '(없음)' ? () => onRecords({ model: m.model }) : undefined}
                  title={`${m.model} 작업 기록 보기`}
                />
              ))}
            </section>

            {a.causes.length > 0 && (
              <section className="ad-card">
                <h3>불합격 원인</h3>
                {a.causes.map((c) => (
                  <Bar
                    key={c.cause}
                    label={ANALYSIS_CAUSE_LABEL[c.cause]}
                    value={c.n / maxCause}
                    text={`${c.n}건 · ${percent1(c.share)}`}
                    tone={c.cause === 'unchecked' ? 'attention' : undefined}
                    testid="an-cause-row"
                    data={{ cause: c.cause, n: c.n }}
                    onClick={() => onRecords({ tab: c.cause === 'unchecked' ? 'check' : 'fail' })}
                    title="불합격 작업 기록 보기"
                  />
                ))}
              </section>
            )}
          </div>

          {/* ⑤ 설명 문장 */}
          <section className="ad-card an-wide" data-testid="an-text" data-source={a.text_source}>
            <h3>설명</h3>
            <ul className="an-text">
              {a.text.map((s, i) => {
                const l = parseLine(s);
                return (
                  <li key={i} data-tone={l.tone ?? 'info'}>
                    {l.tone && <span className="an-tag" data-tone={l.tone}>{TONE_LABEL[l.tone]}</span>}
                    <span>
                      {l.parts.map((p, k) => (p.bold ? <strong key={k}>{p.text}</strong> : <span key={k}>{p.text}</span>))}
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="ad-sub" data-testid="an-source">
              문장: {TEXT_SOURCE_LABEL[a.text_source]}
            </p>
          </section>

          {/* ⑥ 자세히: 요인 표는 접어 둔다 */}
          <details className="ad-card an-wide an-more">
            <summary>
              <h3>자세히: 요인별 합격·불합격 견주기</h3>
              <span className="ad-sub">
                {a.factors.length}개 요인 · 차이 있음 {a.factors.filter((f) => f.flag).length}개
              </span>
            </summary>
            <table className="an-factors" data-testid="an-factors">
              <thead>
                <tr>
                  <th>요인</th>
                  <th className="ad-num">합격 평균</th>
                  <th className="ad-num">불합격 평균</th>
                  <th>구간별 불합격률</th>
                  <th>불합격률(나눈 자리)</th>
                  <th>검정</th>
                  <th>판단</th>
                </tr>
              </thead>
              <tbody>
                {a.factors.map((f) => (
                  <FactorRow key={f.key} f={f} />
                ))}
              </tbody>
            </table>
            <p className="ad-sub">차이 있음: 나눈 양쪽이 10건 이상, 불합격률 차이 10%p 이상, 두 비율 z 검정 p &lt; 0.05/나눈 자리 수. 함께 나타났다는 뜻이지 원인이라는 뜻은 아니다.</p>
          </details>
        </>
      )}
    </main>
  );
}

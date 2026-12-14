/** 목록: 탭(전체·성공·false·확인 대기·그 밖의 신호)과 거르기(기간·사이트·로봇·모델·검색), 날짜별로 묶은 표. */
import { useEffect, useState } from 'react';
import type { EpisodeRow } from '../contracts/messages.gen';
import { PAGE_SIZE, getPage, listQuery, type Filters, type Meta, type Page } from './api';
import { CAUSE_LABEL, EMPTY, OUTCOME_LABEL, TABS, clock, dayLabel, groupByDay, passRate, percent, signals, toSearch } from './logic';

interface Props {
  filters: Filters;
  meta: Meta | null;
  /** 새로 읽기를 누를 때마다 바뀐다 */
  tick: number;
  /** 자동 새로 고침(5초마다 바뀐다): 화면을 비우지 않고 조용히 다시 읽는다 */
  poll?: number;
  onFilters: (f: Filters, replace?: boolean) => void;
  onOpen: (dir: string) => void;
}

export function Outcome({ row }: { row: Pick<EpisodeRow, 'outcome'> }) {
  return (
    <span className="ad-pill" data-outcome={row.outcome}>
      {OUTCOME_LABEL[row.outcome]}
    </span>
  );
}

export function CheckMark({ row }: { row: Pick<EpisodeRow, 'check_state' | 'cause'> }) {
  if (!row.check_state) return null;
  return row.check_state === 'pending' ? (
    <span className="ad-pill" data-check="pending">
      확인 대기
    </span>
  ) : (
    <span className="ad-pill" data-check="done">
      {row.cause ? CAUSE_LABEL[row.cause] : '확인 끝'}
    </span>
  );
}

export function List({ filters, meta, tick, poll = 0, onFilters, onOpen }: Props) {
  const key = `${listQuery(filters)}#${tick}`;
  const [got, setGot] = useState<{ key: string; page: Page | null; error: string | null }>({ key: '', page: null, error: null });
  const [search, setSearch] = useState(filters.q);

  useEffect(() => {
    const ctl = new AbortController();
    getPage(filters, ctl.signal)
      .then((page) => setGot({ key, page, error: null }))
      .catch((e: Error) => e.name !== 'AbortError' && setGot({ key, page: null, error: e.message }));
    return () => ctl.abort();
    // key가 filters와 tick을 모두 담는다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    if (!poll) return;
    const ctl = new AbortController();
    getPage(filters, ctl.signal).then((page) => setGot((g) => (g.key === key ? { key, page, error: null } : g)), () => undefined);
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [poll]);

  const page = got.page;
  const loading = got.key !== key;
  const set = (patch: Partial<Filters>, replace = false) => onFilters({ ...filters, page: 1, ...patch }, replace);
  const rate = page ? passRate(page.counts) : null;
  const pages = page ? Math.max(1, Math.ceil(page.total / PAGE_SIZE)) : 1;
  const filtered = (['site', 'cell', 'model', 'from', 'to', 'q'] as const).some((k) => filters[k]);
  const [first, last] = meta?.days.length ? meta.days : ['', ''];

  return (
    <main className="ad-list" data-testid="admin-list" data-loading={loading ? '1' : '0'}>
      <section className="ad-top">
        <div className="ad-rate" data-testid="admin-rate">
          <div className="ad-rate-num">{rate ? percent(rate.rate) : '-'}</div>
          <div className="ad-rate-text">
            합격률
            <span>{rate ? `합격 ${rate.ok.toLocaleString()} / 판정 ${rate.judged.toLocaleString()}건` : '판정이 난 작업이 없다'}</span>
          </div>
        </div>
        <div className="ad-tabs" role="tablist" aria-label="분류">
          {TABS.map(({ tab, label }) => (
            <button key={tab} type="button" role="tab" className="ad-tab" aria-selected={filters.tab === tab} data-testid={`admin-tab-${tab}`} onClick={() => set({ tab })}>
              <span>{label}</span>
              <b>{page ? page.counts[tab].toLocaleString() : '-'}</b>
            </button>
          ))}
        </div>
      </section>

      <form
        className="ad-filters"
        onSubmit={(e) => {
          e.preventDefault();
          set({ q: search.trim() });
        }}
      >
        <label>
          기간
          <span className="ad-range">
            <input type="date" value={filters.from} min={first} max={filters.to || last} onChange={(e) => set({ from: e.target.value })} data-testid="admin-from" aria-label="시작 날짜" />
            <i>~</i>
            <input type="date" value={filters.to} min={filters.from || first} max={last} onChange={(e) => set({ to: e.target.value })} data-testid="admin-to" aria-label="끝 날짜" />
          </span>
        </label>
        <label>
          사이트
          <select value={filters.site} onChange={(e) => set({ site: e.target.value })} data-testid="admin-site">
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
          <select value={filters.cell} onChange={(e) => set({ cell: e.target.value })} data-testid="admin-cell">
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
          <select value={filters.model} onChange={(e) => set({ model: e.target.value })} data-testid="admin-model">
            <option value="">전체</option>
            {meta?.models.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="ad-grow">
          찾기
          <input type="search" value={search} placeholder="작업 번호, 작업자" onChange={(e) => setSearch(e.target.value)} data-testid="admin-q" />
        </label>
        {filtered && (
          <button
            type="button"
            className="ad-btn"
            data-testid="admin-clear"
            onClick={() => {
              setSearch('');
              onFilters({ ...EMPTY, tab: filters.tab });
            }}
          >
            거르기 지우기
          </button>
        )}
      </form>

      {got.error && !loading ? (
        <p className="ad-empty" data-testid="admin-error">
          {got.error}
        </p>
      ) : !page ? (
        <p className="ad-empty">읽는 중</p>
      ) : page.rows.length === 0 ? (
        <p className="ad-empty" data-testid="admin-empty">
          {meta && meta.total === 0 ? '아직 가져온 작업 기록이 없다. 현장에서 작업을 하거나 lab/pull-episodes.sh로 가져온다.' : '조건에 맞는 작업이 없다.'}
        </p>
      ) : (
        <div className="ad-table" role="table" aria-label="작업 목록">
          <div className="ad-row ad-row-head" role="row">
            <span role="columnheader">시각</span>
            <span role="columnheader">로봇</span>
            <span role="columnheader">작업</span>
            <span role="columnheader">모델 버전</span>
            <span role="columnheader">결과</span>
            <span role="columnheader" className="ad-num">
              신뢰도
            </span>
            <span role="columnheader">신호</span>
            <span role="columnheader">현장 확인</span>
            <span role="columnheader">작업자</span>
          </div>
          {groupByDay(page.rows).map((g) => (
            <div key={g.day} role="rowgroup">
              <div className="ad-day">{dayLabel(g.day)}</div>
              {g.rows.map((r) => (
                <a
                  key={r.dir}
                  role="row"
                  className="ad-row"
                  href={`/admin${toSearch(filters, r.dir, new URLSearchParams(window.location.search).get('lab'))}`}
                  data-testid="admin-row"
                  data-outcome={r.outcome}
                  onClick={(e) => {
                    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return; // 새 탭으로 여는 것은 그대로 둔다
                    e.preventDefault();
                    onOpen(r.dir);
                  }}
                >
                  <span role="cell" className="ad-mono">
                    {clock(r.created_ts)}
                  </span>
                  <span role="cell">
                    {r.cell}
                    <small>{r.site}</small>
                  </span>
                  <span role="cell" className="ad-mono">
                    {r.task_id}
                  </span>
                  <span role="cell">{r.model_version ?? '-'}</span>
                  <span role="cell">
                    <Outcome row={r} />
                  </span>
                  <span role="cell" className="ad-num ad-mono">
                    {percent(r.confidence)}
                  </span>
                  <span role="cell" className="ad-signals">
                    {signals(r).map((s) => (
                      <span key={s} className="ad-tag">
                        {s}
                      </span>
                    ))}
                  </span>
                  <span role="cell">
                    <CheckMark row={r} />
                  </span>
                  <span role="cell">{r.operator ?? '-'}</span>
                </a>
              ))}
            </div>
          ))}
        </div>
      )}

      {page && page.total > 0 && (
        <nav className="ad-pager" aria-label="쪽">
          <span data-testid="admin-range">
            {((filters.page - 1) * PAGE_SIZE + 1).toLocaleString()}–{Math.min(filters.page * PAGE_SIZE, page.total).toLocaleString()} / {page.total.toLocaleString()}건
          </span>
          <button type="button" className="ad-btn" disabled={filters.page <= 1} onClick={() => onFilters({ ...filters, page: filters.page - 1 })} data-testid="admin-prev">
            이전
          </button>
          <button type="button" className="ad-btn" disabled={filters.page >= pages} onClick={() => onFilters({ ...filters, page: filters.page + 1 })} data-testid="admin-next">
            다음
          </button>
        </nav>
      )}
    </main>
  );
}

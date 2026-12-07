/**
 * 연구자 대시보드 /admin (ADR 0014). 연구실 서버(lab/)가 읽은 작업 기록을 나눠 보고, 한 건을 다시 보고,
 * 불합격 건에 관리자의 현장 확인을 적는다. 모니터 기준 화면이다. 디자인 토큰과 규칙은 관제 화면과 같다(ADR 0006).
 *
 *   /admin?tab=fail&site=ship-block&from=2026-12-01      목록(거르기 상태가 주소에 있다)
 *   /admin?ep=2026-12-05/t-spider-1-0060_1796426816289   한 건
 *   /admin?view=analysis&site=ship-block                 분석(3단계, ADR 0016)
 */
import { useCallback, useEffect, useState } from 'react';
import 'pretendard/dist/web/static/Pretendard-Regular.css';
import 'pretendard/dist/web/static/Pretendard-Medium.css';
import { Analysis } from './Analysis';
import { getMeta, type Filters, type Meta } from './api';
import { Detail } from './Detail';
import { List } from './List';
import { clock, parseSearch, toSearch, type View } from './logic';
import './admin.css';

export default function Admin() {
  const [loc, setLoc] = useState(() => parseSearch(window.location.search));
  const [meta, setMeta] = useState<{ data: Meta | null; error: string | null }>({ data: null, error: null });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const onPop = () => setLoc(parseSearch(window.location.search));
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  useEffect(() => {
    document.title = '작업 기록 · 용접 관제';
    const ctl = new AbortController();
    getMeta(ctl.signal)
      .then((data) => setMeta({ data, error: null }))
      .catch((e: Error) => e.name !== 'AbortError' && setMeta({ data: null, error: e.message }));
    return () => ctl.abort();
  }, [tick]);

  const go = useCallback((filters: Filters, ep: string | null = null, replace = false, view: View = 'list') => {
    // ?lab= (연구실 서버 주소를 바꿔 연 경우)은 화면을 옮겨도 들고 간다
    const url = `/admin${toSearch(filters, ep, new URLSearchParams(window.location.search).get('lab'), view)}`;
    if (replace) window.history.replaceState(null, '', url);
    else window.history.pushState(null, '', url);
    setLoc({ filters, ep, view: ep ? 'list' : view });
    if (!replace) window.scrollTo(0, 0);
  }, []);
  const reload = useCallback(() => setTick((n) => n + 1), []);

  const m = meta.data;
  return (
    <div className="admin" data-testid="admin">
      <header className="ad-head">
        <div>
          <h1>작업 기록</h1>
          <p className="ad-sub" data-testid="admin-sub">
            {meta.error ?? (m ? `현장에서 가져온 기록 ${m.total.toLocaleString()}건 · ${clock(m.scanned_ts)}에 읽음` : '읽는 중')}
          </p>
        </div>
        <div className="ad-head-side">
          <div className="ad-views" role="tablist" aria-label="화면">
            <button type="button" role="tab" className="ad-chip" aria-selected={!loc.ep && loc.view === 'list'} onClick={() => go(loc.filters)} data-testid="admin-view-list">
              목록
            </button>
            <button
              type="button"
              role="tab"
              className="ad-chip"
              aria-selected={!loc.ep && loc.view === 'analysis'}
              onClick={() => go({ ...loc.filters, q: '', page: 1 }, null, false, 'analysis')}
              data-testid="admin-view-analysis"
            >
              분석
            </button>
          </div>
          <button type="button" className="ad-btn" onClick={reload} data-testid="admin-reload">
            새로 읽기
          </button>
          <a className="ad-btn" href="/">
            관제 화면
          </a>
        </div>
      </header>
      {m && m.bad.length > 0 && (
        <p className="ad-note" data-testid="admin-bad">
          형식에 맞지 않아 목록에서 뺀 기록 {m.bad.length}건: {m.bad[0].dir} ({m.bad[0].why})
        </p>
      )}
      {loc.ep ? (
        <Detail key={`${loc.ep}#${tick}`} dir={loc.ep} causes={m?.causes ?? []} onBack={() => go(loc.filters)} onChanged={reload} />
      ) : loc.view === 'analysis' ? (
        <Analysis filters={loc.filters} meta={m} tick={tick} onFilters={(f, replace) => go(f, null, replace, 'analysis')} />
      ) : (
        <List filters={loc.filters} meta={m} tick={tick} onFilters={(f, replace) => go(f, null, replace)} onOpen={(dir) => go(loc.filters, dir)} />
      )}
    </div>
  );
}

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
import { ModeNav, type NavKey } from '../app/ModeNav';
import { Analysis } from './Analysis';
import { Debug } from './Debug';
import { DevLog } from './DevLog';
import { Compare } from './Compare';
import { WeldFxResearch } from '../weldfx/WeldFx';
import { Prescan } from './Prescan';
import { getMeta, type Filters, type Meta } from './api';
import { Detail } from './Detail';
import { List } from './List';
import { clock, parseSearch, toSearch, type View } from './logic';
import './admin.css';

const AUTO_MS = 5000;

export default function Admin() {
  const [loc, setLoc] = useState(() => parseSearch(window.location.search));
  const [meta, setMeta] = useState<{ data: Meta | null; error: string | null }>({ data: null, error: null });
  const [tick, setTick] = useState(0);
  // 자동 새로 고침(ADR 0045): 현장에서 작업을 닫으면 몇 초 안에 여기 뜬다. 목록·현황에서만, 탭이 보일 때만
  const [auto, setAuto] = useState(true);
  const [poll, setPoll] = useState(0);
  const recordsView = !loc.ep && (loc.view === 'list' || loc.view === 'analysis');
  useEffect(() => {
    if (!auto || !recordsView) return;
    const t = setInterval(() => {
      if (document.visibilityState === 'visible') setPoll((n) => n + 1);
    }, AUTO_MS);
    return () => clearInterval(t);
  }, [auto, recordsView]);

  useEffect(() => {
    const onPop = () => setLoc(parseSearch(window.location.search));
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  useEffect(() => {
    const ctl = new AbortController();
    getMeta(ctl.signal)
      .then((data) => setMeta({ data, error: null }))
      .catch((e: Error) => e.name !== 'AbortError' && setMeta({ data: null, error: e.message }));
    return () => ctl.abort();
  }, [tick, poll]);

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
  // 위쪽 탭 줄(ADR 0026): 연구자 대시보드 안의 탭은 다시 불러오지 않고 바꾼다
  const navKey: NavKey = loc.ep ? 'records' : loc.view === 'list' ? 'records' : loc.view;
  const pick = (key: NavKey) => {
    if (key === 'records') go(loc.filters);
    else if (key === 'analysis') go({ ...loc.filters, q: '', page: 1 }, null, false, 'analysis');
    else if (key === 'debug' || key === 'devlog' || key === 'weldfx' || key === 'compare' || key === 'prescan') go(loc.filters, null, false, key);
    else return false;
    return true;
  };
  const records = loc.ep || loc.view === 'list' || loc.view === 'analysis';
  const TITLE: Record<View, string> = {
    list: '작업 기록',
    analysis: '현황',
    debug: '실시간 디버그',
    devlog: '개발 기록',
    weldfx: '용접 외란',
    compare: '지도 비교',
    prescan: '사전 스캔',
  };
  const pageTitle = TITLE[loc.ep ? 'list' : loc.view];
  useEffect(() => {
    document.title = `${pageTitle} · 용접 관제`;
  }, [pageTitle]);
  return (
    <div className="admin" data-testid="admin" data-view={loc.ep ? 'detail' : loc.view}>
      <ModeNav current={navKey} onPick={pick} />
      <header className="ad-head">
        <div>
          <h1>{TITLE[loc.ep ? 'list' : loc.view]}</h1>
          <p className="ad-sub" data-testid="admin-sub">
            {records
              ? (meta.error ?? (m ? `현장에서 가져온 기록 ${m.total.toLocaleString()}건 · ${clock(m.scanned_ts)}에 읽음` : '읽는 중'))
              : loc.view === 'prescan'
                ? '폰으로 돌며 찍은 영상을 올려 현장 대시보드의 사진 같은 바탕(가우시안 스플랫)을 다시 만든다. 학습은 Spark에서 돈다'
              : loc.view === 'debug'
                ? '브로커에 오는 토픽을 그대로 받아 본다. 인식·팔·작업 상태가 어디서 막혔는지 가르는 화면'
                : loc.view === 'compare'
                  ? '떠 둔 화면 둘을 현장 대시보드 그대로 나란히 놓고, 정확도·만드는 시간·연동 시간을 같은 표로 견준다'
                  : loc.view === 'weldfx'
                    ? '실물 둘러보기 영상에 가상 아크광·연기·불꽃을 3D로 입히고, 영상만 보정한 것과 지도로 되살린 것을 같은 자로 잰다'
                  : '큰 작업마다 남긴 개발 기록과 설계 결정(ADR). 그림은 개발 서버에서 저장소 파일을 그대로 읽는다'}
          </p>
        </div>
        <div className="ad-head-side">
          {recordsView && (
            <label className="ad-auto" title={`${AUTO_MS / 1000}초마다 연구실 서버에서 다시 읽는다`}>
              <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="admin-auto" />
              자동 새로 고침
            </label>
          )}
          {records && (
            <button type="button" className="ad-btn" onClick={reload} data-testid="admin-reload">
              새로 읽기
            </button>
          )}
        </div>
      </header>
      {records && m && m.bad.length > 0 && (
        <p className="ad-note" data-testid="admin-bad">
          형식에 맞지 않아 목록에서 뺀 기록 {m.bad.length}건: {m.bad[0].dir} ({m.bad[0].why})
        </p>
      )}
      {loc.ep ? (
        <Detail key={`${loc.ep}#${tick}`} dir={loc.ep} causes={m?.causes ?? []} onBack={() => go(loc.filters)} onChanged={reload} />
      ) : loc.view === 'debug' ? (
        <Debug site={loc.filters.site} />
      ) : loc.view === 'devlog' ? (
        <DevLog />
      ) : loc.view === 'weldfx' ? (
        <WeldFxResearch />
      ) : loc.view === 'compare' ? (
        <Compare />
      ) : loc.view === 'prescan' ? (
        <Prescan />
      ) : loc.view === 'analysis' ? (
        <Analysis filters={loc.filters} meta={m} tick={tick} poll={poll} onFilters={(f, replace) => go(f, null, replace, 'analysis')}
          onRecords={(patch) => go({ ...loc.filters, tab: 'all', q: '', ...patch, page: 1 })}
        />
      ) : (
        <List filters={loc.filters} meta={m} tick={tick} poll={poll} onFilters={(f, replace) => go(f, null, replace)} onOpen={(dir) => go(loc.filters, dir)} />
      )}
    </div>
  );
}

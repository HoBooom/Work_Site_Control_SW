/**
 * 지도 비교(/admin?view=compare, ADR 0031). 떠 둔 화면(reality/snap_export.py → data/snaps) 둘을 현장 대시보드 그대로 나란히 띄우고,
 * 그 화면을 만든 방법의 숫자(정확도·만드는 시간·연동 시간)를 한 표로 견준다. 그림이 아니라 실제 화면이라 돌려 보고 눌러 볼 수 있다.
 *   /admin?view=compare&a=map-moge&b=map-dp2b&page=field
 */
import { useEffect, useMemo, useState } from 'react';
import { listSnaps, type SnapIndex } from '../live/snap';

type Page = 'field' | 'live';

function fmt(v: number | string | undefined): string {
  if (v == null) return '–';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return v;
}

export function Compare() {
  const q = useMemo(() => new URLSearchParams(window.location.search), []);
  const [snaps, setSnaps] = useState<SnapIndex[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [a, setA] = useState<string | null>(q.get('a'));
  const [b, setB] = useState<string | null>(q.get('b'));
  const [page, setPage] = useState<Page>(q.get('page') === 'live' ? 'live' : 'field');
  useEffect(() => {
    listSnaps()
      .then((l) => {
        setSnaps(l);
        setA((x) => (x && l.some((s) => s.name === x) ? x : (l[0]?.name ?? null)));
        setB((x) => (x && l.some((s) => s.name === x) ? x : (l.find((s) => s.group === l[0]?.group && s.name !== l[0]?.name)?.name ?? l[1]?.name ?? null)));
      })
      .catch((e) => setError(String(e.message ?? e)));
  }, []);
  useEffect(() => {
    if (!a || !b) return;
    const u = new URLSearchParams(window.location.search);
    u.set('a', a);
    u.set('b', b);
    u.set('page', page);
    window.history.replaceState(null, '', `/admin?${u.toString()}`);
  }, [a, b, page]);
  if (error) return <p className="ad-note">{error} · Spark·맥에서 reality/snap_export.py로 먼저 떠 둔다(개발 서버에서만 보인다)</p>;
  if (!snaps) return <p className="ad-note">읽는 중</p>;
  const sa = snaps.find((s) => s.name === a);
  const sb = snaps.find((s) => s.name === b);
  const keys = [...new Set([...Object.keys(sa?.metrics ?? {}), ...Object.keys(sb?.metrics ?? {})])];
  const src = (s: SnapIndex | undefined) =>
    s ? `/${page}?site=${q.get('site') ?? 'ship-block'}&cell=${q.get('cell') ?? 'spider-1'}&snap=${s.name}${page === 'live' ? '&look=hybrid' : ''}` : 'about:blank';
  const pick = (v: string | null, set: (x: string) => void, id: string) => (
    <select className="ad-select" value={v ?? ''} onChange={(e) => set(e.target.value)} data-testid={id}>
      {[...new Set(snaps.map((s) => s.group ?? ''))].map((g) => (
        <optgroup key={g} label={g || '그 밖'}>
          {snaps
            .filter((s) => (s.group ?? '') === g)
            .map((s) => (
              <option key={s.name} value={s.name}>
                {s.title}
              </option>
            ))}
        </optgroup>
      ))}
    </select>
  );
  return (
    <div className="cmp" data-testid="compare">
      <div className="cmp-bar">
        <span className="cmp-k">왼쪽</span>
        {pick(a, setA, 'compare-a')}
        <span className="cmp-k">오른쪽</span>
        {pick(b, setB, 'compare-b')}
        <span className="cmp-k">화면</span>
        <div className="cmp-seg">
          <button type="button" className={page === 'field' ? 'on' : ''} onClick={() => setPage('field')}>
            현장 대시보드
          </button>
          <button type="button" className={page === 'live' ? 'on' : ''} onClick={() => setPage('live')}>
            인식 화면
          </button>
        </div>
      </div>
      <div className="cmp-panes">
        {[sa, sb].map((s, i) => (
          <section key={i} className="cmp-pane">
            <header>
              <b>{s?.title ?? '–'}</b>
              <span>{s?.note}</span>
            </header>
            <iframe key={`${s?.name}-${page}`} title={s?.title ?? ''} src={src(s)} data-testid={`compare-frame-${i}`} />
          </section>
        ))}
      </div>
      {keys.length > 0 && (
        <table className="cmp-table" data-testid="compare-table">
          <thead>
            <tr>
              <th>잰 것</th>
              <th>{sa?.title}</th>
              <th>{sb?.title}</th>
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k}>
                <td>{k}</td>
                <td>{fmt(sa?.metrics?.[k])}</td>
                <td>{fmt(sb?.metrics?.[k])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="ad-note">
        화면은 그때 브로커에서 받은 값을 떠 둔 것이다(지금 팔과는 상관없다). 지도 {sa?.map_id ?? '–'} · {sb?.map_id ?? '–'}
      </p>
    </div>
  );
}

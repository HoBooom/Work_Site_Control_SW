/**
 * 실시간 디버그(/admin?view=debug, ADR 0026). 그 사이트의 토픽 전체를 받아 어디서 막혔는지 가른다.
 * ① 흐름도: 장비 사이를 오가는 토픽마다 마지막으로 받은 지 몇 초 ② 토픽 표와 고른 토픽의 마지막 내용
 * ③ 인식 요약: 지금 장면·둘러보기 지도·보이는 모습·팔. 받기만 하고 아무것도 보내지 않는다.
 */
import mqtt from 'mqtt';
import { useEffect, useMemo, useRef, useState } from 'react';
import { TOPIC_PREFIX } from '../contracts/messages.gen';
import { defaultBrokerUrl } from '../bus/mqtt-bus';
import { defaultSite } from '../scene/site-configs';
import { ageText, brief, FLOWS, freshness, parseTopic, RATE_WINDOW_MS, rateOf, sizeText, type TopicStat } from './debug-logic';

type Obj = Record<string, unknown>;
const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown) => (typeof v === 'string' ? v : null);

export function Debug(props: { site: string }) {
  const site = props.site || defaultSite() || '';
  const brokerUrl = useMemo(() => new URLSearchParams(window.location.search).get('broker') ?? defaultBrokerUrl(), []);
  const stats = useRef(new Map<string, TopicStat>());
  const frame = useRef<{ url: string; cell: string | null } | null>(null);
  const [conn, setConn] = useState<'connecting' | 'connected' | 'reconnecting'>('connecting');
  const [paused, setPaused] = useState(false);
  const pausedRef = useRef(false);
  pausedRef.current = paused;
  const [, setTick] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const [cellPick, setCellPick] = useState<string | null>(new URLSearchParams(window.location.search).get('cell'));
  const now = Date.now();

  useEffect(() => {
    if (!site) return;
    const seen = stats.current;
    const c = mqtt.connect(brokerUrl, { clientId: `debug-web-${Math.random().toString(16).slice(2, 10)}`, reconnectPeriod: 1000, connectTimeout: 5000 });
    c.on('connect', () => {
      setConn('connected');
      c.subscribe(`${TOPIC_PREFIX}/${site}/#`, { qos: 0 });
    });
    c.on('reconnect', () => setConn('reconnecting'));
    c.on('message', (topic, buf, packet) => {
      if (pausedRef.current) return;
      const t = parseTopic(topic, TOPIC_PREFIX, site);
      if (!t) return;
      const at = Date.now();
      const prev = stats.current.get(t.rel);
      let payload: unknown = null;
      let binary = false;
      if (t.suffix === 'arm/frame') {
        binary = true;
        const url = URL.createObjectURL(new Blob([buf as BlobPart], { type: 'image/jpeg' }));
        if (frame.current) URL.revokeObjectURL(frame.current.url);
        frame.current = { url, cell: t.cell };
      } else if (buf.length) {
        try {
          payload = JSON.parse(new TextDecoder().decode(buf));
        } catch {
          binary = true;
        }
      }
      stats.current.set(t.rel, {
        ...t,
        count: (prev?.count ?? 0) + 1,
        bytes: buf.length,
        times: [...(prev?.times ?? []).filter((x) => at - x < RATE_WINDOW_MS), at],
        last: at,
        retained: !!packet.retain,
        payload,
        binary,
      });
    });
    const tick = setInterval(() => setTick((n) => n + 1), 500);
    return () => {
      clearInterval(tick);
      c.end(true);
      if (frame.current) URL.revokeObjectURL(frame.current.url);
      frame.current = null;
      seen.clear();
    };
  }, [site, brokerUrl]);

  const all = [...stats.current.values()].sort((a, b) => a.rel.localeCompare(b.rel));
  const cells = [...new Set(all.map((s) => s.cell).filter((c): c is string => !!c))].sort();
  const cell = cellPick && cells.includes(cellPick) ? cellPick : (cells.find((c) => stats.current.has(`${c}/map`) || stats.current.has(`${c}/world`)) ?? cells[0] ?? null);
  const of = (suffix: string) => (cell ? stats.current.get(`${cell}/${suffix}`) : undefined);
  const selected = sel ? stats.current.get(sel) : undefined;

  return (
    <div className="dbg" data-testid="admin-debug">
      <div className="dbg-bar">
        <span className={`dbg-conn ${conn}`}>
          <i />
          {conn === 'connected' ? '브로커 연결됨' : conn === 'reconnecting' ? '다시 연결 중' : '연결 중'}
        </span>
        <code>{brokerUrl}</code>
        <span>
          사이트 <b>{site || '—'}</b>
        </span>
        <label>
          셀{' '}
          <select value={cell ?? ''} onChange={(e) => setCellPick(e.target.value || null)} data-testid="debug-cell">
            {cells.length === 0 && <option value="">—</option>}
            {cells.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <span style={{ flex: 1 }} />
        <span>토픽 {all.length}개</span>
        <button type="button" className="ad-btn" onClick={() => setPaused((p) => !p)} data-testid="debug-pause">
          {paused ? '다시 받기' : '멈추고 보기'}
        </button>
      </div>

      <section className="dbg-flows" aria-label="흐름도">
        {FLOWS.map((f) => (
          <div key={f.title} className="dbg-flow">
            <h3>{f.title}</h3>
            <div className="dbg-edges">
              {f.edges.map((e) => {
                const s = of(e.suffix);
                const fr = freshness(s, now);
                return (
                  <button
                    type="button"
                    key={e.suffix}
                    className="dbg-edge"
                    data-fresh={fr}
                    onClick={() => cell && setSel(`${cell}/${e.suffix}`)}
                    title={`${e.from} → ${e.to}: ${e.what}`}
                    data-testid={`debug-edge-${e.suffix.replace('/', '-')}`}
                  >
                    <span className="dbg-edge-route">
                      {e.from} → {e.to}
                    </span>
                    <span className="dbg-edge-topic">{e.suffix}</span>
                    <span className="dbg-edge-what">{e.what}</span>
                    <span className="dbg-edge-age">
                      <i />
                      {s ? `${ageText(now - s.last)}${fr === 'live' ? ` · ${rateOf(s.times, now).toFixed(1)}/초` : ''}${s.retained ? ' · 남겨 둔 값' : ''}` : '받은 적 없음'}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </section>

      <Summary of={of} frameUrl={frame.current && frame.current.cell === cell ? frame.current.url : null} now={now} />

      <section className="dbg-topics">
        <div className="dbg-table-wrap">
          <table className="dbg-table" data-testid="debug-topics">
            <thead>
              <tr>
                <th>토픽</th>
                <th>받은 수</th>
                <th>초당</th>
                <th>크기</th>
                <th>마지막</th>
              </tr>
            </thead>
            <tbody>
              {all.length === 0 && (
                <tr>
                  <td colSpan={5} className="dbg-none">
                    아직 받은 토픽이 없다. 브로커·서버·브리지가 떠 있는지 본다
                  </td>
                </tr>
              )}
              {all.map((s) => (
                <tr key={s.rel} aria-selected={s.rel === sel} onClick={() => setSel(s.rel)} data-fresh={freshness(s, now)}>
                  <td>
                    <code>{s.rel}</code>
                    {s.retained && <span className="dbg-tag">남김</span>}
                  </td>
                  <td>{s.count.toLocaleString()}</td>
                  <td>{rateOf(s.times, now).toFixed(1)}</td>
                  <td>{sizeText(s.bytes)}</td>
                  <td>{ageText(now - s.last)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="dbg-payload" data-testid="debug-payload">
          {!selected ? (
            <p className="dbg-none">토픽이나 흐름도의 선을 누르면 마지막 내용이 여기 나온다</p>
          ) : selected.suffix === 'arm/frame' && frame.current ? (
            <img src={frame.current.url} alt="팔 카메라 영상" />
          ) : selected.binary ? (
            <p className="dbg-none">글이 아닌 내용 {sizeText(selected.bytes)}</p>
          ) : (
            <>
              <div className="dbg-payload-head">
                <code>{selected.rel}</code> · {sizeText(selected.bytes)} · {ageText(now - selected.last)}
              </div>
              <pre>{JSON.stringify(brief(selected.payload), null, 2)}</pre>
            </>
          )}
        </div>
      </section>
    </div>
  );
}

/** 인식 요약: 숫자는 메시지 그대로, 계산은 지연(받은 시각 − 보낸 시각)과 이름 묶기뿐 */
function Summary(props: { of: (suffix: string) => TopicStat | undefined; frameUrl: string | null; now: number }) {
  const { of, frameUrl, now } = props;
  const map = of('map')?.payload as Obj | undefined;
  const mapStat = of('map');
  const world = of('world')?.payload as Obj | undefined;
  const photo = of('world/photo')?.payload as Obj | undefined;
  const splat = of('world/splat')?.payload as Obj | undefined;
  const arm = of('arm/status')?.payload as Obj | undefined;
  const task = of('task/state')?.payload as Obj | undefined;
  const objs = (world?.objects as Obj[] | undefined) ?? [];
  // 남겨 둔 값(retained)은 받은 시각이 붙은 시각이라 지연이 아니다
  const lat = map && num(map.ts) && mapStat && !mapStat.retained ? (mapStat.last - (map.ts as number)) / 1000 : null;
  const joints = arm?.joints_deg && typeof arm.joints_deg === 'object' ? Object.entries(arm.joints_deg as Record<string, number>) : [];
  const sameMap = !!world && !!photo && photo.map_id === world.map_id;
  return (
    <section className="dbg-summary" aria-label="인식 요약">
      <div className="dbg-card">
        <h3>지금 장면 · map</h3>
        {map ? (
          <dl>
            <dt>단계</dt>
            <dd>{str(map.phase)}</dd>
            <dt>배율 출처</dt>
            <dd>{str(map.scale_source) ?? '—'}</dd>
            <dt>깊이</dt>
            <dd>{str(map.depth_source) ?? '—'}</dd>
            <dt>점 · 물체</dt>
            <dd>
              {num(map.count)?.toLocaleString() ?? '—'} · {Array.isArray(map.objects) ? map.objects.length : 0}
            </dd>
            <dt>지연</dt>
            <dd>{lat != null ? `${lat.toFixed(2)}초` : mapStat?.retained ? '남겨 둔 값' : '—'}</dd>
            <dt>레이저 점</dt>
            <dd>{Array.isArray(map.laser_spot_mm) ? (map.laser_spot_mm as number[]).map((v) => Math.round(v)).join(', ') + ' mm' : '—'}</dd>
          </dl>
        ) : (
          <p className="dbg-none">받은 적 없음 (Spark live.py 또는 가상 팔)</p>
        )}
      </div>
      <div className="dbg-card dbg-card-wide">
        <h3>둘러보기 지도 · world</h3>
        {world ? (
          <>
            <dl>
              <dt>지도</dt>
              <dd>
                <code>{str(world.map_id)}</code> · {ageText(now - ((num(world.ts) as number) || now))}
              </dd>
              <dt>점 · 시점</dt>
              <dd>
                {num(world.count)?.toLocaleString()} · {Array.isArray(world.view_poses) ? world.view_poses.length : num(world.views)}곳
              </dd>
              <dt>깊이 · 배율</dt>
              <dd>
                {str(world.depth_source) ?? '—'} · {str(world.scale_source) ?? '—'}
              </dd>
            </dl>
            <table className="dbg-mini">
              <thead>
                <tr>
                  <th>물체</th>
                  <th>종류</th>
                  <th>높이</th>
                  <th>본 시점</th>
                </tr>
              </thead>
              <tbody>
                {objs.slice(0, 8).map((o, i) => (
                  <tr key={String(o.id ?? i)} data-target={o.kind === 'target' ? '1' : '0'}>
                    <td>{str(o.label) ?? '이름 없음'}</td>
                    <td>{o.kind === 'target' ? '대상' : '주변'}</td>
                    <td>{num(o.height_mm) != null ? `${Math.round(o.height_mm as number)}mm` : '—'}</td>
                    <td>{num(o.seen_views) ?? '—'}</td>
                  </tr>
                ))}
                {objs.length > 8 && (
                  <tr>
                    <td colSpan={4}>… 모두 {objs.length}개</td>
                  </tr>
                )}
              </tbody>
            </table>
          </>
        ) : (
          <p className="dbg-none">받은 적 없음 (Spark world.py, 둘러보기 뒤 남겨 둔 값)</p>
        )}
      </div>
      <div className="dbg-card">
        <h3>보이는 모습 · photo · splat</h3>
        <dl>
          <dt>사진 지도</dt>
          <dd>{photo ? (sameMap ? '이 지도 것' : '다른 지도 것') : '없음'}</dd>
          <dt>본 곳 · 셋 넘게</dt>
          <dd>{photo ? `${num(photo.seen_pct)?.toFixed(0) ?? '—'}% · ${num(photo.seen3_pct)?.toFixed(0) ?? '—'}%` : '—'}</dd>
          <dt>메움 · 생성</dt>
          <dd>{photo ? `${num(photo.filled_pct)?.toFixed(0) ?? '—'}% · ${num(photo.generated_pct)?.toFixed(0) ?? '0'}%` : '—'}</dd>
          <dt>스플랫</dt>
          <dd>{splat ? `${num(splat.count)?.toLocaleString()}개 · ${sizeText(of('world/splat')?.bytes ?? 0)} · ${num(splat.seconds)?.toFixed(0) ?? '—'}초` : '없음'}</dd>
        </dl>
      </div>
      <div className="dbg-card">
        <h3>팔 · arm/status · 작업</h3>
        <dl>
          <dt>팔 단계</dt>
          <dd>
            {str(arm?.phase) ?? '—'}
            {num(arm?.progress) != null ? ` · ${Math.round((arm!.progress as number) * 100)}%` : ''}
            {str(arm?.step) ? ` · ${arm!.step}` : ''}
          </dd>
          <dt>레이저</dt>
          <dd>{str(arm?.laser) ?? '—'}</dd>
          <dt>작업 상태</dt>
          <dd>{str(task?.state) ?? '—'}</dd>
        </dl>
        {joints.length > 0 && (
          <div className="dbg-joints">
            {joints.map(([k, v]) => (
              <span key={k}>
                {k} <b>{Number(v).toFixed(1)}°</b>
              </span>
            ))}
          </div>
        )}
        {frameUrl && <img className="dbg-frame" src={frameUrl} alt="팔 카메라 영상" />}
      </div>
    </section>
  );
}

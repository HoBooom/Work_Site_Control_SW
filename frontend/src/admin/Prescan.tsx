/**
 * 사전 스캔(/admin?view=prescan, ADR 0040~0042). 현장에 가서 폰으로 한 바퀴 돌며 찍은 영상을 올리면
 * 대시보드의 사진 같은 바탕(가우시안 스플랫)을 다시 만든다. 이 개발 서버(맥)가 ./x prescan을 돌리고, 학습은 Spark에서 한다.
 * 바탕은 보이는 것일 뿐이다. 각재·마디·치수는 늘 로봇이 둘러보고 만든 지도의 값이다.
 */
import { useEffect, useRef, useState } from 'react';
import { reloadPrescan } from '../live/use-prescan';
import './prescan.css';

interface SetInfo {
  name: string;
  built: number;
  mb: number;
  by: string;
  post_resid_mm: number[] | null;
  views: number | null;
  held_psnr: number | null;
  train_min: number | null;
  arm_pct: number | null;
}
interface Status {
  run: { name: string; started: number; ended: number | null; code: number | null; running: boolean; steps: string[]; log: string[] } | null;
  sets: SetInfo[];
  active: string | null;
  /** 이 컴퓨터에서 영상으로 만들 때 모자란 것(비었으면 만들 수 있다) */
  missing?: string[];
}

const API = '/prescan-api';
const NAME = /^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/;
const BY_KO: Record<string, string> = { frame: '프레임으로 맞춤(가장 정확)', arm: '팔로 맞춤(약 2cm)', 'arm+map': '팔 + 로봇 지도(약 2cm)' };

export const safeName = (file: string) =>
  file
    .replace(/\.[^.]+$/, '')
    .replace(/[^A-Za-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40) || 'site';

export function Prescan() {
  const [st, setSt] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [steps, setSteps] = useState(15000);
  const [scan, setScan] = useState<'latest' | 'none'>('latest');
  const [sending, setSending] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const poll = () =>
    fetch(`${API}/status`)
      .then((r) => (r.ok ? (r.json() as Promise<Status>) : Promise.reject(new Error('개발 서버(./x live)에서만 된다'))))
      .then(
        (s) => {
          setSt(s);
          setError(null);
        },
        (e: unknown) => setError(e instanceof Error ? e.message : String(e)),
      );
  useEffect(() => {
    void poll();
    const t = setInterval(() => void poll(), 2000);
    return () => clearInterval(t);
  }, []);
  // 바탕이 바뀌었거나 만들기가 끝나면 열려 있는 3D 지도가 바로 다시 읽는다
  const stamp = st ? `${st.active}|${st.sets.find((s) => s.name === st.active)?.built ?? ''}` : null;
  const last = useRef<string | null>(null);
  useEffect(() => {
    if (stamp === null) return;
    if (last.current !== null && last.current !== stamp) reloadPrescan();
    last.current = stamp;
  }, [stamp]);

  const post = async (path: string, body?: Blob) => {
    const r = await fetch(`${API}${path}`, { method: 'POST', body });
    const j = (await r.json().catch(() => ({}))) as { error?: string };
    if (!r.ok) throw new Error(j.error ?? `실패(${r.status})`);
    await poll();
  };
  const begin = async () => {
    if (!file || !NAME.test(name)) return;
    setSending(true);
    try {
      const ext = (file.name.split('.').pop() ?? 'mov').toLowerCase();
      await post(`/run?name=${name}&steps=${steps}&scan=${scan}&ext=${ext}`, file);
      setFile(null);
      if (input.current) input.current.value = '';
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };
  const bring = async (f: File | undefined) => {
    if (!f) return;
    setSending(true);
    try {
      const n = f.name.replace(/\.[^.]+$/, '') === 'prescan-splat' ? `import-${Date.now()}` : safeName(f.name);
      await post(`/import?name=${n}`, f);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };
  const act = (path: string) => post(path).catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));

  const run = st?.run ?? null;
  const busy = !!run?.running || sending;
  const missing = st?.missing ?? [];
  const mins = run ? Math.round(((run.ended ?? Date.now()) - run.started) / 60000) : 0;
  return (
    <div className="ps" data-testid="admin-prescan">
      <section className="ps-card">
        <h2>1. 폰 영상 올리기</h2>
        <p className="ps-help">
          팔을 쉬는 자세로 두고, 작업대 둘레를 60~90초 동안 두 바퀴(눈높이 · 조금 위) 천천히 돈다. 찍는 동안 팔·프레임을 건드리지 않는다. 자세한 절차:{' '}
          <code>docs/prescan-site.md</code>
        </p>
        <div className="ps-form">
          <label>
            영상(mov · mp4)
            <input
              ref={input}
              type="file"
              accept="video/quicktime,video/mp4,.mov,.mp4,.m4v"
              data-testid="prescan-file"
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                setFile(f);
                if (f && !name) setName(safeName(f.name));
              }}
            />
          </label>
          <label>
            이름(영문·숫자)
            <input type="text" value={name} placeholder="site1" onChange={(e) => setName(e.target.value)} data-testid="prescan-name" />
          </label>
          <label>
            또렷함
            <select value={steps} onChange={(e) => setSteps(Number(e.target.value))}>
              <option value={15000}>표준 · 학습 약 20분</option>
              <option value={7000}>빠르게 · 약 10분(덜 또렷함)</option>
              <option value={30000}>길게 · 약 40분</option>
            </select>
          </label>
          <label>
            좌표 맞추기
            <select value={scan} onChange={(e) => setScan(e.target.value as 'latest' | 'none')}>
              <option value="latest">로봇의 최근 둘러보기 지도에(권장)</option>
              <option value="none">스캔에 찍힌 팔만으로(길이 5%쯤 틀림)</option>
            </select>
          </label>
          <button type="button" className="ad-btn ps-go" disabled={busy || !file || !NAME.test(name) || missing.length > 0} onClick={() => void begin()} data-testid="prescan-run">
            {sending ? '영상 보내는 중…' : '만들기 시작'}
          </button>
        </div>
        {missing.length > 0 && (
          <div className="ps-need" data-testid="prescan-missing">
            <b>이 컴퓨터에서는 아직 영상으로 만들 수 없다.</b> 모자란 것:
            <ul>
              {missing.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
            갖춰진 컴퓨터에서 만든 결과 파일이 있으면 아래 3번에서 바로 가져올 수 있다.
          </div>
        )}
        {file && !NAME.test(name) && <p className="ps-warn">이름은 영문·숫자·-·_ 만(40자 안)</p>}
        {error && (
          <p className="ps-warn" data-testid="prescan-error">
            {error}
          </p>
        )}
      </section>

      <section className="ps-card">
        <h2>2. 만드는 중</h2>
        {!run ? (
          <p className="ps-help">도는 것이 없다.</p>
        ) : (
          <>
            <p className="ps-run" data-state={run.running ? 'running' : run.code === 0 ? 'ok' : 'fail'} data-testid="prescan-state">
              <b>{run.name}</b> · {run.running ? `만드는 중 · ${mins}분째` : run.code === 0 ? `끝남 · ${mins}분` : `멈춤(코드 ${run.code})`}
              {run.running && (
                <button type="button" className="ad-btn" onClick={() => void act('/stop')}>
                  멈추기
                </button>
              )}
            </p>
            <ol className="ps-steps">
              {run.steps.map((s, k) => (
                <li key={k}>{s.replace(/^▸\s*/, '')}</li>
              ))}
            </ol>
            <pre className="ps-log">{run.log.slice(-12).join('\n')}</pre>
          </>
        )}
      </section>

      <section className="ps-card">
        <h2>3. 만들어 둔 바탕</h2>
        {st && st.sets.length === 0 && <p className="ps-help">아직 없다.</p>}
        <table className="ps-table">
          <tbody>
            {st?.sets.map((s) => (
              <tr key={s.name} data-active={s.name === st.active ? '1' : '0'}>
                <td>
                  <b>{s.name}</b>
                  <span>{new Date(s.built).toLocaleString('ko-KR', { hour12: false })}</span>
                </td>
                <td>
                  {BY_KO[s.by] ?? s.by}
                  {s.post_resid_mm && <span>기둥 어긋남 {s.post_resid_mm.join(' · ')}mm</span>}
                </td>
                <td>
                  {s.views != null ? `사진 ${s.views}장` : ''}
                  <span>
                    {s.held_psnr != null ? `${s.held_psnr}dB` : ''}
                    {s.train_min != null ? ` · 학습 ${s.train_min}분` : ''}
                    {s.arm_pct != null ? ` · 팔 맞춤 ${s.arm_pct}%` : ''}
                    {` · ${s.mb}MB`}
                  </span>
                </td>
                <td>
                  {s.name === st.active ? (
                    <em>지금 쓰는 중</em>
                  ) : (
                    <button type="button" className="ad-btn" disabled={busy} onClick={() => void act(`/use?name=${s.name}`)}>
                      이것으로 바꾸기
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <label className="ps-help">
          다른 컴퓨터에서 만든 결과 가져오기(data/phone/이름/prescan-splat.json):{' '}
          <input
            type="file"
            accept="application/json,.json"
            disabled={busy}
            data-testid="prescan-import"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = '';
              void bring(f);
            }}
          />
        </label>
        <p className="ps-help">바꾸면 3D 지도의 바탕이 바로 바뀐다. 팔 맞춤이 85% 아래거나 기둥 어긋남이 5mm를 넘으면 다시 찍는다.</p>
      </section>
    </div>
  );
}

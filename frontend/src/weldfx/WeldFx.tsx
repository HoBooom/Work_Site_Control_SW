/**
 * 용접 외란 시연(ADR 0027). 현장 대시보드에서는 큰 그림 하나를 원본 · 용접 중 · 영상만 보정 · 지도로 복원으로 바꿔 보고(태블릿),
 * 연구자 대시보드에서는 모든 방법·세기·둘러보기의 숫자와 그림을 본다(맥북). 자료는 미리 계산한 것(public/weld-fx).
 */
import { useEffect, useState } from 'react';
import {
  FIELD_SHOTS,
  LEVEL_KO,
  LEVELS,
  METHOD_KO,
  METHODS,
  SHOTS,
  fmt,
  headline,
  isManifest,
  overall,
  shotFile,
  type FxManifest,
  type Level,
  type ShotId,
} from './weldfx-logic';
import './weldfx.css';

function useManifest(): { m: FxManifest | null; error: string | null } {
  const [st, setSt] = useState<{ m: FxManifest | null; error: string | null }>({
    m: null,
    error: null,
  });
  useEffect(() => {
    const ctl = new AbortController();
    fetch('/weld-fx/manifest.json', { signal: ctl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`자료가 없다(${r.status})`))))
      .then((j) => (isManifest(j) ? setSt({ m: j, error: null }) : setSt({ m: null, error: '자료 형식이 맞지 않다' })))
      .catch((e: Error) => e.name !== 'AbortError' && setSt({ m: null, error: e.message }));
    return () => ctl.abort();
  }, []);
  return st;
}

function Picker<T extends string>(props: { items: readonly T[]; value: T; label: (v: T) => string; onPick: (v: T) => void; name: string; testId: string }) {
  return (
    <div className="wfx-seg" role="radiogroup" aria-label={props.name} data-testid={props.testId}>
      {props.items.map((v) => (
        <button key={v} type="button" role="radio" aria-checked={v === props.value} data-on={v === props.value} onClick={() => props.onPick(v)}>
          {props.label(v)}
        </button>
      ))}
    </div>
  );
}

/** 현장(태블릿): 큰 그림 + 네 단추 + 숫자 둘 */
export function WeldFxField(props: { onClose: () => void }) {
  const { m, error } = useManifest();
  const [shot, setShot] = useState<ShotId>('short');
  const [level, setLevel] = useState<Level>('중');
  const [k, setK] = useState(0);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && props.onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [props]);
  const scan = m?.scans[k % Math.max(1, m.scans.length)];
  const def = SHOTS.find((s) => s.id === shot)!;
  const h = m ? headline(m, level, shot) : { psnr: null, seam: null };
  return (
    <div className="wfx-modal" role="dialog" aria-modal="true" aria-label="용접 외란 시연" data-testid="weldfx-field">
      <div className="wfx-card">
        <header className="wfx-head">
          <div>
            <h2>용접 중에도 용접선을 놓치지 않는가</h2>
            <p>실제 둘러보기 영상에 아크광·연기·불꽃을 3D로 입히고, 둘러보기 지도로 되살린다 · 미리 계산한 결과</p>
          </div>
          <button type="button" className="wfx-close" onClick={props.onClose} aria-label="닫기" data-testid="weldfx-close">
            닫기
          </button>
        </header>
        {error || !m || !scan ? (
          <div className="wfx-empty">{error ?? '읽는 중'}</div>
        ) : (
          <div className="wfx-body">
            <figure className="wfx-shot">
              <img src={shotFile(scan.scan, shot, level)} alt={def.label} data-testid="weldfx-img" />
              <figcaption>
                <b>{def.label}</b> · {def.sub}
              </figcaption>
            </figure>
            <div className="wfx-side">
              <Picker name="보기" testId="weldfx-shots" items={FIELD_SHOTS} value={shot} label={(v) => SHOTS.find((s) => s.id === v)!.label} onPick={setShot} />
              <div className="wfx-k">외란 세기</div>
              <Picker name="외란 세기" testId="weldfx-levels" items={LEVELS} value={level} label={(v) => LEVEL_KO[v]} onPick={setLevel} />
              <div className="wfx-nums">
                <div>
                  <div className="wfx-num" data-testid="weldfx-seam">
                    {fmt(h.seam, 0, '%')}
                  </div>
                  <div className="wfx-num-k">이음선 경계가 남은 몫</div>
                </div>
                <div>
                  <div className="wfx-num">{shot === 'clean' ? '정답' : fmt(h.psnr, 1, 'dB')}</div>
                  <div className="wfx-num-k">원본과 닮은 정도</div>
                </div>
              </div>
              <p className="wfx-note">
                숫자는 둘러보기 {m.scans.length}번 · 시점 여럿의 평균. 이음선 = 대상 핀 밑동 둘레. ‘남은 몫’은 원본에서 보이던 경계가 0.5mm 안에 그대로 있는
                비율
              </p>
              {m.scans.length > 1 && (
                <button type="button" className="wfx-next" onClick={() => setK((n) => n + 1)} data-testid="weldfx-next">
                  다른 둘러보기 ({(k % m.scans.length) + 1}/{m.scans.length})
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

const COLS = [
  {
    key: 'zone_psnr',
    label: '화질(구역)',
    unit: 'dB',
    d: 1,
    tip: '깨끗한 원본과의 PSNR, 밝기 배율 하나 맞춤',
  },
  {
    key: 'near_psnr',
    label: '화질(아크 150mm)',
    unit: 'dB',
    d: 1,
    tip: '아크에서 150mm 안만',
  },
  {
    key: 'seam_found_pct',
    label: '이음선 찾음',
    unit: '%',
    d: 0,
    tip: '원본 경계 자리 0.5mm(2px) 안 + 세기 35% 넘음',
  },
  {
    key: 'seam_mm',
    label: '경계 오차',
    unit: 'mm',
    d: 2,
    tip: '원본 경계와의 거리(중앙값)',
  },
  {
    key: 'from_map_pct',
    label: '지도에서',
    unit: '%',
    d: 0,
    tip: '지도로 메운 픽셀 몫',
  },
] as const;

/** 연구자(맥북): 세기마다 방법 표 + 둘러보기마다 그림 띠 */
export function WeldFxResearch() {
  const { m, error } = useManifest();
  const [level, setLevel] = useState<Level>('중');
  if (error || !m) return <div className="wfx-empty">{error ?? '읽는 중'}</div>;
  return (
    <div className="wfx-research" data-testid="weldfx-research">
      <p className="wfx-lead">{m.note}. 만드는 법·한계는 개발 기록 ‘용접 외란과 지도 복원’과 ADR 0027.</p>
      <Picker name="외란 세기" testId="weldfx-levels" items={LEVELS} value={level} label={(v) => `${v} · ${LEVEL_KO[v]}`} onPick={setLevel} />
      <table className="wfx-table" data-testid="weldfx-table">
        <thead>
          <tr>
            <th>방법</th>
            {COLS.map((c) => (
              <th key={c.key} title={c.tip}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {METHODS.map((me) => (
            <tr key={me} data-method={me}>
              <td>{METHOD_KO[me]}</td>
              {COLS.map((c) => (
                <td key={c.key}>{fmt(overall(m, level, me, c.key), c.d, c.unit)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {m.scans.map((s) => (
        <section key={s.scan} className="wfx-strip">
          <h3>
            {s.scan} · 시점 {s.view} · 대상 {s.target.label ?? '이름 없음'} {Math.round(s.target.height_mm)}mm
          </h3>
          <div className="wfx-strip-row">
            {SHOTS.map((sh) => (
              <figure key={sh.id}>
                <img src={shotFile(s.scan, sh.id, level)} alt={sh.label} loading="lazy" />
                <figcaption>
                  {sh.label}
                  {sh.method ? ` · ${fmt(s.mean[level]?.[sh.method]?.seam_found_pct, 0, '%')}` : ''}
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

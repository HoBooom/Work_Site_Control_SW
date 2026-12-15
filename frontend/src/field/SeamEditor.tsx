import { useRef, useState, type PointerEvent } from 'react';

type Pt = [number, number];

/** 사진 위 이음새 기본 자리(가지 끝 → 마디 → 가지 끝). 구역 사진은 마디를 가운데쯤에 두고 찍었다 */
export const SEAM_START: Pt[] = [
  [255, 240],
  [300, 200],
  [355, 245],
];

/** 구역 사진의 기본 크기. 실물은 world/corners의 thumb.size를 쓴다 */
export const SEAM_SIZE: Pt = [600, 400];
/** 사진 크기에 맞춘 기본 자리 */
export const seamStart = ([w, h]: Pt): Pt[] => SEAM_START.map(([x, y]) => [Math.round((x * w) / SEAM_SIZE[0]), Math.round((y * h) / SEAM_SIZE[1])]);

const HANDLE_KO = ['가지 끝', '마디', '가지 끝'];

/**
 * 관리자 승인 단계의 경로 수정(ADR 0045): 구역 사진 위에 이음새 세 점(가지 끝 → 마디 → 가지 끝)을 끌어 다시 놓는다.
 * 좌표는 사진 원본 픽셀(size). 맞춤(cmd/drag)은 부르는 쪽이 보낸다.
 */
export function SeamEditor({ src, size, path, onChange, alt }: { src: string; size: Pt; path: Pt[]; onChange: (p: Pt[]) => void; alt: string }) {
  const svg = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<number | null>(null);
  const toPx = (e: PointerEvent): Pt | null => {
    const el = svg.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * size[0];
    const y = ((e.clientY - r.top) / r.height) * size[1];
    return [Math.max(0, Math.min(size[0] - 1, Math.round(x))), Math.max(0, Math.min(size[1] - 1, Math.round(y)))];
  };
  const move = (e: PointerEvent) => {
    if (drag == null) return;
    const p = toPx(e);
    if (p) onChange(path.map((q, i) => (i === drag ? p : q)));
  };
  return (
    <div className="se" data-testid="seam-editor">
      <img src={src} alt={alt} />
      <svg
        ref={svg}
        viewBox={`0 0 ${size[0]} ${size[1]}`}
        onPointerMove={move}
        onPointerUp={() => setDrag(null)}
        onPointerLeave={() => setDrag(null)}
      >
        <polyline points={path.map((q) => q.join(',')).join(' ')} className="se-line" />
        {path.map((q, i) => (
          <g key={i} className={`se-h ${i === 1 ? 'node' : ''}`} data-testid={`seam-handle-${i}`}>
            <circle
              cx={q[0]}
              cy={q[1]}
              r={i === 1 ? 14 : 12}
              onPointerDown={(e) => {
                (e.target as Element).setPointerCapture?.(e.pointerId);
                setDrag(i);
              }}
            />
            <text x={q[0] + 16} y={q[1] - 14}>
              {HANDLE_KO[i]}
            </text>
          </g>
        ))}
      </svg>
      <p className="se-tip">점 세 개를 끌어 진짜 이음새(가지 끝 → 마디 → 가지 끝)에 맞춘다</p>
    </div>
  );
}

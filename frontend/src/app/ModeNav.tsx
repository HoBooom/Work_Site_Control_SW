import type { ReactNode } from 'react';
import 'pretendard/dist/web/static/Pretendard-Regular.css';
import 'pretendard/dist/web/static/Pretendard-Medium.css';
import './mode-nav.css';

/**
 * 모든 화면 위의 탭 줄(ADR 0026). 큰 탭 둘(현장 대시보드 · 연구자 대시보드)과 그 안의 작은 탭.
 * 탭은 주소의 site·cell·broker·lab·media를 들고 간다. 같은 페이지 안의 탭은 onPick이 true를 돌려주면 다시 불러오지 않는다.
 */
export type NavKey = 'field' | 'corner' | 'twin' | 'debug' | 'records' | 'analysis' | 'devlog' | 'weldfx' | 'compare' | 'live';

interface Tab {
  key: NavKey;
  label: string;
  path: string;
  view?: string;
  tip: string;
  testId?: string;
}

export const AREAS: {
  id: 'field' | 'research';
  label: string;
  device: string;
  tabs: Tab[];
}[] = [
  {
    id: 'field',
    label: '현장 대시보드',
    device: '태블릿',
    tabs: [
      {
        key: 'field',
        label: '작업 화면',
        path: '/field',
        tip: '실제 주변 인식 위에서 둘러보기 → 승인 → 용접 → 결과 확인',
      },
      {
        key: 'corner',
        label: '코너 용접',
        path: '/corner',
        tip: '둘러보기 → 찾은 프레임 코너(A·B·C) 확인 → 골라 승인 → 용접 → 결과(ADR 0044)',
      },
      {
        key: 'twin',
        label: '로봇 트윈',
        path: '/',
        tip: '여러 로봇의 3D 트윈과 경로 수정(시연·가상 팔도 여기)',
      },
    ],
  },
  {
    id: 'research',
    label: '연구자 대시보드',
    device: '맥북',
    tabs: [
      {
        key: 'debug',
        label: '실시간 디버그',
        path: '/admin',
        view: 'debug',
        tip: '토픽마다 받은 수·속도·마지막 내용, 인식 요약',
      },
      {
        key: 'records',
        label: '작업 기록',
        path: '/admin',
        tip: '현장에서 가져온 작업 기록, 불합격 확인',
        testId: 'admin-view-list',
      },
      {
        key: 'analysis',
        label: '분석',
        path: '/admin',
        view: 'analysis',
        tip: '하루 분석',
        testId: 'admin-view-analysis',
      },
      {
        key: 'devlog',
        label: '개발 기록',
        path: '/admin',
        view: 'devlog',
        tip: '개발 기록과 설계 결정(ADR)을 그림과 함께',
      },
      {
        key: 'weldfx',
        label: '용접 외란',
        path: '/admin',
        view: 'weldfx',
        tip: '가상 아크광·연기를 입힌 영상과 지도 복원, 방법마다 숫자',
      },
      {
        key: 'compare',
        label: '지도 비교',
        path: '/admin',
        view: 'compare',
        tip: '떠 둔 화면 둘을 현장 대시보드 그대로 나란히, 정확도·시간 표',
      },
      {
        key: 'live',
        label: '인식 실험',
        path: '/live',
        tip: '보이는 모습·출처·보기를 모두 바꿔 보는 실물 인식 화면',
      },
    ],
  },
];

const CARRY = ['site', 'cell', 'broker', 'lab', 'media'];

/** 탭 주소: 지금 주소의 site·cell 등을 들고 간다 */
export function tabHref(t: Pick<Tab, 'path' | 'view'>, search = window.location.search): string {
  const now = new URLSearchParams(search);
  const q = new URLSearchParams();
  for (const k of CARRY) {
    const v = now.get(k);
    if (v) q.set(k, v);
  }
  if (t.view) q.set('view', t.view);
  const s = q.toString();
  return `${t.path}${s ? `?${s}` : ''}`;
}

export function areaOf(key: NavKey) {
  return AREAS.find((a) => a.tabs.some((t) => t.key === key))!;
}

export function ModeNav(props: { current: NavKey; right?: ReactNode; onPick?: (key: NavKey) => boolean }) {
  const { current, right, onPick } = props;
  const area = areaOf(current);
  const click = (key: NavKey) => (e: React.MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    if (onPick?.(key)) e.preventDefault();
  };
  return (
    <nav className="mode-nav" aria-label="화면" data-area={area.id} data-testid="mode-nav">
      <div className="mode-areas" role="tablist" aria-label="대시보드">
        {AREAS.map((a) => {
          const first = a.tabs[0];
          const on = a.id === area.id;
          return (
            <a key={a.id} role="tab" aria-selected={on} className="mode-area" href={tabHref(first)} onClick={click(first.key)} data-testid={`nav-area-${a.id}`}>
              <span className="mode-area-label">{a.label}</span>
              <span className="mode-area-device">{a.device}</span>
            </a>
          );
        })}
      </div>
      <div className="mode-tabs" role="tablist" aria-label={area.label}>
        {area.tabs.map((t) => (
          <a
            key={t.key}
            role="tab"
            aria-selected={t.key === current}
            className="mode-tab"
            href={tabHref(t)}
            title={t.tip}
            onClick={click(t.key)}
            data-testid={t.testId ?? `nav-${t.key}`}
          >
            {t.label}
          </a>
        ))}
      </div>
      <div className="mode-right">{right}</div>
    </nav>
  );
}

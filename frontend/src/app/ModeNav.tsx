import { useEffect, useRef, useState, type ReactNode } from 'react';
import 'pretendard/dist/web/static/Pretendard-Regular.css';
import 'pretendard/dist/web/static/Pretendard-Medium.css';
import './mode-nav.css';

/**
 * 모든 화면 위의 탭 줄(ADR 0026). 큰 탭 둘(현장 대시보드 · 연구자 대시보드)과 그 안의 작은 탭.
 * 탭은 주소의 site·cell·broker·lab·media를 들고 간다. 같은 페이지 안의 탭은 onPick이 true를 돌려주면 다시 불러오지 않는다.
 */
export type NavKey = 'field' | 'scan' | 'settings' | 'twin' | 'debug' | 'records' | 'analysis' | 'devlog' | 'weldfx' | 'compare' | 'prescan' | 'live';

interface Tab {
  key: NavKey;
  label: string;
  path: string;
  view?: string;
  tip: string;
  testId?: string;
  /** 탭 줄 대신 '도구' 메뉴 안에 둔다 */
  menu?: boolean;
  /** 탭 줄에 없다(주소로만 연다). 그 화면을 열고 있을 때만 탭 하나로 보인다 */
  hidden?: boolean;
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
      // 작업 화면과 로봇 트윈을 한 화면으로 합쳤다(ADR 0042). 예전 작업 화면(/field)은 주소로만 연다
      {
        key: 'twin',
        label: '작업 화면 · 로봇 트윈',
        path: '/',
        tip: '왼쪽: 로봇을 누르면 용접 구역 확인 → 승인(여러 구역 이어서) → 용접 → 결과 · 오른쪽: 여러 로봇의 3D 트윈',
      },
      {
        key: 'scan',
        label: '주위 인지 · 사전 준비',
        path: '/scan',
        tip: '시연 전에 한 번: 팔이 둘러보고 Spark가 3D 지도와 용접 구역(A·B·C)을 만든다(ADR 0046)',
      },
      {
        key: 'settings',
        label: '설정',
        path: '/settings',
        tip: '사진 같은 3D 지도(폰으로 360° 찍은 영상으로 만든 바탕): 켜고 끄기, 장소를 옮겼을 때 새로 만들기 · 바꾸기',
      },
    ],
  },
  {
    id: 'research',
    label: '연구자 대시보드',
    device: '맥북',
    // 탭 셋: 현황 · 작업 기록 · 도구(메뉴). 실험 전시 화면(용접 외란·지도 비교·개발 기록)은 탭에서 빼고 주소로만 연다
    tabs: [
      {
        key: 'analysis',
        label: '현황',
        path: '/admin',
        view: 'analysis',
        tip: '지금 할 일, 합격률 추이, 모델 버전별 합격률, 불합격 원인',
        testId: 'admin-view-analysis',
      },
      {
        key: 'records',
        label: '작업 기록',
        path: '/admin',
        tip: '현장에서 가져온 작업 한 건씩(영상·경로·판정), 불합격 확인',
        testId: 'admin-view-list',
      },
      {
        key: 'debug',
        label: '실시간 디버그',
        path: '/admin',
        view: 'debug',
        tip: '토픽마다 받은 수·속도·마지막 내용, 인식 요약',
        menu: true,
      },
      {
        key: 'live',
        label: '인식 실험',
        path: '/live',
        tip: '보이는 모습·출처·보기를 모두 바꿔 보는 실물 인식 화면',
        menu: true,
      },
      {
        key: 'prescan',
        label: '사전 스캔',
        path: '/admin',
        view: 'prescan',
        tip: '폰으로 돌며 찍은 영상을 올려 현장 화면의 사진 같은 바탕을 다시 만든다',
        menu: true,
      },
      {
        key: 'weldfx',
        label: '용접 외란',
        path: '/admin',
        view: 'weldfx',
        tip: '가상 아크광·연기를 입힌 영상과 지도 복원, 방법마다 숫자',
        hidden: true,
      },
      {
        key: 'compare',
        label: '지도 비교',
        path: '/admin',
        view: 'compare',
        tip: '떠 둔 화면 둘을 현장 대시보드 그대로 나란히, 정확도·시간 표',
        hidden: true,
      },
      {
        key: 'devlog',
        label: '개발 기록',
        path: '/admin',
        view: 'devlog',
        tip: '개발 기록과 설계 결정(ADR)을 그림과 함께',
        hidden: true,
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
  // 탭에 없는 화면(예전 작업 화면 /field)은 현장 대시보드에 속한다
  return AREAS.find((a) => a.tabs.some((t) => t.key === key)) ?? AREAS[0];
}

export function ModeNav(props: { current: NavKey; right?: ReactNode; onPick?: (key: NavKey) => boolean }) {
  const { current, right, onPick } = props;
  const area = areaOf(current);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menuOpen) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !menuRef.current?.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', close);
    };
  }, [menuOpen]);
  const click = (key: NavKey) => (e: React.MouseEvent) => {
    setMenuOpen(false);
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    if (onPick?.(key)) e.preventDefault();
  };
  // 탭 줄: 메뉴·숨김이 아닌 탭, 그리고 지금 연 숨김 탭(주소로 열었을 때 어디인지 보이게)
  const barTabs = area.tabs.filter((t) => !t.menu && (!t.hidden || t.key === current));
  const menuTabs = area.tabs.filter((t) => t.menu);
  const menuOn = menuTabs.find((t) => t.key === current);
  const tab = (t: Tab) => (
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
  );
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
        {barTabs.map(tab)}
      </div>
      {menuTabs.length > 0 && (
        <div className="mode-menu" ref={menuRef} data-testid="nav-tools">
          <button
            type="button"
            className="mode-tab mode-menu-btn"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            aria-selected={!!menuOn}
            onClick={() => setMenuOpen((v) => !v)}
            data-testid="nav-tools-btn"
          >
            {menuOn ? `도구 · ${menuOn.label}` : '도구'}
            <span className="mode-menu-caret" aria-hidden>
              ▾
            </span>
          </button>
          {menuOpen && (
            <div className="mode-menu-list" role="menu">
              {menuTabs.map((t) => (
                <a
                  key={t.key}
                  role="menuitem"
                  aria-current={t.key === current ? 'page' : undefined}
                  className="mode-menu-item"
                  href={tabHref(t)}
                  onClick={click(t.key)}
                  data-testid={t.testId ?? `nav-${t.key}`}
                >
                  <span className="mode-menu-label">{t.label}</span>
                  <span className="mode-menu-tip">{t.tip}</span>
                </a>
              ))}
            </div>
          )}
        </div>
      )}
      <div className="mode-right">{right}</div>
    </nav>
  );
}

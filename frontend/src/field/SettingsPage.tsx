import { useEffect } from 'react';
import { Prescan } from '../admin/Prescan';
import { ModeNav } from '../app/ModeNav';
import { usePrescan, usePrescanPref } from '../live/use-prescan';
import './scan-page.css';
import './settings-page.css';

/**
 * 현장 대시보드 › 설정 /settings (ADR 0050).
 * 사진 같은 3D 지도(고급 둘러보기): 폰으로 작업대 둘레를 360° 돌며 찍은 영상으로 한 번 만들어 두는 바탕(가우시안 스플랫, ADR 0040~0042).
 * 켜 두면 로봇이 다시 둘러봐도(순찰 · 지도 다시 만들기) 이 바탕은 그대로다. 장소를 옮기면 새 영상을 올려 다시 만들거나, 만들어 둔 것으로 바꾼다.
 * 켜고 끄기는 이 브라우저에 남는다(usePrescanPref). 인식 값(구역 · 용접 경로)은 늘 로봇이 본 지도의 것이다.
 */
export default function SettingsPage() {
  const on = usePrescanPref((s) => s.on);
  const setOn = usePrescanPref((s) => s.set);
  const pre = usePrescan(on);
  useEffect(() => {
    document.title = '설정 · 현장 대시보드';
  }, []);
  const state = !on ? '꺼 둠 · 로봇이 본 지도만 보인다' : pre.state === 'ready' ? '켜짐 · 3D 지도의 바탕으로 쓰는 중' : pre.state === 'loading' ? '읽는 중…' : '켜짐 · 아직 만든 바탕이 없다(아래에서 영상을 올린다)';
  return (
    <div className="sp" data-testid="settings-page">
      <ModeNav current="settings" />
      <main className="st-main">
        <section className="sp-card st-card">
          <div className="st-row">
            <div>
              <div className="sp-h1">사진 같은 3D 지도 (고급 둘러보기)</div>
              <p className="sp-note">
                스마트폰으로 작업대 둘레를 한 바퀴(360°) 돌며 찍은 영상으로 한 번 만들어 두는 바탕이다. 켜 두면 로봇이 다시 둘러봐도 이 바탕은 그대로 남는다. 장소를 옮기면 아래에서 새 영상을 올려 다시 만들거나, 만들어 둔 것으로 바꾼다.
              </p>
            </div>
            <button type="button" role="switch" aria-checked={on} className="st-switch" onClick={() => setOn(!on)} data-testid="settings-prescan-switch">
              <i />
              <span>{on ? '켜짐' : '꺼짐'}</span>
            </button>
          </div>
          <div className="sp-status" data-ready={on && pre.state === 'ready' ? '1' : '0'} data-testid="settings-prescan-state">
            {state}
          </div>
          <p className="st-small">용접 구역 찾기와 용접 경로는 늘 로봇이 직접 본 지도를 쓴다. 이 바탕은 화면에 보이는 모습만 바꾼다.</p>
        </section>
        <section className="st-prescan" aria-label="바탕 만들기 · 바꾸기">
          <Prescan />
        </section>
      </main>
    </div>
  );
}

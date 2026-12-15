import { useEffect, useMemo, useState } from 'react';
import { Prescan } from '../admin/Prescan';
import { usePrescan, usePrescanPref } from '../live/use-prescan';
import { ModeNav } from '../app/ModeNav';
import { useLiveStore } from '../live/live-store';
import { useLiveFeed } from '../live/use-live-feed';
import { cellVisualState } from '../scene/cell-view';
import { cellKey, useTwinStore } from '../store/twin-store';
import { LiveCam, NoMap, cornerZones } from './CornerFlow';
import { useClock, useTaskBus } from './FieldPage';
import { WorkPane } from './WorkPane';
import { zoneCount, zoneFrom } from './corner-zones';
import { frameText, mapWait, scanBlock, scanReply } from './scan-block';
import './corner-flow.css';
import './scan-page.css';

/**
 * 현장 대시보드 › 주위 인지(사전 준비) /scan (ADR 0046).
 * 둘러보기(팔이 돌며 사진 → Spark가 3D 지도 → 코너 A·B·C 찾기)는 몇 분 걸려서 작업 흐름에서 떼어 냈다.
 * 시연 전(오전)에 여기서 한 번 둘러 두면, 작업 화면(/)은 그 지도로 2단계 '용접 구역 확인'부터 한다.
 * 둘러보기 명령(cmd/scan)은 서버로 간다: 어느 단계에서 눌러도 서버가 하던 작업을 닫고 둘러보며, 작업 단계는 1단계로 돌아간다(ADR 0049).
 */
const CONN_KO: Record<string, string> = { connecting: '연결 중', connected: '연결됨', reconnecting: '다시 연결 중', closed: '끊김' };

export default function ScanPage() {
  const feed = useLiveFeed({ liveMap: false });
  const setFeed = useLiveStore((s) => s.set);
  useEffect(() => setFeed(feed));
  useEffect(() => () => setFeed(null), [setFeed]);
  const { site, cell } = feed;
  const { stats } = useTaskBus(site);
  const clock = useClock();
  useEffect(() => {
    document.title = '주위 인지(사전 준비) · 현장 대시보드';
  }, []);
  const c = useTwinStore((s) => (cell ? s.cells[cellKey(site, cell)] : undefined));
  const task = cellVisualState(c);
  const { zones, worldReady, cornersReady } = useMemo(() => cornerZones(feed, c), [feed, c]);
  const world = feed.worldRx?.map ?? null;
  const [video, setVideo] = useState(false);
  const pre = usePrescan(usePrescanPref((s) => s.on));
  useEffect(() => {
    if (!video) return;
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setVideo(false);
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [video]);
  const blocked = scanBlock(task);
  const canScan = feed.conn === 'connected' && !feed.scanning && !blocked;
  // 팔이 움직이기 시작하면 앞 요청의 글은 지운다
  const { scanning, setNotice } = feed;
  useEffect(() => {
    if (scanning) setNotice(null);
  }, [scanning, setNotice]);
  const reply = scanReply(feed.notice, feed.now, feed.armPhase);
  const pct = feed.scanning && feed.armStep.progress != null ? Math.round(feed.armStep.progress * 100) : null;
  const at = world ? new Date(world.ts).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : null;
  const status = feed.scanning
    ? `팔이 둘러보는 중${pct != null ? ` · ${pct}%` : ''}`
    : !world
      ? performance.now() < 15_000
        ? '만들어 둔 3D 지도가 있는지 확인하는 중'
        : '아직 지도가 없다 · 주변 둘러보기를 누른다'
      : (mapWait(world, cornersReady, feed.now, feed.armPhase, performance.now()) ?? '사전 준비 끝 · 작업 화면에서 2단계 용접 구역 확인부터 한다');

  return (
    <div className="sp" data-testid="scan-page">
      <ModeNav
        current="scan"
        right={
          <>
            <span className="sp-conn" data-state={stats?.state ?? 'connecting'}>
              <i />
              {CONN_KO[stats?.state ?? 'connecting']}
            </span>
            <span className="sp-clock">{clock}</span>
          </>
        }
      />
      <main className="sp-main">
        <section className="sp-left">
          <div className="sp-head">
            <div>
              <div className="sp-h1">1 · 주위 인지 (사전 준비)</div>
              <div className="sp-sub">시연 전에 한 번. 팔이 프레임 상단부까지 78곳을 찍고, Spark가 3D 지도를 만들어 프레임과 용접 구역을 찾는다</div>
            </div>
            <button className="sp-scan" disabled={!canScan} onClick={() => feed.scan('frame_top')} data-testid="scan-start">
              {feed.scanning ? `둘러보는 중… ${pct != null ? pct + '%' : ''}` : '주변 둘러보기'}
            </button>
          </div>
          <div className="sp-status" data-ready={worldReady && cornersReady ? '1' : '0'} data-testid="scan-status">
            {status}
            {blocked && !feed.scanning ? ` · ${blocked}` : ''}
          </div>
          {reply && (
            <div className="sp-reply" role="status" data-testid="scan-reply">
              {reply}
            </div>
          )}
          <div className="cf-label">① 3D 지도 · 이 지도를 작업 화면이 그대로 쓴다</div>
          {feed.scene ? <WorkPane steps={false} inset={false} /> : <NoMap />}
        </section>
        <aside className="sp-right">
          <LiveCam />
          <div className="sp-card">
            <div className="sp-card-head">
              <b>지금 지도</b>
              <span>{world ? `${worldReady ? '완성' : '만드는 중'} · 사진 ${world.views ?? 0}장` : '없음'}</span>
            </div>
            <dl className="sp-dl">
              <dt>만든 때</dt>
              <dd>{at ?? '—'}</dd>
              <dt>지도</dt>
              <dd className="sp-mono">{world?.map_id ?? '—'}</dd>
              <dt>프레임</dt>
              <dd data-testid="scan-frame">{frameText(world)}</dd>
            </dl>
          </div>
          <div className="sp-card" data-testid="scan-video-card">
            <div className="sp-card-head">
              <b>외부 영상(선택)</b>
              <span>{pre.state === 'ready' ? '지도 바탕에 쓰는 중' : pre.state === 'loading' ? '읽는 중…' : pre.state === 'off' ? '꺼 둠(설정에서 켠다)' : '아직 없음'}</span>
            </div>
            <p className="sp-note">폰으로 작업대 둘레를 돌며 찍은 영상을 더하면, 팔 카메라가 못 본 바깥·위쪽까지 사진처럼 채워진다. 구역 찾기와 용접 경로는 늘 로봇이 본 지도를 쓴다.</p>
            <button type="button" className="sp-video" onClick={() => setVideo(true)} data-testid="scan-video-open">
              외부 영상 추가 · 바탕 바꾸기
            </button>
          </div>
          <div className="sp-card">
            <div className="sp-card-head">
              <b>찾은 용접 구역</b>
              <span>{cornersReady ? zoneCount(zones) : worldReady ? '찾는 중…' : '—'}</span>
            </div>
            <div className="sp-zones" data-testid="scan-zones">
              {zones.map((z) => (
                <figure key={z.id} data-found={zoneFrom(z, zones) === 'miss' ? '0' : '1'}>
                  {z.thumb ? <img src={`data:image/jpeg;base64,${z.thumb.jpg_b64}`} alt={`구역 ${z.id}`} /> : <i>그림 없음</i>}
                  <figcaption>
                    <b>{z.id}</b> {z.found ? `찾음${z.moved_mm != null ? ` · ${Math.round(z.moved_mm)}mm` : ''}` : zoneFrom(z, zones) === 'taught' ? '가르친 자리' : '못 찾음'}
                  </figcaption>
                </figure>
              ))}
              {!zones.length && <p className="sp-empty">둘러보기가 끝나면 A·B·C가 여기 뜬다</p>}
            </div>
          </div>
          <a className="sp-go" href={import.meta.env.BASE_URL} data-testid="scan-go-work">
            작업 화면 · 로봇 트윈으로 → (2 용접 구역 확인부터)
          </a>
        </aside>
      </main>
      {video && (
        <div className="sp-dialog" role="dialog" aria-modal="true" aria-label="외부 영상 추가" data-testid="scan-video-dialog">
          <div className="sp-dialog-box">
            <div className="sp-dialog-head">
              <b>외부 영상으로 3D 지도 채우기</b>
              <button type="button" onClick={() => setVideo(false)} data-testid="scan-video-close">
                닫기
              </button>
            </div>
            <Prescan />
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * 불합격 작업의 현장 확인 적기(ADR 0013·0014). 연구실 서버가 아니라 그 사이트의 현장 서버로 보낸다:
 * 확인 대기 알람을 푸는 것이 현장 서버이고, 연구실 쪽 기록은 다음에 가져올 때 따라온다.
 */
import { useState } from 'react';
import { postCheck, type Cause } from './api';
import { CAUSE_HINT, CAUSE_LABEL } from './logic';

interface Props {
  siteApi?: string;
  site: string;
  taskId: string;
  episodeId: string;
  causes: Cause[];
  onDone: () => void;
}

const BY_KEY = 'weld-admin-by';
const remembered = () => {
  try {
    return window.localStorage.getItem(BY_KEY) ?? '';
  } catch {
    return '';
  }
};

export function CheckForm({ siteApi, site, taskId, episodeId, causes, onDone }: Props) {
  const [by, setBy] = useState(remembered);
  const [cause, setCause] = useState<Cause | null>(null);
  const [note, setNote] = useState('');
  const [state, setState] = useState<{ kind: 'idle' | 'sending' | 'sent' } | { kind: 'error'; message: string }>({ kind: 'idle' });

  if (!siteApi) {
    return (
      <p className="ad-sub" data-testid="admin-check-off">
        {site} 사이트의 현장 서버 주소를 모른다. 연구실 서버를 띄울 때 <code>--site-api {site}=http://주소:8090</code>을 주면 여기서 적을 수 있다.
      </p>
    );
  }
  if (state.kind === 'sent') {
    return (
      <p className="ad-sub" data-testid="admin-check-sent">
        현장 서버에 적었다. 이 화면의 기록은 다음에 가져올 때 바뀐다.
      </p>
    );
  }

  const ready = by.trim().length > 0 && cause !== null && state.kind !== 'sending';
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready || !cause) return;
    setState({ kind: 'sending' });
    try {
      await postCheck(siteApi, taskId, episodeId, { by: by.trim(), cause, note: note.trim() });
      try {
        window.localStorage.setItem(BY_KEY, by.trim());
      } catch {
        // 저장소를 못 써도 적는 데는 지장이 없다
      }
      setState({ kind: 'sent' });
      // 같은 폴더를 읽는 개발 환경에서는 곧 반영된다(연구실 서버는 2초마다 다시 훑는다)
      window.setTimeout(onDone, 2500);
    } catch (err) {
      setState({ kind: 'error', message: (err as Error).message });
    }
  };

  return (
    <form className="ad-check" onSubmit={submit}>
      <label>
        확인한 사람
        <input value={by} maxLength={64} onChange={(e) => setBy(e.target.value)} placeholder="이름 또는 사번" data-testid="admin-check-by" />
      </label>
      <fieldset>
        <legend>원인</legend>
        <div className="ad-causes">
          {causes.map((c) => (
            <button key={c} type="button" className="ad-cause" aria-pressed={cause === c} onClick={() => setCause(c)} data-testid={`admin-cause-${c}`}>
              <b>{CAUSE_LABEL[c]}</b>
              <span>{CAUSE_HINT[c]}</span>
            </button>
          ))}
        </div>
      </fieldset>
      <label>
        메모
        <textarea value={note} maxLength={2000} rows={3} onChange={(e) => setNote(e.target.value)} placeholder="현장에서 본 것" data-testid="admin-check-note" />
      </label>
      {state.kind === 'error' && (
        <p className="ad-error" role="alert" data-testid="admin-check-error">
          {state.message}
        </p>
      )}
      <button type="submit" className="ad-btn ad-btn-primary" disabled={!ready} data-testid="admin-check-submit">
        {state.kind === 'sending' ? '보내는 중' : '확인 적기'}
      </button>
    </form>
  );
}

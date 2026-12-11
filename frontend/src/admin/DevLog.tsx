/**
 * 개발 기록(/admin?view=devlog, ADR 0026). 저장소의 개발 기록·보고서·설계 결정(ADR)을 목록과 본문으로 본다.
 * 글은 빌드 때 읽어 묶고(import.meta.glob, 글만), 그림은 개발 서버가 저장소 파일을 그대로 준다(/@fs, 개발 서버에서만).
 *   /admin?view=devlog&doc=reality/docs/devlog/2026-12-09-월드-모델-접목.md
 */
import { useEffect, useMemo, useState } from 'react';
import { Markdown, slug, type MdLinks } from './markdown';

const RAW = {
  ...import.meta.glob('../../../reality/docs/devlog/*.md', { query: '?raw', import: 'default' }),
  ...import.meta.glob('../../../reality/docs/devlog.md', { query: '?raw', import: 'default' }),
  ...import.meta.glob('../../../reports/*.md', { query: '?raw', import: 'default' }),
  ...import.meta.glob('../../../docs/adr/*.md', { query: '?raw', import: 'default' }),
} as Record<string, () => Promise<string>>;

type Group = 'devlog' | 'report' | 'adr';
const GROUP_KO: Record<Group, string> = { devlog: '개발 기록', report: '보고서', adr: '설계 결정(ADR)' };

export interface Doc {
  key: string;
  group: Group;
  title: string;
  date: string;
  text: string;
}

const repoPath = (globKey: string) => globKey.replace(/^(\.\.\/)+/, '');

export function groupOf(path: string): Group | null {
  if (path.startsWith('docs/adr/')) return 'adr';
  if (path.startsWith('reports/')) return 'report';
  if (path.startsWith('reality/docs/devlog')) return path.endsWith('/README.md') ? null : 'devlog';
  return null;
}

/** 상대 경로를 저장소 경로로: 'reality/docs/devlog/a.md' + '../img/v8/x.png' → 'reality/docs/img/v8/x.png' */
export function resolvePath(from: string, rel: string): string {
  const clean = decodeURI(rel.split('#')[0]);
  const parts = from.split('/').slice(0, -1);
  for (const p of clean.split('/')) {
    if (p === '..') parts.pop();
    else if (p && p !== '.') parts.push(p);
  }
  return parts.join('/');
}

export function docMeta(path: string, text: string): { title: string; date: string } {
  const title = (text.match(/^#\s+(.+)$/m)?.[1] ?? path.split('/').pop()!).replace(/[`*]/g, '').trim();
  const date = path.match(/(\d{4}-\d{2}-\d{2})/)?.[1] ?? text.match(/^날짜:\s*(\d{4}-\d{2}-\d{2})/m)?.[1] ?? (path.endsWith('devlog.md') ? '2026-12-08' : '');
  return { title, date };
}

const ORDER: Group[] = ['devlog', 'report', 'adr'];

export function DevLog() {
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [key, setKey] = useState<string | null>(() => new URLSearchParams(window.location.search).get('doc'));
  const [filter, setFilter] = useState('');

  useEffect(() => {
    let alive = true;
    Promise.all(
      Object.entries(RAW).map(async ([g, load]) => {
        const path = repoPath(g);
        const group = groupOf(path);
        if (!group) return null;
        const text = await load();
        return { key: path, group, text, ...docMeta(path, text) } as Doc;
      }),
    ).then((all) => {
      if (!alive) return;
      const list = all.filter((d): d is Doc => !!d).sort((a, b) => ORDER.indexOf(a.group) - ORDER.indexOf(b.group) || b.date.localeCompare(a.date) || b.key.localeCompare(a.key));
      setDocs(list);
    });
    return () => {
      alive = false;
    };
  }, []);

  const doc = docs?.find((d) => d.key === key) ?? docs?.[0] ?? null;
  const open = (k: string, hash?: string) => {
    setKey(k);
    const q = new URLSearchParams(window.location.search);
    q.set('view', 'devlog');
    q.set('doc', k);
    window.history.replaceState(null, '', `/admin?${q.toString()}`);
    const art = document.querySelector('.dev-article');
    if (hash) setTimeout(() => document.getElementById(hash)?.scrollIntoView({ block: 'start' }), 50);
    else art?.scrollTo?.(0, 0);
    document.querySelector('.admin')?.scrollTo(0, 0);
  };

  const links: MdLinks | null = useMemo(() => {
    if (!doc || !docs) return null;
    const keys = new Set(docs.map((d) => d.key));
    return {
      asset: (rel) => (/^https?:/.test(rel) ? rel : encodeURI(`/@fs${__REPO_ROOT__}/${resolvePath(doc.key, rel)}`)),
      doc: (rel) => {
        if (/^https?:/.test(rel)) return null;
        const p = resolvePath(doc.key, rel);
        return keys.has(p) ? p : null;
      },
      onDoc: (k) => open(k),
    };
  }, [doc, docs]);

  if (!docs) return <p className="ad-empty">기록을 읽는 중</p>;
  const f = filter.trim().toLowerCase();
  const shown = f ? docs.filter((d) => d.title.toLowerCase().includes(f) || d.key.toLowerCase().includes(f)) : docs;
  const toc = doc ? [...doc.text.matchAll(/^##\s+(.+)$/gm)].map((m) => m[1].replace(/[`*]/g, '')) : [];
  return (
    <div className="dev" data-testid="admin-devlog">
      <nav className="dev-side" aria-label="기록 목록">
        <input className="dev-search" placeholder="제목으로 찾기" value={filter} onChange={(e) => setFilter(e.target.value)} />
        {ORDER.map((g) => {
          const list = shown.filter((d) => d.group === g);
          if (!list.length) return null;
          return (
            <div key={g} className="dev-group">
              <h3>
                {GROUP_KO[g]} <span>{list.length}</span>
              </h3>
              {list.map((d) => (
                <div key={d.key}>
                  <button type="button" className="dev-item" aria-current={d.key === doc?.key} onClick={() => open(d.key)} title={d.key}>
                    <span className="dev-item-date">{d.date}</span>
                    <span className="dev-item-title">{d.title}</span>
                  </button>
                  {d.key === doc?.key && toc.length > 1 && (
                    <div className="dev-toc">
                      {toc.map((t) => (
                        <a
                          key={t}
                          href={`#${slug(t)}`}
                          onClick={(e) => {
                            e.preventDefault();
                            document.getElementById(slug(t))?.scrollIntoView({ block: 'start' });
                          }}
                        >
                          {t}
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          );
        })}
      </nav>
      <article className="dev-article md" data-testid="devlog-article">
        {doc && links ? (
          <>
            <div className="dev-path">
              <code>{doc.key}</code>
            </div>
            <Markdown src={doc.text} links={links} />
          </>
        ) : (
          <p className="ad-empty">기록이 없다</p>
        )}
      </article>
    </div>
  );
}

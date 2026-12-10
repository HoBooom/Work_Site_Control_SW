/**
 * 개발 기록용 작은 마크다운 변환기(ADR 0026). 우리 기록이 쓰는 만큼만 그린다:
 * 제목, 문단, 목록(들여쓰기 2칸마다 한 겹), 표, 그림, 코드 블록, 인용, 가로줄, 굵게·기울임·코드·링크·색 span·<br>.
 * innerHTML을 쓰지 않고 React 요소로 만든다(글 안의 HTML은 색 span과 <br>만 알아듣고 나머지는 글자 그대로).
 */
import { Fragment, type ReactNode } from 'react';

export interface MdLinks {
  /** 그림·파일 주소: 기록 파일 기준 상대 경로 → 화면에서 쓸 주소 */
  asset: (rel: string) => string;
  /** 다른 기록으로 가는 링크면 그 열쇠, 아니면 null */
  doc: (rel: string) => string | null;
  onDoc: (key: string) => void;
}

type Block =
  | { t: 'h'; level: number; text: string }
  | { t: 'p'; text: string }
  | { t: 'code'; text: string; lang: string }
  | { t: 'quote'; lines: string[] }
  | { t: 'hr' }
  | { t: 'img'; alt: string; src: string }
  | { t: 'table'; head: string[]; rows: string[][] }
  | { t: 'list'; items: ListItem[]; ordered: boolean };

interface ListItem {
  text: string;
  children: { items: ListItem[]; ordered: boolean } | null;
}

const LIST_RE = /^(\s*)([-*]|\d+\.)\s+(.*)$/;
const IMG_LINE = /^!\[([^\]]*)\]\(([^)\s]+)\)\s*$/;

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split(/(?<!\\)\|/)
    .map((c) => c.trim().replace(/\\\|/g, '|'));

/** 줄 → 덩어리 */
export function parseBlocks(src: string): Block[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n');
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = line.match(/^```(\w*)/);
    if (fence) {
      const buf: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith('```')) buf.push(lines[i++]);
      i++;
      out.push({ t: 'code', text: buf.join('\n'), lang: fence[1] });
      continue;
    }
    const h = line.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      out.push({ t: 'h', level: h[1].length, text: h[2] });
      i++;
      continue;
    }
    if (/^(-{3,}|\*{3,})\s*$/.test(line)) {
      out.push({ t: 'hr' });
      i++;
      continue;
    }
    const img = line.match(IMG_LINE);
    if (img) {
      out.push({ t: 'img', alt: img[1], src: img[2] });
      i++;
      continue;
    }
    if (line.trim().startsWith('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(cells(lines[i++]));
      out.push({ t: 'table', head, rows });
      continue;
    }
    if (line.startsWith('>')) {
      const buf: string[] = [];
      while (i < lines.length && lines[i].startsWith('>')) buf.push(lines[i++].replace(/^>\s?/, ''));
      out.push({ t: 'quote', lines: buf });
      continue;
    }
    if (LIST_RE.test(line)) {
      const raw: { depth: number; ordered: boolean; text: string }[] = [];
      while (i < lines.length) {
        const m = lines[i].match(LIST_RE);
        if (m) {
          raw.push({ depth: Math.floor(m[1].replace(/\t/g, '  ').length / 2), ordered: /\d/.test(m[2]), text: m[3] });
          i++;
        } else if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && raw.length) {
          raw[raw.length - 1].text += ' ' + lines[i].trim(); // 이어지는 줄
          i++;
        } else break;
      }
      out.push({ t: 'list', ...nest(raw, 0, { i: 0 }) });
      continue;
    }
    const buf: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|>|\|)/.test(lines[i]) && !LIST_RE.test(lines[i]) && !IMG_LINE.test(lines[i])) buf.push(lines[i++]);
    if (!buf.length) buf.push(lines[i++]);
    out.push({ t: 'p', text: buf.join('\n') });
  }
  return out;
}

function nest(raw: { depth: number; ordered: boolean; text: string }[], depth: number, at: { i: number }): { items: ListItem[]; ordered: boolean } {
  const items: ListItem[] = [];
  const ordered = raw[at.i]?.ordered ?? false;
  while (at.i < raw.length) {
    const r = raw[at.i];
    if (r.depth < depth) break;
    if (r.depth > depth) {
      const kids = nest(raw, r.depth, at);
      if (items.length) items[items.length - 1].children = kids;
      else items.push({ text: '', children: kids });
      continue;
    }
    items.push({ text: r.text, children: null });
    at.i++;
  }
  return { items, ordered };
}

const INLINE =
  /(`[^`]+`)|(!\[[^\]]*\]\([^)\s]+\))|(\[[^\]]+\]\([^)\s]+\))|(\*\*[^*]+\*\*)|(<span style="color:\s*#[0-9a-fA-F]{3,6}">[\s\S]*?<\/span>)|(<br\s*\/?>)|(\*[^*\s][^*]*\*)/g;

/** 글 한 줄 → 요소들 */
export function inline(text: string, links: MdLinks, key = 'i'): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const s = m[0];
    const k = `${key}-${n++}`;
    if (m[1]) out.push(<code key={k}>{s.slice(1, -1)}</code>);
    else if (m[2]) {
      const mm = s.match(/^!\[([^\]]*)\]\(([^)\s]+)\)$/)!;
      out.push(<img key={k} src={links.asset(mm[2])} alt={mm[1]} loading="lazy" />);
    } else if (m[3]) {
      const mm = s.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/)!;
      const href = mm[2];
      const doc = links.doc(href);
      if (doc)
        out.push(
          <a
            key={k}
            href={`#${doc}`}
            onClick={(e) => {
              e.preventDefault();
              links.onDoc(doc);
            }}
          >
            {inline(mm[1], links, k)}
          </a>,
        );
      else if (/^https?:/.test(href))
        out.push(
          <a key={k} href={href} target="_blank" rel="noreferrer">
            {inline(mm[1], links, k)}
          </a>,
        );
      else
        out.push(
          <a key={k} href={links.asset(href)} target="_blank" rel="noreferrer">
            {inline(mm[1], links, k)}
          </a>,
        );
    } else if (m[4]) out.push(<strong key={k}>{inline(s.slice(2, -2), links, k)}</strong>);
    else if (m[5]) {
      const mm = s.match(/^<span style="color:\s*(#[0-9a-fA-F]{3,6})">([\s\S]*?)<\/span>$/)!;
      out.push(
        <span key={k} style={{ color: mm[1] }}>
          {inline(mm[2], links, k)}
        </span>,
      );
    } else if (m[6]) out.push(<br key={k} />);
    else if (m[7]) out.push(<em key={k}>{inline(s.slice(1, -1), links, k)}</em>);
    last = at + s.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** 제목 → 앵커 id(목차용) */
export const slug = (s: string) =>
  s
    .replace(/[`*]/g, '')
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-|-$/g, '');

function List({ items, ordered, links, k }: { items: ListItem[]; ordered: boolean; links: MdLinks; k: string }) {
  const Tag = ordered ? 'ol' : 'ul';
  return (
    <Tag>
      {items.map((it, j) => (
        <li key={j}>
          {inline(it.text, links, `${k}-${j}`)}
          {it.children && <List {...it.children} links={links} k={`${k}-${j}c`} />}
        </li>
      ))}
    </Tag>
  );
}

export function Markdown({ src, links }: { src: string; links: MdLinks }) {
  const blocks = parseBlocks(src);
  return (
    <>
      {blocks.map((b, j) => {
        const k = `b${j}`;
        switch (b.t) {
          case 'h': {
            const H = `h${Math.min(6, b.level)}` as 'h1';
            return (
              <H key={k} id={slug(b.text)}>
                {inline(b.text, links, k)}
              </H>
            );
          }
          case 'p':
            return (
              <p key={k}>
                {b.text.split('\n').map((ln, x) => (
                  <Fragment key={x}>
                    {x > 0 && ' '}
                    {inline(ln, links, `${k}-${x}`)}
                  </Fragment>
                ))}
              </p>
            );
          case 'code':
            return (
              <pre key={k}>
                <code>{b.text}</code>
              </pre>
            );
          case 'quote':
            return <blockquote key={k}>{inline(b.lines.join(' '), links, k)}</blockquote>;
          case 'hr':
            return <hr key={k} />;
          case 'img':
            return (
              <figure key={k}>
                <a href={links.asset(b.src)} target="_blank" rel="noreferrer">
                  <img src={links.asset(b.src)} alt={b.alt} loading="lazy" />
                </a>
                {b.alt && <figcaption>{b.alt}</figcaption>}
              </figure>
            );
          case 'table':
            return (
              <div key={k} className="md-table">
                <table>
                  <thead>
                    <tr>
                      {b.head.map((c, x) => (
                        <th key={x}>{inline(c, links, `${k}h${x}`)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {b.rows.map((r, y) => (
                      <tr key={y}>
                        {r.map((c, x) => (
                          <td key={x}>{inline(c, links, `${k}r${y}c${x}`)}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          case 'list':
            return <List key={k} items={b.items} ordered={b.ordered} links={links} k={k} />;
        }
      })}
    </>
  );
}

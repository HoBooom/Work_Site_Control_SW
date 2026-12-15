import {
  CELL_TOPIC_SUFFIXES,
  TOPIC_PREFIX,
  type CellTopicPayloads,
  type CellTopicSuffix,
} from '../contracts/messages.gen';

export interface CellTopic {
  site: string;
  cell: string;
  suffix: CellTopicSuffix;
}

const SUFFIXES = new Set<string>(CELL_TOPIC_SUFFIXES);

/** `innoworks/{site}/{cell}/{suffix}`를 나눈다. 셀 토픽이 아니면 null. */
/**
 * 공용 연결이 구독할 토픽. 계약에 있는 셀 토픽만 받는다(`#`로 받으면 카메라 영상·둘러보기 지도까지 탭마다 또 받는다).
 * liveMap=false면 실시간 지도(map, 실물에서 초당 약 1.5MB)도 뺀다: 정지 명령과 heartbeat가 같은 연결로 나간다(ADR 0046).
 */
export const busTopics = (site: string, liveMap = true): string[] =>
  [...SUFFIXES].filter((s) => liveMap || s !== 'map').map((s) => `${TOPIC_PREFIX}/${site}/+/${s}`);

export function parseCellTopic(topic: string): CellTopic | null {
  const parts = topic.split('/');
  if (parts.length < 4 || parts[0] !== TOPIC_PREFIX) return null;
  const [, site, cell, ...rest] = parts;
  const suffix = rest.join('/');
  if (!site || !cell || !SUFFIXES.has(suffix)) return null;
  return { site, cell, suffix: suffix as CellTopicSuffix };
}

export function cellTopic<S extends CellTopicSuffix>(site: string, cell: string, suffix: S): string {
  return `${TOPIC_PREFIX}/${site}/${cell}/${suffix}`;
}

export type { CellTopicPayloads };

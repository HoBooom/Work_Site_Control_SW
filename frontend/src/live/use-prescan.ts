import { useEffect, useState } from "react";
import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { WorldSplat } from "../contracts/messages.gen";

/**
 * 사진 같은 바탕(사전 스캔)을 쓸지: 이 브라우저에 남는 설정(ADR 0050). 한 번 켜 두면 로봇이 다시 둘러봐도, 화면을 새로 열어도 그대로다.
 * 끄는 곳은 설정 화면(/settings)과 3D 지도의 '사전 스캔' 단추 둘 다 같은 값이다
 */
export const usePrescanPref = create<{ on: boolean; set: (on: boolean) => void }>()(
  persist((set) => ({ on: true, set: (on) => set({ on }) }), { name: "prescan-on" }),
);

/**
 * 사전 스캔 바탕(ADR 0040): 바깥에서 폰으로 한 번 돌며 찍어 만든 스플랫. 로봇의 둘러보기 지도 좌표에 맞춰 둔 것을
 * 정적 파일(public/prescan/splat.json: world/splat과 같은 몸통, 크기 제한 없음)로 읽는다. 브로커로 보내지 않는다(수십 MB).
 * 인식 값(각재·마디·치수·바뀜)은 늘 로봇 지도의 것이고, 이것은 보이는 바탕일 뿐이다
 */
export const PRESCAN_URL = "/prescan/splat.json";

export type PrescanState = "off" | "loading" | "ready" | "missing";

let cache: Promise<WorldSplat | null> | null = null;
const listeners = new Set<() => void>();

/** 바탕을 새로 만들었거나 바꿨다: 열려 있는 3D 지도가 새로 고치지 않아도 다시 읽는다 */
export function reloadPrescan(): void {
  cache = null;
  for (const f of listeners) f();
}

function load(): Promise<WorldSplat | null> {
  cache ??= fetch(PRESCAN_URL, { cache: "no-cache" })
    .then((r) => (r.ok ? (r.json() as Promise<WorldSplat>) : null))
    .then((j) => (j && typeof j.data === "string" && j.count > 0 ? j : null))
    .catch(() => null);
  return cache;
}

/** 사전 스캔에서 팔을 지웠으면 그 자리에 세울 팔 모델의 색(스캔에서 잰 출력물 색, 0~1) */
export interface PrescanArm {
  rgb: [number, number, number];
}

export function prescanArm(s: WorldSplat | null): PrescanArm | null {
  const a = (s as unknown as { arm?: { removed?: number; body_rgb?: number[] } } | null)?.arm;
  return a?.removed && a.body_rgb?.length === 3 ? { rgb: a.body_rgb as [number, number, number] } : null;
}

export function usePrescan(on: boolean): { splat: WorldSplat | null; state: PrescanState } {
  const [splat, setSplat] = useState<WorldSplat | null>(null);
  const [state, setState] = useState<PrescanState>("off");
  const [n, setN] = useState(0);
  useEffect(() => {
    const f = () => setN((v) => v + 1);
    listeners.add(f);
    return () => {
      listeners.delete(f);
    };
  }, []);
  useEffect(() => {
    if (!on) {
      setState("off");
      return;
    }
    let alive = true;
    setState("loading");
    void load().then((s) => {
      if (!alive) return;
      setSplat(s);
      setState(s ? "ready" : "missing");
    });
    return () => {
      alive = false;
    };
  }, [on, n]);
  return { splat: on ? splat : null, state };
}

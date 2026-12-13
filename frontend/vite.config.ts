import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { prescanPlugin } from './prescan-plugin';

// 저장소 맨 위(개발 기록 화면이 그림을 /@fs로 읽는다, ADR 0026)
const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');

// 영상·프레임을 받을 서버. 맥 개발은 이 맥의 8090, ./init.sh edge는 엣지(MIC-711D)의 8090
const media = process.env.WELD_MEDIA_URL || 'http://localhost:8090';
// 연구자 대시보드(/admin)가 읽는 연구실 서버(lab/, ADR 0014)
const labApi = process.env.WELD_LAB_URL || 'http://localhost:8091';
// ./init.sh edge: 브로커가 다른 장비(엣지)에 있다. 브라우저가 거기에 직접 붙지 않고 이 개발 서버를 거치게 한다(/mqtt → 엣지 9001).
// 브라우저는 이 맥하고만 통신하면 된다: macOS가 그 브라우저의 "로컬 네트워크" 접근을 막아 둔 경우에도, 포트를 하나만 열 수 있는 경우에도 붙는다.
const remoteBroker = /^wss?:\/\//.test(process.env.VITE_BROKER_URL ?? '') ? process.env.VITE_BROKER_URL! : null;

export default defineConfig(({ command }) => ({
  // 사전 스캔 만들기(연구자 대시보드 › 사전 스캔): 개발 서버가 ./x prescan을 돌린다(ADR 0042)
  plugins: [react(), prescanPlugin(repoRoot)],
  define: {
    __REPO_ROOT__: JSON.stringify(repoRoot),
    ...(command === 'serve' && remoteBroker ? { 'import.meta.env.VITE_BROKER_URL': JSON.stringify('/mqtt') } : {}),
  },
  server: {
    // digital-twin/fixtures, digital-twin/site-config, contracts/를 직접 읽는다
    fs: { allow: ['..'] },
    // 영상·멈춘 프레임은 서버(server/, 또는 Node Mock 서버 tools/mock-server.mjs. 둘 다 8090)가 준다
    proxy: {
      '/stream': media,
      '/frames': media,
      '/lab-api': labApi,
      ...(remoteBroker ? { '/mqtt': { target: remoteBroker, ws: true, changeOrigin: true, rewrite: () => '/' } } : {}),
    },
  },
  test: {
    include: ['src/**/*.test.ts'],
    environment: 'node',
  },
}));

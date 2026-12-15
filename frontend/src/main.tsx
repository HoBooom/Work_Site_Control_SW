import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import "./index.css";

const Lab = lazy(() => import("./lab/Lab"));
const RobotLab = lazy(() => import("./lab/RobotLab"));
const Admin = lazy(() => import("./admin/Admin")); // 연구자 대시보드(ADR 0014). 관제 화면과 따로 불러온다
const Live = lazy(() => import("./live/LivePage")); // 실시간 인식 화면(ADR 0018). 실제 카메라가 본 세계
const Field = lazy(() => import("./field/FieldPage")); // 현장 대시보드(ADR 0026). 태블릿, 실물 인식 위의 작업 흐름
const Scan = lazy(() => import("./field/ScanPage")); // 현장 대시보드 › 주위 인지(사전 준비, ADR 0046)
const Settings = lazy(() => import("./field/SettingsPage")); // 현장 대시보드 › 설정(사진 같은 3D 지도, ADR 0050)
const path = window.location.pathname.replace(/\/$/, "");
const LabPage =
  path === "/lab"
    ? Lab
    : path === "/lab/robot"
      ? RobotLab
      : path === "/admin"
        ? Admin
        : path === "/live"
          ? Live
          : path === "/field"
            ? Field
            : path === "/scan"
              ? Scan
              : path === "/settings"
                ? Settings
                : null;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {LabPage ? (
      <Suspense fallback={null}>
        <LabPage />
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
);

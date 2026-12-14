import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import "./index.css";

const Lab = lazy(() => import("./lab/Lab"));
const RobotLab = lazy(() => import("./lab/RobotLab"));
const Admin = lazy(() => import("./admin/Admin")); // 연구자 대시보드(ADR 0014). 관제 화면과 따로 불러온다
const Live = lazy(() => import("./live/LivePage")); // 실시간 인식 화면(ADR 0018). 실제 카메라가 본 세계
const Field = lazy(() => import("./field/FieldPage")); // 현장 대시보드(ADR 0026). 태블릿, 실물 인식 위의 작업 흐름
const Corner = lazy(() => import("./corner/CornerPage")); // 현장 대시보드 › 코너 용접(ADR 0044)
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
            : path === "/corner"
              ? Corner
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

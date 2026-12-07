/* 생성 파일. 직접 고치지 않는다. contracts/schemas를 고친 뒤 `npm run gen:types`. */
/* eslint-disable */

/**
 * innoworks/{site}/{cell}/alarm. 서버→웹, QoS 1. 같은 alarm_id로 active=false가 오면 해제.
 */
export interface Alarm {
  v: 1;
  ts: number;
  alarm_id: string;
  severity: 'info' | 'warning' | 'critical';
  /**
   * 예: CMD_REJECTED, HEARTBEAT_LOST, SCENE_CHANGED
   */
  code: string;
  message: string;
  active: boolean;
  /**
   * 이 알람을 낸 명령(CMD_REJECTED일 때)
   */
  cmd_id?: string;
}

/**
 * innoworks/{site}/{cell}/arm/decision. 서버→젯슨 팔, QoS 1, retained 금지. 사람이 경로를 승인(true)하거나 거부(false)했다. 승인이면 path_px(사람이 고쳤으면 고친 경로)를 따라 용접을 시작한다. 거부면 움직이지 않고 새 경로를 찾는다.
 */
export interface ArmDecision {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 팔이 만든 경로 id. 같은 경로를 다시 보낼 때는 같은 id
   */
  plan_id: string;
  task_id: string;
  approve: boolean;
  /**
   * 승인한 경로(원본 픽셀). 사람이 고쳤으면 plan의 경로와 다르다. 일시정지 뒤 다시 승인하면 남은 경로
   *
   * @minItems 2
   */
  path_px?: [[number, number], [number, number], ...[number, number][]];
  /**
   * 사람이 경로를 고쳤다
   */
  edited?: boolean;
  operator?: string;
}

/**
 * innoworks/{site}/{cell}/arm/plan. 젯슨 팔→서버, QoS 1, retained 금지. 팔이 찾은 용접 경로. 결정(arm/decision)을 받을 때까지 팔은 움직이지 않고 2초마다 같은 plan_id로 다시 보낸다.
 */
export interface ArmPlan {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 팔이 만든 경로 id. 같은 경로를 다시 보낼 때는 같은 id
   */
  plan_id: string;
  /**
   * 원본 프레임 픽셀 [x, y] 점 배열, 시작 → 끝
   *
   * @minItems 2
   */
  path_px: [[number, number], [number, number], ...[number, number][]];
  /**
   * 원본 프레임 [너비, 높이] 픽셀
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size: [number, number];
  confidence?: number;
  /**
   * 시작점(파란 점) 픽셀. 못 찾았으면 뺀다
   *
   * @minItems 2
   * @maxItems 2
   */
  start_px?: [number, number];
  /**
   * 끝점(빨간 점) 픽셀. 못 찾았으면 뺀다
   *
   * @minItems 2
   * @maxItems 2
   */
  end_px?: [number, number];
  /**
   * 이 경로를 낸 모델(정책)의 버전. 서버가 작업 기록에 남긴다(ADR 0013). 모르면 뺀다
   */
  model_version?: string;
}

/**
 * innoworks/{site}/{cell}/arm/result. 서버→젯슨 팔, QoS 1, retained 금지. 사람이 끝난 용접을 확인했다. ok 합격, fail 불합격(관리자가 현장에서 확인한다. 팔은 다시 하지 않는다). 기록용.
 */
export interface ArmResult {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  task_id: string;
  /**
   * 팔이 만든 경로 id. 같은 경로를 다시 보낼 때는 같은 id
   */
  plan_id?: string;
  result: 'ok' | 'fail';
  operator?: string;
}

/**
 * innoworks/{site}/{cell}/arm/status. 젯슨 팔→서버, QoS 0, retained 금지. 0.5초마다와 단계가 바뀔 때. 5초 넘게 없으면 서버는 팔이 꺼진 것으로 본다(실행 중이면 일시정지).
 */
export interface ArmStatus {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * searching 경로를 찾는 중, waiting 경로를 보내고 결정을 기다림, running 승인받아 용접 중, done 끝, failed 실패(message에 까닭), stopped 서버의 정지 명령으로 멈춤
   */
  phase: 'searching' | 'waiting' | 'running' | 'done' | 'failed' | 'stopped';
  /**
   * 팔이 만든 경로 id. 같은 경로를 다시 보낼 때는 같은 id
   */
  plan_id?: string;
  /**
   * running·done·failed·stopped면 결정에서 받은 task_id
   */
  task_id?: string;
  /**
   * 지금 실행 경로 기준 진행률. 모르면 뺀다(서버가 시간으로 추정)
   */
  progress?: number;
  /**
   * 팔 쪽 세부 단계(예: observe, calibrating, travel, arrived). 표시·기록용
   */
  step?: string;
  /**
   * 관절 이름 → 각도(deg). 예: so101_1~so101_5
   */
  joints_deg?: {
    [k: string]: number;
  };
  message?: string;
}

/**
 * innoworks/{site}/{cell}/arm/stop. 서버→젯슨 팔, QoS 1, retained 금지. 지금 동작을 바로 멈춘다(긴급정지·일시정지). 멈춘 뒤 arm/status phase=stopped.
 */
export interface ArmStop {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * estop 긴급정지, pause 일시정지(운영자 화면 끊김·장면 변화 등)
   */
  reason: 'estop' | 'pause';
  task_id?: string;
  message?: string;
}

/**
 * 지금 제안 경로로 용접 시작. proposed에서만 받는다. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/approve
 */
export interface CmdApprove {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 명령 대상 작업(서버가 발급한 task_id)
   */
  task_id: string;
}

/**
 * 완료한 용접의 결과 확인. completed에서만 받는다. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/confirm
 */
export interface CmdConfirm {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 명령 대상 작업(서버가 발급한 task_id)
   */
  task_id: string;
  /**
   * ok 합격, fail 불합격(같은 자리를 다시 제안하지 않는다. 관리자의 현장 확인 대기로 쌓인다)
   */
  result: 'ok' | 'fail';
}

/**
 * 사용자가 멈춘 프레임 위에 그린 경로. 손을 뗄 때 한 번만 보낸다. 서버가 용접선으로 수렴시켜 task/snap으로 답한다. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/drag
 */
export interface CmdDrag {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 명령 대상 작업(서버가 발급한 task_id)
   */
  task_id: string;
  /**
   * 그린 프레임(edit_start 뒤 서버가 알린 값)
   */
  frame_id: string;
  /**
   * 원본 프레임 픽셀 [x, y] 점 배열, 시작 → 끝
   *
   * @minItems 2
   */
  path_px: [[number, number], [number, number], ...[number, number][]];
}

/**
 * 수정 취소. editing에서만 받는다. 그린 선을 버리고 수정 전 제안으로 돌아가 proposed(영상은 다시 실시간). 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/edit_cancel
 */
export interface CmdEditCancel {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 명령 대상 작업(서버가 발급한 task_id)
   */
  task_id: string;
}

/**
 * 수정 시작. proposed에서만 받는다. 서버가 지금 프레임을 멈추고 frame_id를 task/proposal로 알린다. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/edit_start
 */
export interface CmdEditStart {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 명령 대상 작업(서버가 발급한 task_id)
   */
  task_id: string;
}

/**
 * 긴급정지. 아무 상태에서나 받는다. 셀 토픽이면 그 로봇만, 사이트 토픽이면 모든 로봇. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/estop 또는 innoworks/{site}/cmd/estop
 */
export interface CmdEstop {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 사람이 적은 이유(선택)
   */
  reason?: string;
}

/**
 * 제안 경로를 거부한다. proposed·editing에서만 받는다. 작업을 닫고 idle로(새 제안을 기다린다). 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/reject
 */
export interface CmdReject {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
  /**
   * 명령 대상 작업(서버가 발급한 task_id)
   */
  task_id: string;
  reason?: string;
}

/**
 * 긴급정지·일시정지에서 재개. 하던 작업이 있으면 승인 대기로, 없으면 대기로. 셀 토픽이면 그 로봇만, 사이트 토픽이면 모든 로봇. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/resume 또는 innoworks/{site}/cmd/resume
 */
export interface CmdResume {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 웹이 만든 명령 id(uuid). 거부 알람이 이 값을 돌려준다
   */
  cmd_id: string;
  /**
   * 운영자 id(로그인 전에는 브라우저마다 만든 값)
   */
  operator: string;
}

/**
 * innoworks/{site}/env/{source}. 센서·현장 기기→서버, QoS 0, retained. 날씨·현장 상황·그 밖의 센서 값(ADR 0013). {source}는 보내는 곳 이름(소문자 kebab-case, 예: weather, site-sensor). 값의 종류는 정해 두지 않는다. 서버는 작업 기록(에피소드)에 남기기만 하고 웹은 구독하지 않는다.
 */
export interface EnvReading {
  v: 1;
  /**
   * 잰 시각, epoch ms
   */
  ts: number;
  /**
   * 이 로봇에만 해당하는 값이면 그 로봇 id. 없으면 사이트 전체
   */
  cell?: string;
  /**
   * 이름 → 값. 이름은 소문자 snake_case이고 단위를 이름에 적는다(temp_c, wind_mps, illuminance_lux)
   */
  values: {
    [k: string]: number | string | boolean;
  };
}

/**
 * 연구실 서버(lab/)의 작업 목록 한 줄(GET /api/episodes의 rows, ADR 0014). episode.json에서 목록·거르기에 쓰는 값만 뽑은 것이다. MQTT 메시지가 아니다.
 */
export interface EpisodeRow {
  episode_id: string;
  /**
   * 날짜 폴더
   */
  day: string;
  /**
   * episodes 폴더 기준 경로({날짜}/{폴더}). 상세·파일 주소에 쓴다
   */
  dir: string;
  site: string;
  cell: string;
  task_id: string;
  surface?: string;
  created_ts: number;
  ended_ts?: number;
  outcome: 'open' | 'ok' | 'fail' | 'rejected';
  model_version?: string;
  /**
   * AI 원래 제안의 신뢰도
   */
  confidence: number;
  /**
   * 사람이 고친 경로로 승인했거나, 승인 전이면 수렴에 성공한 수정이 있다
   */
  edited: boolean;
  /**
   * 사람이 그린 횟수(실패 포함)
   */
  edits: number;
  /**
   * 실행 도중 멈춘 까닭
   */
  stops: string[];
  /**
   * 실행 중 남긴 프레임 수
   */
  run_frames: number;
  /**
   * fail일 때 관리자의 현장 확인
   */
  check_state?: 'pending' | 'done';
  /**
   * 원인 분류: vision 인식(선 위치가 틀림), tracking 로봇이 경로를 못 따라감, calibration 보정 오차, disturbance 외란(연기·아크·조명), workpiece 작업물, other 그 밖
   */
  cause?: 'vision' | 'tracking' | 'calibration' | 'disturbance' | 'workpiece' | 'other';
  /**
   * 확인(없으면 승인)한 작업자
   */
  operator?: string;
}

/**
 * @minItems 2
 */
export type Path = [[number, number], [number, number], ...[number, number][]];
/**
 * 면 좌표 mm
 *
 * @minItems 2
 */
export type Path1 = [[number, number], [number, number], ...[number, number][]];
/**
 * 사람이 그린 선(원본 프레임 픽셀)
 *
 * @minItems 2
 */
export type Path2 = [[number, number], [number, number], ...[number, number][]];
/**
 * 수렴한 경로. 실패면 가장 가까이 붙인 것
 *
 * @minItems 2
 */
export type Path3 = [[number, number], [number, number], ...[number, number][]];

/**
 * 작업 하나의 기록 묶음 요약(episode.json, ADR 0013). MQTT 메시지가 아니라 파일이다: 서버가 data/episodes/{날짜}/{task_id}_{created_ts}/ 에 쓰고, 연구실(Spark)의 대시보드·분석·학습이 읽는다. 같은 폴더에 events.jsonl(사건), trace.jsonl(실행 중 진행률·관절), env.jsonl(작업 중 환경 값), frames/(영상)이 있다.
 */
export interface Episode {
  v: 1;
  /**
   * {site}_{task_id}_{created_ts}. 폴더 이름은 {task_id}_{created_ts}
   */
  episode_id: string;
  site: string;
  /**
   * 로봇 id
   */
  cell: string;
  task_id: string;
  /**
   * 경로가 놓인 면(이동 로봇)
   */
  surface?: string;
  /**
   * 제안한 시각, epoch ms
   */
  created_ts: number;
  /**
   * 닫은 시각. open이면 없다
   */
  ended_ts?: number;
  /**
   * open 아직 닫지 않음(또는 서버가 도중에 꺼짐), ok 합격, fail 불합격, rejected 승인 전에 거부
   */
  outcome: 'open' | 'ok' | 'fail' | 'rejected';
  /**
   * 제안을 낸 모델(정책) 버전
   */
  model_version?: string;
  /**
   * 원본 프레임 [너비, 높이] 픽셀
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size: [number, number];
  /**
   * AI의 원래 제안(사람이 고치기 전)
   */
  proposal: {
    path_px: Path;
    path: Path1;
    confidence: number;
    /**
     * 제안에 쓴 프레임 파일(이 폴더 기준)
     */
    frame?: string;
  };
  /**
   * 사람이 그린 선과 수렴 결과, 시간순(실패한 것도 남긴다)
   */
  edits: {
    ts: number;
    /**
     * 수렴 성공
     */
    ok: boolean;
    drawn_px: Path2;
    path_px?: Path3;
    /**
     * 수렴 점수 0~1
     */
    score: number;
    /**
     * 그릴 때 멈춘 프레임 파일
     */
    frame?: string;
  }[];
  /**
   * 승인해서 로봇에 넘긴 경로
   */
  final?: {
    ts: number;
    path_px: Path;
    path: Path;
    confidence: number;
    /**
     * 사람이 고친 경로인가
     */
    edited: boolean;
    operator?: string;
  };
  /**
   * 실행 기록 요약. 자세한 것은 trace.jsonl
   */
  run?: {
    started_ts: number;
    /**
     * 로봇이 끝났다고 알린 시각
     */
    ended_ts?: number;
    /**
     * frames/run-*.jpg 수
     */
    frames: number;
    /**
     * 도중에 멈춘 까닭(ESTOP, HEARTBEAT_LOST, ROBOT_FAULT …), 시간순
     */
    stops: string[];
  };
  /**
   * 작업자의 확인
   */
  confirm?: {
    ts: number;
    result: 'ok' | 'fail';
    operator?: string;
  };
  /**
   * 승인 전 거부
   */
  reject?: {
    ts: number;
    reason?: string;
    operator?: string;
  };
  /**
   * fail일 때 관리자의 현장 확인
   */
  check?: {
    state: 'pending' | 'done';
    /**
     * 확인을 적은 시각
     */
    ts?: number;
    /**
     * 확인한 사람
     */
    by?: string;
    /**
     * 원인 분류: vision 인식(선 위치가 틀림), tracking 로봇이 경로를 못 따라감, calibration 보정 오차, disturbance 외란(연기·아크·조명), workpiece 작업물, other 그 밖
     */
    cause?: 'vision' | 'tracking' | 'calibration' | 'disturbance' | 'workpiece' | 'other';
    note?: string;
  };
  /**
   * 환경 값(env 토픽). 작업 중 값은 env.jsonl
   */
  env: {
    start: EnvSnapshot;
    end?: EnvSnapshot;
  };
}
/**
 * source → 그때 마지막으로 받은 값
 */
export interface EnvSnapshot {
  [k: string]: {
    ts: number;
    values: {};
  };
}

/**
 * innoworks/operator/{client_id}/heartbeat. 웹→서버, QoS 0, 1초마다. 3초 넘게 없으면 서버가 실행 중 로봇을 일시정지한다.
 */
export interface Heartbeat {
  v: 1;
  ts: number;
  /**
   * 보고 있는 사이트
   */
  site: string;
  operator: string;
}

/**
 * innoworks/{site}/{cell}/robot/state. 서버→웹, 10~20Hz, QoS 0. {cell}은 작업 단위 = 로봇 id(ADR 0003). 관절 이름은 로봇 URDF의 joint 이름과 같다. 이동 로봇은 base·contacts를 함께 보낸다. 고정 로봇은 보내지 않는다.
 */
export interface RobotState {
  /**
   * 스키마 버전
   */
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 관절 이름 → 각도(deg)
   */
  joints: {
    [k: string]: number;
  };
  base?: RobotBase;
  contacts?: FootContacts;
}
/**
 * 이동 로봇의 몸통 자세(URDF base_link). 사이트 좌표계(Z-up, m). 있으면 site-config의 셀·로봇 자세 대신 이것으로 놓는다
 */
export interface RobotBase {
  /**
   * 위치(m)
   *
   * @minItems 3
   * @maxItems 3
   */
  position_m: [number, number, number];
  /**
   * 단위 쿼터니언 [x, y, z, w]
   *
   * @minItems 4
   * @maxItems 4
   */
  orientation_xyzw: [number, number, number, number];
  /**
   * 발이 붙어 있는 site-config surfaces의 id. 바닥을 걷거나 면에 붙지 않았으면 null
   */
  surface: string | null;
}
/**
 * 발(URDF 링크 이름) → 자석이 켜져 면에 붙어 있으면 true
 */
export interface FootContacts {
  [k: string]: boolean;
}

export type KebabId = string;
/**
 * @minItems 3
 * @maxItems 3
 */
export type Vec3 = [number, number, number];
/**
 * 단위 쿼터니언 [x, y, z, w]
 *
 * @minItems 4
 * @maxItems 4
 */
export type QuatXyzw = [number, number, number, number];

/**
 * digital-twin/site-config/{site}.json. 웹이 읽는 사이트 설정. 좌표는 사이트 좌표계(USD와 같음: Z-up, m, 회전 deg). 셀의 위치·회전과 surfaces는 USD에서 생성한다.
 */
export interface SiteConfig {
  v: 1;
  site: KebabId;
  name: string;
  background: {
    /**
     * 배경 GLB 경로(public 기준). 에셋이 없으면 null
     */
    glb: string | null;
  };
  environment?: {
    hdri?: string | null;
    exposure?: number;
  };
  /**
   * 용접선이 놓이는 강판 면(내저판, 격벽, 외판 등). task/proposal의 surface가 가리킨다. USD에서 생성한다
   */
  surfaces?: Surface[];
  /**
   * 작업 단위 = 로봇 1대(ADR 0003). 셀 id는 토픽의 {cell}, site는 토픽의 {site}와 같다. 고정 로봇은 작업판(plate)을 갖고, 이동 로봇은 작업판 없이 surfaces 위에서 일한다(pose는 대기 위치)
   *
   * @minItems 1
   */
  cells: [
    {
      id: KebabId;
      name: string;
      pose: Pose;
      /**
       * 고정 로봇의 작업판. 이동 로봇은 없다
       */
      plate?: {
        /**
         * [가로 X, 세로 Y]
         *
         * @minItems 2
         * @maxItems 2
         */
        size_mm: [number, number];
        pose: Pose;
      };
      robot: {
        /**
         * URDF 경로(public 기준). 준비 전이면 null
         */
        urdf: string | null;
        pose: Pose;
      };
      camera?: {
        /**
         * MJPEG 주소
         */
        stream?: string | null;
      };
    },
    ...{
      id: KebabId;
      name: string;
      pose: Pose;
      /**
       * 고정 로봇의 작업판. 이동 로봇은 없다
       */
      plate?: {
        /**
         * [가로 X, 세로 Y]
         *
         * @minItems 2
         * @maxItems 2
         */
        size_mm: [number, number];
        pose: Pose;
      };
      robot: {
        /**
         * URDF 경로(public 기준). 준비 전이면 null
         */
        urdf: string | null;
        pose: Pose;
      };
      camera?: {
        /**
         * MJPEG 주소
         */
        stream?: string | null;
      };
    }[]
  ];
  /**
   * @minItems 1
   */
  presets: [
    {
      id: KebabId;
      name: string;
      eye_m: Vec3;
      target_m: Vec3;
    },
    ...{
      id: KebabId;
      name: string;
      eye_m: Vec3;
      target_m: Vec3;
    }[]
  ];
}
export interface Surface {
  id: KebabId;
  name: string;
  /**
   * [면 X, 면 Y]
   *
   * @minItems 2
   * @maxItems 2
   */
  size_mm: [number, number];
  pose: SurfacePose;
}
/**
 * 면 좌표계의 사이트 기준 자세. 원점 = 면의 한 모서리, 면 위가 XY, +Z = 로봇이 붙는 쪽(용접하는 쪽) 법선
 */
export interface SurfacePose {
  position_m: Vec3;
  orientation_xyzw: QuatXyzw;
}
/**
 * 부모 좌표계 기준 자세. 셀은 사이트 기준, 작업판(원점 모서리, 윗면 높이)과 로봇 베이스는 셀 기준
 */
export interface Pose {
  position_m: Vec3;
  /**
   * Z축 회전(deg). position_m은 위치(m)
   */
  yaw_deg: number;
}

/**
 * innoworks/{site}/{cell}/status. 서버→웹, retained. offline은 브로커가 LWT로 대신 발행한다.
 */
export interface Status {
  v: 1;
  ts: number;
  state: 'online' | 'offline';
}

/**
 * innoworks/{site}/{cell}/task/progress. 서버→웹, QoS 0.
 */
export interface TaskProgress {
  v: 1;
  ts: number;
  task_id: string;
  /**
   * 경로 길이 기준 완료 비율
   */
  progress: number;
}

/**
 * innoworks/{site}/{cell}/task/proposal. 서버→웹, QoS 1, retained. AI가 제안한 용접 경로.
 */
export interface TaskProposal {
  v: 1;
  ts: number;
  task_id: string;
  /**
   * 경로가 놓인 site-config surfaces의 id. 이동 로봇은 꼭 적는다. 없으면 셀의 작업판(고정 로봇)
   */
  surface?: string;
  /**
   * 면 좌표(mm) 점 배열, 시작 → 끝. surface가 있으면 그 면, 없으면 셀의 작업판
   *
   * @minItems 2
   */
  path: [[number, number], [number, number], ...[number, number][]];
  confidence?: number;
  /**
   * 경로를 그린 카메라 프레임(/frames/{frame_id}). 패널이 영상 위에 path_px를 그린다
   */
  frame_id?: string;
  /**
   * 원본 프레임 [너비, 높이] 픽셀
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size?: [number, number];
  /**
   * 원본 프레임 픽셀 [x, y] 점 배열, 시작 → 끝
   *
   * @minItems 2
   */
  path_px?: [[number, number], [number, number], ...[number, number][]];
  /**
   * false면 카메라가 로봇 팔에 달려 함께 움직인다. 실행 중(running·paused·estopped) 영상 위에는 path_px를 그리지 않는다. 없으면 true
   */
  live_overlay?: boolean;
}

/**
 * innoworks/{site}/{cell}/task/snap. 서버→웹, QoS 1. 드래그 경로를 용접선으로 수렴시킨 결과.
 */
export interface TaskSnap {
  v: 1;
  ts: number;
  task_id: string;
  /**
   * false면 수렴 실패. path는 사용자가 그린 경로 그대로
   */
  ok: boolean;
  /**
   * 경로가 놓인 site-config surfaces의 id. 이동 로봇은 꼭 적는다. 없으면 셀의 작업판(고정 로봇)
   */
  surface?: string;
  /**
   * 면 좌표(mm) 점 배열, 시작 → 끝. surface가 있으면 그 면, 없으면 셀의 작업판
   *
   * @minItems 2
   */
  path: [[number, number], [number, number], ...[number, number][]];
  /**
   * 경로를 그린 카메라 프레임(/frames/{frame_id}). 패널이 영상 위에 path_px를 그린다
   */
  frame_id?: string;
  /**
   * 원본 프레임 [너비, 높이] 픽셀
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size?: [number, number];
  /**
   * 원본 프레임 픽셀 [x, y] 점 배열, 시작 → 끝
   *
   * @minItems 2
   */
  path_px?: [[number, number], [number, number], ...[number, number][]];
}

/**
 * innoworks/{site}/{cell}/task/state. 서버→웹, QoS 1, retained. 상태 이름은 초안이며 서버 상태 머신 문서에서 확정한다.
 */
export interface TaskState {
  v: 1;
  ts: number;
  /**
   * idle 대기, proposed 승인 대기, editing 수정 중, running 실행 중, completed 확인 대기, paused 일시정지, estopped 긴급정지
   */
  state: 'idle' | 'proposed' | 'editing' | 'running' | 'completed' | 'paused' | 'estopped';
  /**
   * 서버가 발급. idle이면 null
   */
  task_id: string | null;
}

/**
 * innoworks/{site}/{cell}/vision/metrics. 서버→웹, QoS 0, 1초마다.
 */
export interface VisionMetrics {
  v: 1;
  ts: number;
  /**
   * 추론 지연(ms)
   */
  latency_ms: number;
  /**
   * 지금 제안 경로의 신뢰도
   */
  confidence: number;
  /**
   * 외란(조명·연기·장면 변화) 강도
   */
  disturbance: number;
}

export const TOPIC_PREFIX = 'innoworks';

/** 셀 토픽 접미사 → payload 타입 */
export interface CellTopicPayloads {
  'robot/state': RobotState;
  'task/state': TaskState;
  'task/proposal': TaskProposal;
  'task/snap': TaskSnap;
  'task/progress': TaskProgress;
  'alarm': Alarm;
  'status': Status;
  'vision/metrics': VisionMetrics;
}

export type CellTopicSuffix = keyof CellTopicPayloads;

export const CELL_TOPIC_SUFFIXES: readonly CellTopicSuffix[] = ['robot/state', 'task/state', 'task/proposal', 'task/snap', 'task/progress', 'alarm', 'status', 'vision/metrics'];

/** 명령 토픽 접미사(cmd/…) → payload 타입. 웹→서버 */
export interface CommandPayloads {
  'cmd/edit_start': CmdEditStart;
  'cmd/edit_cancel': CmdEditCancel;
  'cmd/drag': CmdDrag;
  'cmd/approve': CmdApprove;
  'cmd/reject': CmdReject;
  'cmd/confirm': CmdConfirm;
  'cmd/estop': CmdEstop;
  'cmd/resume': CmdResume;
}

export type CommandSuffix = keyof CommandPayloads;

export const COMMAND_SUFFIXES: readonly CommandSuffix[] = ['cmd/edit_start', 'cmd/edit_cancel', 'cmd/drag', 'cmd/approve', 'cmd/reject', 'cmd/confirm', 'cmd/estop', 'cmd/resume'];
/** 사이트 토픽({prefix}/{site}/{suffix})으로도 보낼 수 있는 명령(모든 로봇 대상) */
export const SITE_COMMAND_SUFFIXES: readonly CommandSuffix[] = ['cmd/estop', 'cmd/resume'];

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

export type AnalysisDay = string;
export type AnalysisCount = number;
/**
 * 합격률의 95% Wilson 구간 [아래, 위]. 판정이 없으면 null
 *
 * @minItems 2
 * @maxItems 2
 */
export type AnalysisCi = [number, number] | null;
/**
 * 0~1. 분모가 0이면 null
 */
export type AnalysisRatio = number | null;
/**
 * episode.check.cause의 값, 그리고 unchecked(원인이 아직 적히지 않은 불합격)
 */
export type AnalysisCause =
  'vision' | 'tracking' | 'calibration' | 'disturbance' | 'workpiece' | 'other' | 'unchecked';

/**
 * 연구실 서버(lab/)의 일일 분석 응답(GET /lab-api/analysis, lab/analyze.py의 JSON, ADR 0016). 숫자는 모두 코드가 센다. text는 그 숫자를 옮긴 문장일 뿐 새 숫자를 만들지 않는다. 합격률의 분모는 판정이 난 것(합격+불합격)만이다. 비율은 0~1. MQTT 메시지가 아니다.
 */
export interface DailyAnalysis {
  v: 1;
  /**
   * 만든 시각, epoch ms
   */
  generated_ts: number;
  /**
   * 요청의 거르기(준 것만)
   */
  filters: {
    day_from?: AnalysisDay;
    day_to?: AnalysisDay;
    site?: string;
    cell?: string;
    model?: string;
  };
  /**
   * 날짜 축. 거르기에 날짜가 없으면 기록의 처음·마지막 날. 기록이 없으면 빈 객체
   */
  range: {
    from?: AnalysisDay;
    to?: AnalysisDay;
  };
  totals: {
    /**
     * 작업 수(거부·닫지 못함 포함)
     */
    n: number;
    ok: AnalysisCount;
    fail: AnalysisCount;
    /**
     * 합격 + 불합격
     */
    judged: number;
    /**
     * 0~1. 분모가 0이면 null
     */
    rate: number | null;
    ci: AnalysisCi;
    rejected: AnalysisCount;
    open: AnalysisCount;
    /**
     * 관리자 현장 확인을 기다리는 불합격
     */
    check_pending: number;
  };
  /**
   * 날짜마다 하나, range의 모든 날(기록이 없는 날은 n=0, rate=null)
   */
  series: {
    day: AnalysisDay;
    n: AnalysisCount;
    ok: AnalysisCount;
    fail: AnalysisCount;
    judged: AnalysisCount;
    rate: AnalysisRatio;
  }[];
  /**
   * 모델 버전마다. 버전이 적히지 않은 기록은 model '(없음)'
   */
  models: {
    model: string;
    /**
     * 그 버전이 쓰인 사이트
     */
    site: string[];
    n: AnalysisCount;
    ok: AnalysisCount;
    fail: AnalysisCount;
    judged: AnalysisCount;
    rate: AnalysisRatio;
    ci: AnalysisCi;
    first_day: AnalysisDay;
    last_day: AnalysisDay;
  }[];
  /**
   * 불합격을 관리자가 적은 원인으로 나눈 것. 많은 것부터
   */
  causes: {
    cause: AnalysisCause;
    n: AnalysisCount;
    /**
     * 0~1. 분모가 0이면 null
     */
    share: number | null;
  }[];
  /**
   * 요인(AI 신뢰도, 도중 정지, 사람이 고침, 처음 환경 값의 숫자·참거짓)마다 합격·불합격을 견준 것. 표시한 것부터, p가 작은 것부터. 판단 규칙은 lab/docs/README.md
   */
  factors: {
    /**
     * confidence, stops, edited, 또는 {env source}.{이름}
     */
    key: string;
    /**
     * 사람이 읽을 이름(모르는 환경 값은 이름 그대로)
     */
    label: string;
    unit?: string;
    /**
     * episode(기록 자체의 값) 또는 env source
     */
    source: string;
    /**
     * number 숫자, flag 참거짓
     */
    kind: 'number' | 'flag';
    n_ok: AnalysisCount;
    n_fail: AnalysisCount;
    /**
     * 합격 작업의 평균(flag는 참인 비율)
     */
    mean_ok: number | null;
    /**
     * 불합격 작업의 평균(flag는 참인 비율)
     */
    mean_fail: number | null;
    /**
     * 구간별 합격률. number는 사분위 경계, flag는 없음·있음
     */
    bins: {
      label: string;
      lo?: number;
      hi?: number;
      n: AnalysisCount;
      ok: AnalysisCount;
      fail: AnalysisCount;
      rate: AnalysisRatio;
      ci: AnalysisCi;
    }[];
    /**
     * 가장 뚜렷한 둘로 나누기(hi: cut 이상 또는 참, lo: 미만 또는 거짓). 양쪽 다 10건 이상인 자리가 없으면 null
     */
    split: null | {
      /**
       * number만. 이 값 이상이 hi
       */
      cut?: number;
      hi: AnalysisGroup;
      lo: AnalysisGroup;
      /**
       * 불합격률 hi - lo
       */
      diff: number;
      z: number;
      /**
       * 두 비율 z 검정의 양쪽 p
       */
      p: number;
      /**
       * 견준 자리 수(Bonferroni로 나눈다)
       */
      tests: number;
    };
    /**
     * p < 0.05/tests이고 |diff| ≥ 0.1
     */
    flag: boolean;
    /**
     * flag일 때 불합격이 많은 쪽: high(cut 이상·참) 또는 low
     */
    direction: 'high' | 'low' | null;
  }[];
  /**
   * 눈여겨볼 것. kind마다 쓰는 항목이 다르다
   */
  notable: {
    /**
     * drop_day 합격률이 앞 7일보다 가장 크게 떨어진 날, fail_streak 한 로봇의 연속 불합격(3건 이상), model_change 사이트의 마지막 두 모델 버전, pending_checks 확인 대기
     */
    kind: 'drop_day' | 'fail_streak' | 'model_change' | 'pending_checks';
    /**
     * drop_day 그날, fail_streak 마지막 불합격 날, pending_checks 가장 오래된 날
     */
    day?: string;
    site?: string;
    cell?: string;
    /**
     * model_change: [앞 버전, 새 버전]
     *
     * @minItems 2
     * @maxItems 2
     */
    models?: [string, string];
    /**
     * 0~1. 분모가 0이면 null
     */
    rate?: number | null;
    /**
     * 0~1. 분모가 0이면 null
     */
    baseline?: number | null;
    /**
     * baseline - rate
     */
    drop?: number;
    /**
     * 그날(새 버전)의 판정 수, pending_checks는 대기 건수
     */
    n?: number;
    baseline_n?: AnalysisCount;
    p?: number;
    /**
     * p < 0.05
     */
    significant?: boolean;
    length?: number;
    first_task?: string;
    last_task?: string;
    /**
     * fail_streak: 그 로봇의 마지막 판정까지 이어지는가
     */
    ongoing?: boolean;
  }[];
  /**
   * 위 숫자를 설명하는 한국어 문장
   *
   * @minItems 1
   */
  text: [string, ...string[]];
  /**
   * template 코드의 문장 틀, llm 로컬 모델이 다시 쓴 것(사실에 없는 숫자가 있으면 쓰지 않는다)
   */
  text_source: 'template' | 'llm';
}
/**
 * 요인으로 나눈 한쪽: 판정 수, 불합격 수, 불합격률
 */
export interface AnalysisGroup {
  n: AnalysisCount;
  fail: AnalysisCount;
  fail_rate: AnalysisRatio;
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
  /**
   * 이 프레임의 픽셀 → 셀 작업판(plate) mm 호모그래피(행 우선 3×3). 팔이 자기 자세와 깊이로 계산해 보낸다(ADR 0015). 없으면 서버가 Mock 보정을 늘려 쓴다
   *
   * @minItems 9
   * @maxItems 9
   */
  h_px_to_mm?: [number, number, number, number, number, number, number, number, number];
  /**
   * 선택. 이 경로를 낸 인식 한 번에 걸린 시간(ms). 서버가 vision/metrics의 추론 지연으로 쓴다
   */
  latency_ms?: number;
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
 * innoworks/{site}/{cell}/map. 팔(지도 만드는 쪽)→웹, QoS 0, retained. 손목 카메라로 훑으며 쌓는 실시간 3D 지도와 그 위에서 찾은 이음선(ADR 0015). 작업 중에도 계속 쌓아 지금 보이는 대로 갱신한다(phase tracking, age_s, camera: ADR 0017). 카메라 영상처럼 센서 자료라 작업 상태를 바꾸지 않는다. 좌표는 사이트 좌표계(Z-up), mm.
 */
export interface LiveMap {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 지도 id. 새로 훑기 시작하면 바뀐다(웹은 옛 지도를 지운다)
   */
  map_id: string;
  /**
   * scanning 훑는 중(점이 늘어난다), ready 다 훑었다, tracking 가까이 보기·따라가기 중에도 계속 쌓는 중(ADR 0017)
   */
  phase: 'scanning' | 'ready' | 'tracking';
  /**
   * 지금까지 합친 카메라 시점 수
   */
  views: number;
  /**
   * 이번 훑기에서 볼 시점 수. 모르면 뺀다
   */
  views_total?: number;
  /**
   * 점 간격(복셀 한 변, mm)
   */
  voxel_mm: number;
  /**
   * 점 수
   */
  count: number;
  /**
   * 점 좌표: Int16 리틀엔디언 [x, y, z] × count를 base64로. 사이트 좌표 mm
   */
  points: string;
  /**
   * 점 색: Uint8 [r, g, b] × count를 base64로. 없으면 웹이 높이로 칠한다
   */
  colors?: string;
  /**
   * 점마다 이음선일 가능성: Uint8(0~255) × count를 base64로. 없으면 뺀다
   */
  seam_score?: string;
  /**
   * 점마다 마지막으로 본 뒤 지난 시간: Uint8 초(0~255, 넘으면 255) × count를 base64로. 웹은 오래된 점을 옅게 칠한다(ADR 0017). 없으면 뺀다
   */
  age_s?: string;
  /**
   * 지도 위에서 찾은 이음선들
   */
  seams?: {
    id: string;
    /**
     * 지도에서 찾은 이음선 [x, y, z] mm, 시작 → 끝
     *
     * @minItems 2
     */
    points_mm: [[number, number, number], [number, number, number], ...[number, number, number][]];
    confidence?: number;
  }[];
  /**
   * 마지막으로 합친 시점의 손목 카메라 자세(사이트 좌표). 웹이 카메라 위치를 그리고 뒤따라 보기 시점을 만든다(ADR 0017). 카메라는 자기 -z를 보고 +y가 화면 위다
   */
  camera?: {
    /**
     * @minItems 3
     * @maxItems 3
     */
    position_mm: [number, number, number];
    /**
     * 단위 쿼터니언 [x, y, z, w]
     *
     * @minItems 4
     * @maxItems 4
     */
    orientation_xyzw: [number, number, number, number];
    /**
     * 세로 화각
     */
    fov_deg?: number;
  };
  /**
   * 깊이를 어디서 얻었나. 예: sim-render(가상 렌더러), stereo, mono-depth
   */
  depth_source?: string;
  /**
   * 이음선을 찾은 인식 모델 버전
   */
  model_version?: string;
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
      lamp?: CellLamp;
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
      lamp?: CellLamp;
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
 * 고정 로봇 셀의 상태 램프 기둥(셀 기준, USD 셀의 Lamp). 없으면 웹 기본 자리(공장 규모: 셀 기준 (2.2, 1.3, 0), 높이 1.7m). 작업대 위 작은 팔(weld-lab, ADR 0015)처럼 규모가 다르면 둔다
 */
export interface CellLamp {
  pose: Pose;
  /**
   * 기둥 높이(m). 램프 머리도 이 비율로 줄어든다
   */
  height_m: number;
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
  'map': LiveMap;
}

export type CellTopicSuffix = keyof CellTopicPayloads;

export const CELL_TOPIC_SUFFIXES: readonly CellTopicSuffix[] = ['robot/state', 'task/state', 'task/proposal', 'task/snap', 'task/progress', 'alarm', 'status', 'vision/metrics', 'map'];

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

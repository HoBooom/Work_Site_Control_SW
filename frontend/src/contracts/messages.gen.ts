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
    /**
     * 사람이 개입했거나 중단된 작업 수: 사람이 경로를 고침 · 거부 · 도중 정지 · 닫지 못함(목록의 '개입·중단' 탭과 같은 기준). 없으면 옛 서버
     */
    intervened?: number;
    /**
     * 0~1. 분모가 0이면 null
     */
    intervention_rate?: number | null;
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
    /**
     * 그날 사람이 개입했거나 중단된 작업 수(totals.intervened와 같은 기준)
     */
    intervened?: number;
    /**
     * 0~1. 분모가 0이면 null
     */
    intervention_rate?: number | null;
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
   * 위 숫자를 설명하는 한국어 개조식 줄. 맨 앞에 꼬리표 하나([문제]·[주의]·[좋음]·[정보]), 강조는 **…**(화면은 꼬리표를 색 표로, **…**를 굵게 그린다)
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
 * innoworks/{site}/{cell}/arm/decision. 서버→젯슨 팔, QoS 1, retained 금지. 사람이 경로를 승인(true)하거나 거부(false)했다. 승인이면 path_px(사람이 고쳤으면 고친 경로)를 따라 용접을 시작한다. 거부면 움직이지 않고 새 경로를 찾는다. trace가 있으면(지도로 낸 경로, ADR 0030) 팔은 선 찾기 경로 대신 그 관절 경로를 우리 서보 드라이버로 따라간다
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
  /**
   * 지도로 낸 이음선 경로(ADR 0030, world/weld의 것). 관절 순서는 shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll(모델 각, deg). 팔은 지금 자세 → 첫 점(10°씩) → 점마다 서서(dwell) → 끝나면 return_deg로 물러난다. 부하·정지 감시는 둘러보기와 같다
   */
  trace?: {
    /**
     * 경로 점마다 관절 각(점 간격 STEP_MM 둘레)
     *
     * @minItems 2
     * @maxItems 400
     */
    joints_path: [
      [number, number, number, number, number],
      [number, number, number, number, number],
      ...[number, number, number, number, number][]
    ];
    /**
     * 끝나거나 멈추면 물러날 자세(바라보기 자세)
     *
     * @minItems 5
     * @maxItems 5
     */
    return_deg: [number, number, number, number, number];
    /**
     * 점 하나에 머무는 시간(레이저 점 속도 = 점 간격 / step_ms)
     */
    step_ms?: number;
    /**
     * 첫 점·끝 점에서 머무는 시간(아크를 켜고 끄는 것처럼)
     */
    dwell_ms?: number;
    label?: string;
    /**
     * 있으면 첫 점 전에 둘러보기와 같은 길로 이 자세(코너 바라보기 자세)에 먼저 간다(ADR 0044). 그동안 phase running, step look
     *
     * @minItems 5
     * @maxItems 5
     */
    look_deg?: [number, number, number, number, number];
    /**
     * 있으면 끝난 뒤 return_deg에서 이 자세(쉬는 자세)로 돌아간다(ADR 0044)
     *
     * @minItems 5
     * @maxItems 5
     */
    rest_deg?: [number, number, number, number, number];
    /**
     * 코너 이름(기록용)
     */
    corner?: string;
    /**
     * 따라가는 동안 카메라 노출(100µs 단위)
     */
    exposure?: number;
    /**
     * 레이저 점 기준 픽셀
     */
    laser_px?: {
      [k: string]: unknown;
    };
    /**
     * 사진 보정 기준(가르친 사진)
     */
    vis?: {
      [k: string]: unknown;
    };
    /**
     * 레이저 줄기 꺾은선
     */
    beam_px?: {
      [k: string]: unknown;
    };
    /**
     * 실시간 보간(화면 벡터·비율)
     */
    live_interp?: {
      [k: string]: unknown;
    };
    smooth?: boolean;
    waypoint?: boolean;
    max_laser_miss?: number;
    rec_every?: number;
    /**
     * 가짜 아크광 세기(weak·medium·strong)
     */
    arc?: string | null;
    glide_lead?: number | null;
    /**
     * 점마다 머무는 초
     */
    dwell_s?: unknown[] | null;
    /**
     * 점마다 내려 짚기
     */
    descend?: unknown[] | null;
    /**
     * 점마다 미끄러지는 초(이음선 구간)
     */
    glide?: unknown[] | null;
  };
}

/**
 * innoworks/{site}/{cell}/arm/depth. 가상 팔만(sim/bridge.py)→실물 인식 Mock, QoS 0, retained 금지. arm/frame을 낼 때마다 같은 장면의 렌더러 깊이와 진짜 카메라 자세(ADR 0028). 실물에는 없다(실물은 깊이 모델과 관절 각·둘러보기 시작 자세로 낸다)
 */
export interface ArmDepth {
  v: 1;
  /**
   * 짝이 되는 arm/frame을 낸 시각, epoch ms
   */
  ts: number;
  /**
   * [너비, 높이] 픽셀
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size: [number, number];
  /**
   * 렌더러 깊이(카메라 z축 거리, mm, 16비트 PNG)를 base64로. arm/view.depth_png와 같다
   */
  depth_png: string;
  camera: {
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
    fov_deg: number;
  };
}

/**
 * 팔의 지금 관절 각(ADR 0041). 브리지가 서보를 읽을 때마다 초당 10번까지 낸다. 화면의 팔 모델이 이 값으로 움직인다. QoS 0, retained 아님. 상태(arm/status)와 달리 단계가 없고 가볍다
 */
export interface ArmJoints {
  v: 1;
  /**
   * 서보를 읽은 시각(epoch ms)
   */
  ts: number;
  /**
   * 모델 관절 각(도): shoulder_pan · shoulder_lift · elbow_flex · wrist_flex · wrist_roll
   */
  joints_deg: {
    shoulder_pan: number;
    shoulder_lift: number;
    elbow_flex: number;
    wrist_flex: number;
    wrist_roll: number;
  };
  /**
   * servo 실물 서보를 읽은 값 · replay 녹화를 다시 흘린 것 · sim 가상 팔
   */
  source?: 'servo' | 'replay' | 'sim';
}

/**
 * innoworks/{site}/{cell}/arm/look. 서버→팔, QoS 1, retained 금지. 둘러보기 뒤 대상(연결핀)을 바라보는 자세로 간다(ADR 0029). 팔은 둘러보기와 같은 길(둘러보기 자세로 서서 → 밑동을 돌리고 → 그 자세)로 10°씩 움직이며 부하를 본다. 움직이는 동안 arm/status phase=scanning, step=look. 닿으면 searching으로 돌아와 그 자리에 선다(joints_deg = 모델 관절 이름)
 */
export interface ArmLook {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 이 자세를 낸 둘러보기 id(world/look.map_id)
   */
  scan_id: string;
  /**
   * 모델 관절 이름 → 각(deg). arm/view.joints_deg와 같은 보정한 모델 각(tools/arm-bridge/joint_calib.json)
   */
  joints_deg: {
    shoulder_pan: number;
    shoulder_lift: number;
    elbow_flex: number;
    wrist_flex: number;
    wrist_roll: number;
  };
  label?: string;
  message?: string;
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
 * innoworks/{site}/{cell}/arm/scan. 서버→팔, QoS 1, retained 금지. 작업 전에 팔을 여러 방향으로 돌려 주위를 찍는다(ADR 0019). 팔은 둘러보는 동안 arm/status phase=scanning, 시점마다 arm/view, 끝나면 시작 자세로 돌아와 searching. 그 뒤 지도가 대상을 찾으면 서버가 arm/look으로 대상을 바라보는 자세를 보낸다(ADR 0029)
 */
export interface ArmScan {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 서버가 만든 둘러보기 id. arm/view와 world.map_id에 그대로 실린다
   */
  scan_id: string;
  /**
   * frame_top = around + 프레임 상단 줄 19곳(막대 끝단·프레임 과제, ADR 0035), upper·upper_quick·frame = 위를 올려다보는 줄(2026-12-11 실험, 카메라가 프레임보다 높아 천장을 본다), sparse = 예전 19곳. around 기본(밑동 ±90°, 세 줄 57곳), chase = around + 높은 줄 10곳(뒤 위에서 보는 화면용, ADR 0024), refind = 가까운·가운데 줄을 20°마다 20곳(대상이 사라져 스스로 다시 둘러볼 때, ADR 0031), quick 시험용(가운데 줄 3곳)
   */
  preset?:
    | 'around'
    | 'chase'
    | 'refind'
    | 'quick'
    | 'frame_top'
    | 'upper'
    | 'upper_quick'
    | 'frame'
    | 'sparse';
  message?: string;
  /**
   * 바깥 줄(far)과 높은 줄(high)에서 밑동을 돌릴 범위 [작은 각, 큰 각](deg). 한쪽에 가까운 물체(의자 등)가 있어 레이저 근접 감시가 멈출 때 그쪽을 뺀다. 없으면 전부(−90~+90). near·mid 줄은 그대로 돈다
   *
   * @minItems 2
   * @maxItems 2
   */
  outer_pan_deg?: [number, number];
  /**
   * 누가 시켰나: operator = 사람(cmd/scan), target_lost = 대상이 화각에서 사라져 서버가 스스로(world/target lost, ADR 0031). 없으면 operator
   */
  reason?: 'operator' | 'target_lost';
  /**
   * 시점마다 서서 찍나(stop, 기본), 한 줄을 서지 않고 지나며 찍나(sweep, ADR 0032). sweep이면 줄의 처음·끝만 서고 사이 시점은 움직이는 중에 찍는다(arm/view.motion·joint_rate_deg_s)
   */
  motion?: 'stop' | 'sweep';
  /**
   * sweep일 때 밑동이 도는 빠르기(deg/s). 없으면 팔이 정한 값(15)
   */
  sweep_deg_s?: number;
  /**
   * true면 브리지가 둘러보기 내내 카메라 영상 모두와 서보에서 읽은 관절 각 모두를 받은 시각과 함께 MIC data/robot/scan-videos/<scan_id>/에 남긴다(ADR 0035). 월드 모델을 같은 둘러보기로 되풀이해 다시 만드는 데 쓴다. 없으면 false
   */
  record?: boolean;
}

/**
 * innoworks/{site}/{cell}/arm/status. 젯슨 팔→서버, QoS 0, retained 금지. 0.5초마다와 단계가 바뀔 때. 5초 넘게 없으면 서버는 팔이 꺼진 것으로 본다(실행 중이면 일시정지).
 */
export interface ArmStatus {
  /**
   * 우리 서보 드라이버 연결(브리지 --warm-servo). ready면 누르는 즉시 움직인다. connecting은 서보 보드 리셋 중(가끔 1~2분)
   */
  servo?: 'none' | 'connecting' | 'ready' | 'error';
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * searching 경로를 찾는 중, waiting 경로를 보내고 결정을 기다림, running 승인받아 용접 중, done 끝, failed 실패(message에 까닭), stopped 서버의 정지 명령으로 멈춤, scanning 작업 전 둘러보기 중(ADR 0019, progress에 진행률)
   */
  phase: 'searching' | 'waiting' | 'running' | 'done' | 'failed' | 'stopped' | 'scanning';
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
   * 팔 쪽 세부 단계(예: observe, calibrating, travel, arrived). 둘러보기 중에는 '<줄> n/N', 대상 바라보기 자세로 가는 동안은 look(ADR 0029). 표시·기록용
   */
  step?: string;
  /**
   * 관절 이름 → 각도(deg). 실물 브리지는 용접 중 so101_1~so101_5(서보 눈금을 편 값), 둘러보기·바라보기 자세로 선 뒤에는 모델 관절 이름(shoulder_pan…, 보정한 모델 각). 가상 팔은 늘 모델 관절 이름
   */
  joints_deg?: {
    [k: string]: number;
  };
  message?: string;
  /**
   * 레이저 상태: on 켬(용접 실행 중·그 밖), off 끔(둘러보기 중: 인식 모델이 붉은 점을 보지 않게), always_on 스위치가 없어 늘 켜져 있다(상시 전원: 둘러보기 영상에서 점을 지워 쓴다) none: 레이저가 달려 있지 않다(막대 끝단, ADR 0034)
   */
  laser?: 'on' | 'off' | 'always_on' | 'none';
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
 * innoworks/{site}/{cell}/arm/view. 팔→지도 만드는 쪽(Spark reality/world.py), QoS 1, retained 금지. 둘러보기 한 시점: 원본 영상(인식 그림 없음)과 그때의 관절(ADR 0019). 각도는 joint_calib(0점·방향)을 거친 모델 관절 각이다
 */
export interface ArmView {
  v: 1;
  /**
   * 찍은 시각, epoch ms
   */
  ts: number;
  scan_id: string;
  /**
   * 몇 번째 시점(0부터)
   */
  seq: number;
  /**
   * 이번 둘러보기 시점 수(계획, 촘촘한 둘러보기는 59). 안전 때문에 일찍 끝나면 last가 true인 시점이 마지막이다
   */
  total: number;
  /**
   * 마지막 시점(시작 자세로 돌아와 찍은 것)
   */
  last?: boolean;
  /**
   * 어느 줄의 시점인가: home 시작 자세, near 아래·가까이, mid 그 사이, far 멀리, up 수평·위(13° 위), up2·up3 더 올려다봄(38°·63° 위, preset upper), high 팔을 세워 더 높이서(chase 둘러보기). look: 둘러보기 뒤 대상 바라보기 자세에 닿아 찍은 한 장(ADR 0030, seq 0·total 1·last true, scan_id는 그 둘러보기). 지도는 이 장을 둘러보기에 넣지 않고 이음선 경로를 낸다
   */
  ring?: 'home' | 'near' | 'mid' | 'far' | 'up' | 'up2' | 'up3' | 'high' | 'look';
  /**
   * 모델 관절 이름(shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll) → deg
   */
  joints_deg: {
    [k: string]: number;
  };
  /**
   * 서보 눈금 그대로(보정 자료)
   */
  ticks?: number[];
  /**
   * 팔 쪽에서 찾은 레이저 점 픽셀. 못 찾으면 null
   *
   * @minItems 2
   * @maxItems 2
   */
  laser_px?: [number, number] | null;
  /**
   * [너비, 높이] 픽셀
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size: [number, number];
  /**
   * 원본 영상 JPEG를 base64로
   */
  jpeg: string;
  /**
   * 가상 팔만: 렌더러 깊이(카메라 z축 거리, mm, 16비트 PNG)를 base64로. 실물에는 없다
   */
  depth_png?: string;
  /**
   * 가상 팔만: 진짜 카메라 자세(사이트 좌표). 실물에는 없다(지도 쪽이 관절로 계산한다)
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
   * 찍을 때 레이저 상태(arm/status의 laser와 같다). off가 기본이다: 둘러보기는 레이저를 끄고 찍는다 none: 레이저가 달려 있지 않다(막대 끝단, ADR 0034)
   */
  laser?: 'on' | 'off' | 'always_on' | 'none';
  /**
   * 이 시점을 서서 찍었나(stop, 없으면 stop), 움직이는 중에 찍었나(sweep, ADR 0032)
   */
  motion?: 'stop' | 'sweep';
  /**
   * sweep 시점: 찍는 순간 관절이 돌던 빠르기(모델 관절 이름 → deg/s, 부호 있음). 지도가 영상과 관절 각의 시각 차이를 풀 때 쓴다(관절 각 + 빠르기 × 시각 차이). 서서 찍은 시점은 없다
   */
  joint_rate_deg_s?: {
    [k: string]: number;
  };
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
  /**
   * 용접할 코너(task/proposal.corners의 id, ADR 0044). 제안에 corners가 있으면 corner나 corners 하나를 싣는다
   */
  corner?: string;
  /**
   * 여러 코너를 이 순서대로 이어서 용접한다(ADR 0046). 모두 용접할 수 있는(ready) 코너여야 한다. corner와 함께 오면 corners를 따른다
   *
   * @minItems 1
   * @maxItems 64
   */
  corners?: [string, ...string[]];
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
 * 주변 둘러보기(ADR 0019). 언제든 받는다(ADR 0049): 하던 작업은 닫고, 용접 중이면 멈추고 쉬는 자세로 돌아온 뒤 둘러본다. 긴급정지·팔 꺼짐·이미 둘러보는 중이면 CMD_REJECTED 알람. 웹→서버, QoS 1, retained 금지. 토픽: innoworks/{site}/{cell}/cmd/scan
 */
export interface CmdScan {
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
   * 운영자 id
   */
  operator: string;
  /**
   * 사람이 적은 이유(선택)
   */
  reason?: string;
  /**
   * 어디까지 둘러보나(ADR 0050). around = 하단부 59곳, frame_top = 프레임 상단부까지 78곳(주위 인지 · 사전 준비), zones = 용접 구역 확인: 3D 지도는 그대로 두고 찾아 둔 구역만 하나씩 바라본다(작업 화면, ADR 0051). 없으면 서버 기본(WELD_SCAN_PRESET)
   */
  preset?: 'around' | 'frame_top' | 'zones';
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
 * innoworks/{site}/{cell}/map. 팔(지도 만드는 쪽)→웹, QoS 0, retained. 손목 카메라로 훑으며 쌓는 실시간 3D 지도와 그 위에서 찾은 이음선(ADR 0015). 작업 중에도 계속 쌓아 지금 보이는 대로 갱신한다(phase tracking, age_s, camera: ADR 0017). 카메라 영상처럼 센서 자료라 작업 상태를 바꾸지 않는다. 좌표는 사이트 좌표계(Z-up), mm. 같은 형식을 innoworks/{site}/{cell}/world에도 쓴다: 작업 전 둘러보기로 쌓은 주변 지도(ADR 0019, phase scanning·ready, retained). world는 지금 장면(map)과 따로 남는다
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
   * scanning 훑는 중(점이 늘어난다), ready 다 훑었다, tracking 가까이 보기·따라가기 중에도 계속 쌓는 중(ADR 0017), live 실물 카메라의 지금 한 장면(쌓지 않고 장면마다 새로 낸다, ADR 0018)
   */
  phase: 'scanning' | 'ready' | 'tracking' | 'live';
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
  /**
   * 장면 속 물체를 대충의 모양으로(ADR 0018). 작업판 위 바닥 윤곽(다각형)과 높이. 웹은 윤곽을 높이만큼 세운 둥근 덩어리로 그린다. 용접할 대상(kind target)은 점 구름(points)으로도 정확히 보낸다. 둘러보기 지도 2판(ADR 0020)은 인식 모델이 붙인 이름(label)도 보낸다. 고도화(ADR 0021): 물체마다 높이 격자(shape)로 실제 모양을 보낸다
   *
   * @maxItems 64
   */
  objects?: {
    id: string;
    /**
     * target 용접할 대상, object 그 밖의 물체
     */
    kind: 'target' | 'object';
    /**
     * 작업판 위 바닥 윤곽 [x, y, z] mm(사이트 좌표), 둘레 순서
     *
     * @minItems 3
     * @maxItems 64
     */
    footprint_mm: [
      [number, number, number],
      [number, number, number],
      [number, number, number],
      ...[number, number, number][]
    ];
    /**
     * 작업판에서 꼭대기까지 높이(윤곽 면의 법선 방향)
     */
    height_mm: number;
    /**
     * label이 있으면 그 이름의 평균 점수(인식 모델)
     */
    confidence?: number;
    /**
     * 인식 모델이 붙인 이름(예: 연결핀, 의자, 종이). 이름을 못 붙였거나 여러 시점의 이름이 갈린 물체는 뺀다(ADR 0020·0021)
     */
    label?: string;
    /**
     * 이 물체를 그 이름으로 본 시점 수(label이 있을 때). 많을수록 믿을 만하다
     */
    seen_views?: number;
    /**
     * 물체의 실제 모양을 높이 격자로(ADR 0021). 작업판 위에 cols × rows 칸을 깔고 칸마다 꼭대기 높이를 적는다. 웹은 이것으로 물체를 흰 덩어리 모양 그대로 그린다(없으면 footprint_mm을 height_mm만큼 세운 기둥)
     */
    shape?: {
      /**
       * 격자의 (행 0, 열 0) 칸 바깥 모서리 [x, y, z] mm(사이트 좌표, 작업판 위)
       *
       * @minItems 3
       * @maxItems 3
       */
      origin_mm: [number, number, number];
      /**
       * 열 방향으로 한 칸 가는 벡터 [x, y, z] mm(사이트 좌표). 길이가 칸 크기
       *
       * @minItems 3
       * @maxItems 3
       */
      u_mm: [number, number, number];
      /**
       * 행 방향으로 한 칸 가는 벡터 [x, y, z] mm(사이트 좌표). 높이 방향은 u × v(작업판에서 위)
       *
       * @minItems 3
       * @maxItems 3
       */
      v_mm: [number, number, number];
      cols: number;
      rows: number;
      /**
       * 높이 한 눈금(mm). 칸 높이 = 값 × step_mm
       */
      step_mm: number;
      /**
       * base64. uint8 rows × cols개, 행 우선(행 0부터, 행 안에서는 열 0부터). 0 = 빈 칸(물체 없음)
       */
      heights: string;
    };
  }[];
  /**
   * 영상에서 찾은 레이저 점의 3D 자리(사이트 mm). 웹이 카메라에서 이 점까지 레이저를 그린다
   *
   * @minItems 3
   * @maxItems 3
   */
  laser_spot_mm?: [number, number, number];
  /**
   * 점들의 mm 배율을 무엇으로 맞췄나. laser 레이저 점 삼각측량, plane 작업판까지 거리, model 깊이 모델 그대로(믿기 어렵다), sim 가상 렌더러, arm 팔 링크 길이(관절 자세로 시점끼리 삼각측량 + 작업대 = 밑동 높이, ADR 0020)
   */
  scale_source?: 'laser' | 'plane' | 'model' | 'sim' | 'arm';
  /**
   * 둘러보기 시점마다 카메라 자세(사이트 좌표, world 전용). 웹이 어디서 봤는지 작은 사각뿔로 그린다
   *
   * @maxItems 96
   */
  view_poses?: {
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
  }[];
  /**
   * 팔 밑동(관절 1 축이 작업판과 만나는 점)의 사이트 좌표 mm(world 전용)
   *
   * @minItems 3
   * @maxItems 3
   */
  base_mm?: [number, number, number];
  /**
   * 지도 점에 맞춘 각재 프레임(알루미늄 프로파일 구조물, ADR 0037). 높이 격자(objects[].shape)로는 기둥 사이 창과 위 가로대를 그릴 수 없어 각재의 가운데 선으로 낸다. 둘러보기 지도(world)에만
   */
  frame?: {
    /**
     * 각재 한 변 굵기(mm). 2020 프로파일이면 20
     */
    profile_mm: number;
    /**
     * @maxItems 32
     */
    bars: {
      id: string;
      /**
       * top 위 가로대, bottom 아래 가로대(작업대 위), post 기둥, leg 작업대에 누운 다리
       */
      kind: 'top' | 'bottom' | 'post' | 'leg';
      /**
       * 각재 가운데 선의 한 끝(사이트 mm)
       *
       * @minItems 3
       * @maxItems 3
       */
      a_mm: [number, number, number];
      /**
       * 다른 끝(사이트 mm)
       *
       * @minItems 3
       * @maxItems 3
       */
      b_mm: [number, number, number];
    }[];
    /**
     * 각재가 만나는 마디(연결부 후보)
     *
     * @maxItems 32
     */
    joints?: {
      id: string;
      /**
       * top 기둥 ↔ 위 가로대, bottom 기둥 ↔ 아래 가로대 ↔ 다리
       */
      kind: 'top' | 'bottom';
      /**
       * 마디 자리(사이트 mm)
       *
       * @minItems 3
       * @maxItems 3
       */
      at_mm: [number, number, number];
    }[];
  };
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
  /**
   * 프레임 연결부 작업(ADR 0043): 후보 연결부 가운데 AI가 고른 것. 화면이 지도·트윈의 그 연결부에 이름표와 용접 진행을 그린다. 연결부 id는 지도 world.frame.joints의 '<id>-top'·'<id>-bottom'의 <id>와 같은 글자
   */
  joint?: {
    /**
     * 고른 연결부(예: C)
     */
    id: string;
    /**
     * 후보 연결부(예: A·B·C). id가 들어 있다
     *
     * @minItems 1
     */
    candidates: [string, ...string[]];
    /**
     * 고른 까닭 한 줄(화면에 그대로 낸다)
     */
    reason?: string;
    /**
     * 연결부의 어느 마디: top 기둥 위끝(가로대와 만나는 곳) · bottom 아래(기둥·아래 가로대·다리가 만나는 모서리). 없으면 top
     */
    at?: 'top' | 'bottom';
  };
  /**
   * 고를 수 있는 프레임 코너(ADR 0044, world/corners에서 찾고 가르친 경로가 있는 것). 있으면 cmd/approve에 corner를 꼭 싣는다
   *
   * @maxItems 64
   */
  corners?: {
    id: string;
    /**
     * 이번 둘러보기에서 찾았다
     */
    found: boolean;
    /**
     * 가르친 경로가 있어 고를 수 있다. found가 false인데 true면 이번 지도에서 못 찾아 가르친 자리를 쓴다(ADR 0052)
     */
    ready?: boolean;
    score?: number;
    moved_mm?: number;
    /**
     * @minItems 3
     * @maxItems 3
     */
    node_mm?: [number, number, number];
    /**
     * 원본 프레임 픽셀(frame_size)
     *
     * @minItems 2
     * @maxItems 64
     */
    path_px?: [[number, number], [number, number], ...[number, number][]];
  }[];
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
  /**
   * 코너 제안(ADR 0044)을 승인할 때 고른 코너. 그 작업이 끝날 때까지(running·paused·estopped·completed) 싣는다. 웹이 트윈에서 같은 연결부를 칠한다(ADR 0045). 여러 코너를 이어서 할 때는 지금 하는(또는 멈춘) 코너
   */
  corner?: string;
  /**
   * 승인 때 고른 코너 전부(용접 순서, ADR 0046). corner와 같은 동안 싣는다
   *
   * @minItems 1
   * @maxItems 64
   */
  corners?: [string, ...string[]];
  /**
   * corners 가운데 끝낸 수(ADR 0046)
   */
  corners_done?: number;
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

/**
 * innoworks/{site}/{cell}/world/corners. Spark corner_service.py → 서버(웹도 읽는다), QoS 1, retained. 둘러보기 사진(가까운·가운데 고리)에서 이음새 모델로 프레임 코너(A·B·C …)의 마디와 두 가지를 3D로 맞춘 결과(ADR 0044). 서버는 자기가 시킨 둘러보기이고 팔이 쉬고 있을 때만, 찾은 코너 가운데 가르친 경로가 있는 것을 고를 수 있는 제안(task/proposal.corners)으로 낸다
 */
export interface WorldCorners {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 둘러보기 scan_id
   */
  map_id: string;
  /**
   * ok 하나라도 찾음, none 하나도 못 찾음, error 계산 실패(message)
   */
  status: 'ok' | 'none' | 'error';
  /**
   * path_px의 원본 영상 크기(팔 카메라, 둘러보기 시작 자세 = 쉬는 자세)
   *
   * @minItems 2
   * @maxItems 2
   */
  frame_size?: [number, number];
  /**
   * @maxItems 64
   */
  corners: {
    /**
     * 코너 이름(A·B·C …)
     */
    id: string;
    /**
     * 마디 점수와 두 가지가 문턱을 넘었다
     */
    found: boolean;
    /**
     * 맞춘 마디(사이트 mm)
     *
     * @minItems 3
     * @maxItems 3
     */
    node_mm?: [number, number, number];
    /**
     * 기준 자리에서 맞춘 마디까지
     */
    moved_mm?: number;
    /**
     * 마디 점수(위 두 봉우리 확률 합, 0~2)
     */
    score?: number;
    /**
     * 본 시점 수
     */
    views?: number;
    /**
     * 마디에서 뻗은 이음새 가지(수평면 위 방위각·길이)
     *
     * @maxItems 64
     */
    arms?: {
      dir_deg: number;
      length_mm: number;
      score?: number;
      /**
       * @minItems 3
       * @maxItems 3
       */
      end_mm?: [number, number, number];
    }[];
    /**
     * 가지1 끝 → 마디 → 가지2 끝을 쉬는 자세 영상(원본 픽셀)에 투영한 것. 화면 밖이면 음수·크기를 넘을 수 있다
     *
     * @minItems 2
     * @maxItems 64
     */
    path_px?: [[number, number], [number, number], ...[number, number][]];
    /**
     * 이 둘러보기에서 그 코너를 가장 잘 본 사진 한 장(바로 세움, 마디 둘레를 잘라 키움) 위에 이음새(가지 끝 → 마디 → 가지 끝)와 마디를 그린 그림. 화면의 구역 카드용
     */
    thumb?: {
      /**
       * 둘러보기 시점 번호(views.jsonl seq)
       */
      seq: number;
      /**
       * 그림 [폭, 높이] px
       *
       * @minItems 2
       * @maxItems 2
       */
      size?: [number, number];
      /**
       * JPEG, base64
       */
      jpg_b64: string;
    };
  }[];
  /**
   * 이음새 모델
   */
  weights?: string;
  elapsed_ms?: number;
  message?: string;
}

/**
 * innoworks/{site}/{cell}/world/live. 실물 인식(reality/live.py)→웹, QoS 0, retained. 둘러보기 지도(world)를 한 번 세운 뒤, 손목 카메라가 지금 보는 칸만 새 영상으로 다시 본 결과(ADR 0028). view = 지금 화각 안 칸의 색과 높이(웹은 이것만 컬러로, 나머지 지도는 회색으로 그린다). changes = 지도와 달라진 곳(새로 생김·없어짐). 카메라가 떠난 뒤에도 남는다. world와 map_id가 같을 때만 쓴다. 둘러보기를 새로 하면 map_id가 바뀌고 changes는 비워진다. 좌표는 사이트 좌표계(Z-up), mm
 */
export interface WorldLive {
  v: 1;
  /**
   * 이 장면의 영상을 받은 시각, epoch ms
   */
  ts: number;
  /**
   * 바탕이 된 world 지도의 id
   */
  map_id: string;
  /**
   * ok 화각 칸을 다시 봤다, no_world 지도를 아직 못 받음, no_pose 카메라 자세를 모름(관절 각이 없고 둘러보기 시작 자세도 아님), pose_mismatch 둘러보기 시작 자세로 봤는데 영상이 그때와 달라 팔이 움직인 것으로 봄(칸을 고치지 않는다), no_depth 깊이를 지도에 맞추지 못함(색만 칠하고 바뀜은 세지 않는다)
   */
  status: 'ok' | 'no_world' | 'no_pose' | 'pose_mismatch' | 'no_depth';
  /**
   * status가 ok가 아닐 때 사람이 읽을 까닭
   */
  message?: string;
  /**
   * 카메라 자세를 어디서: joints 팔이 알려 준 관절 각, home 둘러보기 시작 자세(실물이 쉬는 자세로 선 찾는 중), sim 가상 팔의 진짜 자세
   */
  pose_source?: 'joints' | 'home' | 'sim';
  /**
   * 깊이를 어디서. 예: map-anything-apache(모델 깊이를 지도에 맞춤), sim-render
   */
  depth_source?: string;
  /**
   * 작업대 면의 사이트 z(mm). footprint_mm·changes 윤곽이 놓이는 높이
   */
  table_z_mm: number;
  /**
   * 이 장면을 찍은 손목 카메라 자세(사이트 좌표). map.camera와 같은 규약: 카메라는 자기 -z를 보고 +y가 화면 위다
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
    fov_deg: number;
    /**
     * 영상 너비 ÷ 높이
     */
    aspect?: number;
  };
  /**
   * 화각이 작업대에 닿는 범위 [x, y](사이트 mm). 너무 먼 곳은 자른다
   *
   * @minItems 3
   * @maxItems 8
   */
  footprint_mm?:
    | [[number, number], [number, number], [number, number]]
    | [[number, number], [number, number], [number, number], [number, number]]
    | [[number, number], [number, number], [number, number], [number, number], [number, number]]
    | [
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number]
      ]
    | [
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number]
      ]
    | [
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number],
        [number, number]
      ];
  /**
   * 지금 화각 안 칸들: 위에서 내려다본 격자 한 장. 칸 (c, r)의 가운데 = origin + (c + 0.5)·u + (r + 0.5)·v, 높이는 작업대에서
   */
  view?: {
    /**
     * @minItems 3
     * @maxItems 3
     */
    origin_mm: [number, number, number];
    /**
     * @minItems 3
     * @maxItems 3
     */
    u_mm: [number, number, number];
    /**
     * @minItems 3
     * @maxItems 3
     */
    v_mm: [number, number, number];
    width: number;
    height: number;
    /**
     * 칸마다 지금 영상의 색: JPEG를 base64로. width × height
     */
    jpeg: string;
    /**
     * 칸마다 높이: 8비트 회색 PNG를 base64로. 0 = 이번 장면에서 못 봄(화각 밖·가려짐), 그 밖 = 1 + 높이 ÷ h_step_mm(작업대 아래는 1)
     */
    height_png: string;
    /**
     * height_png 한 눈금의 높이(mm)
     */
    h_step_mm: number;
    /**
     * 이번에 본 칸 수
     */
    seen?: number;
  };
  /**
   * 지도와 달라진 곳. 같은 자리를 여러 장 연달아 다르게 봐야 올리고(한 장의 깊이 흔들림은 무시), 다시 지도대로 보이면 뺀다
   *
   * @maxItems 32
   */
  changes: {
    id: string;
    /**
     * added 지도에 없던 것이 솟았다, removed 지도의 물체가 있던 자리가 비었다
     */
    kind: 'added' | 'removed';
    /**
     * 바닥 윤곽 [x, y](사이트 mm, 작업대 면)
     *
     * @minItems 3
     * @maxItems 64
     */
    polygon_mm: [[number, number], [number, number], [number, number], ...[number, number][]];
    /**
     * added: 지금 본 꼭대기 높이, removed: 지도에 있던 높이(작업대에서)
     */
    height_mm: number;
    area_mm2: number;
    /**
     * 처음 달라졌다고 올린 시각
     */
    first_ts: number;
    /**
     * 마지막으로 다르게 본 시각
     */
    last_ts: number;
    /**
     * 지금 화각 안에 있나(화면이 이것만 컬러로)
     */
    in_view: boolean;
    /**
     * removed: 비어 버린 world 물체의 id(웹이 그 덩어리를 감춘다)
     */
    object_id?: string;
  }[];
  /**
   * 검사·화면 숫자용
   */
  stats?: {
    /**
     * 모델 깊이에 곱한 배율(지도에 맞춘 것)
     */
    align_scale?: number;
    /**
     * 맞춘 뒤 바뀌지 않은 칸의 높이 차 중앙값
     */
    align_err_mm?: number;
    /**
     * 시작 자세 영상과의 닮음(조각마다 정규 상관의 중앙값)
     */
    pose_score?: number;
    changed_cells?: number;
    /**
     * 이 장면 계산 시간
     */
    ms?: number;
    /**
     * 이 장면으로 '새로 생김'을 판단했나(모든 칸의 높이 오차 중앙값이 15mm를 넘는 장면은 색만 칠하고 판단하지 않는다)
     */
    judged?: boolean;
    /**
     * 이 장면에서 쓴 솟음·꺼짐 기준(장면의 깊이 오차에 맞춰 올린다)
     */
    rise_mm?: number;
    /**
     * 배율을 따로 맞춘 화면 조각 수
     */
    tiles?: number;
    /**
     * 지도 깊이와 견준 픽셀 가운데 '지도대로' 맞은 몫(%). 가까이서 본 물체가 옮겨지면 낮아진다
     */
    fit_pct?: number;
    /**
     * 이 장면으로 '없어짐'을 판단했나. judged가 false여도 지도대로 맞은 칸의 오차가 작으면 true(대상이 옮겨져 화면의 절반이 바뀐 장면, ADR 0031)
     */
    judged_removed?: boolean;
  };
}

/**
 * innoworks/{site}/{cell}/world/look. Spark world.py → 서버(웹도 읽는다), QoS 1, retained. 둘러보기 지도를 세운 뒤, 용접할 대상(연결핀)을 손목 카메라 화면 가운데에 두고 비스듬히 내려다보는 팔 자세(ADR 0029). 서버는 방금 자기가 시킨 둘러보기(map_id = scan_id)의 것이고 팔이 쉴 때만 arm/look으로 팔에 보낸다
 */
export interface WorldLook {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * world.map_id(= 둘러보기 scan_id)
   */
  map_id: string;
  /**
   * ok = 자세를 찾았다, no_target = 지도에 대상이 없다, unreachable = 대상이 팔이 닿는 범위 밖(바라볼 자세가 없다)
   */
  status: 'ok' | 'no_target' | 'unreachable';
  /**
   * 모델 관절 이름 → 각(deg). arm/view.joints_deg와 같은 보정한 모델 각(tools/arm-bridge/joint_calib.json)
   */
  joints_deg?: {
    shoulder_pan: number;
    shoulder_lift: number;
    elbow_flex: number;
    wrist_flex: number;
    wrist_roll: number;
  };
  /**
   * 바라보는 점(작업 자리 mm): 대상 윤곽의 가운데, 높이의 절반
   *
   * @minItems 3
   * @maxItems 3
   */
  target_mm?: [number, number, number];
  /**
   * 그 자세의 카메라 자리(작업 자리 mm)
   *
   * @minItems 3
   * @maxItems 3
   */
  camera_mm?: [number, number, number];
  /**
   * 카메라 → 바라보는 점 거리
   */
  distance_mm?: number;
  /**
   * 광축이 작업대 아래로 기운 각
   */
  down_deg?: number;
  /**
   * 그 자세에서 바라보는 점이 영상 가운데서 떨어진 거리(px)
   */
  center_err_px?: number;
  /**
   * 대상 이름(화면에 쓴 것)
   */
  label?: string;
  message?: string;
}

/**
 * innoworks/{site}/{cell}/world/photo. 지도 만드는 쪽→웹, QoS 1, retained. 둘러보기 시점들의 실제 사진을 지도의 윗면(작업대와 물체 꼭대기)에 위에서 내려 비춘 한 장(사진 지도, ADR 0023 A안). 웹은 world의 같은 map_id일 때만 책상 면과 물체 덩어리에 입힌다. 형태는 world 그대로다: 인식이 틀린 곳은 사진이 어긋나 보인다. 좌표는 사이트 좌표계(Z-up), mm
 */
export interface WorldPhoto {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 이 사진이 입혀질 world 지도의 id
   */
  map_id: string;
  /**
   * 사진의 왼쪽 위 모서리(픽셀 (0, 0)의 바깥 모서리)가 놓이는 자리. 높이는 작업대 면
   *
   * @minItems 3
   * @maxItems 3
   */
  origin_mm: [number, number, number];
  /**
   * 픽셀 한 칸 오른쪽으로 갈 때의 이동. 픽셀 (c, r)의 가운데 = origin + (c + 0.5)·u + (r + 0.5)·v
   *
   * @minItems 3
   * @maxItems 3
   */
  u_mm: [number, number, number];
  /**
   * 픽셀 한 칸 아래로 갈 때의 이동
   *
   * @minItems 3
   * @maxItems 3
   */
  v_mm: [number, number, number];
  width: number;
  height: number;
  /**
   * 색: JPEG를 base64로. width × height
   */
  jpeg: string;
  /**
   * 불투명도: 회색 8비트 PNG를 base64로(255 = 사진 있음, 0 = 아무 시점도 못 봄, 가장자리는 흐려진다)
   */
  mask_png: string;
  /**
   * 출처(ADR 0025): 회색 8비트 PNG를 base64로, 칸마다 그 면이 어디서 왔나. 0 = 아무 시점도 못 봄, 64 = 생성(월드 모델이 채움. 본 것이 아니다), 128 = 메움(가까운 본 칸의 색. 본 것이 아니다), 192 = 한두 시점이 봄, 255 = 세 시점 넘게 봄. 크기는 width × height. 웹은 255가 아닌 칸을 '덜 믿을 곳'으로 칠한다
   */
  support_png?: string;
  /**
   * 쓴 시점 수
   */
  views?: number;
  /**
   * 사진 네모 가운데 어느 시점이든 실제로 본 칸의 몫(%)
   */
  seen_pct?: number;
  /**
   * 못 봐서 가까운 본 칸의 색으로 메운 칸의 몫(%). 본 것이 아니다
   */
  filled_pct?: number;
  /**
   * 사진 네모 가운데 세 시점 넘게 본 칸의 몫(%)
   */
  seen3_pct?: number;
  /**
   * 월드 모델이 채운 칸의 몫(%). 본 것이 아니다(ADR 0025)
   */
  generated_pct?: number;
  /**
   * 만드는 데 걸린 시간
   */
  seconds?: number;
}

/**
 * innoworks/{site}/{cell}/world/splat. 지도 만드는 쪽→웹, QoS 1, retained. 둘러보기 시점들로 학습한 가우시안 스플랫(ADR 0023 B안): 어느 자리에서 봐도 사진처럼 보이게 그리는 작은 타원 덩어리들. 웹은 world의 같은 map_id일 때만 그린다. 형태까지 영상에 맞춰 다시 푼 것이라 인식(world)과 다를 수 있다: 화면용이다. 좌표는 사이트 좌표계(Z-up), mm
 */
export interface WorldSplat {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * 이 스플랫이 속한 world 지도의 id
   */
  map_id: string;
  /**
   * 가우시안 하나 32바이트(리틀엔디언): 자리 Float32 × 3(mm), 크기 Float32 × 3(축마다 표준편차, mm), 색·불투명도 Uint8 × 4(RGBA), 방향 Uint8 × 4(사원수 w, x, y, z를 값 × 128 + 128로)
   */
  format: 'splat32';
  /**
   * 가우시안 수. data는 count × 32바이트
   */
  count: number;
  /**
   * count × 32바이트를 base64로. 크고 불투명한 것부터
   */
  data: string;
  /**
   * 학습 걸음 수
   */
  steps?: number;
  /**
   * 학습에 쓴 시점 수
   */
  views?: number;
  /**
   * 학습에 걸린 시간
   */
  seconds?: number;
}

/**
 * innoworks/{site}/{cell}/world/target. Spark live.py → 서버(웹도 읽는다), QoS 1, retained. 지도의 용접 대상(map.objects의 kind target)이 지금 화각에서도 제자리에 있는가(ADR 0031). 화각 칸 다시 보기(world/live)의 '없어짐'이 대상 물체에 걸리면 lost. 서버는 lost를 받으면 팔이 쉬고 작업이 없을 때(또는 그 지도로 낸 제안을 거두고) 다시 둘러보기(arm/scan, reason target_lost)를 시킨다. 상태가 바뀔 때와 5초마다 낸다
 */
export type WorldTarget = {
  v: 1;
  /**
   * epoch ms. 이 판단을 낸 영상의 시각
   */
  ts: number;
  /**
   * 견준 지도(world.map_id = 둘러보기 scan_id)
   */
  map_id: string;
  /**
   * present = 대상 자리가 화각 안에 있고 지도대로다, lost = 대상이 있던 자리가 비었다: 가까이서 볼 때 몸통의 20% 넘게 꺼졌거나 물체째 없어짐(연달아 세 장 본 뒤 확정). 옮겨진 것도 여기에 든다, unknown = 지금은 알 수 없다(대상이 화각 밖, 자세·깊이 모름, 팔이 움직이는 중), no_target = 지도에 대상이 없다
   */
  status: 'present' | 'lost' | 'unknown' | 'no_target';
  /**
   * 대상 물체의 id(map.objects[].id)
   */
  object_id?: string;
  /**
   * 대상 이름(화면용)
   */
  label?: string;
  /**
   * lost: 대상 자리가 처음 빈 것으로 보인 영상의 시각(epoch ms). ts − lost_ts가 확정까지 걸린 시간
   */
  lost_ts?: number;
  /**
   * 이 status가 시작된 시각(epoch ms)
   */
  since_ts?: number;
  /**
   * 판단에 쓴 실시간 깊이(모델 이름·sim-render)
   */
  depth_source?: string;
  message?: string;
  /**
   * 대상 몸통 칸(안쪽) 가운데 꺼짐으로 확정된 몫(%). 카메라가 대상에서 300mm 안일 때 20%를 넘으면 lost
   */
  gone_pct?: number;
};

/**
 * innoworks/{site}/{cell}/world/weld. Spark world.py → 서버(웹도 읽는다), QoS 1, retained. 둘러보기 지도와 바라보기 자세의 영상(arm/view ring look)으로 낸 연결핀 칼라 이음선 경로(ADR 0030): 원기둥을 영상 윤곽에 맞추고 칼라 끝을 찾아, 레이저가 그 둘레를 지나가는 관절 경로. 서버는 자기가 시킨 둘러보기이고 팔이 바라보기 자세에 쉬고 있을 때만 제안(task/proposal)으로 내고, 승인되면 arm/decision.trace로 팔에 보낸다
 */
export interface WorldWeld {
  v: 1;
  /**
   * epoch ms
   */
  ts: number;
  /**
   * world.map_id(= 둘러보기 scan_id)
   */
  map_id: string;
  /**
   * ok 경로 있음, no_pin 누운 관을 영상에 못 맞춤, no_seam 칼라 끝을 못 찾음, unreachable 레이저가 닿는 둘레가 짧다
   */
  status: 'ok' | 'no_pin' | 'no_seam' | 'unreachable';
  plan_id?: string;
  label?: string;
  /**
   * 칼라 어느 끝(축 −쪽·+쪽)
   */
  seam?: 'minus' | 'plus';
  /**
   * 경로를 바라보기 영상(원본 픽셀)에 투영한 것. 제안 화면에 그린다
   *
   * @minItems 2
   * @maxItems 400
   */
  path_px?: [[number, number], [number, number], ...[number, number][]];
  /**
   * @minItems 2
   * @maxItems 2
   */
  frame_size?: [number, number];
  /**
   * 경로 점(사이트 mm)
   *
   * @maxItems 400
   */
  seam_mm?: [number, number, number][];
  /**
   * 경로 점마다 관절 각(모델 각, deg, 순서는 arm/decision.trace)
   *
   * @minItems 2
   * @maxItems 400
   */
  joints_path?: [
    [number, number, number, number, number],
    [number, number, number, number, number],
    ...[number, number, number, number, number][]
  ];
  /**
   * 바라보기 자세(끝나면 물러날 곳)
   *
   * @minItems 5
   * @maxItems 5
   */
  return_deg?: [number, number, number, number, number];
  /**
   * 경로 길이(둘레)
   */
  length_mm?: number;
  /**
   * 레이저 출구에서 점까지 [최소, 최대]
   *
   * @minItems 2
   * @maxItems 2
   */
  standoff_mm?: [number, number];
  /**
   * 레이저와 표면 법선 사이 가장 큰 각
   */
  incidence_deg?: number;
  /**
   * 카메라·레이저 출구와 핀 표면 사이 가장 작은 거리
   */
  clear_mm?: number;
  /**
   * 영상에 맞춘 원기둥(작업대 좌표 mm): c0_mm, axis, r_mm, seams_s_mm
   */
  pin?: {};
  confidence?: number;
  step_ms?: number;
  dwell_ms?: number;
  message?: string;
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
  'world': LiveMap;
  'world/photo': WorldPhoto;
  'world/splat': WorldSplat;
  'world/live': WorldLive;
  'world/look': WorldLook;
  'world/weld': WorldWeld;
  'world/target': WorldTarget;
  'world/corners': WorldCorners;
}

export type CellTopicSuffix = keyof CellTopicPayloads;

export const CELL_TOPIC_SUFFIXES: readonly CellTopicSuffix[] = ['robot/state', 'task/state', 'task/proposal', 'task/snap', 'task/progress', 'alarm', 'status', 'vision/metrics', 'map', 'world', 'world/photo', 'world/splat', 'world/live', 'world/look', 'world/weld', 'world/target', 'world/corners'];

/** 명령 토픽 접미사(cmd/…) → payload 타입. 웹→서버 */
export interface CommandPayloads {
  'cmd/edit_start': CmdEditStart;
  'cmd/edit_cancel': CmdEditCancel;
  'cmd/drag': CmdDrag;
  'cmd/approve': CmdApprove;
  'cmd/reject': CmdReject;
  'cmd/confirm': CmdConfirm;
  'cmd/scan': CmdScan;
  'cmd/estop': CmdEstop;
  'cmd/resume': CmdResume;
}

export type CommandSuffix = keyof CommandPayloads;

export const COMMAND_SUFFIXES: readonly CommandSuffix[] = ['cmd/edit_start', 'cmd/edit_cancel', 'cmd/drag', 'cmd/approve', 'cmd/reject', 'cmd/confirm', 'cmd/scan', 'cmd/estop', 'cmd/resume'];
/** 사이트 토픽({prefix}/{site}/{suffix})으로도 보낼 수 있는 명령(모든 로봇 대상) */
export const SITE_COMMAND_SUFFIXES: readonly CommandSuffix[] = ['cmd/estop', 'cmd/resume'];

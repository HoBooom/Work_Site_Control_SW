"""브리지가 서보를 읽을 때마다 관절 각을 arm/joints로 낸다(ADR 0041). 초당 10번까지, 읽는 횟수는 늘리지 않는다"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))


def test_joint_cast_publishes_model_angles_at_most_ten_per_second():
    import arm_bridge as AB

    class Bus:
        ids = [1, 2, 3, 4, 5]
        reads = 0

        def positions(self):
            self.reads += 1
            return [2048, 2048, 2048, 2048, 2048]

        def ping(self, i):
            return True

    class Mqtt:
        def __init__(self):
            self.sent = []

        def send(self, name, body, qos=0):
            self.sent.append((name, body))

    now = [0.0]
    bus, m = Bus(), Mqtt()
    jc = AB.cast_joints(bus, m, lambda ticks: [1.0, 2.0, 3.0, 4.0, 2873.0], clock=lambda: now[0])
    for k in range(30):                       # 0.02초마다 30번 = 0.6초
        now[0] = 1.0 + 0.02 * k
        assert jc.positions() == [2048] * 5
    assert bus.reads == 30                    # 읽는 횟수는 그대로
    assert 5 <= len(m.sent) <= 7              # 0.1초에 한 번
    name, body = m.sent[0]
    assert name == "joints" and body["source"] == "servo"
    q = body["joints_deg"]
    assert list(q) == ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
    assert q["shoulder_pan"] == 1.0 and abs(q["wrist_roll"] - (-7.0)) < 1e-6   # 이음매 너머 읽기(2873°)는 모델 각으로
    assert jc is bus and jc.ping(1) is True                                     # 버스는 같은 물건이다(감싸지 않는다)


def test_joint_cast_never_blocks_the_arm_when_publishing_fails():
    import arm_bridge as AB

    class Bus:
        def positions(self):
            return [1, 2, 3, 4, 5]

    class Broken:
        def send(self, *a, **k):
            raise RuntimeError("브로커가 끊겼다")

    jc = AB.cast_joints(Bus(), Broken(), lambda t: [0.0] * 5, clock=lambda: 10.0)
    assert jc.positions() == [1, 2, 3, 4, 5]


def test_joint_cast_does_nothing_without_a_broker():
    import arm_bridge as AB

    class Bus:
        def positions(self):
            return [1, 2, 3, 4, 5]

    b = Bus()
    assert AB.cast_joints(b, None, lambda t: [0.0] * 5) is b and "positions" not in vars(b)

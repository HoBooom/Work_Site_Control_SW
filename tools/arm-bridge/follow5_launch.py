"""팀원 follow5.py를 카메라 번호만 맞춰 그대로 실행한다(팀원 python3로 돈다. 팀원 코드는 고치지 않는다).

팀원 config.CAMERA_INDEX는 0으로 고정이다. 카메라를 다시 꽂으면 /dev/video1처럼 바뀌어 follow5가 카메라를 못 연다.
여기서 장치 이름(Arducam)으로 번호를 찾아 config에 넣은 뒤 follow5.py를 __main__으로 돌린다
(vision.Camera의 기본 인자가 import 때 config에서 정해지므로, vision보다 먼저 config를 바꾼다).

  python3 -u follow5_launch.py --code ~/aiot/laser_tracker -- [follow5.py 인자...]
"""
import os
import runpy
import sys

from arm_preview import use_camera  # 같은 폴더

if __name__ == "__main__":
    argv = sys.argv[1:]
    if len(argv) < 2 or argv[0] != "--code":
        sys.exit("사용법: follow5_launch.py --code DIR -- [follow5 인자]")
    code = os.path.abspath(os.path.expanduser(argv[1]))
    rest = argv[2:]
    if rest[:1] == ["--"]:
        rest = rest[1:]
    os.chdir(code)
    sys.path.insert(0, code)
    idx = use_camera(code)
    if idx not in (None, 0):
        print("camera index %d (Arducam)" % idx, flush=True)
    script = os.path.join(code, "follow5.py")
    sys.argv = [script] + rest
    runpy.run_path(script, run_name="__main__")

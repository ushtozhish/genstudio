"""Позируемый манекен (genstudio/ui/previz/posekit.js, считается в node): пресеты → «поза → слова», кости не
отрываются (длины постоянны во всех позах), фигура стоит на земле, IK кисти/стопы попадает в точку, зеркало,
пределы суставов; карта позы рисуется с этих суставов."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from genstudio import controlmap as CM
from genstudio import pose as P

HERE = Path(__file__).resolve().parent
EXPECT = {
    "stand": "standing, both arms at the sides", "walk": "standing",
    "sit_chair": "sitting on the chair, both hands resting on the lap",
    "sit_floor": "sitting cross-legged on the ground, both hands resting on the lap",
    "kneel": "kneeling on both knees", "kneel_one": "kneeling on one knee",
    "fours": "on all fours", "lie_back": "lying on the back", "lie_side": "lying on the side",
    "lie_front": "lying face down", "crouch": "crouching", "bend": "standing, leaning forward, both arms hanging down",
    "hips": "standing, both hands on the hips", "crossed": "standing, arms crossed over the chest",
    "hand_table": "standing, left arm at the side, right arm extended forward",
    "hand_up": "standing, left arm at the side, right arm raised",
}
CHAIR = {"tag": "chair", "x": 0, "y": -0.05, "z": 0, "w": 0.45, "d": 0.45, "h": 0.46, "az": 0}


@pytest.fixture(scope="module")
def data():
    node = shutil.which("node")
    if not node:
        pytest.skip("нет node")
    out = subprocess.run([node, str(HERE / "js" / "pose_presets.mjs")], capture_output=True, text=True, timeout=120, cwd=HERE.parent)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_presets_read_as_words(data):
    assert set(k.split("/")[0] for k in data["presets"]) == set(EXPECT)
    for key, v in data["presets"].items():
        name = key.split("/")[0]
        sk = {"tag": "@A", "height": v["height"], "forward": (0, 1), "joints": v["joints"]}
        w = P.classify(sk, [CHAIR] if name == "sit_chair" else [])["words"]
        assert w.startswith(EXPECT[name]), (key, w)


def test_body_proportions_and_ground(data):
    m, f = data["presets"]["stand/male"], data["presets"]["stand/female"]
    assert m["height"] == 1.8 and f["height"] == 1.68
    assert m["joints"]["head"][2] > f["joints"]["head"][2] + 0.08                   # мужчина выше
    sw = lambda j: abs(j["shoulderL"][0] - j["shoulderR"][0])
    hw = lambda j: abs(j["hipL"][0] - j["hipR"][0])
    assert sw(m["joints"]) / hw(m["joints"]) > sw(f["joints"]) / hw(f["joints"])  # у мужчины плечи шире бёдер сильнее
    for k, v in data["presets"].items():
        if not k.startswith("sit_chair"):
            assert 0.0 <= v["minY"] < 0.13, (k, v["minY"])     # центр ближайшего сустава — на толщину тела от земли


def test_bones_never_detach(data):
    lens = list(data["bones"].values())
    assert all(l == lens[0] for l in lens), data["bones"]


def test_ik_mirror_limits(data):
    assert data["ik"]["arm"] < 0.01 and data["ik"]["leg"] < 0.01
    assert data["mirror"]["armL"]["pitch"] > 150 and data["mirror"]["armR"]["pitch"] < 10   # рука вверх → другая рука
    c = data["clamped"]
    L = data["limits"]
    assert c["armL"]["pitch"] == L["arm"]["pitch"][1] and c["armL"]["side"] == L["arm"]["side"][0]
    assert c["armL"]["elbow"] == L["arm"]["elbow"][1] and c["legR"]["knee"] == 0


def test_pose_map_from_mannequin(data):
    v = data["presets"]["hand_up/male"]
    sk = {"tag": "@A", "height": v["height"], "forward": (0, 1), "joints": v["joints"]}
    cam = {"x": 0, "y": 4, "z": 1.2, "yaw": 180, "pitch": 0, "hfov": 45}
    kp = CM.keypoints2d(sk, {**cam, "aspect": 1}, 512, 512)
    assert kp[4][1] < kp[1][1] < kp[7][1]                 # правая кисть выше шеи, левая — ниже
    img = CM.render_pose([sk], cam, 512, 512)
    assert img.getpixel((int(kp[4][0]), int(kp[4][1]))) == CM.COLORS[4]

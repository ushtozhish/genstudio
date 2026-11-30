"""Поза → слова: классификатор на готовых позах (стоит, сидит на ящике, на коленях, лёжа, на четвереньках, руки),
касание предметов, место в кадре и направление к камере."""
from genstudio import pose as P

H = 1.75


def stand(**over):
    """Персонаж в (0,0) лицом на север (+y); его левая сторона — запад (−x)."""
    j = {"pelvis": (0, 0, 0.95), "chest": (0, 0, 1.38), "neck": (0, 0, 1.5), "head": (0, 0, 1.62), "face": (0, 0.12, 1.62),
         "shoulderL": (-0.2, 0, 1.42), "shoulderR": (0.2, 0, 1.42), "elbowL": (-0.22, 0, 1.12), "elbowR": (0.22, 0, 1.12),
         "wristL": (-0.23, 0.02, 0.85), "wristR": (0.23, 0.02, 0.85), "hipL": (-0.1, 0, 0.92), "hipR": (0.1, 0, 0.92),
         "kneeL": (-0.1, 0.01, 0.5), "kneeR": (0.1, 0.01, 0.5), "ankleL": (-0.1, 0, 0.08), "ankleR": (0.1, 0, 0.08),
         "footL": (-0.1, 0.15, 0.03), "footR": (0.1, 0.15, 0.03)}
    j.update(over)
    return {"tag": "@Abai", "height": H, "forward": (0, 1), "joints": j}


def test_standing_default():
    r = P.classify(stand())
    assert r["posture"] == "standing" and r["lean"] == "" and r["head"] == ""
    assert r["words"] == "standing, both arms at the sides"


def test_arms_raised_bent_extended():
    r = P.classify(stand(elbowL=(-0.25, 0, 1.7), wristL=(-0.27, 0, 1.95)))
    assert r["arms"]["L"] == "left arm raised" and r["arms"]["R"] == "right arm at the side"
    r = P.classify(stand(elbowR=(0.22, 0.25, 1.4), wristR=(0.22, 0.55, 1.42)))
    assert r["arms"]["R"] == "right arm extended forward"
    r = P.classify(stand(elbowR=(0.24, 0.0, 1.15), wristR=(0.1, 0.2, 1.3)))
    assert r["arms"]["R"] == "right arm bent"


def test_head_turn_and_lean():
    r = P.classify(stand(face=(-0.12, 0.02, 1.62)))           # лицо на запад = влево от «вперёд»
    assert r["head"] == "head turned to the left"
    r = P.classify(stand(face=(0.0, 0.06, 1.74)))
    assert "looking up" in r["head"]
    r = P.classify(stand(chest=(0, 0.2, 1.33), neck=(0, 0.28, 1.43)))
    assert r["lean"] == "leaning forward"


def test_sitting_on_box_and_hand_on_edge():
    crate = {"tag": "wooden crate", "x": 0, "y": -0.1, "z": 0, "w": 0.6, "d": 0.5, "h": 0.45, "az": 0}
    table = {"tag": "table", "x": 0.6, "y": 0.2, "z": 0, "w": 0.6, "d": 0.6, "h": 0.75, "az": 0}
    sk = stand(pelvis=(0, 0, 0.57), chest=(0, 0, 1.0), neck=(0, 0, 1.12), head=(0, 0, 1.24), face=(0, 0.12, 1.24),
               shoulderL=(-0.2, 0, 1.04), shoulderR=(0.2, 0, 1.04), elbowL=(-0.22, 0.05, 0.8), elbowR=(0.3, 0.1, 0.85),
               wristL=(-0.22, 0.2, 0.62), wristR=(0.27, 0.2, 0.6),
               hipL=(-0.1, 0, 0.55), hipR=(0.1, 0, 0.55), kneeL=(-0.1, 0.42, 0.52), kneeR=(0.1, 0.42, 0.52),
               ankleL=(-0.1, 0.45, 0.08), ankleR=(0.1, 0.45, 0.08))
    r = P.classify(sk, [crate, table])
    assert r["posture"] == "sitting on the wooden crate"
    assert r["arms"]["R"] == "right hand resting on the table edge"
    assert {"part": "pelvis", "prop": "wooden crate", "where": "top"} in r["contacts"]


def test_kneeling_lying_all_fours_crossed():
    r = P.classify(stand(pelvis=(0, 0, 0.55), hipL=(-0.1, 0, 0.53), hipR=(0.1, 0, 0.53), kneeL=(-0.1, 0.2, 0.05),
                         ankleL=(-0.1, -0.25, 0.06), kneeR=(0.1, 0.4, 0.5), ankleR=(0.1, 0.42, 0.07),
                         chest=(0, 0, 0.98), neck=(0, 0, 1.1), head=(0, 0, 1.22), face=(0, 0.12, 1.22)))
    assert r["posture"] == "kneeling on one knee"
    lying = stand(pelvis=(0, 0, 0.12), chest=(0, 0.45, 0.14), neck=(0, 0.56, 0.15), head=(0, 0.68, 0.14),
                  face=(0, 0.68, 0.27), hipL=(-0.1, 0, 0.1), hipR=(0.1, 0, 0.1))
    assert P.classify(lying)["posture"] == "lying on the back"
    lying["joints"]["face"] = (0, 0.68, 0.02)
    assert P.classify(lying)["posture"] == "lying face down"
    fours = stand(pelvis=(0, 0, 0.62), chest=(0, 0.45, 0.62), neck=(0, 0.56, 0.62), head=(0, 0.68, 0.64), face=(0, 0.78, 0.6),
                  wristL=(-0.2, 0.55, 0.04), wristR=(0.2, 0.55, 0.04), kneeL=(-0.1, 0.0, 0.05), kneeR=(0.1, 0.0, 0.05))
    assert P.classify(fours)["posture"] == "on all fours"
    crossed = stand(ankleL=(0.06, 0.0, 0.08), ankleR=(-0.06, 0.0, 0.08))
    assert "legs crossed" in P.classify(crossed)["legs"]


def test_foot_on_prop():
    step = {"tag": "step", "x": 0.1, "y": 0.3, "z": 0, "w": 0.4, "d": 0.4, "h": 0.3, "az": 0}
    r = P.classify(stand(footR=(0.1, 0.3, 0.32), ankleR=(0.1, 0.2, 0.38), kneeR=(0.1, 0.15, 0.7)), [step])
    assert "right foot on the step" in r["legs"]


def test_placement_and_facing():
    cam = {"x": 0, "y": 5, "z": 1.5, "yaw": 180, "pitch": 0, "hfov": 54, "aspect": 16 / 9}   # камера на севере смотрит на юг
    pl = P.placement(stand(), cam)
    assert pl["facing"] == "facing the camera" and pl["words"].startswith("in the centre of the frame, about 5 m")
    left = stand(); left["joints"] = {k: (x + 1.5, y, z) for k, (x, y, z) in left["joints"].items()}   # восток = слева в кадре
    assert P.placement(left, cam)["words"].startswith("on the left of the frame")
    side = stand(); side["forward"] = (1, 0)                   # смотрит на восток → в кадре налево
    assert P.placement(side, cam)["facing"] == "in profile, facing screen left"
    back = stand(); back["forward"] = (0, -1)
    assert P.placement(back, cam)["facing"] == "with the back to the camera"
    rows = P.describe([stand(), {**left, "tag": "@Trader"}], [], cam, {"@Abai": "a stocky man in a navy jacket"})
    assert rows[0]["text"].startswith("Abai (a stocky man in a navy jacket): standing")
    assert P.pose_tags(P.classify(stand(elbowL=(-0.25, 0, 1.7), wristL=(-0.27, 0, 1.95)))) == ["standing", "arm up"]

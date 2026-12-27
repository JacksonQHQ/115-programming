"""PoseRank 多視角骨架檢索；改寫使用者提供的多視角與近鄰重排方法。"""

import atexit
import csv
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
LANDMARK_COUNT = 33
XY_SIZE = LANDMARK_COUNT * 2
VISIBILITY_SIZE = LANDMARK_COUNT
WORLD_SIZE = LANDMARK_COUNT * 3
FEATURE_SIZE = XY_SIZE + VISIBILITY_SIZE + WORLD_SIZE
MAX_VIEWS = 4


@lru_cache(maxsize=2)
def detector(retry=False):
    import mediapipe as mp

    # OJ 會提供 POSE_MODEL。在自己的電腦也可以把模型放在程式旁。
    model = (
        Path(os.environ["POSE_MODEL"])
        if "POSE_MODEL" in os.environ
        else HERE / "pose_landmarker_lite.task"
    )
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=model.read_bytes()),
        num_poses=1,
        min_pose_detection_confidence=0.28 if retry else 0.5,
        min_pose_presence_confidence=0.32 if retry else 0.5,
    )
    engine = mp.tasks.vision.PoseLandmarker.create_from_options(options)
    atexit.register(engine.close)
    return engine


def detect_view(rgb):
    import mediapipe as mp

    # 將旋轉後偵測到的點還原。水平鏡像由 distance 的四種對應方式處理。
    for turns in (0, 1, 3, 2):
        data = np.ascontiguousarray(np.rot90(rgb, turns))
        result = detector().detect(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=data)
        )
        if result.pose_landmarks and result.pose_world_landmarks:
            points = result.pose_landmarks[0]
            xy = np.array([(p.x, p.y) for p in points], dtype=np.float32)
            visibility = np.array(
                [getattr(p, "visibility", 1.0) or 0.0 for p in points],
                dtype=np.float32,
            )
            world = np.array(
                [
                    (p.x, p.y, p.z)
                    for p in result.pose_world_landmarks[0]
                ],
                dtype=np.float32,
            )
            for _ in range(turns):
                xy = np.column_stack((1 - xy[:, 1], xy[:, 0]))
            # 水平和垂直座標都以影像高度為單位，減少不同畫幅造成的肢體比例變化。
            xy[:, 0] *= rgb.shape[1] / rgb.shape[0]
            return np.concatenate(
                (xy.ravel(), visibility, world.ravel())
            ).tolist()
    return []


def fallback(rgb):
    """偵測困難時降低模型門檻，按可見度和關節位置排除不可信的骨架。"""
    import mediapipe as mp

    h, w = rgb.shape[:2]
    im = Image.fromarray(rgb)
    im.thumbnail((960, 960))
    arr = np.asarray(im)
    best, quality = [], 0
    for turns in (0, 1, 3, 2):
        data = np.ascontiguousarray(np.rot90(arr[:, ::-1], turns))
        result = detector(True).detect(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=data)
        )
        if not result.pose_landmarks or not result.pose_world_landmarks:
            continue
        points = result.pose_landmarks[0]
        xy = np.array([(p.x, p.y) for p in points])
        visibility = np.array([p.visibility or 0.0 for p in points], dtype=np.float32)
        world = np.array(
            [(p.x, p.y, p.z) for p in result.pose_world_landmarks[0]],
            dtype=np.float32,
        )
        for _ in range(turns):
            xy = np.column_stack((1 - xy[:, 1], xy[:, 0]))
        xy[:, 0] = 1 - xy[:, 0]
        # 鏡像偵測後將左右標記交換。
        swap = [0, 4, 5, 6, 1, 2, 3, 8, 7, 10, 9] + [
            j for i in range(11, 33, 2) for j in (i + 1, i)
        ]
        xy = xy[swap]
        visibility = visibility[swap]
        world = world[swap]
        body = xy[11:29]
        inside = np.all((body >= -0.08) & (body <= 1.08), axis=1).mean()
        vis = np.mean(
            [
                points[i].visibility or 0
                for i in (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
            ]
        )
        if inside < 0.72 or vis < 0.48 or np.ptp(body, axis=0).max() < 0.18:
            continue
        if vis * inside > quality:
            quality = vis * inside
            xy[:, 0] *= w / h
            best = np.concatenate(
                (xy.ravel(), visibility, world.ravel())
            ).tolist()
        if quality > 0.86:
            break
    return best


# 只取鼻、肩、肘、腕、髖、膝、踝與腳尖，避免臉部密集座標主導距離。
POINTS = [0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 31, 32]
SWAP = [0, 2, 1, 4, 3, 6, 5, 8, 7, 10, 9, 12, 11, 14, 13]
START = [1, 2, 3, 4, 7, 8, 9, 10, 1, 2]
END = [3, 4, 5, 6, 9, 10, 11, 12, 7, 8]
WORLD_ANGLE_TRIPLETS = (
    (11, 13, 15), (12, 14, 16),
    (13, 11, 23), (14, 12, 24),
    (11, 23, 25), (12, 24, 26),
    (23, 25, 27), (24, 26, 28),
)
WORLD_ANGLE_SWAP = [1, 0, 3, 2, 5, 4, 7, 6]
WORLD_ANGLE_WEIGHTS = np.asarray([0.8, 0.8, 1.1, 1.1, 1.5, 1.5, 1.4, 1.4], dtype=np.float32)
POINT_CONFIDENCE_WEIGHTS = np.asarray(
    [0.25] + [1.0] * 12 + [0.7] * 2, dtype=np.float32
)
TOP_K = 45


def normalize(vectors):
    records = np.asarray(vectors, dtype=np.float32).reshape(-1, FEATURE_SIZE)
    xy = records[:, :XY_SIZE].reshape(-1, LANDMARK_COUNT, 2)[:, POINTS].copy()
    xy -= xy[:, :13].mean(axis=1, keepdims=True)
    scale = np.sqrt((xy[:, :13] ** 2).sum(axis=2).mean(axis=1))
    return xy / np.maximum(scale[:, None, None], 1e-6)


def describe(xy):
    # 方向向量的內積反映手肘與膝蓋彎曲程度，極短肢段降低權重。
    bones = xy[:, END] - xy[:, START]
    unit = bones / np.maximum(np.linalg.norm(bones, axis=2, keepdims=True), 0.18)
    bends = (unit[:, [0, 1, 4, 5]] * unit[:, [2, 3, 6, 7]]).sum(axis=2)
    # 手腕、腳踝和頭部的間距協助辨別雙手合十、雙腿分開等動作。
    gaps = np.linalg.norm(
        xy[:, [5, 11, 5, 6, 5, 6, 5, 6]] - xy[:, [6, 12, 0, 0, 11, 12, 12, 11]], axis=2
    )
    return tuple(
        np.ascontiguousarray(a, dtype=np.float32) for a in (xy, unit, bends, gaps)
    )


def world_angles(records):
    """從 MediaPipe 世界座標計算 3D 關節角，並保留每個角度的可見度信心。"""
    records = np.asarray(records, dtype=np.float32).reshape(-1, FEATURE_SIZE)
    visibility = np.clip(
        np.nan_to_num(records[:, XY_SIZE:XY_SIZE + VISIBILITY_SIZE], nan=0.0),
        0.0,
        1.0,
    )
    world = records[:, XY_SIZE + VISIBILITY_SIZE:].reshape(-1, LANDMARK_COUNT, 3)
    angles, confidence = [], []
    for first, joint, last in WORLD_ANGLE_TRIPLETS:
        left = world[:, first] - world[:, joint]
        right = world[:, last] - world[:, joint]
        denominator = np.linalg.norm(left, axis=1) * np.linalg.norm(right, axis=1)
        cosine = np.divide(
            np.einsum("ij,ij->i", left, right),
            denominator,
            out=np.zeros_like(denominator),
            where=denominator > 1e-8,
        )
        angles.append(np.arccos(np.clip(cosine, -1.0, 1.0)) / np.pi)
        confidence.append(
            np.minimum(
                np.minimum(visibility[:, first], visibility[:, joint]),
                visibility[:, last],
            )
        )
    return np.stack(angles, axis=1), np.stack(confidence, axis=1)


@lru_cache(maxsize=1)
def load_features(feature_path):
    """只索引完整的 33 點骨架。每張圖保留一至四組，檔名只出現一次。"""
    names, poses, mapping = [], [], []
    with open(feature_path, encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f)
        header = next(rows)
        n = (len(header) - 1) // FEATURE_SIZE
        if n < 1 or n > MAX_VIEWS or len(header) != n * FEATURE_SIZE + 1:
            raise ValueError("特徵欄位數錯誤")
        for row in rows:
            if len(row) != len(header):
                continue
            indexes = []
            for start in range(1, len(row), FEATURE_SIZE):
                fields = row[start : start + FEATURE_SIZE]
                if not all(fields):
                    continue
                pts = np.asarray(fields, dtype=np.float32)
                if (
                    not np.isfinite(pts).all()
                    or np.ptp(pts[:XY_SIZE].reshape(LANDMARK_COUNT, 2), axis=0).max() < 1e-6
                ):
                    continue
                indexes.append(len(poses))
                poses.append(pts)
            if indexes:
                names.append(row[0])
                mapping.append(indexes + [-1] * (n - len(indexes)))
    if not names:
        return [], None
    records = np.asarray(poses, dtype=np.float32)
    geometry = describe(normalize(records))
    visibility = records[:, XY_SIZE:XY_SIZE + VISIBILITY_SIZE][:, POINTS]
    angles, angle_confidence = world_angles(records)
    gallery = (geometry, visibility, angles, angle_confidence, records)
    return names, (gallery, np.asarray(mapping, dtype=np.int32).T)


def lengths(x):
    return np.sqrt(x[..., 0] ** 2 + x[..., 1] ** 2)


def planar_distance(target, gallery_geometry):
    """只用正規化 2D 骨架計算多關節幾何距離。"""
    coords_gallery, bones_gallery, bends_gallery, gaps_gallery = gallery_geometry
    target = np.asarray(target, dtype=np.float32).reshape(-1, len(POINTS), 2)
    best = np.full(len(coords_gallery), np.inf, dtype=np.float32)
    for points in (target, target[:, SWAP]):
        for sign in (1.0, -1.0):
            oriented = points.copy()
            oriented[:, 0] *= sign
            coords, bones, bends, gaps = describe(oriented)
            position = lengths(coords_gallery - coords).clip(max=1.6).mean(axis=1)
            direction = lengths(bones_gallery - bones).mean(axis=1)
            angle = np.abs(bends_gallery - bends).mean(axis=1)
            spread = np.abs(gaps_gallery - gaps).clip(max=1.6).mean(axis=1)
            best = np.minimum(
                best, position + 0.38 * direction + 0.14 * angle + 0.16 * spread
            )
    return best


def distance(target, gallery):
    """混合 visibility 加權的 2D 關節位置與 3D 世界座標關節角。"""
    geometry, gallery_vis, gallery_angles, gallery_angle_conf, _ = gallery
    record = np.asarray(target, dtype=np.float32).reshape(FEATURE_SIZE)
    points = normalize(record[None])[0]
    visibility = np.clip(
        record[XY_SIZE:XY_SIZE + VISIBILITY_SIZE][POINTS], 0.0, 1.0
    )
    target_angles, target_angle_conf = world_angles(record[None])
    target_angles = target_angles[0]
    target_angle_conf = target_angle_conf[0]
    best = np.full(len(gallery_vis), np.inf, dtype=np.float32)

    for swapped in (False, True):
        qpoints = points[SWAP] if swapped else points
        qvisibility = visibility[SWAP] if swapped else visibility
        qangles = target_angles[WORLD_ANGLE_SWAP] if swapped else target_angles
        qangle_conf = target_angle_conf[WORLD_ANGLE_SWAP] if swapped else target_angle_conf
        for sign in (1.0, -1.0):
            oriented = qpoints.copy()
            oriented[:, 0] *= sign
            coords, bones, bends, gaps = describe(oriented[None])

            point_conf = np.minimum(gallery_vis, qvisibility[None, :])
            point_weights = point_conf * POINT_CONFIDENCE_WEIGHTS[None, :]
            point_error = lengths(geometry[0] - coords)
            position = np.sum(point_error * point_weights, axis=1) / np.maximum(
                point_weights.sum(axis=1), 1e-6
            )
            direction = lengths(geometry[1] - bones).mean(axis=1)
            planar_angle = np.abs(geometry[2] - bends).mean(axis=1)
            spread = np.abs(geometry[3] - gaps).clip(max=1.6).mean(axis=1)
            planar = position + 0.38 * direction + 0.14 * planar_angle + 0.16 * spread

            confidence = np.minimum(gallery_angle_conf, qangle_conf[None, :])
            angle_weights = confidence * WORLD_ANGLE_WEIGHTS[None, :]
            angle_error = np.abs(gallery_angles - qangles[None, :])
            world_angle = np.sum(angle_error * angle_weights, axis=1) / np.maximum(
                angle_weights.sum(axis=1), 1e-6
            )
            best = np.minimum(best, 0.8 * planar + 0.2 * world_angle)
    return best


def choose_count(sorted_scores):
    """只有排名附近有明顯距離斷層時才調整回傳張數。"""
    if len(sorted_scores) < 60:
        return min(TOP_K, len(sorted_scores))
    gaps = np.diff(sorted_scores)
    k = np.arange(32, min(TOP_K, len(sorted_scores) - 1) + 1)
    if not len(k):
        return min(TOP_K, len(sorted_scores))
    # 越偏離預設的 45 張，要求的距離斷層越大。
    strength = gaps[k - 1] / (1 + np.abs(k - TOP_K) / 12)
    j = int(np.argmax(strength))
    if strength[j] > max(0.008, 3.2 * np.median(gaps[20:70])):
        return min(TOP_K, int(k[j]))
    return min(TOP_K, len(sorted_scores))


def unsupported(scores):
    """所有偵測結果都與最近鄰相距很遠，且前幾名和後段距離相近，才拒絕匹配。"""
    if scores.shape[1] < 90:
        return False
    closest = np.partition(scores, (0, 4, 89), axis=1)
    return bool(
        np.all((closest[:, 0] > 0.79) & (closest[:, 4] > 0.84 * closest[:, 89]))
    )


def neighbor_cost(xy, direct):
    """比較候選之間的姿勢，以共同近鄰輔助重排，避免孤立候選影響整體排名。"""

    def embed(x):
        coords, bones, angles, spans = describe(x)
        return np.concatenate(
            (
                coords.reshape(len(x), -1),
                0.64 * bones.reshape(len(x), -1),
                0.55 * angles,
                0.45 * spans,
            ),
            axis=1,
        )

    ref = embed(xy)
    norms = np.sum(ref * ref, axis=1)
    d2 = np.full((len(xy), len(xy)), np.inf)
    for perm in (xy, xy[:, SWAP]):
        for sign in (1, -1):
            alt = embed(perm * [sign, 1])
            trial = (
                norms[:, None] + np.sum(alt * alt, axis=1)[None, :] - 2 * (ref @ alt.T)
            )
            d2 = np.minimum(d2, trial)
    if len(xy) < 3:
        return np.tile(direct, (3, 1))
    np.fill_diagonal(d2, np.inf)
    # 同時比較緊密的局部姿勢群與較廣的近鄰，保留不同密度的候選。
    costs = []
    for size, step in ((18, 0.62), (8, 0.72), (32, 0.72)):
        k = min(size, len(xy) - 1)
        ids = np.argpartition(d2, k - 1, axis=1)[:, :k]
        local = np.take_along_axis(d2, ids, axis=1)
        probs = np.exp(-local / np.maximum(local.mean(1, keepdims=True), 1e-6))
        probs /= probs.sum(1, keepdims=True)
        cost = direct.copy()
        for _ in range(2):
            cost = (1 - step) * direct + step * (probs * cost[ids]).sum(1)
        costs.append(cost)
    return np.stack(costs)


def score_views(views, index):
    gallery, mapping = index[1]
    records = np.asarray(views, dtype=np.float32).reshape(-1, FEATURE_SIZE)
    inputs = normalize(records)
    scores = np.stack([distance(record, gallery) for record in records])
    # 四組查詢與四組圖庫偵測可各自比對，缺失的偵測保留空位。
    cost = scores[:, mapping]
    cost[:, mapping < 0] = np.inf
    return cost, inputs


def merge(cost, inputs):
    # 主要採用最相似的骨架，其次採用第二相似的骨架，避免其餘失準的視角拉高距離。
    best = cost.min(1)
    second = np.partition(cost, 1, axis=1)[:, 1] if cost.shape[1] > 1 else best
    second = np.where(np.isfinite(second), second, best)
    scores = (0.82 * best + 0.18 * second).astype(np.float64)
    if unsupported(scores):
        return None
    k = min(8, scores.shape[1])
    local = np.partition(scores, k - 1, axis=1)[:, :k].mean(1)
    # 偏好有圖庫近鄰支持且和其他偵測接近的查詢骨架。
    desc = describe(inputs)
    agreement = np.median([planar_distance(x[None], desc) for x in inputs], axis=1)
    logits = (
        -(local - local.min()) / 0.15
        - np.minimum(agreement - agreement.min(), 0.75) / 0.70
    )
    weights = np.exp(logits)
    weights /= weights.sum()
    direct = weights @ scores
    near = np.argsort(direct)[:150]
    means = (cost[:, :, near] * weights[:, None, None]).sum(0)
    orient = means.argmin(0)
    return near, direct[near], scores[:, near].min(0), orient


def prepare(views, index):
    if not views or not index[0]:
        return None
    return rerank(merge(*score_views(views, index)), index)


def rerank(merged, index):
    if merged is None:
        return None
    near, direct, minimum, orient = merged
    gallery, mapping = index[1]
    selected = mapping[orient, near]
    subset = (
        tuple(a[selected] for a in gallery[0]),
        gallery[1][selected],
        gallery[2][selected],
        gallery[3][selected],
        gallery[4][selected],
    )
    size = min(len(near), 10)
    d = np.array([distance(subset[4][i], subset) for i in range(size)])
    # 以最近的十張圖投票，再依鄰近骨架之間的距離調整後段排名。
    cohesion = np.median(d[:, :size], axis=1)
    votes = np.exp(
        -(direct[:size] - direct[0]) / 0.12 - (cohesion - cohesion.min()) / 0.23
    )
    consensus = np.average(d, axis=0, weights=votes)
    alpha = 0.48 * min(1.0, direct[0] / 0.4)
    base = (1 - alpha) * direct + alpha * consensus
    support = neighbor_cost(subset[0][0], base)
    return near, base, support, direct, minimum


PARAMS = (0.2, 0, 0.55, 1.3)


def select(pack, params):
    if not pack:
        return []
    near, base, support, direct, minimum = pack
    narrow, wide, bonus, cut = params
    smooth = 0.72
    support = (1 - narrow - wide) * support[0] + narrow * support[1] + wide * support[2]
    # 極相近的單一視角仍保有獨立的比對價值。
    correction = (direct - minimum) * np.clip(1 - minimum / 0.60, 0, 1)
    combined = (1 - smooth) * base + smooth * support - bonus * correction
    order = np.argsort(combined)
    count = choose_count(combined[order] / cut)
    # 保留原始距離與近鄰投票排出的前十名，後段再使用圖上的支持程度。
    original = np.argsort(base)[:10]
    tail = order[~np.isin(order, original)]
    return near[np.concatenate((original, tail))[:count]].tolist()


def rank(views, index):
    selected = select(prepare(views, index), PARAMS)
    # 評測規則要求重複檔名只計一次，且回傳數不得超過 45。
    return list(dict.fromkeys(index[0][j] for j in selected))[:TOP_K]


def rescue(rgb):
    """僅在原先偵測全部失敗時重試。加上留白並嘗試不同傾角。"""
    import mediapipe as mp

    h, w = rgb.shape[:2]
    side = int(max(w, h) * 1.24)
    x0, y0 = (w - side) / 2, (h - side) / 2
    canvas = Image.fromarray(rgb).transform(
        (512, 512),
        Image.Transform.EXTENT,
        (x0, y0, x0 + side, y0 + side),
        resample=Image.Resampling.BILINEAR,
        fillcolor=(135, 135, 135),
    )
    for deg in (0, 45, -45, 135, -135, 90, 180, -90):
        im = canvas.rotate(
            deg, resample=Image.Resampling.BILINEAR, fillcolor=(135, 135, 135)
        )
        data = np.ascontiguousarray(np.asarray(im))
        res = detector(True).detect(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=data)
        )
        if not res.pose_landmarks or not res.pose_world_landmarks:
            continue
        pts = res.pose_landmarks[0]
        visibility = np.array([p.visibility or 0.0 for p in pts], dtype=np.float32)
        world = np.array(
            [(p.x, p.y, p.z) for p in res.pose_world_landmarks[0]],
            dtype=np.float32,
        )
        vis = np.mean([pts[j].visibility or 0 for j in POINTS])
        if vis < 0.58:
            continue
        theta = np.radians(deg)
        c, s = np.cos(theta), np.sin(theta)
        xy = np.array([(p.x, p.y) for p in pts])
        xy = ((xy - 0.5) @ np.array([[c, s], [-s, c]]) + 0.5) * side + [x0, y0]
        body = xy[POINTS] / [w, h]
        if np.all((body >= -0.1) & (body <= 1.1), axis=1).mean() < 0.8:
            continue
        if np.ptp(body, axis=0).max() < 0.22:
            continue
        xy[:, 0] /= h
        xy[:, 1] /= h
        return np.concatenate((xy.ravel(), visibility, world.ravel())).tolist()
    return []


def padded(rgb, mirrored=False):
    """改變背景邊界，重新推估關節。座標會在比較前去除平移及尺度。"""
    h, w = rgb.shape[:2]
    factor = 1.20 if mirrored else 1.13
    width, height = (round(factor * w), round(factor * h))
    # 將畫面略往正方形調整，並限制偵測的輸入大小。
    side = max(width, height)
    width, height = (
        round(0.55 * width + 0.45 * side),
        round(0.55 * height + 0.45 * side),
    )
    ratio = 768 / side
    cw, ch = max(1, round(ratio * width)), max(1, round(ratio * height))
    iw, ih = max(1, round(ratio * w)), max(1, round(ratio * h))
    img = Image.fromarray(rgb).resize((iw, ih), Image.Resampling.BILINEAR)
    canvas = Image.new("RGB", (cw, ch), (147, 147, 147))
    canvas.paste(img, ((cw - iw) // 2, (ch - ih) // 2))
    a = np.asarray(canvas)
    return detect_view(a[:, ::-1] if mirrored else a)


def get_pose_views(image_path: str | Path) -> list[list[float]]:
    """供圖庫前處理使用：原圖、鏡像、補邊與補邊鏡像各取一組骨架。"""
    with Image.open(image_path) as image:
        rgb = np.asarray(image.convert("RGB"))
    views = [
        detect_view(rgb),
        detect_view(rgb[:, ::-1]),
        padded(rgb),
        padded(rgb, True),
    ]
    views = [view for view in views if view]
    if not views:
        fallback_view = fallback(rgb) or rescue(rgb)
        if fallback_view:
            views = [fallback_view]
    return views[:4]


def get_pose(image_path: str | Path) -> list[float]:
    """相容單視角呼叫；圖庫建檔請使用 get_pose_views。"""
    views = get_pose_views(image_path)
    return views[0] if views else []


def query(image_path: str, feature_path: str) -> list[str]:
    with Image.open(image_path) as image:
        rgb = np.asarray(image.convert("RGB"))
    views = [v for v in (detect_view(rgb), detect_view(rgb[:, ::-1])) if v]
    if not views:
        extra = fallback(rgb) or rescue(rgb)
        if extra:
            views = [extra]
    views.extend(v for v in (padded(rgb), padded(rgb, True)) if v)
    if not views:
        return []
    return rank(views, load_features(feature_path))


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        raise SystemExit("請輸入查詢圖片路徑")
    print(query(sys.argv[1], HERE / "features.csv"))

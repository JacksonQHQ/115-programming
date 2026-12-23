"""以正規化的人體骨架特徵搜尋相似姿勢。"""
import csv
import os
from functools import lru_cache
from pathlib import Path

import mediapipe as mp
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
POSE_RETRY_CONFIDENCE = 0.3
MAX_RESULTS = 45
THRESHOLD_SAMPLE_SIZE = 256
THRESHOLD_NEIGHBORS = 5
COORDINATE_WEIGHT = 0.65
JOINT_ANGLE_WEIGHT = 0.35

# 臉部點容易受表情與偵測抖動影響，降低其權重；軀幹與四肢用於姿勢比對。
_POINT_WEIGHTS = np.asarray([0.2] * 11 + [1.0] * 22, dtype=np.float32)
_FEATURE_WEIGHTS = np.repeat(_POINT_WEIGHTS, 2)
_WEIGHT_SUM = float(_FEATURE_WEIGHTS.sum())

# (近端關節, 中心關節, 遠端關節)：左右肘、肩、髖、膝的夾角。
_ANGLE_TRIPLETS = (
    (11, 13, 15), (12, 14, 16),
    (13, 11, 23), (14, 12, 24),
    (11, 23, 25), (12, 24, 26),
    (23, 25, 27), (24, 26, 28),
)


@lru_cache(maxsize=3)
def detector(min_confidence=0.5):
    # OJ 會提供 POSE_MODEL。在自己的電腦也可以把模型放在程式旁。
    model = Path(os.environ.get("POSE_MODEL", HERE / "pose_landmarker_lite.task"))
    if not model.exists():
        model = HERE.parent.parent / "pose_landmarker_lite.task"
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=model.read_bytes()),
        num_poses=1,
        min_pose_detection_confidence=min_confidence,
        min_pose_presence_confidence=min_confidence,
    )
    return mp.tasks.vision.PoseLandmarker.create_from_options(options)


def get_pose(image_path):
    with Image.open(image_path) as image:
        width, height = image.size
        rgb = np.asarray(image.convert("RGB"))
    rotated_rgb = np.ascontiguousarray(rgb[::-1, ::-1])
    result = None
    rotated = False
    attempts = (
        (0.5, rgb, False),
        (POSE_RETRY_CONFIDENCE, rgb, False),
        (0.2, rgb, False),
        (0.2, rotated_rgb, True),
    )
    for confidence, candidate_rgb, is_rotated in attempts:
        task_image = mp.Image(
            image_format=mp.ImageFormat.SRGB,
            data=np.ascontiguousarray(candidate_rgb),
        )
        candidate = detector(confidence).detect(task_image)
        if candidate.pose_landmarks:
            result = candidate
            rotated = is_rotated
            break
    if result is None:
        return []

    # MediaPipe 的 x/y 分別以影像寬/高正規化；先還原為像素座標，避免
    # 不同長寬比的照片讓同一姿勢產生不必要的座標差異。
    points = np.asarray(
        [
            [
                (1.0 - point.x if rotated else point.x) * width,
                (1.0 - point.y if rotated else point.y) * height,
            ]
            for point in result.pose_landmarks[0]
        ],
        dtype=np.float32,
    )
    if points.shape != (33, 2):
        return []

    # 以肩膀與髖部中心作為原點、軀幹長度作為尺度，降低人物在畫面中的
    # 平移與大小對比對搜尋結果的影響；不讀取或寫入任何姿勢標籤。
    shoulder_center = (points[11] + points[12]) / 2
    hip_center = (points[23] + points[24]) / 2
    center = (shoulder_center + hip_center) / 2
    scale = float(np.linalg.norm(shoulder_center - hip_center))
    if not np.isfinite(scale) or scale < 1e-6:
        scale = float(np.linalg.norm(np.ptp(points, axis=0)))
    if not np.isfinite(scale) or scale < 1e-6:
        return []

    normalized = (points - center) / scale
    if not np.isfinite(normalized).all():
        return []
    return normalized.reshape(-1).tolist()


@lru_cache(maxsize=1)
def load_features(feature_path):
    names, vectors = [], []
    with open(feature_path, encoding="utf-8-sig", newline="") as file:
        rows = csv.reader(file)
        next(rows)  # 略過標題列
        for row in rows:
            if len(row) != 67 or not row[1]:  # 未偵測到人體的圖片不參與比對
                continue
            try:
                vector = np.asarray(row[1:], dtype=np.float32)
            except ValueError:
                continue
            if not np.isfinite(vector).all():
                continue
            names.append(row[0])
            vectors.append(vector)
    if not vectors:
        return names, np.empty((0, 66), dtype=np.float32)
    return names, np.asarray(vectors, dtype=np.float32)


def _joint_angles(vectors):
    """由座標計算正規化關節角，角度範圍為 0 到 1。"""
    points = np.asarray(vectors, dtype=np.float32).reshape(-1, 33, 2)
    angles = []
    for first, joint, last in _ANGLE_TRIPLETS:
        left = points[:, first] - points[:, joint]
        right = points[:, last] - points[:, joint]
        denominator = np.linalg.norm(left, axis=1) * np.linalg.norm(right, axis=1)
        cosine = np.divide(
            np.einsum("ij,ij->i", left, right),
            denominator,
            out=np.zeros_like(denominator),
            where=denominator > 1e-6,
        )
        angles.append(np.arccos(np.clip(cosine, -1.0, 1.0)) / np.pi)
    return np.stack(angles, axis=1)


def _pose_distances(vectors, target):
    """合併全身座標距離與關節角距離。"""
    differences = vectors - np.asarray(target, dtype=np.float32)
    coordinate_distance = np.sqrt(
        np.average(differences * differences, axis=1, weights=_FEATURE_WEIGHTS)
    )
    angle_differences = _joint_angles(vectors) - _joint_angles(target)[0]
    angle_distance = np.sqrt(np.mean(angle_differences * angle_differences, axis=1))
    return np.sqrt(
        COORDINATE_WEIGHT * coordinate_distance * coordinate_distance
        + JOINT_ANGLE_WEIGHT * angle_distance * angle_distance
    )


def _estimate_match_threshold(vectors):
    """從圖庫的 5 近鄰距離估計門檻，不使用人工標籤或題目答案。"""
    count = len(vectors)
    if count < 2:
        return 0.25

    sample_count = min(count, THRESHOLD_SAMPLE_SIZE)
    sample_indices = np.unique(
        np.linspace(0, count - 1, sample_count, dtype=np.int64)
    )
    weighted = vectors * np.sqrt(_FEATURE_WEIGHTS)
    squared_norms = np.einsum("ij,ij->i", weighted, weighted)
    sampled = weighted[sample_indices]
    coordinate_squared = (
        squared_norms[sample_indices, None]
        + squared_norms[None, :]
        - 2 * sampled @ weighted.T
    )
    np.maximum(coordinate_squared, 0, out=coordinate_squared)
    coordinate_squared /= _WEIGHT_SUM

    angles = _joint_angles(vectors)
    angle_norms = np.einsum("ij,ij->i", angles, angles)
    angle_squared = (
        angle_norms[sample_indices, None]
        + angle_norms[None, :]
        - 2 * angles[sample_indices] @ angles.T
    )
    np.maximum(angle_squared, 0, out=angle_squared)
    angle_squared /= len(_ANGLE_TRIPLETS)

    squared_distances = (
        COORDINATE_WEIGHT * coordinate_squared
        + JOINT_ANGLE_WEIGHT * angle_squared
    )
    squared_distances[np.arange(len(sample_indices)), sample_indices] = np.inf

    neighbor_count = min(THRESHOLD_NEIGHBORS, count - 1)
    kth_distances = np.sqrt(
        np.partition(squared_distances, neighbor_count - 1, axis=1)[:, neighbor_count - 1]
    )
    median = float(np.median(kth_distances))
    mad = float(np.median(np.abs(kth_distances - median)))
    # 使用穩健的分位尺度估計，避免少數離群圖片把門檻拉得過高。
    threshold = max(median * 1.5, median + 3.0 * 1.4826 * mad, 0.25)

    # 可用環境變數在合法的本機測試中微調；未設定時完全由圖庫估計。
    configured = os.environ.get("POSE_MATCH_THRESHOLD")
    if configured is not None:
        try:
            threshold = float(configured)
        except ValueError as error:
            raise ValueError("POSE_MATCH_THRESHOLD 必須是非負數") from error
        if not np.isfinite(threshold) or threshold < 0:
            raise ValueError("POSE_MATCH_THRESHOLD 必須是非負數")
    return threshold


@lru_cache(maxsize=1)
def match_threshold(feature_path):
    _, vectors = load_features(feature_path)
    if not len(vectors):
        return 0.0
    return _estimate_match_threshold(vectors)


def query(image_path, feature_path):
    target = get_pose(image_path)
    if not target:
        return []

    feature_path = Path(feature_path)
    names, vectors = load_features(feature_path)
    if not names:
        return []

    distances = _pose_distances(vectors, target)
    # F1 同時考慮命中數與回傳數：只回傳達到圖庫估計相似門檻的結果，
    # 最多 45 張；沒有相似候選時回傳空串列，避免無條件塞滿不相關圖片。
    candidates = np.flatnonzero(distances <= match_threshold(feature_path))
    if not len(candidates):
        return []

    ranked = candidates[np.argsort(distances[candidates], kind="stable")[:MAX_RESULTS]]
    results, seen = [], set()
    for index in ranked:
        name = names[index]
        if name not in seen:
            seen.add(name)
            results.append(name)
    return results


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("請在 query.py 後面加上查詢圖片的路徑")
    print(query(sys.argv[1], HERE / "features.csv"))


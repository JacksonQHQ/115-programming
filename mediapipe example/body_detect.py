from io import BytesIO
from pathlib import Path
from urllib.request import urlopen

import mediapipe as mp
import numpy as np
import streamlit as st
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from mediapipe.tasks import python
from mediapipe.tasks.python import vision


APP_DIR = Path(__file__).resolve().parent
MODEL_PATH = APP_DIR / "pose_landmarker_lite.task"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
MIN_LANDMARK_VISIBILITY = 0.3
POSE_COLORS = (
    (40, 220, 90),
    (255, 170, 40),
    (60, 180, 255),
    (230, 80, 220),
    (255, 220, 50),
)

st.set_page_config(page_title="MediaPipe 人體骨架偵測", page_icon="🧍", layout="wide")
st.title("MediaPipe 人體骨架偵測")
st.caption("載入一張圖片，即可在右側預覽新版 MediaPipe Tasks 偵測到的人體骨架。")


def ensure_pose_model() -> Path:
    """若模型不存在，下載官方 Pose Landmarker Lite 模型。"""
    if not MODEL_PATH.exists():
        with st.spinner("正在下載 MediaPipe 人體骨架模型……"):
            with urlopen(MODEL_URL, timeout=60) as response:
                model_data = response.read()
            if not model_data:
                raise RuntimeError("下載到的模型檔是空的。")
            MODEL_PATH.write_bytes(model_data)
    return MODEL_PATH


@st.cache_resource(show_spinner=False)
def create_pose_landmarker(model_path: str):
    """建立並快取 Image 模式的 Pose Landmarker，避免每次重跑都重載模型。"""
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.IMAGE,
        num_poses=5,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return vision.PoseLandmarker.create_from_options(options)


def draw_pose_landmarks(image: Image.Image, poses) -> Image.Image:
    """在 RGB PIL 圖片上繪製每個偵測到的人體骨架。"""
    annotated = image.copy()
    draw = ImageDraw.Draw(annotated)
    width, height = annotated.size
    line_width = max(2, round(min(width, height) * 0.004))
    point_radius = max(3, round(min(width, height) * 0.006))
    connections = vision.PoseLandmarksConnections.POSE_LANDMARKS

    for pose_index, landmarks in enumerate(poses):
        color = POSE_COLORS[pose_index % len(POSE_COLORS)]
        points = []
        for landmark in landmarks:
            visibility = landmark.visibility
            if visibility is None or visibility >= MIN_LANDMARK_VISIBILITY:
                x = round(landmark.x * (width - 1))
                y = round(landmark.y * (height - 1))
                points.append((x, y))
            else:
                points.append(None)

        # 先畫骨架連線，再畫關節點，讓節點清晰可見。
        for connection in connections:
            start = points[connection.start]
            end = points[connection.end]
            if start is not None and end is not None:
                draw.line((start, end), fill=color, width=line_width)

        for point in points:
            if point is None:
                continue
            x, y = point
            draw.ellipse(
                (
                    x - point_radius,
                    y - point_radius,
                    x + point_radius,
                    y + point_radius,
                ),
                fill=(255, 70, 70),
                outline=(255, 255, 255),
                width=max(1, line_width // 2),
            )

    return annotated


uploaded_file = st.file_uploader(
    "載入圖片",
    type=("jpg", "jpeg", "png", "webp", "bmp"),
    accept_multiple_files=False,
    help="選擇含有人體的圖片；首次偵測時需要網路下載模型。",
)

st.divider()
left_column, right_column = st.columns(2, gap="large")

with left_column:
    st.subheader("原始圖片")

with right_column:
    st.subheader("人體骨架偵測結果")

if uploaded_file is None:
    with left_column:
        st.info("按上方「載入圖片」選擇圖片。")
    with right_column:
        st.info("載入圖片後，這裡會顯示骨架偵測結果。")
else:
    try:
        original_image = ImageOps.exif_transpose(
            Image.open(BytesIO(uploaded_file.getvalue()))
        ).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as error:
        st.error(f"無法讀取這張圖片：{error}")
    else:
        with left_column:
            st.image(original_image, width="stretch")

        try:
            model_path = ensure_pose_model()
            landmarker = create_pose_landmarker(str(model_path))
            image_array = np.asarray(original_image)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_array)
            detection_result = landmarker.detect(mp_image)
            annotated_image = draw_pose_landmarks(
                original_image, detection_result.pose_landmarks
            )
        except Exception as error:
            with right_column:
                st.error(f"人體骨架偵測失敗：{error}")
        else:
            with right_column:
                st.image(annotated_image, width="stretch")
                person_count = len(detection_result.pose_landmarks)
                if person_count:
                    st.caption(f"偵測到 {person_count} 個人體骨架。")
                else:
                    st.info("沒有偵測到人體；右側目前顯示原始圖片。")

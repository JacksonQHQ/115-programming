"""讀取學生圖庫，建立正規化姿勢特徵並產生 OJ 上傳檔。"""
import argparse
import csv
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

try:
    from query import get_pose
except ModuleNotFoundError as error:
    if error.name in {"mediapipe", "numpy", "PIL"}:
        raise SystemExit(
            f"缺少必要套件：{error.name}。請使用 iem_python Conda 環境執行；"
            "執行方式請參考 README.md。"
        ) from error
    raise

HERE = Path(__file__).resolve().parent
IMAGES = HERE.parent / "PoseRank-Student" / "student" / "images"
FEATURE_COUNT = 33 * 2


def preprocess(folder):
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise SystemExit(
            f"圖片資料夾不存在：{folder.resolve()}\n"
            '請先解壓縮學生圖片，或執行：python preprocessing.py "圖片資料夾路徑"'
        )

    images = sorted(
        (image for image in folder.iterdir()
         if image.is_file() and image.suffix.lower() in {".jpg", ".jpeg"}),
        key=lambda image: image.name.casefold(),
    )
    if not images:
        raise SystemExit(f"資料夾內找不到 JPG/JPEG 圖片：{folder.resolve()}")

    columns = ["filename"]
    for i in range(33):
        columns.extend([f"x{i}", f"y{i}"])

    features_path = HERE / "features.csv"
    submission_path = HERE / "submission.zip"
    temporary_features = HERE / "features.csv.tmp"
    temporary_submission = HERE / "submission.zip.tmp"
    no_pose = 0
    try:
        with open(temporary_features, "w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(columns)
            for count, image in enumerate(images, 1):
                vector = get_pose(image)
                if not vector:
                    no_pose += 1
                    vector = [""] * FEATURE_COUNT
                elif len(vector) != FEATURE_COUNT:
                    raise SystemExit(
                        f"姿勢特徵格式錯誤：{image.name} 應有 {FEATURE_COUNT} 個座標，"
                        f"實際取得 {len(vector)} 個。"
                    )
                writer.writerow([image.name] + vector)
                if count % 250 == 0 or count == len(images):
                    print(f"{count}/{len(images)}，未取得姿勢關鍵點 {no_pose} 張", flush=True)

        with ZipFile(temporary_submission, "w", ZIP_DEFLATED) as package:
            package.write(HERE / "query.py", "query.py")
            package.write(temporary_features, "features.csv")

        # 全部成功後才取代正式檔，避免中途錯誤留下不完整的 features.csv。
        temporary_features.replace(features_path)
        temporary_submission.replace(submission_path)
    finally:
        temporary_features.unlink(missing_ok=True)
        temporary_submission.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "image_folder",
        nargs="?",
        type=Path,
        default=IMAGES,
        help=f"學生 JPG/JPEG 圖片資料夾（預設：{IMAGES}）",
    )
    args = parser.parse_args()
    preprocess(args.image_folder)


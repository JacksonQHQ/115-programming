# 115-programming
2026/10/17

## MediaPipe 人體骨架偵測

從專案根目錄啟動 Streamlit 網頁應用程式：

```powershell
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python streamlit run "mediapipe example/body_detect.py"
```

首次載入圖片時，程式會下載官方 Pose Landmarker Lite 模型至 `mediapipe example/pose_landmarker_lite.task`，因此需要網路連線。左側顯示原圖，右側顯示人體骨架偵測結果。

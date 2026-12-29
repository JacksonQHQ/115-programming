# 人體姿勢相似搜尋課堂範例

## 上傳示範

登入 PoseRank 後，選擇 submission.zip 上傳。這個 ZIP 最上層只有 query.py 和 features.csv。老師可在「示範上傳」看到平時結果，學生從「評測首頁」提交。範例沒有圖形介面。

## 在自己的電腦執行

在這個資料夾開啟 PowerShell。使用 `iem_python` Conda 環境（Python 3.12），先從課程網站取得學生版圖片，解壓縮到自己的電腦。請勿再散布課程圖片。預設圖片位置是專案根目錄下的 `PoseRank-Student\student\images`；若圖片已放在該位置，可直接執行以下指令。

```powershell
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python python preprocessing.py
```

評測容器使用 Python 3.12、MediaPipe 1.0.1、NumPy 2.5.3、OpenCV 5.0.0.93 和 Pillow 12.3，且不可連網；查詢程式透過 `POSE_MODEL` 環境變數讀取 Lite 模型。提交 ZIP 不要包含模型、第三方套件或圖片。

若圖片放在其他位置，將路徑作為參數傳入。本機執行時可將 `pose_landmarker_lite.task` 放在 `query.py` 旁；評測容器則使用 `POSE_MODEL` 指定模型路徑。

```powershell
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python python preprocessing.py "D:\student\images"
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python python query.py "D:\query.jpg"
```

preprocessing.py 每張圖建立一列，最多儲存 4 組骨架特徵（原圖、鏡像、補邊、補邊鏡像），每組含 33 點 x/y、visibility 和世界座標 x/y/z，features.csv 共 793 欄。各視角都由 MediaPipe 動態偵測，沒有標籤。偵測失敗的視角留白；全部失敗時保留檔名並留白。重新執行會更新 features.csv 和 submission.zip；若處理中途失敗，會保留前一次完整輸出。

query.py 會比對多視角的核心關節座標、肢體方向、彎曲角、肢體間距，以及 visibility 加權的 3D 世界座標關節角；左右鏡像也會納入比對，並以候選近鄰一致性調整排序。相似門檻與回傳數都依骨架距離動態計算；目前測試版最多回傳 42 個不重複檔名，沒有相似姿勢時回傳空串列。程式不使用題目答案或人工標籤；OJ 的每題 F1 仍由評測網站依正解計算。

修改 query.py 後，記得把新版本與 features.csv 重新打包。別把整個教材包、模型或圖片傳到評測網站。若改變特徵格式，請重新執行前處理。


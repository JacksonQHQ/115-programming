# 人體姿勢相似搜尋課堂範例

## 上傳示範

登入 PoseRank 後，選擇 submission.zip 上傳。這個 ZIP 最上層只有 query.py 和 features.csv。老師可在「示範上傳」看到平時結果，學生從「評測首頁」提交。範例沒有圖形介面。

## 在自己的電腦執行

在這個資料夾開啟 PowerShell。使用 `iem_python` Conda 環境（Python 3.12），先從課程網站取得學生版圖片，解壓縮到自己的電腦。請勿再散布課程圖片。預設圖片位置是專案根目錄下的 `PoseRank-Student\student\images`；若圖片已放在該位置，可直接執行以下指令。

```powershell
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python python preprocessing.py
```

若提示缺少 `mediapipe`、`numpy` 或 `PIL`，請確認不是直接呼叫系統的 `python`；套件必須安裝在 `iem_python` 環境中。需要安裝時可執行：

```powershell
C:\Users\user\anaconda3\Scripts\conda.exe install -n iem_python -c conda-forge mediapipe numpy pillow
```

若圖片放在其他位置，將路徑作為參數傳入。模型檔 `pose_landmarker_lite.task` 須與兩個程式放在一起。

```powershell
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python python preprocessing.py "D:\student\images"
C:\Users\user\anaconda3\Scripts\conda.exe run -n iem_python python query.py "D:\query.jpg"
```

preprocessing.py 會讀取指定資料夾下的 JPG，以 33 個姿勢關鍵點建立 features.csv。座標會依肩膀／髖部中心與軀幹長度正規化，降低人物在畫面中的平移、大小與圖片長寬比對比對結果的影響。姿勢模型先以預設信心門檻偵測；若沒有產生關鍵點，會依序降低門檻重試，最後再以 0.2 門檻測試旋轉 180 度的圖片。重試仍失敗的圖片會保留檔名、座標留白；這代表模型未取得姿勢關鍵點，不等於圖片中一定沒有人。重新執行會更新 features.csv 和 submission.zip；若處理中途失敗，會保留前一次完整輸出。

query.py 讀取一張查詢圖片，以正規化骨架座標與 8 個主要關節角的加權距離比對圖庫，並依圖庫近鄰距離估計相似門檻；只回傳門檻內最多 45 個不重複檔名，沒有符合者或查詢圖片偵測不到人體時回傳空串列。此作法以姿勢特徵搜尋，不使用題目答案或人工標籤；OJ 的每題 F1 仍由評測網站依正解計算。

修改 query.py 後，記得把新版本與 features.csv 重新打包。別把整個教材包、模型或圖片傳到評測網站。若改變特徵格式，請重新執行前處理。


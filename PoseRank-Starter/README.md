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

preprocessing.py 會讀取指定資料夾下的 JPG，以 33 個點的 x、y 座標建立 features.csv。姿勢模型先以預設信心門檻偵測；若沒有產生關鍵點，會再以 0.3 門檻重試一次。重試仍失敗的圖片會保留檔名、座標留白；這代表模型未取得姿勢關鍵點，不等於圖片中一定沒有人。重新執行會覆寫 features.csv 和 submission.zip。

query.py 讀取一張查詢圖片，取 66 個座標值，計算歐氏距離並列出最接近的 45 個檔名。查詢圖片偵測不到人體時回傳空串列。這個版本沒有另外判斷圖庫是否有相同姿勢。

修改 query.py 後，記得把新版本與 features.csv 重新打包。別把整個教材包、模型或圖片傳到評測網站。若改變特徵格式，請重新執行前處理。


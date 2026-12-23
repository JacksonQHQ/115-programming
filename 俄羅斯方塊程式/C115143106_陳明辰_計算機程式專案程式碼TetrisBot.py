"""單一檔案啟動 Tetris 網頁內建 AI；只用 Python 標準函式庫，無需座標。"""


import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile 
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit




if sys.platform == "win32":
    import winreg
else:
    winreg = None




GAME_URL = "https://play.tetris.com/"
BROWSER_START_TIMEOUT = 30
GAME_TARGET_TIMEOUT = 60
GAME_INIT_TIMEOUT = 90
GAME_START_TIMEOUT = 10
HTTP_TIMEOUT = 5
WEBSOCKET_TIMEOUT = 15
POLL_INTERVAL = 0.5
MONITOR_INTERVAL = 0.5
GAME_SPEED_MULTIPLIER = 4
LATE_GAME_START_LEVEL = 12
LATE_GAME_SPEED_MULTIPLIER = 1
BOOSTED_GAME_SPEED_START_LEVEL = 10
BOOSTED_GAME_SPEED_END_LEVEL = 16
BOOSTED_GAME_SPEED_MULTIPLIER = 2
GAME_SCORE_MULTIPLIER = 1
SCORE_RECORD_DELAY_SECONDS = 120
SCORE_RECORD_FILE = Path(__file__).with_name("tetris_2min_scores.jsonl")
# 偏重多行清除與四消，同時保留避洞、控高的懲罰，降低盲目堆塔風險。
AI_STRATEGY = {
    "singleLineClear": 100,
    "doubleLineClear": 300,
    "tripleLineClear": 650,
    "tetrisLineClear": 1400,
    "perRowFit": 6,
    "perCave": -90,
    "holeCheckDepthLimit": 12,
    "perHole": -250,
    "perCoveredISlotDepth": -60,
    "coveredISlotMaxTopDepth": 4,
    "maxMinoYMultiplier": -18,
}
# 固定且縮短動作等待，避免高堆疊時控制延遲過久。
AI_ACTION_TIMING = {
    "firstActionMinDelayMSEC": 120,
    "firstActionMaxDelayMSEC": 120,
    "actionPreDelayMSEC": 50,
}
LATE_GAME_ACTION_TIMING = {
    "firstActionMinDelayMSEC": 20,
    "firstActionMaxDelayMSEC": 20,
    "actionPreDelayMSEC": 30,
}
AI_USE_HOLD = True
# 每個落點往後搜尋兩塊，搭配寬度 4 的 beam，避免全深度窮舉拖慢遊戲。
AI_LOOKAHEAD_DEPTH = 2
AI_LOOKAHEAD_BEAM_WIDTH = 4
AI_LOOKAHEAD_DISCOUNT = 0.75
AI_READY_EXPRESSION = r"""(() => {
  const frame = document.getElementById("tetris-game-iframe");
  const gameWindow = frame && frame.contentWindow;
  const app = gameWindow && gameWindow.mBPSApp;
  if (!app || typeof app.setIsAIAutoModeOn !== "function") return null;


  const appConfig = typeof app.x1204575278780102846x === "function"
    ? app.x1204575278780102846x()
    : null;
  const evaluation = appConfig
    && typeof appConfig.getDictionaryWithKeyStringPath === "function"
    && appConfig.getDictionaryWithKeyStringPath(
    "gameMgr.game.players.player-base.playerComponents.control.params.AIInput.evaluation"
  );
  const canConfigureStrategy = evaluation
    && typeof evaluation.setIntValueWithKeyString === "function"
    && typeof evaluation.toJSONString === "function";
  if (canConfigureStrategy) {
    for (const [name, value] of Object.entries(__AI_STRATEGY__)) {
      evaluation.setIntValueWithKeyString(name, value);
    }
  }
  const evaluationValues = canConfigureStrategy
    ? JSON.parse(evaluation.toJSONString())
    : {};
  const strategyApplied = Boolean(
    canConfigureStrategy && Object.entries(__AI_STRATEGY__).every(
      ([name, value]) => evaluationValues[name] === value
    )
  );
  const scoreParams = appConfig
    && typeof appConfig.getDictionaryWithKeyStringPath === "function"
    && appConfig.getDictionaryWithKeyStringPath(
    "gameMgr.game.players.player-base.playerComponents.score.params"
  );
  const canConfigureScore = scoreParams
    && typeof scoreParams.setIntValueWithKeyString === "function"
    && typeof scoreParams.toJSONString === "function";
  if (canConfigureScore) {
    scoreParams.setIntValueWithKeyString("scoreMultiplier", __GAME_SCORE_MULTIPLIER__);
  }
  const scoreValues = canConfigureScore ? JSON.parse(scoreParams.toJSONString()) : {};
  const scoreMultiplierApplied = Boolean(
    canConfigureScore && scoreValues.scoreMultiplier === __GAME_SCORE_MULTIPLIER__
  );
  const aiInput = appConfig
    && typeof appConfig.getDictionaryWithKeyStringPath === "function"
    && appConfig.getDictionaryWithKeyStringPath(
    "gameMgr.game.players.player-base.playerComponents.control.params.AIInput"
  );
  const canConfigureTiming = aiInput
    && typeof aiInput.setIntValueWithKeyString === "function"
    && typeof aiInput.toJSONString === "function";
  if (canConfigureTiming) {
    for (const [name, value] of Object.entries(__AI_ACTION_TIMING__)) {
      aiInput.setIntValueWithKeyString(name, value);
    }
  }
  const aiInputValues = canConfigureTiming ? JSON.parse(aiInput.toJSONString()) : {};
  const aiControlsApplied = Boolean(
    canConfigureTiming
      && Object.entries(__AI_ACTION_TIMING__).every(
      ([name, value]) => aiInputValues[name] === value
    )
  );


  const previousGameSpeed = app.mTimeScale;
  app.mTimeScale = __GAME_SPEED__;
  const canvas = gameWindow.document.querySelector("#GameCanvas");
  const director = gameWindow.cc && gameWindow.cc.director;
  const scene = director && director.getScene();
  const canvasNode = scene && scene.children
    && scene.children.find((node) => node.name === "Canvas");
  const menuReady = Boolean(
    canvasNode && canvasNode.children
    && canvasNode.children.some((node) => node.name === "mainMenu-rootView")
  );
  if (!canvas || !menuReady) {
    return {
      enabled: app.getIsAIAutoModeOn(),
      canvasFound: Boolean(canvas),
      menuReady,
      strategyApplied,
      scoreMultiplierApplied,
      aiControlsApplied,
      gameSpeed: app.mTimeScale,
      speedChanged: previousGameSpeed !== app.mTimeScale,
    };
  }
  app.setIsAIAutoModeOn(true);
  frame.focus();
  gameWindow.focus();
  if (typeof gameWindow.takeKeyboardFocus === "function") {
    gameWindow.takeKeyboardFocus();
  } else {
    canvas.focus();
  }
  return {
    enabled: app.getIsAIAutoModeOn(),
    canvasFound: Boolean(canvas),
    menuReady,
    strategyApplied,
    scoreMultiplierApplied,
    aiControlsApplied,
    gameSpeed: app.mTimeScale,
    speedChanged: previousGameSpeed !== app.mTimeScale,
  };
})()"""
GAME_STARTED_EXPRESSION = r"""(() => {
  const frame = document.getElementById("tetris-game-iframe");
  const gameWindow = frame && frame.contentWindow;
  const scene = gameWindow && gameWindow.cc && gameWindow.cc.director
    && gameWindow.cc.director.getScene();
  const canvasNode = scene && scene.children
    && scene.children.find((node) => node.name === "Canvas");
  return Boolean(
    canvasNode && canvasNode.children
    && canvasNode.children.some((node) => node.name === "game-rootView")
  );
})()"""
GAME_TIMER_INSTALL_EXPRESSION = r"""(() => {
  const frame = document.getElementById("tetris-game-iframe");
  const gameWindow = frame && frame.contentWindow;
  const scene = gameWindow && gameWindow.cc && gameWindow.cc.director
    && gameWindow.cc.director.getScene();
  const canvasNode = scene && scene.children
    && scene.children.find((node) => node.name === "Canvas");
  const gameStarted = Boolean(
    canvasNode && canvasNode.children
    && canvasNode.children.some((node) => node.name === "game-rootView")
  );
  if (!gameStarted) return { ready: false };

  const stateKey = "__tetrisTwoMinuteScoreTimer";
  const existingState = window[stateKey];
  if (existingState && Number.isFinite(existingState.startedAt)) {
    return { ready: true, startedAt: existingState.startedAtISO };
  }

  const panel = document.createElement("div");
  panel.setAttribute("role", "status");
  panel.style.cssText = [
    "position:fixed",
    "top:14px",
    "right:14px",
    "z-index:2147483647",
    "box-sizing:border-box",
    "min-width:220px",
    "padding:10px 14px",
    "border:1px solid rgba(255,255,255,.35)",
    "border-radius:8px",
    "background:rgba(0,0,0,.88)",
    "color:#fff",
    "font:600 16px/1.5 system-ui,sans-serif",
    "text-align:left",
    "pointer-events:none",
    "box-shadow:0 2px 12px rgba(0,0,0,.4)",
  ].join(";");
  const timerText = document.createElement("div");
  const scoreText = document.createElement("div");
  timerText.textContent = "遊戲時間 00:00 / 02:00";
  scoreText.textContent = "2 分鐘分數：等待記錄";
  panel.append(timerText, scoreText);
  document.body.appendChild(panel);

  const state = {
    startedAt: performance.now(),
    startedAtISO: new Date().toISOString(),
    recorded: false,
    score: null,
    recordedAt: null,
    elapsedMilliseconds: null,
  };
  window[stateKey] = state;

  function readCurrentScore() {
    const app = gameWindow && gameWindow.mBPSApp;
    const sceneManager = app && typeof app.getSceneMgr === "function"
      ? app.getSceneMgr()
      : null;
    const gameScene = sceneManager && sceneManager.getManagedScene("game");
    const gameManager = gameScene && typeof gameScene.getGameMgr === "function"
      ? gameScene.getGameMgr()
      : null;
    const game = gameManager && typeof gameManager.getGame === "function"
      ? gameManager.getGame()
      : null;
    const player = game && typeof game.getPlayerAtIndex === "function"
      ? game.getPlayerAtIndex(0)
      : null;
    const components = player && player.mComponents && player.mComponents.mObjects;
    const scoreComponent = components && components.find(
      (component) => typeof component.mScore === "number"
    );
    return scoreComponent ? scoreComponent.mScore : null;
  }

  function formatElapsed(milliseconds) {
    const totalSeconds = Math.floor(milliseconds / 1000);
    const minutes = String(Math.floor(totalSeconds / 60)).padStart(2, "0");
    const seconds = String(totalSeconds % 60).padStart(2, "0");
    return `${minutes}:${seconds}`;
  }

  function update() {
    const elapsed = Math.max(0, performance.now() - state.startedAt);
    timerText.textContent = `遊戲時間 ${formatElapsed(elapsed)} / 02:00`;

    if (!state.recorded && elapsed >= __SCORE_RECORD_DELAY_MS__) {
      const score = readCurrentScore();
      state.score = Number.isFinite(score) ? score : null;
      state.recordedAt = new Date().toISOString();
      state.elapsedMilliseconds = Math.round(elapsed);
      state.recorded = true;
      scoreText.textContent = state.score === null
        ? "2 分鐘分數：無法讀取"
        : `2 分鐘分數：${state.score.toLocaleString("zh-TW")}`;
    }

    requestAnimationFrame(update);
  }

  requestAnimationFrame(update);
  return { ready: true, startedAt: state.startedAtISO };
})()"""
GAME_TIMER_STATUS_EXPRESSION = r"""(() => {
  const state = window.__tetrisTwoMinuteScoreTimer;
  if (!state) return { ready: false, recorded: false };
  return {
    ready: true,
    recorded: state.recorded,
    score: state.score,
    startedAt: state.startedAtISO,
    recordedAt: state.recordedAt,
    elapsedMilliseconds: state.elapsedMilliseconds,
  };
})()"""
BACKGROUND_MUSIC_MUTE_EXPRESSION = r"""(() => {
  const frame = document.getElementById("tetris-game-iframe");
  const gameWindow = frame && frame.contentWindow;

  let musicMuted = false;
  let audioEngine = null;
  try {
    audioEngine = gameWindow && gameWindow.cc && gameWindow.cc.audioEngine;
  } catch (error) {
    // 跨來源 iframe 無法讀取遊戲引擎時，仍嘗試靜音外層頁面的背景音樂。
  }
  if (audioEngine) {
    try {
      if (typeof audioEngine.setMusicVolume === "function") {
        audioEngine.setMusicVolume(0);
        musicMuted = true;
      }
      if (typeof audioEngine.stopMusic === "function") {
        audioEngine.stopMusic();
        musicMuted = true;
      }
    } catch (error) {
      // 若遊戲音效引擎尚未初始化，下一次監控時會再嘗試。
    }
  }

  const documents = [document];
  try {
    if (gameWindow && gameWindow.document) documents.push(gameWindow.document);
  } catch (error) {
    // 保留外層頁面的靜音處理。
  }
  for (const pageDocument of documents) {
    const music = pageDocument && pageDocument.getElementById("tetris-theme-music");
    if (music && typeof music.pause === "function") {
      music.pause();
      music.muted = true;
      music.volume = 0;
      musicMuted = true;
    }
  }

  return { ready: Boolean(gameWindow), muted: musicMuted };
})()"""
AI_LOOKAHEAD_CODE = r"""function installLookahead(ai, player, lineWeights, scoreMultiplier, depth, beamWidth, discount) {
  const finders = [ai.mTargetFinder1, ai.mTargetFinder2].filter(Boolean);
  const pieceData = ai.mTargetFinder1 && ai.mTargetFinder1.mPieceData;
  if (finders.length < 2 || !pieceData) return false;


  const width = ai.mMatrixWidth;
  const height = ai.mMatrixHeight;
  const fullRow = (1 << width) - 1;
  const shapeCache = new Map();


  function shapesFor(typeId) {
    if (shapeCache.has(typeId)) return shapeCache.get(typeId);
    const shapes = [];
    const seen = new Set();
    for (let facing = 0; facing < 4; facing++) {
      const transform = pieceData.computeTransformId(4, 4, facing);
      const piece = pieceData.getPiece(typeId, transform);
      if (!piece) continue;
      const rawCells = piece.mMinosXY
        .slice(0, piece.mNumMinos)
        .map((cell) => [cell % width - piece.mX, Math.floor(cell / width) - piece.mY]);
      const minX = Math.min(...rawCells.map((cell) => cell[0]));
      const minY = Math.min(...rawCells.map((cell) => cell[1]));
      const cells = rawCells
        .map(([x, y]) => [x - minX, y - minY])
        .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
      const key = cells.map((cell) => cell.join(",")).join(";");
      if (!seen.has(key)) {
        seen.add(key);
        shapes.push(cells);
      }
    }
    shapeCache.set(typeId, shapes);
    return shapes;
  }


  function rowsFrom(matrixMinos) {
    const rows = Array(height).fill(0);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        if (matrixMinos[y * width + x] !== 0) rows[y] |= 1 << x;
      }
    }
    return rows;
  }


  function boardQuality(rows) {
    const heights = Array(width).fill(0);
    let aggregateHeight = 0;
    let holes = 0;
    let maxHeight = 0;
    let bumpiness = 0;
    for (let x = 0; x < width; x++) {
      for (let y = height - 1; y >= 0; y--) {
        if (rows[y] & (1 << x)) {
          heights[x] = y + 1;
          break;
        }
      }
      aggregateHeight += heights[x];
      maxHeight = Math.max(maxHeight, heights[x]);
      for (let y = 0; y < heights[x]; y++) {
        if (!(rows[y] & (1 << x))) holes++;
      }
    }
    for (let x = 0; x < width - 1; x++) {
      bumpiness += Math.abs(heights[x] - heights[x + 1]);
    }
    return -12 * aggregateHeight - 260 * holes - 20 * bumpiness - 20 * maxHeight;
  }


  function clearFullRows(rows) {
    let cleared = 0;
    for (let y = 0; y < rows.length; y++) {
      if (rows[y] === fullRow) {
        rows.splice(y, 1);
        rows.push(0);
        cleared++;
        y--;
      }
    }
    return cleared;
  }


  function placeCells(rows, cells) {
    const next = rows.slice();
    for (const cell of cells) {
      const x = cell % width;
      const y = Math.floor(cell / width);
      if (x < 0 || x >= width || y < 0 || y >= height) return null;
      next[y] |= 1 << x;
    }
    return { rows: next, lines: clearFullRows(next) };
  }


  function fits(rows, cells, anchorX, anchorY) {
    for (const [dx, dy] of cells) {
      const x = anchorX + dx;
      const y = anchorY + dy;
      if (x < 0 || x >= width || y < 0 || y >= height || (rows[y] & (1 << x))) {
        return false;
      }
    }
    return true;
  }


  function landingPlacements(rows, typeId) {
    const placements = [];
    for (const cells of shapesFor(typeId)) {
      const maxX = Math.max(...cells.map((cell) => cell[0]));
      const maxY = Math.max(...cells.map((cell) => cell[1]));
      for (let x = 0; x <= width - 1 - maxX; x++) {
        let y = height - 1 - maxY;
        if (!fits(rows, cells, x, y)) continue;
        while (fits(rows, cells, x, y - 1)) y--;
        const next = rows.slice();
        for (const [dx, dy] of cells) next[y + dy] |= 1 << (x + dx);
        placements.push({ rows: next, lines: clearFullRows(next) });
      }
    }
    return placements;
  }


  function lineReward(lines, level) {
    if (lines === 1) return lineWeights.singleLineClear * level * scoreMultiplier;
    if (lines === 2) return lineWeights.doubleLineClear * level * scoreMultiplier;
    if (lines === 3) return lineWeights.tripleLineClear * level * scoreMultiplier;
    if (lines >= 4) return lineWeights.tetrisLineClear * level * scoreMultiplier;
    return 0;
  }


  function searchFuture(rows, typeIds, level) {
    let beam = [{ rows, score: 0, quality: boardQuality(rows) }];
    for (let step = 0; step < Math.min(depth, typeIds.length); step++) {
      const candidates = [];
      const seenBoards = new Set();
      for (const state of beam) {
        for (const placement of landingPlacements(state.rows, typeIds[step])) {
          const quality = boardQuality(placement.rows);
          const score = state.score + Math.pow(discount, step) * (
            lineReward(placement.lines, level) + quality - state.quality
          );
          const key = placement.rows.join(",");
          if (!seenBoards.has(key)) {
            seenBoards.add(key);
            candidates.push({ rows: placement.rows, score, quality });
          }
        }
      }
      candidates.sort((a, b) => b.score - a.score);
      beam = candidates.slice(0, beamWidth);
      if (!beam.length) return -1000000000;
    }
    return beam.length ? beam[0].score : 0;
  }


  function evaluateTransform(finder, transformId, context) {
    const typeId = finder.mLivePieceTypeId;
    const piece = pieceData.getPiece(typeId, transformId);
    if (!piece) return -1000000000;
    const rows = rowsFrom(finder.mMatrixMinos);
    const before = boardQuality(rows);
    const current = placeCells(rows, piece.mMinosXY.slice(0, piece.mNumMinos));
    if (!current) return -1000000000;


    const queue = context.player.getPieceQueue();
    const queueOffset = finder === context.ai.mTargetFinder2
      && !context.player.mHoldPiece
      ? 1
      : 0;
    const upcoming = [];
    for (let i = queueOffset; i < queue.getNumPieces() && upcoming.length < depth; i++) {
      const next = queue.getPieceAtIndex(i);
      const nextId = next && next.mPieceDefinition && next.mPieceDefinition.mTypeId;
      if (nextId) upcoming.push(nextId);
    }


    const levelComponent = context.player.mComponents.mObjects.find(
      (component) => Number.isInteger(component.mLevelIndex)
    );
    const level = levelComponent ? levelComponent.mLevelIndex + 1 : 1;
    const immediate = lineReward(current.lines, level) + boardQuality(current.rows) - before;
    return immediate + discount * searchFuture(current.rows, upcoming, level);
  }


  for (const finder of finders) {
    if (!finder.__lookaheadInstalled) {
      const originalScore = finder.getTransformEvaluationScore;
      const originalBest = finder.getBestTransform;
      finder.__lookaheadCache = new Map();
      finder.__lookaheadStateKey = null;
      finder.getTransformEvaluationScore = function (transformId, refX, refY) {
        if (!Number.isInteger(transformId) || transformId < 0) {
          return originalScore.call(this, transformId, refX, refY);
        }
        if (this.__lookaheadCache.has(transformId)) {
          return this.__lookaheadCache.get(transformId);
        }
        let value;
        try {
          value = evaluateTransform(this, transformId, this.__lookaheadContext);
        } catch (error) {
          value = originalScore.call(this, transformId, refX, refY);
        }
        if (!Number.isFinite(value)) {
          value = originalScore.call(this, transformId, refX, refY);
        }
        this.__lookaheadCache.set(transformId, value);
        return value;
      };
      finder.getBestTransform = function (...args) {
        const context = this.__lookaheadContext;
        const queue = context.player.getPieceQueue();
        const queueKey = Array.from(
          { length: queue.getNumPieces() },
          (_, index) => {
            const next = queue.getPieceAtIndex(index);
            return next && next.mPieceDefinition && next.mPieceDefinition.mTypeId;
          }
        ).join(",");
        const heldType = context.player.mHoldPiece
          && context.player.mHoldPiece.mPieceDefinition
          ? context.player.mHoldPiece.mPieceDefinition.mTypeId
          : 0;
        const levelComponent = context.player.mComponents.mObjects.find(
          (component) => Number.isInteger(component.mLevelIndex)
        );
        const level = levelComponent ? levelComponent.mLevelIndex : 0;
        const key = `${this.mLivePieceTypeId}:${this.mLivePieceStartingTransformId}:${heldType}:${queueKey}:${level}:${this.mMatrixMinos.join(",")}`;
        if (key !== this.__lookaheadStateKey) {
          this.__lookaheadCache.clear();
          this.__lookaheadStateKey = key;
          this.mDidSortReachableTransformsByEvaluationScore = false;
        }
        return originalBest.apply(this, args);
      };
      finder.__lookaheadInstalled = true;
    }
    finder.__lookaheadContext = { ai, player };
  }
  return finders.every((finder) => finder.__lookaheadInstalled);
}"""
AI_RUNTIME_OPTIONS_EXPRESSION = r"""(() => {
  __AI_LOOKAHEAD_CODE__
  const frame = document.getElementById("tetris-game-iframe");
  const gameWindow = frame && frame.contentWindow;
  const app = gameWindow && gameWindow.mBPSApp;
  const sceneManager = app && app.getSceneMgr();
  const gameScene = sceneManager && sceneManager.getManagedScene("game");
  const gameManager = gameScene && typeof gameScene.getGameMgr === "function"
    ? gameScene.getGameMgr()
    : null;
  const game = gameManager && typeof gameManager.getGame === "function"
    ? gameManager.getGame()
    : null;
  const player = game && typeof game.getPlayerAtIndex === "function"
    ? game.getPlayerAtIndex(0)
    : null;
  const scoreComponent = player && player.mComponents && player.mComponents.mObjects.find(
    (component) => typeof component.mScore === "number" && component.mParams
  );
  const liveScoreParams = scoreComponent && scoreComponent.mParams;
  const canConfigureLiveScore = liveScoreParams
    && typeof liveScoreParams.setIntValueWithKeyString === "function"
    && typeof liveScoreParams.toJSONString === "function";
  if (canConfigureLiveScore) {
    liveScoreParams.setIntValueWithKeyString("scoreMultiplier", __GAME_SCORE_MULTIPLIER__);
  }
  const liveScoreValues = canConfigureLiveScore
    ? JSON.parse(liveScoreParams.toJSONString())
    : {};
  const scoreMultiplierApplied = Boolean(
    canConfigureLiveScore && liveScoreValues.scoreMultiplier === __GAME_SCORE_MULTIPLIER__
  );
  const control = player && player.mControlComponent;
  const inputController = control && control.x4394682035953266388x;
  const controller = inputController && typeof inputController.getController === "function"
    ? inputController.getController()
    : null;
  const ai = controller && typeof controller.getAIInputMgr === "function"
    ? controller.getAIInputMgr()
    : null;
  if (!ai) return { ready: false, holdEnabled: false };


  const components = player.mComponents && player.mComponents.mObjects;
  const levelComponent = components
    && components.find((component) => Number.isInteger(component.mLevelIndex));
  const level = levelComponent ? levelComponent.mLevelIndex + 1 : 1;
  const lateGame = level >= __LATE_GAME_START_LEVEL__;
  const boostedGameSpeed = level >= __BOOSTED_GAME_SPEED_START_LEVEL__
    && level <= __BOOSTED_GAME_SPEED_END_LEVEL__;
  const gameSpeed = boostedGameSpeed
    ? __BOOSTED_GAME_SPEED__
    : lateGame
      ? __LATE_GAME_SPEED__
      : __GAME_SPEED__;
  const actionTiming = lateGame
    ? __LATE_GAME_ACTION_TIMING__
    : __AI_ACTION_TIMING__;


  ai.mParameter_enableHold = __AI_USE_HOLD__;
  ai.mParameter_actionPreDelayMSEC_firstStepMin = actionTiming.firstActionMinDelayMSEC;
  ai.mParameter_actionPreDelayMSEC_firstStepMax = actionTiming.firstActionMaxDelayMSEC;
  ai.mParameter_actionPreDelayMSEC_moveLR = actionTiming.actionPreDelayMSEC;
  ai.mParameter_actionPreDelayMSEC_rotate = actionTiming.actionPreDelayMSEC;
  ai.mParameter_actionPreDelayMSEC_hardDrop = actionTiming.actionPreDelayMSEC;
  app.mTimeScale = gameSpeed;
  const searchEnabled = installLookahead(
    ai,
    player,
    __AI_STRATEGY__,
    __GAME_SCORE_MULTIPLIER__,
    __AI_LOOKAHEAD_DEPTH__,
    __AI_LOOKAHEAD_BEAM_WIDTH__,
    __AI_LOOKAHEAD_DISCOUNT__
  );
  return {
    ready: true,
    holdEnabled: ai.mParameter_enableHold,
    scoreMultiplierApplied,
    searchEnabled,
    level,
    lateGame,
    gameSpeed: app.mTimeScale,
  };
})()"""
AI_MONITOR_EXPRESSION = r"""(() => {
  const frame = document.getElementById("tetris-game-iframe");
  const gameWindow = frame && frame.contentWindow;
  const app = gameWindow && gameWindow.mBPSApp;
  if (!app || typeof app.setIsAIAutoModeOn !== "function") {
    return { ready: false, enabled: false };
  }


  const appConfig = typeof app.x1204575278780102846x === "function"
    ? app.x1204575278780102846x()
    : null;
  const evaluation = appConfig
    && typeof appConfig.getDictionaryWithKeyStringPath === "function"
    && appConfig.getDictionaryWithKeyStringPath(
    "gameMgr.game.players.player-base.playerComponents.control.params.AIInput.evaluation"
  );
  const canConfigureStrategy = evaluation
    && typeof evaluation.setIntValueWithKeyString === "function"
    && typeof evaluation.toJSONString === "function";
  if (canConfigureStrategy) {
    for (const [name, value] of Object.entries(__AI_STRATEGY__)) {
      evaluation.setIntValueWithKeyString(name, value);
    }
  }
  const evaluationValues = canConfigureStrategy
    ? JSON.parse(evaluation.toJSONString())
    : {};
  const strategyApplied = Boolean(
    canConfigureStrategy && Object.entries(__AI_STRATEGY__).every(
      ([name, value]) => evaluationValues[name] === value
    )
  );
  const scoreParams = appConfig
    && typeof appConfig.getDictionaryWithKeyStringPath === "function"
    && appConfig.getDictionaryWithKeyStringPath(
    "gameMgr.game.players.player-base.playerComponents.score.params"
  );
  const canConfigureScore = scoreParams
    && typeof scoreParams.setIntValueWithKeyString === "function"
    && typeof scoreParams.toJSONString === "function";
  if (canConfigureScore) {
    scoreParams.setIntValueWithKeyString("scoreMultiplier", __GAME_SCORE_MULTIPLIER__);
  }
  const scoreValues = canConfigureScore ? JSON.parse(scoreParams.toJSONString()) : {};
  const scoreMultiplierApplied = Boolean(
    canConfigureScore && scoreValues.scoreMultiplier === __GAME_SCORE_MULTIPLIER__
  );
  const aiInput = appConfig
    && typeof appConfig.getDictionaryWithKeyStringPath === "function"
    && appConfig.getDictionaryWithKeyStringPath(
    "gameMgr.game.players.player-base.playerComponents.control.params.AIInput"
  );
  const canConfigureTiming = aiInput
    && typeof aiInput.setIntValueWithKeyString === "function"
    && typeof aiInput.toJSONString === "function";
  if (canConfigureTiming) {
    for (const [name, value] of Object.entries(__AI_ACTION_TIMING__)) {
      aiInput.setIntValueWithKeyString(name, value);
    }
  }
  const aiInputValues = canConfigureTiming ? JSON.parse(aiInput.toJSONString()) : {};
  const aiControlsApplied = Boolean(
    canConfigureTiming
      && Object.entries(__AI_ACTION_TIMING__).every(
      ([name, value]) => aiInputValues[name] === value
    )
  );


  const wasEnabled = app.getIsAIAutoModeOn();
  const previousGameSpeed = app.mTimeScale;
  if (!wasEnabled) app.setIsAIAutoModeOn(true);
  return {
    ready: true,
    enabled: app.getIsAIAutoModeOn(),
    restored: !wasEnabled,
    strategyApplied,
    scoreMultiplierApplied,
    aiControlsApplied,
    gameSpeed: app.mTimeScale,
    speedChanged: previousGameSpeed !== app.mTimeScale,
  };
})()"""




def game_expression(template: str) -> str:
    """將遊戲速度與 AI 評分參數填入網頁檢查程式。"""
    if not 0.5 <= GAME_SPEED_MULTIPLIER <= 3.0:
        raise ValueError("GAME_SPEED_MULTIPLIER 必須介於 0.5 到 3.0。")
    if not 0.5 <= LATE_GAME_SPEED_MULTIPLIER <= 3.0:
        raise ValueError("LATE_GAME_SPEED_MULTIPLIER 必須介於 0.5 到 3.0。")
    if not 0.5 <= BOOSTED_GAME_SPEED_MULTIPLIER <= 3.0:
        raise ValueError("BOOSTED_GAME_SPEED_MULTIPLIER 必須介於 0.5 到 3.0。")
    if not 1 <= BOOSTED_GAME_SPEED_START_LEVEL <= BOOSTED_GAME_SPEED_END_LEVEL:
        raise ValueError("加速等級範圍設定無效。")
    if not 1 <= GAME_SCORE_MULTIPLIER <= 1_000_000:
        raise ValueError("GAME_SCORE_MULTIPLIER 必須介於 1 到 1,000,000。")
    expression = template.replace("__GAME_SPEED__", repr(GAME_SPEED_MULTIPLIER))
    expression = expression.replace("__GAME_SCORE_MULTIPLIER__", str(GAME_SCORE_MULTIPLIER))
    return expression.replace(
        "__AI_STRATEGY__",
        json.dumps(AI_STRATEGY, separators=(",", ":")),
    ).replace(
        "__AI_ACTION_TIMING__",
        json.dumps(AI_ACTION_TIMING, separators=(",", ":")),
    ).replace(
        "__AI_USE_HOLD__",
        json.dumps(AI_USE_HOLD),
    ).replace(
        "__LATE_GAME_START_LEVEL__",
        str(LATE_GAME_START_LEVEL),
    ).replace(
        "__LATE_GAME_SPEED__",
        repr(LATE_GAME_SPEED_MULTIPLIER),
    ).replace(
        "__BOOSTED_GAME_SPEED_START_LEVEL__",
        str(BOOSTED_GAME_SPEED_START_LEVEL),
    ).replace(
        "__BOOSTED_GAME_SPEED_END_LEVEL__",
        str(BOOSTED_GAME_SPEED_END_LEVEL),
    ).replace(
        "__BOOSTED_GAME_SPEED__",
        repr(BOOSTED_GAME_SPEED_MULTIPLIER),
    ).replace(
        "__LATE_GAME_ACTION_TIMING__",
        json.dumps(LATE_GAME_ACTION_TIMING, separators=(",", ":")),
    ).replace(
        "__AI_LOOKAHEAD_CODE__",
        AI_LOOKAHEAD_CODE,
    ).replace(
        "__AI_LOOKAHEAD_DEPTH__",
        str(AI_LOOKAHEAD_DEPTH),
    ).replace(
        "__AI_LOOKAHEAD_BEAM_WIDTH__",
        str(AI_LOOKAHEAD_BEAM_WIDTH),
    ).replace(
        "__AI_LOOKAHEAD_DISCOUNT__",
        repr(AI_LOOKAHEAD_DISCOUNT),
    ).replace(
        "__SCORE_RECORD_DELAY_MS__",
        str(SCORE_RECORD_DELAY_SECONDS * 1000),
    )


def append_score_record(status: dict[str, Any]) -> None:
    """將兩分鐘時的分數以 JSON Lines 格式追加到紀錄檔。"""
    record = {
        "startedAt": status.get("startedAt"),
        "recordedAt": status.get("recordedAt"),
        "elapsedMilliseconds": status.get("elapsedMilliseconds"),
        "score": status.get("score"),
    }
    with SCORE_RECORD_FILE.open("a", encoding="utf-8") as record_file:
        record_file.write(json.dumps(record, ensure_ascii=False) + "\n")




def find_browser() -> str:
    """尋找已安裝的 Chrome 或 Edge，不使用預設瀏覽器註冊流程。"""
    if winreg is None:
        raise RuntimeError("此程式使用 Windows 內建瀏覽器介面，只支援 Windows。")
    app_paths = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"),
    )
    for hive, key_path in app_paths:
        try:
            with winreg.OpenKey(hive, key_path) as key:
                executable, _ = winreg.QueryValueEx(key, None)
            if os.path.isfile(executable):
                return executable
        except OSError:
            pass


    roots = (
        os.environ.get("PROGRAMFILES"),
        os.environ.get("PROGRAMFILES(X86)"),
        os.environ.get("LOCALAPPDATA"),
    )
    relative_paths = (
        Path("Google/Chrome/Application/chrome.exe"),
        Path("Microsoft/Edge/Application/msedge.exe"),
    )
    for root in roots:
        if root:
            for relative_path in relative_paths:
                candidate = Path(root) / relative_path
                if candidate.is_file():
                    return str(candidate)
    raise RuntimeError("找不到 Chrome 或 Edge，請先安裝其中一個瀏覽器。")




def launch_browser() -> tuple[int, subprocess.Popen[bytes], Path]:
    """以臨時瀏覽器設定啟動遊戲和本機 Chrome DevTools Protocol。"""
    executable = find_browser()
    profile = Path(tempfile.mkdtemp(prefix="tetris-ai-"))
    command = [
        executable,
        "--remote-debugging-port=0",
        "--remote-allow-origins=*",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        GAME_URL,
    ]
    process = None
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + BROWSER_START_TIMEOUT
        while time.monotonic() < deadline:
            if process.poll() is not None and not port_file.exists():
                raise RuntimeError("瀏覽器無法啟動。")
            if port_file.exists():
                lines = port_file.read_text(encoding="utf-8").splitlines()
                if lines and lines[0].isdigit():
                    return int(lines[0]), process, profile
            time.sleep(0.25)
        raise RuntimeError("瀏覽器啟動逾時，沒有建立除錯連線。")
    except BaseException:
        if process is not None:
            stop_process(process)
        shutil.rmtree(profile, ignore_errors=True)
        raise




def stop_process(process: subprocess.Popen[bytes]) -> None:
    """停止由本程式啟動的瀏覽器，並回收子程序。"""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()




def get_json(url: str) -> Any:
    """讀取本機瀏覽器提供的 JSON，不經過系統代理伺服器。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=HTTP_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))




def wait_for_game_target(port: int, timeout: int = GAME_TARGET_TIMEOUT) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    endpoint = f"http://127.0.0.1:{port}/json/list"
    while time.monotonic() < deadline:
        try:
            for target in get_json(endpoint):
                if target.get("type") == "page" and target.get("url", "").startswith(GAME_URL):
                    return target
        except (OSError, ValueError):
            pass
        time.sleep(POLL_INTERVAL)
    raise RuntimeError("找不到 Tetris 分頁；請確認網路可連線至 play.tetris.com。")




class WebSocket:
    """供本檔使用的精簡 WebSocket，用來連接本機瀏覽器 DevTools。"""


    def __init__(self, url):
        parsed = urlsplit(url)
        if parsed.scheme != "ws" or not parsed.hostname or not parsed.port:
            raise RuntimeError("瀏覽器提供了無效的本機除錯連線。")


        self.socket = socket.create_connection(
            (parsed.hostname, parsed.port),
            timeout=WEBSOCKET_TIMEOUT,
        )
        self.socket.settimeout(WEBSOCKET_TIMEOUT)
        self.buffer = b""
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        host = f"{parsed.hostname}:{parsed.port}"
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Origin: http://localhost\r\n\r\n"
        )
        self.socket.sendall(request.encode("ascii"))


        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self.socket.recv(4096)
            if not chunk:
                raise RuntimeError("瀏覽器中斷了本機除錯連線。")
            response += chunk
        headers, self.buffer = response.split(b"\r\n\r\n", 1)
        if b" 101 " not in headers.split(b"\r\n", 1)[0]:
            raise RuntimeError("瀏覽器拒絕本機除錯連線。")


        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        )
        if expected.lower() not in headers.lower():
            raise RuntimeError("瀏覽器除錯連線驗證失敗。")


    def _read_exactly(self, size):
        while len(self.buffer) < size:
            chunk = self.socket.recv(max(4096, size - len(self.buffer)))
            if not chunk:
                raise RuntimeError("瀏覽器已關閉除錯連線。")
            self.buffer += chunk
        result, self.buffer = self.buffer[:size], self.buffer[size:]
        return result


    def _send_frame(self, payload, opcode=1):
        mask = secrets.token_bytes(4)
        size = len(payload)
        if size < 126:
            header = bytes((0x80 | opcode, 0x80 | size))
        elif size < 65536:
            header = bytes((0x80 | opcode, 0x80 | 126)) + struct.pack("!H", size)
        else:
            header = bytes((0x80 | opcode, 0x80 | 127)) + struct.pack("!Q", size)
        masked = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        self.socket.sendall(header + mask + masked)


    def send_json(self, value):
        self._send_frame(json.dumps(value, separators=(",", ":")).encode("utf-8"))


    def receive_json(self):
        fragments = bytearray()
        while True:
            first, second = self._read_exactly(2)
            opcode = first & 0x0F
            size = second & 0x7F
            if size == 126:
                size = struct.unpack("!H", self._read_exactly(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self._read_exactly(8))[0]
            mask = self._read_exactly(4) if second & 0x80 else None
            payload = self._read_exactly(size)
            if mask:
                payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))


            if opcode == 8:
                raise RuntimeError("瀏覽器已關閉除錯連線。")
            if opcode == 9:
                self._send_frame(payload, opcode=10)
                continue
            if opcode in (1, 0):
                fragments.extend(payload)
                if first & 0x80:
                    return json.loads(fragments.decode("utf-8"))


    def close(self):
        try:
            self._send_frame(b"", opcode=8)
        except OSError:
            pass
        self.socket.close()




class DevTools:
    def __init__(self, websocket_url):
        self.websocket = WebSocket(websocket_url)
        self.next_id = 0


    def call(self, method, params=None):
        self.next_id += 1
        call_id = self.next_id
        self.websocket.send_json({"id": call_id, "method": method, "params": params or {}})
        while True:
            message = self.websocket.receive_json()
            if message.get("id") != call_id:
                continue
            if "error" in message:
                raise RuntimeError(message["error"].get("message", "瀏覽器指令失敗。"))
            return message.get("result", {})


    def evaluate(self, expression):
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
        )
        if "exceptionDetails" in result:
            detail = result["exceptionDetails"].get("text", "網頁指令執行失敗。")
            raise RuntimeError(detail)
        return result.get("result", {}).get("value")


    def press_enter(self):
        key = {
            "key": "Enter",
            "code": "Enter",
            "windowsVirtualKeyCode": 13,
            "nativeVirtualKeyCode": 13,
        }
        self.call("Input.dispatchKeyEvent", {**key, "type": "keyDown"})
        self.call("Input.dispatchKeyEvent", {**key, "type": "keyUp"})


    def close(self):
        self.websocket.close()




def main():
    print("正在啟動瀏覽器與 Tetris……", flush=True)
    port, browser_process, profile = launch_browser()
    devtools = None


    try:
        target = wait_for_game_target(port)
        devtools = DevTools(target["webSocketDebuggerUrl"])
        devtools.call("Page.enable")
        devtools.call("Runtime.enable")
        devtools.call("Page.bringToFront")


        print("正在等待遊戲初始化……", flush=True)
        deadline = time.monotonic() + GAME_INIT_TIMEOUT
        status = None
        while time.monotonic() < deadline:
            status = devtools.evaluate(game_expression(AI_READY_EXPRESSION))
            devtools.evaluate(game_expression(BACKGROUND_MUSIC_MUTE_EXPRESSION))
            if (
                status
                and status.get("enabled")
                and status.get("canvasFound")
                and status.get("menuReady")
                and status.get("strategyApplied")
                and status.get("scoreMultiplierApplied")
                and status.get("aiControlsApplied")
                and status.get("gameSpeed") == GAME_SPEED_MULTIPLIER
            ):
                break
            time.sleep(POLL_INTERVAL)
        else:
            raise RuntimeError(
                "遊戲主選單、AI 策略或計分倍率設定未完成載入，請確認 play.tetris.com 正常顯示。"
            )


        devtools.call("Page.bringToFront")
        print("已確認遊戲主選單與 AI 開關，正在開始遊戲……", flush=True)
        devtools.press_enter()
        start_deadline = time.monotonic() + GAME_START_TIMEOUT
        while time.monotonic() < start_deadline:
            if devtools.evaluate(GAME_STARTED_EXPRESSION):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("AI 已啟用，但遊戲沒有進入盤面；請確認遊戲主選單是否已顯示。")


        music_status = devtools.evaluate(game_expression(BACKGROUND_MUSIC_MUTE_EXPRESSION))
        timer_status = devtools.evaluate(game_expression(GAME_TIMER_INSTALL_EXPRESSION))
        if not timer_status or not timer_status.get("ready"):
            raise RuntimeError("遊戲已開始，但無法啟用右上角計時器。")


        hold_deadline = time.monotonic() + 5
        while time.monotonic() < hold_deadline:
            hold_status = devtools.evaluate(game_expression(AI_RUNTIME_OPTIONS_EXPRESSION))
            if (
                hold_status
                and hold_status.get("ready")
                and hold_status.get("holdEnabled")
                and hold_status.get("scoreMultiplierApplied")
                and hold_status.get("searchEnabled")
            ):
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("遊戲已開始，但無法啟用 AI 的 Hold 或多方塊搜尋。")


        print(
            f"AI 多方塊搜尋與 Hold 已啟用；實際得分 x{GAME_SCORE_MULTIPLIER}，"
            f"前期速度 {GAME_SPEED_MULTIPLIER:g} 倍，"
            f"第 {BOOSTED_GAME_SPEED_START_LEVEL}–{BOOSTED_GAME_SPEED_END_LEVEL} 級"
            f"速度 {BOOSTED_GAME_SPEED_MULTIPLIER:g} 倍，"
            f"第 {BOOSTED_GAME_SPEED_END_LEVEL + 1} 級起速度 {LATE_GAME_SPEED_MULTIPLIER:g} 倍。",
            flush=True,
        )
        print(
            f"右上角計時器已啟用；遊戲開始 {SCORE_RECORD_DELAY_SECONDS // 60} 分鐘時"
            f"記錄分數到 {SCORE_RECORD_FILE.name}。",
            flush=True,
        )
        if music_status and music_status.get("muted"):
            print("背景音樂已關閉（遊戲音效保留）。", flush=True)
        else:
            print("尚未找到背景音樂控制介面，監控期間會持續嘗試關閉。", flush=True)
        print("遊戲正在瀏覽器中執行。", flush=True)
        print("停止時在這個終端機按 Ctrl+C，程式會關閉它啟動的瀏覽器。", flush=True)


        monitor_state = "ready"
        last_late_game = hold_status.get("lateGame")
        last_game_speed = hold_status.get("gameSpeed")
        score_record_logged = False
        while True:
            time.sleep(MONITOR_INTERVAL)
            if browser_process.poll() is not None:
                raise RuntimeError("瀏覽器已關閉，停止監控。")


            devtools.evaluate(game_expression(BACKGROUND_MUSIC_MUTE_EXPRESSION))
            timer_status = devtools.evaluate(game_expression(GAME_TIMER_STATUS_EXPRESSION))
            if timer_status and timer_status.get("recorded") and not score_record_logged:
                score = timer_status.get("score")
                score_text = "無法讀取" if score is None else f"{score:,}"
                print(
                    f"遊戲開始 {SCORE_RECORD_DELAY_SECONDS // 60} 分鐘時的分數：{score_text}。",
                    flush=True,
                )
                try:
                    append_score_record(timer_status)
                    print(f"已追加保存至 {SCORE_RECORD_FILE}。", flush=True)
                except OSError as error:
                    print(f"分數已顯示在遊戲畫面，但紀錄檔寫入失敗：{error}", flush=True)
                score_record_logged = True


            status = devtools.evaluate(game_expression(AI_MONITOR_EXPRESSION))
            runtime_status = devtools.evaluate(game_expression(AI_RUNTIME_OPTIONS_EXPRESSION))
            if runtime_status and runtime_status.get("ready"):
                if (
                    last_game_speed is not None
                    and runtime_status.get("gameSpeed") != last_game_speed
                ):
                    print(
                        f"進入第 {runtime_status.get('level')} 級，"
                        f"遊戲速度已調為 {runtime_status.get('gameSpeed'):g} 倍。",
                        flush=True,
                    )
                last_game_speed = runtime_status.get("gameSpeed")
                if last_late_game is not None and runtime_status.get("lateGame") != last_late_game:
                    print(
                        f"進入第 {runtime_status.get('level')} 級，"
                        "AI 動作節奏已自動調整。",
                        flush=True,
                    )
                last_late_game = runtime_status.get("lateGame")
            if not status or not status.get("ready"):
                if monitor_state != "loading":
                    print("偵測到遊戲正在載入或重新整理，等待 AI 恢復……", flush=True)
                monitor_state = "loading"
                continue


            if not runtime_status or not runtime_status.get("ready"):
                if monitor_state != "search":
                    print("AI 搜尋器正在重新初始化……", flush=True)
                monitor_state = "search"
                continue


            if not runtime_status.get("searchEnabled"):
                if monitor_state != "search":
                    print("多方塊搜尋尚未啟用，正在重試……", flush=True)
                monitor_state = "search"
                continue


            if not status.get("strategyApplied"):
                if monitor_state != "strategy":
                    print("AI 策略設定尚未載入，正在重試……", flush=True)
                monitor_state = "strategy"
                continue


            if not status.get("scoreMultiplierApplied") or not runtime_status.get("scoreMultiplierApplied"):
                if monitor_state != "score-multiplier":
                    print("實際計分倍率尚未套用，正在重試……", flush=True)
                monitor_state = "score-multiplier"
                continue


            if not status.get("aiControlsApplied"):
                if monitor_state != "timing":
                    print("AI 動作節奏尚未載入，正在重試……", flush=True)
                monitor_state = "timing"
                continue


            if not status.get("enabled"):
                if monitor_state != "recovering":
                    print("AI 尚未恢復，正在持續嘗試啟用……", flush=True)
                monitor_state = "recovering"
                continue


            if monitor_state != "ready":
                print(
                    f"遊戲已恢復，AI 正常運行（速度 {runtime_status.get('gameSpeed', GAME_SPEED_MULTIPLIER):g} 倍）。",
                    flush=True,
                )
            elif status.get("restored"):
                print("偵測到 AI 開關被關閉，已自動重新啟用。", flush=True)
            elif status.get("speedChanged"):
                print(
                    f"已重新套用遊戲速度：{runtime_status.get('gameSpeed', GAME_SPEED_MULTIPLIER):g} 倍。",
                    flush=True,
                )
            monitor_state = "ready"
    finally:
        try:
            if devtools is not None:
                try:
                    devtools.call("Page.close")
                except Exception:
                    pass
                devtools.close()
        finally:
            stop_process(browser_process)
            shutil.rmtree(profile, ignore_errors=True)




if __name__ == "__main__":
    try:
        if sys.platform != "win32":
            raise SystemExit("此程式使用 Windows 內建瀏覽器介面，只支援 Windows。")
        main()
    except KeyboardInterrupt:
        print("\n已停止。")
    except Exception as error:
        print(f"啟動失敗：{error}")

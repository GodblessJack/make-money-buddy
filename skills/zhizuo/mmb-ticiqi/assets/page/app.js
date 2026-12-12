(() => {
  "use strict";

  const PAGE = window.MMB_TELEPROMPTER || {};
  const RUNTIME_BASE = "/assets/mmb-ticiqi/";
  const STORAGE_KEY = `voice-prompter-script-v1:${PAGE.id || "local"}`;
  const SETTINGS_KEY = "voice-prompter-settings-v1";
  const MEDIAPIPE_WASM_URL = RUNTIME_BASE.replace(/\/$/, "");
  const FACE_MODEL_URL = `${RUNTIME_BASE}face_landmarker.task`;
  const VOSK_MODEL_URL = `${RUNTIME_BASE}vosk-model.tar.gz`;
  const DEFAULT_SCRIPT = `大家好，今天想和你认真聊一个正在发生的变化。

过去，我们习惯把“一个人做成一件事”，理解为更努力、更高效，或者学更多工具。但真正拉开差距的，往往不是你会不会用 AI，而是你能不能借助 AI，重新设计自己的工作方式。

想象一下：同样是一周时间，一个人还在整理资料、反复修改文案；另一个人已经完成选题、内容、产品雏形和第一轮客户沟通。

差距从哪里开始？从每一个“这件事我是不是必须亲手做”的判断开始。

第一步，先找到最值得被放大的能力。
不是把所有事都交给 AI，而是识别出真正只有你能做的部分。你的经验、判断、审美和与人的连接，才是不可替代的。

第二步，把重复工作变成一条可以复用的流程。
让 AI 帮你搜集、整理、生成初稿，再由你做最后的选择和表达。

第三步，不要等准备好了再开始。
从一个真实的小项目出发，让工具进入你的工作，而不是停留在收藏夹里。

超级个体不是一个人做完所有事，而是一个人拥有调动更多资源的能力。

当你开始这样工作，增长就不再只依靠堆时间。你会拥有更快的反馈、更稳的产品，以及更大的选择空间。

接下来，就从你手边最重复的那件事开始。把它写下来，拆开，再交给 AI 完成第一步。`;

  const elements = {
    app: document.getElementById("app"),
    stage: document.getElementById("stage"),
    viewport: document.getElementById("scriptViewport"),
    reader: document.getElementById("scriptReader"),
    status: document.getElementById("voiceStatus"),
    statusLabel: document.getElementById("statusLabel"),
    stopVoiceButton: document.getElementById("stopVoiceButton"),
    primaryButton: document.getElementById("primaryButton"),
    primaryLabel: document.getElementById("primaryLabel"),
    restartButton: document.getElementById("restartButton"),
    paceValue: document.getElementById("paceValue"),
    paceLabel: document.getElementById("paceLabel"),
    manualSpeedValue: document.getElementById("manualSpeedValue"),
    slowerButton: document.getElementById("slowerButton"),
    fasterButton: document.getElementById("fasterButton"),
    fontSmallerButton: document.getElementById("fontSmallerButton"),
    fontLargerButton: document.getElementById("fontLargerButton"),
    progressRailFill: document.getElementById("progressRailFill"),
    progressPercent: document.getElementById("progressPercent"),
    mirrorButton: document.getElementById("mirrorButton"),
    fullscreenButton: document.getElementById("fullscreenButton"),
    editButton: document.getElementById("editButton"),
    editorBackdrop: document.getElementById("editorBackdrop"),
    editorDrawer: document.getElementById("editorDrawer"),
    scriptInput: document.getElementById("scriptInput"),
    characterCount: document.getElementById("characterCount"),
    estimatedDuration: document.getElementById("estimatedDuration"),
    loadSampleButton: document.getElementById("loadSampleButton"),
    clearButton: document.getElementById("clearButton"),
    fileInput: document.getElementById("fileInput"),
    closeEditorButton: document.getElementById("closeEditorButton"),
    cancelEditorButton: document.getElementById("cancelEditorButton"),
    saveScriptButton: document.getElementById("saveScriptButton"),
    helpButton: document.getElementById("helpButton"),
    helpBackdrop: document.getElementById("helpBackdrop"),
    helpModal: document.getElementById("helpModal"),
    closeHelpButton: document.getElementById("closeHelpButton"),
    helpConfirmButton: document.getElementById("helpConfirmButton"),
    firstRunTip: document.getElementById("firstRunTip"),
    dismissTipButton: document.getElementById("dismissTipButton"),
    wakeCard: document.getElementById("wakeCard"),
    wakeEyebrow: document.getElementById("wakeEyebrow"),
    wakeTitle: document.getElementById("wakeTitle"),
    wakeHint: document.getElementById("wakeHint"),
    wakeProgress: document.getElementById("wakeProgress"),
    wakeProgressBar: document.getElementById("wakeProgressBar"),
    wakeProgressText: document.getElementById("wakeProgressText"),
    startWithoutWakeButton: document.getElementById("startWithoutWakeButton"),
    finishCard: document.getElementById("finishCard"),
    finishRestartButton: document.getElementById("finishRestartButton"),
    toast: document.getElementById("toast"),
  };

  const state = {
    script: "",
    normalized: "",
    charMap: [],
    wordRecords: [],
    progress: 0,
    readFrontier: -1,
    currentWord: null,
    playState: "idle",
    micOn: false,
    manualMode: false,
    manualSpeed: 180,
    targetSpeed: 180,
    estimatedSpeed: 0,
    mirrored: false,
    fontSize: 0,
    targetScroll: 0,
    renderedScroll: 0,
    scrollFrame: 0,
    userScrollHoldUntil: 0,
    wakeArmed: false,
    finishShown: false,
    speedBias: 0,
    finalizedSpeech: "",
    interimSpeech: "",
    lastProgressAt: 0,
    manualFrame: 0,
    lastManualFrameAt: 0,
    manualProgress: 0,
    quickCorrectionUntil: 0,
    lastVoiceProgress: -1,
    lastVoiceMatchAt: 0,
    lastRecognizedAt: 0,
    lastRecognitionLength: 0,
    lastRecognitionAt: 0,
    paceAnchorLength: 0,
    paceAnchorAt: 0,
    lastVoiceStatusAt: 0,
    lastSpeedUiAt: 0,
    lastSpeedSaveAt: 0,
    voiceEnergy: 0,
    noiseFloor: 0.002,
    lastVoicedAt: 0,
    voiceActive: false,
    voiceSegmentStartAt: 0,
    voiceLog: [],
    toastTimer: 0,
    localVoice: {
      modelPromise: null,
      model: null,
      recognizer: null,
      audioContext: null,
      mediaStream: null,
      sourceNode: null,
      processorNode: null,
      silentGain: null,
      starting: false,
      ready: false,
    },
  };

  function loadSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}");
      state.manualSpeed = clamp(Number(saved.manualSpeed) || 180, 80, 320);
      state.targetSpeed = state.manualSpeed;
      state.mirrored = Boolean(saved.mirrored);
      state.fontSize = clamp(Number(saved.fontSize) || 0, 0, 30);
    } catch {
      // A corrupt local preference should never block the prompter.
    }
    elements.manualSpeedValue.textContent = String(state.manualSpeed);
    elements.app.classList.toggle("is-mirrored", state.mirrored);
    elements.mirrorButton.classList.toggle("is-active", state.mirrored);
    elements.mirrorButton.setAttribute("aria-label", state.mirrored ? "关闭镜像显示" : "开启镜像显示");
    applyFontSize();
  }

  function saveSettings() {
    localStorage.setItem(
      SETTINGS_KEY,
      JSON.stringify({
        manualSpeed: state.manualSpeed,
        mirrored: state.mirrored,
        fontSize: state.fontSize,
      }),
    );
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function isContentCharacter(character) {
    return /[\p{L}\p{N}]/u.test(character);
  }

  function isLatinOrDigit(character) {
    return /[\p{Script=Latin}\p{N}]/u.test(character);
  }

  function normalizeText(text) {
    return Array.from(text)
      .map((character) => {
        if (!isContentCharacter(character)) return "";
        return character.toLocaleLowerCase("zh-CN");
      })
      .join("");
  }

  function normalizeWord(word) {
    return normalizeText(word);
  }

  function getSavedScript() {
    // 提词器页的稿子由脚本从大脑里的逐字稿导入：每次都先用导入的这一版，
    // 页面上临时改的只留在本机、不写回大脑（页面不持有状态）。
    if (typeof PAGE.text === "string" && PAGE.text.trim()) return PAGE.text;
    const saved = localStorage.getItem(STORAGE_KEY);
    return typeof saved === "string" && saved.trim() ? saved : DEFAULT_SCRIPT;
  }

  function renderScript(text) {
    const scrollTopBefore = elements.viewport.scrollTop;
    elements.reader.replaceChildren();
    state.normalized = "";
    state.charMap = [];
    state.wordRecords = [];
    state.currentWord = null;
    state.readFrontier = -1;
    state.progress = 0;

    const lines = text.replace(/\r\n?/g, "\n").split("\n");
    for (const line of lines) {
      const paragraph = document.createElement("p");
      if (!line.trim()) {
        const spacer = document.createElement("span");
        spacer.className = "empty-line";
        paragraph.append(spacer);
        elements.reader.append(paragraph);
        continue;
      }

      const chars = Array.from(line);
      let index = 0;
      while (index < chars.length) {
        const character = chars[index];
        if (!isContentCharacter(character)) {
          let punctuation = character;
          index += 1;
          while (index < chars.length && !isContentCharacter(chars[index])) {
            punctuation += chars[index];
            index += 1;
          }
          paragraph.append(document.createTextNode(punctuation));
          continue;
        }

        let word = character;
        index += 1;
        if (isLatinOrDigit(character)) {
          while (
            index < chars.length &&
            isContentCharacter(chars[index]) &&
            isLatinOrDigit(chars[index])
          ) {
            word += chars[index];
            index += 1;
          }
        }

        const normalizedWord = normalizeWord(word);
        const start = state.normalized.length;
        const wordElement = document.createElement("span");
        wordElement.className = "word";
        wordElement.textContent = word;
        paragraph.append(wordElement);

        const record = {
          element: wordElement,
          start,
          end: start + normalizedWord.length,
        };
        state.wordRecords.push(record);
        state.normalized += normalizedWord;
        for (let offset = 0; offset < normalizedWord.length; offset += 1) {
          state.charMap[start + offset] = record;
        }
      }
      elements.reader.append(paragraph);
    }

    elements.finishCard.hidden = true;
    state.finishShown = false;

    if (state.normalized.length) {
      setProgress(0, { center: false, preserveFinish: true });
      elements.viewport.scrollTop = 0;
      state.renderedScroll = 0;
      requestAnimationFrame(() => centerProgress({ immediate: true }));
    } else {
      updateProgressUI();
    }

    if (scrollTopBefore > 0 && state.normalized.length) {
      requestAnimationFrame(() => centerProgress({ immediate: true }));
    }
  }

  function setScript(text) {
    state.script = text;
    localStorage.setItem(STORAGE_KEY, text);
    elements.scriptInput.value = text;
    updateEditorMetrics();
    renderScript(text);
    state.finalizedSpeech = "";
    state.interimSpeech = "";
    state.lastProgressAt = 0;
    state.estimatedSpeed = 0;
    state.manualProgress = 0;
  }

  function resetRecognitionSession({ armForWake = false } = {}) {
    state.finalizedSpeech = "";
    state.interimSpeech = "";
    state.lastProgressAt = 0;
    if (!state.micOn) return;
    if (armForWake) showWakeCard();
  }

  function applyFontSize() {
    const base = window.matchMedia("(max-width: 760px)").matches ? 31 : 46;
    elements.app.style.setProperty("--script-size", `${base + state.fontSize}px`);
  }

  function changeFontSize(delta) {
    state.fontSize = clamp(state.fontSize + delta, -10, 24);
    applyFontSize();
    saveSettings();
    requestAnimationFrame(() => centerProgress({ immediate: true }));
    showToast(state.fontSize >= 0 ? `字号放大 ${state.fontSize} 级` : `字号缩小 ${-state.fontSize} 级`, 1200);
  }

  function updateEditorMetrics() {
    const text = elements.scriptInput.value;
    const length = normalizeText(text).length;
    const minutes = Math.max(1, Math.ceil(length / 220));
    elements.characterCount.textContent = String(length);
    elements.estimatedDuration.textContent = `${minutes} 分钟`;
  }

  function setStatus(label, kind = "idle") {
    elements.statusLabel.textContent = label;
    elements.status.classList.toggle("is-live", kind === "live");
    elements.status.classList.toggle("is-error", kind === "error");
  }

  function recordVoiceLog(type, details = {}) {
    const entry = {
      time: new Date().toISOString(),
      type,
      progress: Math.round(state.progress * 10) / 10,
      autoSpeed: state.manualSpeed,
      playState: state.playState,
      ...details,
    };
    state.voiceLog.push(entry);
    if (state.voiceLog.length > 160) state.voiceLog.shift();
    console.debug("[prompter:voice]", entry);
  }

  function setPrimaryControlMode(mode) {
    state.playState = mode;
    const labels = {
      idle: state.manualMode ? "开始滚动" : "开始跟读",
      armed: "直接开始",
      playing: "暂停",
      paused: "继续",
      complete: "重新开始",
      loading: "准备语音…",
    };
    elements.primaryLabel.textContent = labels[mode] || "开始跟读";
    elements.primaryButton.classList.toggle("is-playing", mode === "playing");
    elements.primaryButton.setAttribute("aria-label", labels[mode] || "开始跟读");
  }

  function setMicVisual(on) {
    state.micOn = on;
    elements.stopVoiceButton.hidden = !on;
  }

  function showToast(message, duration = 3200) {
    window.clearTimeout(state.toastTimer);
    elements.toast.textContent = message;
    elements.toast.classList.add("is-visible");
    state.toastTimer = window.setTimeout(() => {
      elements.toast.classList.remove("is-visible");
    }, duration);
  }

  function hideFirstRunTip(remember = true) {
    elements.firstRunTip.classList.add("is-hidden");
    if (remember) localStorage.setItem("voice-prompter-tip-dismissed", "1");
  }

  function showWakeCard() {
    state.wakeArmed = true;
    elements.wakeCard.hidden = false;
    elements.wakeCard.classList.remove("is-loading");
    elements.finishCard.hidden = true;
    elements.wakeEyebrow.textContent = "本地麦克风已开启";
    elements.wakeTitle.innerHTML = "说「<span>开始</span>」";
    elements.wakeHint.textContent = "然后自然朗读。说「暂停」会停在当前位置。";
    elements.wakeProgress.hidden = true;
    elements.startWithoutWakeButton.hidden = false;
    setStatus("正在听你说「开始」", "live");
    setPrimaryControlMode("armed");
    hideFirstRunTip();
  }

  function showVoiceLoadingCard(progress = 0, label = "正在准备本地语音识别") {
    state.wakeArmed = false;
    elements.wakeCard.hidden = false;
    elements.wakeCard.classList.add("is-loading");
    elements.finishCard.hidden = true;
    elements.wakeEyebrow.textContent = "本地语音 · 随 MMB 装好，不联网";
    elements.wakeTitle.textContent = "正在准备本地语音";
    elements.wakeHint.textContent = "语音只在本机识别，不需要连接在线语音服务。";
    elements.wakeProgress.hidden = false;
    elements.wakeProgressBar.style.width = `${clamp(progress, 0, 100)}%`;
    elements.wakeProgressText.textContent = `${label} · ${Math.round(progress)}%`;
    elements.startWithoutWakeButton.hidden = true;
    setStatus(label, "live");
    setPrimaryControlMode("loading");
  }

  function hideWakeCard() {
    state.wakeArmed = false;
    elements.wakeCard.hidden = true;
    elements.wakeCard.classList.remove("is-loading");
  }

  function loadVoskLibrary() {
    // 语音库只有入口页面里那个声明过的同源 <script> 一处加载；这里不动态插脚本，也不联网。
    if (window.Vosk) return Promise.resolve(window.Vosk);
    return Promise.reject(new Error("本地语音库没有载入"));
  }

  function ensureLocalVoiceModel() {
    const localVoice = state.localVoice;
    if (localVoice.model) return Promise.resolve(localVoice.model);
    if (localVoice.modelPromise) return localVoice.modelPromise;
    localVoice.modelPromise = (async () => {
      showVoiceLoadingCard(2, "正在载入本地识别引擎");
      const Vosk = await loadVoskLibrary();
      showVoiceLoadingCard(60, "正在载入本地语音模型");
      // 模型是随 MMB 一起装好的本机文件，由工作台从 127.0.0.1 端出来；Vosk 自己去读这个地址。
      const model = await Vosk.createModel(VOSK_MODEL_URL);
      showVoiceLoadingCard(90, "正在建立本地模型");
      model.setLogLevel?.(-1);
      localVoice.model = model;
      localVoice.ready = true;
      showVoiceLoadingCard(100, "本地语音已就绪");
      return model;
    })().catch((error) => {
      localVoice.modelPromise = null;
      throw error;
    });
    return localVoice.modelPromise;
  }

  async function startLocalMicrophone(model) {
    const localVoice = state.localVoice;
    const stream = await navigator.mediaDevices.getUserMedia({
      video: false,
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) throw new Error("当前浏览器不支持音频分析");

    const audioContext = new AudioContextClass({ latencyHint: "interactive" });
    await audioContext.resume();
    const recognizer = new model.KaldiRecognizer(audioContext.sampleRate);
    recognizer.setWords(false);
    recognizer.on("partialresult", (message) => {
      if (state.micOn) handleLocalTranscript(message.result.partial, false);
    });
    recognizer.on("result", (message) => {
      if (state.micOn) handleLocalTranscript(message.result.text, true);
    });

    const sourceNode = audioContext.createMediaStreamSource(stream);
    const processorNode = audioContext.createScriptProcessor(4096, 1, 1);
    const silentGain = audioContext.createGain();
    silentGain.gain.value = 0;
    processorNode.onaudioprocess = (event) => {
      if (!state.micOn) return;
      const channel = event.inputBuffer.getChannelData(0);
      let energy = 0;
      const stride = Math.max(1, Math.floor(channel.length / 1024));
      let samples = 0;
      for (let index = 0; index < channel.length; index += stride) {
        energy += channel[index] * channel[index];
        samples += 1;
      }
      const rms = samples ? Math.sqrt(energy / samples) : 0;
      state.voiceEnergy = state.voiceEnergy * 0.82 + rms * 0.18;
      if (rms < state.noiseFloor * 1.35) {
        state.noiseFloor = state.noiseFloor * 0.995 + rms * 0.005;
      }
      const threshold = Math.max(0.008, state.noiseFloor * 2.4);
      const now = performance.now();
      if (rms > threshold) {
        if (!state.voiceActive) state.voiceSegmentStartAt = now;
        state.lastVoicedAt = now;
        state.voiceActive = true;
      } else if (now - state.lastVoicedAt > 950) {
        state.voiceActive = false;
      }
      try {
        recognizer.acceptWaveform(event.inputBuffer);
      } catch {
        // A single malformed audio block should not stop the microphone.
      }
    };
    sourceNode.connect(processorNode);
    processorNode.connect(silentGain);
    silentGain.connect(audioContext.destination);

    localVoice.mediaStream = stream;
    localVoice.audioContext = audioContext;
    localVoice.recognizer = recognizer;
    localVoice.sourceNode = sourceNode;
    localVoice.processorNode = processorNode;
    localVoice.silentGain = silentGain;
  }

  async function startVoiceSession() {
    if (state.micOn) {
      if (state.playState === "idle" || state.playState === "complete") {
        showWakeCard();
      } else if (state.wakeArmed) {
        beginReading("button");
      }
      return;
    }
    if (state.localVoice.starting) return;

    state.localVoice.starting = true;
    recordVoiceLog("voice-start");
    showVoiceLoadingCard(0, "正在准备本地语音");
    try {
      const model = await ensureLocalVoiceModel();
      await startLocalMicrophone(model);
      setMicVisual(true);
      state.lastRecognizedAt = 0;
      state.lastVoiceProgress = -1;
      state.lastVoiceMatchAt = 0;
      state.paceAnchorLength = 0;
      state.paceAnchorAt = 0;
      state.voiceSegmentStartAt = 0;
      state.lastVoicedAt = performance.now();
      state.voiceActive = false;
      recordVoiceLog("microphone-ready", { autoSpeed: state.manualSpeed });
      state.localVoice.starting = false;
      if (state.manualMode) {
        state.manualMode = false;
        elements.app.classList.remove("is-manual");
      }
      showWakeCard();
    } catch (error) {
      state.localVoice.starting = false;
      const name = error?.name || "";
      recordVoiceLog("voice-error", { name, message: error?.message || "" });
      if (name === "NotAllowedError" || name === "SecurityError") {
        setStatus("麦克风权限未开启", "error");
        showToast("请允许浏览器使用麦克风，再重新点「开始跟读」。本地识别不会上传声音。", 5200);
      } else {
        enableManualMode({ notify: false });
        setStatus("本地语音启动失败 · 已切换匀速滚动", "error");
        showToast(`本地语音启动失败，已切换为匀速滚动：${error?.message || "请刷新后重试"}`, 6000);
      }
      hideWakeCard();
      setPrimaryControlMode("idle");
    }
  }

  function stopVoiceSession({ silent = false } = {}) {
    const localVoice = state.localVoice;
    recordVoiceLog("voice-stop");
    localVoice.starting = false;
    try {
      localVoice.recognizer?.remove();
    } catch {
      // The recognizer may already be disposed.
    }
    try {
      localVoice.processorNode?.disconnect();
      localVoice.sourceNode?.disconnect();
      localVoice.silentGain?.disconnect();
      for (const track of localVoice.mediaStream?.getTracks() || []) track.stop();
      localVoice.audioContext?.close();
    } catch {
      // Closing an already-closed audio context is harmless.
    }
    localVoice.recognizer = null;
    localVoice.audioContext = null;
    localVoice.mediaStream = null;
    localVoice.sourceNode = null;
    localVoice.processorNode = null;
    localVoice.silentGain = null;
    state.lastRecognizedAt = 0;
    state.lastVoiceProgress = -1;
    state.lastVoiceMatchAt = 0;
    state.lastVoicedAt = 0;
    state.voiceActive = false;
    state.voiceSegmentStartAt = 0;
    setMicVisual(false);
    hideWakeCard();
    state.finalizedSpeech = "";
    state.interimSpeech = "";
    if (!state.manualMode) {
      pauseReading({ silent: true });
      setPrimaryControlMode("idle");
      setStatus("准备就绪");
    }
    if (!silent) showToast("语音跟读已关闭，仍可按空格匀速滚动。");
  }

  function extractWakeContent(normalized) {
    if (normalized.startsWith("开始")) return normalized.slice(2);
    const prefixedWake = normalized.match(/^(好的?|那么|现在|那我们?|让我们)开始(.*)$/u);
    return prefixedWake ? prefixedWake[2] : null;
  }

  function updatePaceFromRecognition(normalized) {
    const now = performance.now();
    const currentLength = normalized.length;
    if (!state.paceAnchorAt || currentLength < state.paceAnchorLength) {
      state.paceAnchorLength = currentLength;
      state.paceAnchorAt = now;
      state.lastRecognitionLength = currentLength;
      state.lastRecognitionAt = now;
      return;
    }

    const addedCharacters = currentLength - state.paceAnchorLength;
    const elapsed = now - state.paceAnchorAt;
    if (addedCharacters >= 2 && elapsed >= 1200 && elapsed <= 5000) {
      const instantSpeed = (addedCharacters / elapsed) * 60000;
      if (instantSpeed >= 65 && instantSpeed <= 320) {
        state.estimatedSpeed = state.estimatedSpeed
          ? state.estimatedSpeed * 0.68 + instantSpeed * 0.32
          : instantSpeed;
        state.targetSpeed = clamp(Math.round(state.estimatedSpeed) + state.speedBias, 80, 320);
        recordVoiceLog("pace-estimate", {
          instantSpeed: Math.round(instantSpeed),
          targetSpeed: state.targetSpeed,
          addedCharacters,
          elapsed: Math.round(elapsed),
        });
        if (now - state.lastSpeedSaveAt > 5000) {
          state.lastSpeedSaveAt = now;
          saveSettings();
        }
      }
      state.paceAnchorLength = currentLength;
      state.paceAnchorAt = now;
    }

    state.lastRecognitionLength = currentLength;
    state.lastRecognitionAt = now;
  }

  function handleLocalTranscript(text, isFinal) {
    const normalized = normalizeText(text);
    if (!normalized || !state.micOn) return;
    state.lastRecognizedAt = performance.now();
    updatePaceFromRecognition(normalized);
    if (isFinal && state.voiceSegmentStartAt && normalized.length >= 3) {
      const now = performance.now();
      const elapsed = now - state.voiceSegmentStartAt;
      if (elapsed >= 800 && elapsed <= 10000) {
        const instantSpeed = (normalized.length / elapsed) * 60000;
        if (instantSpeed >= 65 && instantSpeed <= 320) {
          state.estimatedSpeed = state.estimatedSpeed
            ? state.estimatedSpeed * 0.62 + instantSpeed * 0.38
            : instantSpeed;
          state.targetSpeed = clamp(Math.round(state.estimatedSpeed) + state.speedBias, 80, 320);
          recordVoiceLog("pace-estimate-final", {
            instantSpeed: Math.round(instantSpeed),
            targetSpeed: state.targetSpeed,
            characters: normalized.length,
            elapsed: Math.round(elapsed),
          });
        }
      }
      state.voiceSegmentStartAt = 0;
    }
    recordVoiceLog(isFinal ? "final-recognition" : "partial-recognition", {
      text: normalized.slice(-120),
    });

    if (state.wakeArmed) {
      const contentAfterWake = extractWakeContent(normalized);
      if (contentAfterWake === null) return;
      recordVoiceLog("wake-word", { content: contentAfterWake.slice(0, 50) });
      hideWakeCard();
      beginReading("voice");
      state.finalizedSpeech = contentAfterWake;
      state.interimSpeech = isFinal ? "" : contentAfterWake;
      if (contentAfterWake.length >= 3) {
        matchAndAdvance(contentAfterWake, isFinal);
      }
      return;
    }

    if (isStandaloneCommand(normalized, ["暂停", "停一下", "先停一下", "停"])) {
      recordVoiceLog("voice-command", { command: "pause" });
      pauseReading();
      state.finalizedSpeech = "";
      state.interimSpeech = "";
      return;
    }
    if (isStandaloneCommand(normalized, ["继续", "继续读", "接着读", "开始"])) {
      recordVoiceLog("voice-command", { command: "resume" });
      resumeReading();
      state.finalizedSpeech = "";
      state.interimSpeech = "";
      return;
    }
    if (isStandaloneCommand(normalized, ["重新开始", "回到开头", "从头开始"])) {
      recordVoiceLog("voice-command", { command: "restart" });
      restartReading();
      return;
    }
    if (state.playState !== "playing") return;

    if (isFinal) {
      state.finalizedSpeech = `${state.finalizedSpeech}${normalized}`.slice(-140);
      state.interimSpeech = "";
    } else {
      state.interimSpeech = normalized.slice(-90);
    }
    const speechTail = `${state.finalizedSpeech}${state.interimSpeech}`.slice(-100);
    matchAndAdvance(speechTail, isFinal);
  }

  function isStandaloneCommand(normalized, commands) {
    return commands.some((command) => normalized === command || normalized === `${command}吧`);
  }

  function commonPrefixLength(a, b) {
    const length = Math.min(a.length, b.length);
    let index = 0;
    while (index < length && a[index] === b[index]) index += 1;
    return index;
  }

  function findBestExactMatch(speechTail, from, searchStart, searchEnd) {
    const maxNeedle = Math.min(18, speechTail.length);
    const minNeedle = 4;
    for (let needleLength = maxNeedle; needleLength >= minNeedle; needleLength -= 1) {
      const needle = speechTail.slice(-needleLength);
      const occurrences = [];
      let matchAt = state.normalized.indexOf(needle, searchStart);
      while (matchAt !== -1 && matchAt <= searchEnd) {
        const expectedStart = Math.max(0, Math.max(from, state.progress - Math.min(18, needleLength)));
        const distance = Math.abs(matchAt - expectedStart);
        const aheadBonus = matchAt >= from - 2 ? 7 : -12;
        occurrences.push({
          start: matchAt,
          end: matchAt + needleLength,
          score: needleLength * 4 + aheadBonus - distance * 0.14,
        });
        matchAt = state.normalized.indexOf(needle, matchAt + 1);
      }
      if (occurrences.length) {
        occurrences.sort((a, b) => b.score - a.score);
        return occurrences[0];
      }
    }
    return null;
  }

  function bigrams(text) {
    if (text.length < 2) return [text];
    const result = [];
    for (let index = 0; index < text.length - 1; index += 1) {
      result.push(text.slice(index, index + 2));
    }
    return result;
  }

  function diceCoefficient(a, b) {
    if (!a || !b) return 0;
    const left = bigrams(a);
    const right = bigrams(b);
    const counts = new Map();
    for (const item of left) counts.set(item, (counts.get(item) || 0) + 1);
    let overlap = 0;
    for (const item of right) {
      const count = counts.get(item) || 0;
      if (count > 0) {
        overlap += 1;
        counts.set(item, count - 1);
      }
    }
    return (2 * overlap) / (left.length + right.length);
  }

  function findFuzzyMatch(speechTail, from, searchStart, searchEnd) {
    const needleLength = Math.min(22, speechTail.length);
    if (needleLength < 5) return null;
    const needle = speechTail.slice(-needleLength);
    const candidateLength = needleLength + 8;
    let best = null;

    for (let start = searchStart; start <= searchEnd; start += 1) {
      const candidate = state.normalized.slice(start, start + candidateLength);
      if (candidate.length < Math.min(5, needle.length)) continue;
      const similarity = diceCoefficient(needle, candidate);
      const distancePenalty = Math.abs(start - from) * 0.0015;
      const score = similarity - distancePenalty;
      if (!best || score > best.score) best = { start, score, similarity };
    }

    if (!best || best.similarity < 0.45) return null;
    const exactPrefix = commonPrefixLength(best.start ? state.normalized.slice(best.start) : "", needle);
    const advance = Math.max(needle.length, exactPrefix);
    return {
      start: best.start,
      end: Math.min(state.normalized.length, best.start + Math.min(advance, 30)),
      score: best.score,
    };
  }

  function matchAndAdvance(speechTail, isFinal = false) {
    if (!state.normalized.length || !speechTail) return;
    const from = state.progress;
    const searchStart = Math.max(0, state.progress - 24);
    const searchEnd = Math.min(
      Math.max(0, state.normalized.length - 3),
      state.progress + Math.max(190, speechTail.length * 8),
    );

    const exactMatch = findBestExactMatch(speechTail, from, searchStart, searchEnd);
    const fuzzyMatch = exactMatch ? null : findFuzzyMatch(speechTail, from, searchStart, searchEnd);
    const match = exactMatch || fuzzyMatch;
    if (!match) {
      recordVoiceLog("match-miss", { tail: speechTail.slice(-36) });
      return;
    }

    const nextProgress = clamp(match.end, 0, state.normalized.length);
    const correctionDelta = nextProgress - state.progress;
    recordVoiceLog("match", {
      method: exactMatch ? "exact" : "fuzzy",
      tail: speechTail.slice(-36),
      nextProgress,
      correctionDelta,
    });
    if (isFinal) {
      state.interimSpeech = "";
      if (state.finalizedSpeech.length > 80) {
        state.finalizedSpeech = state.finalizedSpeech.slice(-80);
      }
    }

    if (Math.abs(correctionDelta) < 3) return;
    if (correctionDelta < -6 && Math.abs(correctionDelta) > 46) return;
    if (correctionDelta < 0 && speechTail.length < 6) return;

    state.quickCorrectionUntil =
      performance.now() + (Math.abs(correctionDelta) >= 12 ? 620 : 280);
    state.manualProgress = nextProgress;
    setProgress(nextProgress, { center: true });

    updateSpeedUI();
  }

  function setProgress(nextProgress, { center = true, preserveFinish = false } = {}) {
    if (!state.normalized.length) {
      state.progress = 0;
      updateProgressUI();
      return;
    }

    state.progress = clamp(Math.round(nextProgress), 0, state.normalized.length);
    const displayIndex = Math.min(state.progress, state.normalized.length - 1);
    const record = state.charMap[displayIndex];
    if (!record) return;

    if (state.currentWord && state.currentWord !== record) {
      state.currentWord.element.classList.remove("is-active");
    }
    if (state.readFrontier > state.progress) {
      for (const item of state.wordRecords) {
        item.element.classList.toggle("is-read", item.end <= state.progress);
      }
    } else {
      for (const item of state.wordRecords) {
        if (item.end <= state.progress && !item.element.classList.contains("is-read")) {
          item.element.classList.add("is-read");
        }
      }
    }

    record.element.classList.remove("is-read");
    record.element.classList.add("is-active");
    state.currentWord = record;
    state.readFrontier = state.progress;
    updateProgressUI();

    if (center) centerProgress();
    if (!preserveFinish && state.progress >= state.normalized.length - 2) finishReading();
  }

  function updateProgressUI() {
    const total = state.normalized.length;
    const percent = total ? clamp((state.progress / total) * 100, 0, 100) : 0;
    elements.progressRailFill.style.height = `${percent}%`;
    elements.progressPercent.textContent = `${Math.round(percent)}%`;
  }

  function centerProgress({ immediate = false } = {}) {
    if (!state.currentWord) return;
    if (Date.now() < state.userScrollHoldUntil) return;
    const stageRect = elements.stage.getBoundingClientRect();
    const viewportRect = elements.viewport.getBoundingClientRect();
    const wordRect = state.currentWord.element.getBoundingClientRect();
    const currentAbsoluteTop = wordRect.top - viewportRect.top + elements.viewport.scrollTop;
    const focusY = viewportRect.top - stageRect.top + viewportRect.height * 0.46;
    state.targetScroll = clamp(
      currentAbsoluteTop + wordRect.height * 0.5 - focusY,
      0,
      Math.max(0, elements.viewport.scrollHeight - elements.viewport.clientHeight),
    );
    if (immediate) {
      state.renderedScroll = state.targetScroll;
      elements.viewport.scrollTop = state.targetScroll;
    }
    startScrollAnimation();
  }

  function startScrollAnimation() {
    if (state.scrollFrame) return;
    const animate = () => {
      state.scrollFrame = 0;
      const delta = state.targetScroll - state.renderedScroll;
      if (Math.abs(delta) < 0.35) {
        state.renderedScroll = state.targetScroll;
        elements.viewport.scrollTop = state.renderedScroll;
        return;
      }
      const correctionBoost =
        state.quickCorrectionUntil > performance.now() ? 0.2 : 0;
      const ease = window.matchMedia("(prefers-reduced-motion: reduce)")
        ? 1
        : 0.17 + correctionBoost;
      state.renderedScroll += delta * ease;
      elements.viewport.scrollTop = state.renderedScroll;
      state.scrollFrame = requestAnimationFrame(animate);
    };
    state.scrollFrame = requestAnimationFrame(animate);
  }

  function beginReading(source = "button") {
    if (!state.normalized.length) {
      openEditor();
      showToast("先粘贴一份提词稿。");
      return;
    }
    hideWakeCard();
    hideFirstRunTip();
    elements.finishCard.hidden = true;
    state.finishShown = false;
    if (state.progress >= state.normalized.length - 2) {
      restartReading(false);
    }
    setPrimaryControlMode("playing");
    state.lastProgressAt = performance.now();
    if (state.micOn) state.lastVoicedAt = performance.now();
    if (source === "voice") {
      state.finalizedSpeech = "";
      state.interimSpeech = "";
      setStatus("自动滚动 · 语音校准中", "live");
      if (!state.micOn) startVoiceSession();
    } else if (state.micOn) {
      setStatus("自动滚动 · 语音等待中", "live");
    }
    startManualReading();
  }

  function pauseReading({ silent = false } = {}) {
    stopManualReading();
    if (state.playState !== "playing") return;
    setPrimaryControlMode("paused");
    if (state.micOn) setStatus("已暂停 · 说「继续」恢复", "live");
    else setStatus("已暂停");
    if (!silent) showToast("已停在当前位置。");
  }

  function resumeReading() {
    if (!state.normalized.length) return;
    hideWakeCard();
    setPrimaryControlMode("playing");
    state.lastProgressAt = performance.now();
    if (state.micOn) state.lastVoicedAt = performance.now();
    if (state.micOn) {
      setStatus("自动滚动 · 语音校准中", "live");
    }
    startManualReading();
    elements.finishCard.hidden = true;
  }

  function restartReading(showMessage = true) {
    stopManualReading();
    state.lastProgressAt = performance.now();
    state.estimatedSpeed = 0;
    state.manualProgress = 0;
    elements.finishCard.hidden = true;
    state.finishShown = false;
    setProgress(0, { center: true, preserveFinish: true });
    updateSpeedUI();
    requestAnimationFrame(() => centerProgress({ immediate: true }));
    setPrimaryControlMode("paused");
    if (state.micOn) setStatus("已回到开头 · 继续朗读即可", "live");
    else setStatus("已回到开头");
    if (showMessage) showToast("已回到开头。");
  }

  function finishReading() {
    if (state.finishShown) return;
    state.finishShown = true;
    stopManualReading();
    elements.finishCard.hidden = false;
    setPrimaryControlMode("complete");
    if (state.micOn) setStatus("朗读完成", "live");
    else setStatus("朗读完成");
  }

  function startManualReading() {
    stopManualReading();
    state.manualProgress = state.progress;
    state.manualFrame = requestAnimationFrame(manualTick);
    state.lastManualFrameAt = performance.now();
  }

  function stopManualReading() {
    if (state.manualFrame) cancelAnimationFrame(state.manualFrame);
    state.manualFrame = 0;
  }

  function manualTick(timestamp) {
    if (state.playState !== "playing") {
      state.manualFrame = 0;
      return;
    }
    const elapsed = Math.min(80, timestamp - state.lastManualFrameAt);
    state.lastManualFrameAt = timestamp;
    if (state.micOn) {
      const speedDelta = clamp(
        state.targetSpeed - state.manualSpeed,
        -(22 * elapsed) / 1000,
        (22 * elapsed) / 1000,
      );
      state.manualSpeed += speedDelta;
    }
    const silentFor = performance.now() - state.lastVoicedAt;
    const waitingForVoice = state.micOn && state.lastVoicedAt && silentFor > 1400;
    const advance = waitingForVoice ? 0 : (state.manualSpeed / 60000) * elapsed;
    state.manualProgress = Math.min(state.normalized.length, state.manualProgress + advance);
    const displayIndex = Math.min(Math.floor(state.manualProgress), state.normalized.length - 1);
    setProgress(displayIndex, { center: true });
    if (
      state.micOn &&
      timestamp - state.lastVoiceStatusAt > 1500
    ) {
      state.lastVoiceStatusAt = timestamp;
      const recognitionLag = performance.now() - state.lastRecognizedAt;
      const speedLabel = `动态 ${Math.round(state.manualSpeed)} 字/分`;
      if (state.voiceActive) {
        setStatus(
          state.lastRecognizedAt && recognitionLag < 2800
            ? `语音已识别 · ${speedLabel}`
            : `检测到朗读 · ${speedLabel}`,
          "live",
        );
      } else {
        setStatus(`检测到停顿 · ${speedLabel} 等待继续`, "live");
      }
    }
    if (timestamp - state.lastSpeedUiAt > 450) {
      state.lastSpeedUiAt = timestamp;
      elements.manualSpeedValue.textContent = String(Math.round(state.manualSpeed));
      updateSpeedUI();
    }
    if (state.manualProgress < state.normalized.length) {
      state.manualFrame = requestAnimationFrame(manualTick);
    } else {
      state.manualFrame = 0;
    }
  }

  function enableManualMode({ notify = true } = {}) {
    state.manualMode = true;
    elements.app.classList.add("is-manual");
    elements.paceLabel.textContent = "匀速滚动";
    setStatus("匀速滚动模式");
    setPrimaryControlMode(state.playState === "playing" ? "playing" : "idle");
    if (state.playState === "playing") startManualReading();
    if (notify) {
      showToast("当前浏览器不支持语音跟随，已切换为匀速滚动。推荐使用 Chrome、Edge 或 Safari。", 5200);
    }
  }

  function updateSpeedUI() {
    elements.manualSpeedValue.textContent = String(state.manualSpeed);
    if (state.manualMode) {
      elements.paceValue.textContent = String(state.manualSpeed);
      return;
    }
    elements.paceLabel.textContent = state.micOn ? "动态速度" : "自动滚动";
    elements.paceValue.textContent = String(state.manualSpeed);
  }

  function handlePrimaryAction() {
    if (!state.normalized.length) {
      openEditor();
      return;
    }

    if (!state.micOn) {
      startVoiceSession();
      return;
    }

    if (state.wakeArmed) {
      beginReading("voice");
      return;
    }

    if (state.playState === "playing") {
      pauseReading();
    } else if (state.playState === "paused") {
      resumeReading();
    } else if (state.playState === "complete") {
      restartReading(false);
      beginReading("voice");
    } else {
      showWakeCard();
    }
  }

  function openEditor() {
    elements.scriptInput.value = state.script;
    updateEditorMetrics();
    elements.editorBackdrop.hidden = false;
    elements.editorDrawer.classList.add("is-open");
    elements.editorDrawer.setAttribute("aria-hidden", "false");
    requestAnimationFrame(() => elements.scriptInput.focus());
  }

  function closeEditor() {
    elements.editorDrawer.classList.remove("is-open");
    elements.editorDrawer.setAttribute("aria-hidden", "true");
    window.setTimeout(() => {
      if (!elements.editorDrawer.classList.contains("is-open")) {
        elements.editorBackdrop.hidden = true;
      }
    }, 280);
  }

  function saveEditorScript() {
    const nextScript = elements.scriptInput.value.trim();
    if (!normalizeText(nextScript).length) {
      showToast("稿子里还没有可朗读的文字，先输入一些内容。");
      elements.scriptInput.focus();
      return;
    }
    setScript(nextScript);
    closeEditor();
    setPrimaryControlMode("idle");
    if (state.micOn) {
      resetRecognitionSession({ armForWake: true });
      setStatus("新稿件已就绪 · 说「开始」", "live");
      showToast("新稿件已保存。请说「开始」，从新稿第一段继续。", 4600);
    } else {
      setStatus("稿件已保存");
      showToast("稿件已保存，并已回到开头。点「语音跟读」即可开始。");
    }
  }

  function openHelp() {
    elements.helpBackdrop.hidden = false;
    elements.helpModal.hidden = false;
    requestAnimationFrame(() => elements.helpConfirmButton.focus());
  }

  function closeHelp() {
    elements.helpBackdrop.hidden = true;
    elements.helpModal.hidden = true;
  }

  function toggleMirror() {
    state.mirrored = !state.mirrored;
    elements.app.classList.toggle("is-mirrored", state.mirrored);
    elements.mirrorButton.classList.toggle("is-active", state.mirrored);
    elements.mirrorButton.setAttribute("aria-label", state.mirrored ? "关闭镜像显示" : "开启镜像显示");
    elements.mirrorButton.title = state.mirrored ? "关闭镜像显示" : "镜像显示";
    saveSettings();
    showToast(state.mirrored ? "镜像显示已开启。" : "镜像显示已关闭。", 1600);
  }

  async function toggleFullscreen() {
    try {
      if (!document.fullscreenElement) {
        await document.documentElement.requestFullscreen();
        elements.fullscreenButton.classList.add("is-active");
        elements.fullscreenButton.setAttribute("aria-label", "退出全屏");
      } else {
        await document.exitFullscreen();
        elements.fullscreenButton.classList.remove("is-active");
        elements.fullscreenButton.setAttribute("aria-label", "进入全屏");
      }
    } catch {
      showToast("当前浏览器不支持全屏，或全屏请求被拦截。");
    }
  }

  function handleManualSpeed(delta) {
    state.speedBias = clamp(state.speedBias + delta, -100, 100);
    state.manualSpeed = clamp(state.manualSpeed + delta, 80, 320);
    if (state.micOn) state.targetSpeed = clamp(state.targetSpeed + delta, 80, 320);
    elements.manualSpeedValue.textContent = String(state.manualSpeed);
    updateSpeedUI();
    saveSettings();
  }

  function handleViewportInteraction() {
    state.userScrollHoldUntil = Date.now() + 1250;
    window.clearTimeout(handleViewportInteraction.timer);
    handleViewportInteraction.timer = window.setTimeout(() => {
      state.renderedScroll = elements.viewport.scrollTop;
      centerProgress();
    }, 1300);
  }

  function handleKeyboard(event) {
    const target = event.target;
    const isTyping =
      target instanceof HTMLTextAreaElement ||
      target instanceof HTMLInputElement ||
      target?.isContentEditable;
    if (isTyping) return;
    if (!elements.helpModal.hidden || elements.editorDrawer.classList.contains("is-open")) {
      if (event.key === "Escape") {
        closeHelp();
        closeEditor();
      }
      return;
    }

    if (event.code === "Space") {
      event.preventDefault();
      handlePrimaryAction();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      setProgress(state.progress + Math.max(1, Math.round(state.normalized.length / 90)), { center: true });
      state.manualProgress = state.progress;
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setProgress(state.progress - Math.max(1, Math.round(state.normalized.length / 90)), { center: true });
      state.manualProgress = state.progress;
    } else if (event.key === "r" || event.key === "R") {
      restartReading();
    } else if (event.key === "Escape") {
      if (state.wakeArmed) hideWakeCard();
      if (state.playState === "playing") pauseReading();
    }
  }

  function bindEvents() {
    elements.primaryButton.addEventListener("click", handlePrimaryAction);
    elements.stopVoiceButton.addEventListener("click", () => stopVoiceSession());
    elements.restartButton.addEventListener("click", () => restartReading());
    elements.startWithoutWakeButton.addEventListener("click", () => beginReading("voice"));
    elements.finishRestartButton.addEventListener("click", () => {
      restartReading(false);
      setPrimaryControlMode(state.micOn ? "paused" : "idle");
    });
    elements.slowerButton.addEventListener("click", () => handleManualSpeed(-10));
    elements.fasterButton.addEventListener("click", () => handleManualSpeed(10));
    elements.fontSmallerButton.addEventListener("click", () => changeFontSize(-2));
    elements.fontLargerButton.addEventListener("click", () => changeFontSize(2));
    elements.mirrorButton.addEventListener("click", toggleMirror);
    elements.fullscreenButton.addEventListener("click", toggleFullscreen);
    elements.editButton.addEventListener("click", openEditor);
    elements.closeEditorButton.addEventListener("click", closeEditor);
    elements.cancelEditorButton.addEventListener("click", closeEditor);
    elements.editorBackdrop.addEventListener("click", closeEditor);
    elements.saveScriptButton.addEventListener("click", saveEditorScript);
    elements.scriptInput.addEventListener("input", updateEditorMetrics);
    elements.loadSampleButton.addEventListener("click", () => {
      elements.scriptInput.value = DEFAULT_SCRIPT;
      updateEditorMetrics();
    });
    elements.clearButton.addEventListener("click", () => {
      if (elements.scriptInput.value.trim() && !window.confirm("确定清空当前稿件吗？")) return;
      elements.scriptInput.value = "";
      updateEditorMetrics();
      elements.scriptInput.focus();
    });
    elements.fileInput.addEventListener("change", async () => {
      const file = elements.fileInput.files?.[0];
      if (!file) return;
      try {
        elements.scriptInput.value = await file.text();
        updateEditorMetrics();
        showToast(`已导入 ${file.name}`);
      } catch {
        showToast("文件读取失败，请换一个 TXT 文件。");
      } finally {
        elements.fileInput.value = "";
      }
    });
    elements.helpButton.addEventListener("click", openHelp);
    elements.closeHelpButton.addEventListener("click", closeHelp);
    elements.helpConfirmButton.addEventListener("click", closeHelp);
    elements.helpBackdrop.addEventListener("click", closeHelp);
    elements.dismissTipButton.addEventListener("click", () => hideFirstRunTip());
    elements.viewport.addEventListener("wheel", handleViewportInteraction, { passive: true });
    elements.viewport.addEventListener("touchstart", handleViewportInteraction, { passive: true });
    document.addEventListener("keydown", handleKeyboard);
    document.addEventListener("fullscreenchange", () => {
      const fullscreen = Boolean(document.fullscreenElement);
      elements.fullscreenButton.classList.toggle("is-active", fullscreen);
      elements.fullscreenButton.setAttribute("aria-label", fullscreen ? "退出全屏" : "进入全屏");
    });
    window.addEventListener("resize", () => {
      applyFontSize();
      requestAnimationFrame(() => centerProgress({ immediate: true }));
    });
    window.addEventListener("beforeunload", () => {
      if (state.micOn) stopVoiceSession({ silent: true });
    });
    window.addEventListener("pagehide", () => {
      if (state.micOn) stopVoiceSession({ silent: true });
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden && state.micOn) {
        stopVoiceSession({ silent: true });
      }
    });
  }

  function init() {
    window.__prompterDebug = {
      getLog: () => JSON.parse(JSON.stringify(state.voiceLog)),
      clearLog: () => {
        state.voiceLog = [];
      },
      snapshot: () => ({
        progress: state.progress,
        manualProgress: state.manualProgress,
        autoSpeed: state.manualSpeed,
        targetSpeed: state.targetSpeed,
        estimatedSpeed: state.estimatedSpeed,
        voiceEnergy: Math.round(state.voiceEnergy * 10000) / 10000,
        voiceActive: state.voiceActive,
        playState: state.playState,
        microphone: state.micOn,
        wakeArmed: state.wakeArmed,
        finalizedSpeech: state.finalizedSpeech,
        localModelReady: state.localVoice.ready,
        totalCharacters: state.normalized.length,
        scriptText: state.script,
      }),
      // 页面级验证用：没有真麦克风时，模拟「已经开了麦克风、收到了识别结果」和「还在出声」。
      startForTest: () => {
        state.micOn = true;
        hideWakeCard();
        beginReading("button");
      },
      feedForTest: (text, isFinal = true) => handleLocalTranscript(text, isFinal),
      voiceForTest: () => {
        state.lastVoicedAt = performance.now();
        state.voiceActive = true;
      },
      setScriptForTest: (text) => {
        setScript(text);
        if (state.micOn) resetRecognitionSession({ armForWake: true });
      },
    };
    loadSettings();
    bindEvents();
    state.script = getSavedScript();
    elements.scriptInput.value = state.script;
    updateEditorMetrics();
    renderScript(state.script);
    updateSpeedUI();
    setPrimaryControlMode("idle");
    const chip = document.getElementById("mmbSource");
    if (chip && PAGE.source) {
      chip.textContent = PAGE.source;
      chip.title = PAGE.sourcePath || PAGE.source;
      chip.classList.toggle("is-final", PAGE.stage === "已定稿");
    }
    if (Array.isArray(PAGE.missing) && PAGE.missing.length) {
      enableManualMode({ notify: false });
      setStatus("本地语音资产不完整 · 匀速滚动", "error");
      showToast("提词器的本地语音资产不全，先用匀速滚动；补全后刷新这一页。", 6200);
    }
    if (localStorage.getItem("voice-prompter-tip-dismissed") === "1") {
      hideFirstRunTip(false);
    }
    window.setTimeout(() => centerProgress({ immediate: true }), 60);
  }

  init();
})();

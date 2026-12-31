(() => {
  "use strict";

  const EXACT_BV_RE = /^BV[a-zA-Z0-9]{10}$/;
  const VIDEO_PATH_BV_RE = /\/video\/(BV[a-zA-Z0-9]{10})(?![a-zA-Z0-9])/;
  const BOUNDED_BV_RE = /(?<![a-zA-Z0-9])(BV[a-zA-Z0-9]{10})(?![a-zA-Z0-9])/;

  const TYPE_LABELS = {
    bvid: "纯 BV 号",
    url: "完整链接",
    text: "文本提取",
  };

  const SOURCE_LABELS = {
    bilibili_subtitle: "官方 / AI 字幕",
    asr_siliconflow: "ASR · 硅基流动",
    asr_faster_whisper: "ASR · 本地 faster-whisper",
  };

  const state = {
    lastExtracted: null,
    lastVideo: null,
    results: [],
    activeResultIdx: 0,
    activeView: "txt",
    folderToken: "",
    folderName: "",
    toastTimer: null,
    defaultCloudModel: "FunAudioLLM/SenseVoiceSmall",
    defaultLocalModel: "small",
    fasterWhisperAvailable: false,
    hasEnvAsrKey: false,
    hasEnvAsrModelDir: false,
    localAsrState: "idle",
    localAsrPollTimer: null,
    localAsrInstallingStarted: false,
    seasonSelected: new Set(),
    seasonSection: "",
    seasonJobId: "",
    seasonJobRunning: false,
    seasonPollTimer: null,
    seasonEpisodeStatuses: {},
  };

  const $ = (id) => document.getElementById(id);

  // DOM 引用
  const els = {
    versionPill: $("versionPill"),
    localAsrPill: $("localAsrPill"),
    ytdlpPill: $("ytdlpPill"),
    bvRawInput: $("bvRawInput"),
    autoLinkBv: $("autoLinkBv"),
    btnPasteBv: $("btnPasteBv"),
    btnClearBv: $("btnClearBv"),
    btnExtractBv: $("btnExtractBv"),
    bvFeedback: $("bvFeedback"),
    bvResultBox: $("bvResultBox"),
    bvInputTypeBadge: $("bvInputTypeBadge"),
    bvPageBadge: $("bvPageBadge"),
    bvSyncBadge: $("bvSyncBadge"),
    bvOutputValue: $("bvOutputValue"),
    btnCopyBv: $("btnCopyBv"),
    btnUseBv: $("btnUseBv"),
    bvCanonicalLink: $("bvCanonicalLink"),
    btnCopyCanonical: $("btnCopyCanonical"),
    extractCard: $("extractCard"),
    targetInput: $("targetInput"),
    targetParsedHint: $("targetParsedHint"),
    btnQueryInfo: $("btnQueryInfo"),
    btnExtractSub: $("btnExtractSub"),
    pageSelect: $("pageSelect"),
    folderPicker: $("folderPicker"),
    selectedFolderLabel: $("selectedFolderLabel"),
    btnPickFolder: $("btnPickFolder"),
    btnClearFolder: $("btnClearFolder"),
    videoInfoPanel: $("videoInfoPanel"),
    videoTitle: $("videoTitle"),
    videoMetaLine: $("videoMetaLine"),
    videoBvidBadge: $("videoBvidBadge"),
    videoPageList: $("videoPageList"),
    videoNoSubAsrTip: $("videoNoSubAsrTip"),
    videoNoSubAsrTipText: $("videoNoSubAsrTipText"),
    btnQuickInstallLocalAsr: $("btnQuickInstallLocalAsr"),
    seasonPanel: $("seasonPanel"),
    seasonTitle: $("seasonTitle"),
    seasonMetaLine: $("seasonMetaLine"),
    seasonSectionSelect: $("seasonSectionSelect"),
    btnSeasonSelectAll: $("btnSeasonSelectAll"),
    btnSeasonSelectNone: $("btnSeasonSelectNone"),
    btnSeasonSelectInvert: $("btnSeasonSelectInvert"),
    seasonPageModeSelect: $("seasonPageModeSelect"),
    btnExtractSeason: $("btnExtractSeason"),
    seasonEpisodeList: $("seasonEpisodeList"),
    seasonProgressPanel: $("seasonProgressPanel"),
    seasonProgressText: $("seasonProgressText"),
    seasonProgressStats: $("seasonProgressStats"),
    seasonProgressBar: $("seasonProgressBar"),
    seasonProgressFill: $("seasonProgressFill"),
    advancedBox: $("advancedBox"),
    localAsrInstallCard: $("localAsrInstallCard"),
    localAsrStateBadge: $("localAsrStateBadge"),
    localAsrStateDesc: $("localAsrStateDesc"),
    localAsrEnvMeta: $("localAsrEnvMeta"),
    btnInstallLocalAsr: $("btnInstallLocalAsr"),
    btnUninstallLocalAsr: $("btnUninstallLocalAsr"),
    btnRefreshLocalAsr: $("btnRefreshLocalAsr"),
    localAsrInstallLog: $("localAsrInstallLog"),
    asrProviderField: $("asrProviderField"),
    asrProviderSelect: $("asrProviderSelect"),
    asrProviderHint: $("asrProviderHint"),
    asrKeyField: $("asrKeyField"),
    asrKeyInput: $("asrKeyInput"),
    btnToggleAsrKey: $("btnToggleAsrKey"),
    asrKeyEnvHint: $("asrKeyEnvHint"),
    asrModelField: $("asrModelField"),
    asrModelInput: $("asrModelInput"),
    asrModelHint: $("asrModelHint"),
    localAsrOptions: $("localAsrOptions"),
    asrLocalModelSelect: $("asrLocalModelSelect"),
    asrLocalModelHint: $("asrLocalModelHint"),
    asrDeviceSelect: $("asrDeviceSelect"),
    asrComputeTypeSelect: $("asrComputeTypeSelect"),
    asrLanguageSelect: $("asrLanguageSelect"),
    asrBatchSizeSelect: $("asrBatchSizeSelect"),
    asrBeamSizeSelect: $("asrBeamSizeSelect"),
    asrVadInput: $("asrVadInput"),
    prefetchSelect: $("prefetchSelect"),
    proxyInput: $("proxyInput"),
    proxyEnvHint: $("proxyEnvHint"),
    useCacheInput: $("useCacheInput"),
    useYtdlpInput: $("useYtdlpInput"),
    noSslVerifyInput: $("noSslVerifyInput"),
    extractFeedback: $("extractFeedback"),
    logPanel: $("logPanel"),
    logContent: $("logContent"),
    resultCard: $("resultCard"),
    resultMetaBar: $("resultMetaBar"),
    resultPageTabs: $("resultPageTabs"),
    resultStats: $("resultStats"),
    resultPreview: $("resultPreview"),
    btnCopyResult: $("btnCopyResult"),
    btnDownloadSrt: $("btnDownloadSrt"),
    btnDownloadTxt: $("btnDownloadTxt"),
    btnDownloadJson: $("btnDownloadJson"),
    btnRefreshHistory: $("btnRefreshHistory"),
    historyEmpty: $("historyEmpty"),
    historyList: $("historyList"),
    toast: $("toast"),
  };

  function showToast(message) {
    els.toast.textContent = message;
    els.toast.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      els.toast.classList.add("hidden");
    }, 2200);
  }

  function setFeedback(el, type, message) {
    if (!message) {
      el.classList.add("hidden");
      el.textContent = "";
      el.className = "inline-feedback hidden";
      return;
    }
    el.className = `inline-feedback is-${type}`;
    el.textContent = message;
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
  }

  function formatElapsed(seconds) {
    const sec = Math.max(0, Number(seconds) || 0);
    if (sec < 10) return `${sec.toFixed(2)}s`;
    if (sec < 60) return `${sec.toFixed(1)}s`;
    const totalInt = Math.floor(sec);
    const h = Math.floor(totalInt / 3600);
    const m = Math.floor((totalInt % 3600) / 60);
    if (h > 0) {
      const s = totalInt % 60;
      return `${h}h ${String(m).padStart(2, "0")}m ${String(s).padStart(2, "0")}s`;
    }
    const s = sec - m * 60;
    return `${m}m ${s.toFixed(1).padStart(4, "0")}s`;
  }

  function formatTimeAgo(unixSec) {
    if (!unixSec) return "";
    const date = new Date(unixSec * 1000);
    return date.toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  async function copyText(text, successMsg) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      showToast(successMsg || "已复制到剪贴板");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        showToast(successMsg || "已复制到剪贴板");
      } catch {
        showToast("复制失败，请手动选择复制");
      }
      document.body.removeChild(ta);
    }
  }

  async function apiJson(url, options) {
    const resp = await fetch(url, options);
    let data;
    try {
      data = await resp.json();
    } catch {
      throw new Error(`服务返回了非 JSON 响应 (HTTP ${resp.status})`);
    }
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `请求失败 (HTTP ${resp.status})`);
    }
    return data;
  }

  // 前端即时解析 BV 号（与后端 parse_video_input 规则保持一致）
  function parseVideoInputLocal(raw) {
    const text = (raw || "").trim();
    if (!text) return null;

    if (EXACT_BV_RE.test(text)) {
      return {
        bvid: text,
        input_type: "bvid",
        page: null,
        canonical_url: `https://www.bilibili.com/video/${text}`,
      };
    }

    const lower = text.toLowerCase();
    const looksLikeUrl =
      text.startsWith("http://") ||
      text.startsWith("https://") ||
      lower.includes("bilibili.com/") ||
      lower.includes("b23.tv/");

    const extractPage = (str) => {
      try {
        const u = new URL(str);
        const p = u.searchParams.get("p");
        if (p && /^\d+$/.test(p.trim())) {
          const num = parseInt(p.trim(), 10);
          return num >= 1 ? num : null;
        }
      } catch {
        return null;
      }
      return null;
    };

    const mPath = text.match(VIDEO_PATH_BV_RE);
    if (mPath) {
      const bvid = mPath[1];
      return {
        bvid,
        input_type: "url",
        page: looksLikeUrl ? extractPage(text) : null,
        canonical_url: `https://www.bilibili.com/video/${bvid}`,
      };
    }

    const mAny = text.match(BOUNDED_BV_RE);
    if (mAny) {
      const bvid = mAny[1];
      return {
        bvid,
        input_type: looksLikeUrl ? "url" : "text",
        page: looksLikeUrl ? extractPage(text) : null,
        canonical_url: `https://www.bilibili.com/video/${bvid}`,
      };
    }

    return { error: lower.includes("b23.tv/") ? "暂不自动展开 b23.tv 短链接，请粘贴完整链接或 BV 号" : "未检测到有效的 BV 号" };
  }

  function syncExtractedToTarget(result, isAuto) {
    if (!result || !result.bvid) return;
    els.targetInput.value = result.bvid;
    const pageTip = result.page ? `，检测到分P P${result.page}` : "";
    els.targetParsedHint.textContent = `${isAuto ? "已从提取模块自动联动" : "已同步"} BV 号: ${result.bvid}${pageTip}`;
    els.targetParsedHint.className = "field-subhint is-ok";
    if (result.page) {
      const pStr = String(result.page);
      if (![...els.pageSelect.options].some((o) => o.value === pStr)) {
        const opt = document.createElement("option");
        opt.value = pStr;
        opt.textContent = `第 ${pStr}P（来自链接参数）`;
        els.pageSelect.insertBefore(opt, els.pageSelect.lastElementChild);
      }
      els.pageSelect.value = pStr;
    }
  }

  function updateLinkUi() {
    const linked = Boolean(els.autoLinkBv.checked && state.lastExtracted);
    els.bvSyncBadge.classList.toggle("hidden", !linked);
    els.btnUseBv.classList.toggle("hidden", els.autoLinkBv.checked);
  }

  function renderBvResult(result) {
    state.lastExtracted = result;
    els.bvInputTypeBadge.textContent = TYPE_LABELS[result.input_type] || "已解析";
    if (result.page) {
      els.bvPageBadge.textContent = `检测到分P: P${result.page}`;
      els.bvPageBadge.classList.remove("hidden");
    } else {
      els.bvPageBadge.classList.add("hidden");
    }
    els.bvOutputValue.textContent = result.bvid;
    els.bvCanonicalLink.textContent = result.canonical_url;
    els.bvCanonicalLink.href = result.canonical_url;
    els.bvResultBox.classList.remove("hidden");
    if (els.autoLinkBv.checked) {
      syncExtractedToTarget(result, true);
    }
    updateLinkUi();
  }

  function hideBvResult() {
    state.lastExtracted = null;
    els.bvResultBox.classList.add("hidden");
    updateLinkUi();
  }

  function updateTargetHint() {
    const raw = els.targetInput.value.trim();
    if (!raw) {
      els.targetParsedHint.textContent = "";
      els.targetParsedHint.className = "field-subhint";
      return;
    }
    const parsed = parseVideoInputLocal(raw);
    if (!parsed || parsed.error) {
      els.targetParsedHint.textContent = parsed ? parsed.error : "";
      els.targetParsedHint.className = "field-subhint is-error";
      return;
    }
    const pageTip = parsed.page ? `，检测到分P P${parsed.page}` : "";
    els.targetParsedHint.textContent = `将使用 BV 号: ${parsed.bvid}${pageTip}`;
    els.targetParsedHint.className = "field-subhint is-ok";
  }

  // 通过后端校验提取 BV 号
  async function extractBvViaApi() {
    const raw = els.bvRawInput.value.trim();
    if (!raw) {
      hideBvResult();
      setFeedback(els.bvFeedback, "error", "请先输入 BV 号或完整 B站视频链接。");
      return;
    }
    els.btnExtractBv.disabled = true;
    try {
      const data = await apiJson("/api/extract-bvid", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ input: raw }),
      });
      setFeedback(els.bvFeedback, "", "");
      renderBvResult(data);
    } catch (err) {
      hideBvResult();
      setFeedback(els.bvFeedback, "error", err.message);
    } finally {
      els.btnExtractBv.disabled = false;
    }
  }

  function handleBvLiveInput() {
    const raw = els.bvRawInput.value.trim();
    if (!raw) {
      setFeedback(els.bvFeedback, "", "");
      hideBvResult();
      return;
    }
    const parsed = parseVideoInputLocal(raw);
    if (!parsed) {
      hideBvResult();
      return;
    }
    if (parsed.error) {
      hideBvResult();
      setFeedback(els.bvFeedback, "error", parsed.error);
      return;
    }
    setFeedback(els.bvFeedback, "", "");
    renderBvResult(parsed);
  }

  function buildDownloadUrl(folderName, fileName, folderToken) {
    const params = new URLSearchParams({
      folder: folderName,
      file: fileName,
      folder_token: folderToken || "",
    });
    return `/api/download?${params.toString()}`;
  }

  function updateFolderPickerUi(hasError = false) {
    const selected = Boolean(state.folderToken);
    els.folderPicker.classList.toggle("is-selected", selected);
    els.folderPicker.classList.toggle("is-error", hasError);
    if (selected) {
      els.selectedFolderLabel.textContent = state.folderName || "已选择文件夹";
      els.selectedFolderLabel.classList.remove("is-empty");
      els.btnPickFolder.textContent = "重新选择";
      els.btnClearFolder.classList.remove("hidden");
    } else {
      els.selectedFolderLabel.textContent = "未选择文件夹";
      els.selectedFolderLabel.classList.add("is-empty");
      els.btnPickFolder.textContent = "选择文件夹";
      els.btnClearFolder.classList.add("hidden");
    }
  }

  function clearSelectedFolder() {
    state.folderToken = "";
    state.folderName = "";
    updateFolderPickerUi(false);
    els.historyEmpty.textContent = "选择输出文件夹后，可在此查看或刷新已保存的字幕记录。";
    els.historyEmpty.classList.remove("hidden");
    els.historyList.classList.add("hidden");
    els.historyList.textContent = "";
  }

  function renderVideoInfo(video) {
    state.lastVideo = video;
    els.videoTitle.textContent = video.title || "未知标题";
    els.videoMetaLine.textContent = `UP主：${video.author || "未知"} · 共 ${video.page_count} P · 总时长 ${formatDuration(video.duration)}`;
    els.videoBvidBadge.textContent = video.bvid;

    // 重建分P下拉框
    const prevValue = els.pageSelect.value;
    els.pageSelect.textContent = "";
    for (const p of video.pages) {
      const opt = document.createElement("option");
      opt.value = String(p.page);
      const subFlag = p.has_subtitle ? "有字幕" : "无字幕/需ASR";
      opt.textContent = `P${p.page}: ${p.part} (${formatDuration(p.duration)}, ${subFlag})`;
      els.pageSelect.appendChild(opt);
    }
    const allOpt = document.createElement("option");
    allOpt.value = "all";
    allOpt.textContent = `全部分P（共 ${video.pages.length} P）`;
    els.pageSelect.appendChild(allOpt);
    if ([...els.pageSelect.options].some((o) => o.value === prevValue)) {
      els.pageSelect.value = prevValue;
    } else if (video.pages.length > 0) {
      els.pageSelect.value = String(video.pages[0].page);
    }

    // 渲染分P字幕列表
    els.videoPageList.textContent = "";
    for (const p of video.pages) {
      const row = document.createElement("div");
      row.className = "page-item";

      const title = document.createElement("span");
      title.className = "page-item-title";
      title.textContent = `P${p.page} · ${p.part} (${formatDuration(p.duration)})`;
      row.appendChild(title);

      const subsWrap = document.createElement("div");
      subsWrap.className = "page-item-subs";
      if (p.subtitles && p.subtitles.length > 0) {
        for (const s of p.subtitles) {
          const badge = document.createElement("span");
          badge.className = s.is_best ? "badge badge-green" : "badge badge-neutral";
          badge.textContent = s.is_best ? `${s.lan_doc}（推荐）` : s.lan_doc;
          subsWrap.appendChild(badge);
        }
      } else {
        const badge = document.createElement("span");
        badge.className = "badge badge-amber";
        badge.textContent = "无字幕 → 需 ASR";
        subsWrap.appendChild(badge);
      }
      row.appendChild(subsWrap);
      els.videoPageList.appendChild(row);
    }

    els.videoInfoPanel.classList.remove("hidden");
    updateVideoNoSubAsrTip();

    // 初始化合集面板
    state.seasonSection = "";
    state.seasonEpisodeStatuses = {};
    state.seasonSelected = new Set();
    if (video.season && Array.isArray(video.season.episodes) && video.season.episodes.length > 0) {
      for (const ep of video.season.episodes) {
        state.seasonSelected.add(ep.index);
      }
    }
    renderSeasonPanel();
  }

  function getVisibleSeasonEpisodes() {
    const season = state.lastVideo && state.lastVideo.season;
    if (!season || !Array.isArray(season.episodes)) return [];
    if (!state.seasonSection) return season.episodes;
    return season.episodes.filter((ep) => ep.section_title === state.seasonSection);
  }

  const SEASON_EP_STATUS_UI = {
    pending: { text: "等待", cls: "badge-neutral" },
    running: { text: "提取中…", cls: "badge-blue" },
    ok: { text: "完成", cls: "badge-green" },
    cached: { text: "缓存命中", cls: "badge-pink" },
    failed: { text: "失败", cls: "badge-amber" },
  };

  function updateExtractSeasonBtn() {
    const season = state.lastVideo && state.lastVideo.season;
    const count = state.seasonSelected.size;
    els.btnExtractSeason.textContent = count > 0 ? `提取所选合集 (${count})` : "提取所选合集";
    els.btnExtractSeason.disabled = !season || count === 0 || state.seasonJobRunning;
  }

  function renderSeasonPanel() {
    const season = state.lastVideo && state.lastVideo.season;
    if (!season || !Array.isArray(season.episodes) || season.episodes.length === 0) {
      els.seasonPanel.classList.add("hidden");
      els.seasonEpisodeList.textContent = "";
      return;
    }

    els.seasonPanel.classList.remove("hidden");
    els.seasonTitle.textContent = season.title || `合集 ${season.id}`;
    const secCount = Array.isArray(season.sections) ? season.sections.length : 1;
    els.seasonMetaLine.textContent = `共 ${season.episode_count} 个视频${secCount > 1 ? ` · ${secCount} 个分栏` : ""} · 勾选后将按集归档并生成清单（单集失败不影响其余）`;

    if (secCount > 1) {
      els.seasonSectionSelect.classList.remove("hidden");
      els.seasonSectionSelect.textContent = "";
      const allOpt = document.createElement("option");
      allOpt.value = "";
      allOpt.textContent = `全部分栏 (${season.episode_count})`;
      els.seasonSectionSelect.appendChild(allOpt);
      for (const sec of season.sections) {
        const opt = document.createElement("option");
        opt.value = sec.title;
        opt.textContent = `${sec.title} (${sec.episode_count})`;
        els.seasonSectionSelect.appendChild(opt);
      }
      els.seasonSectionSelect.value = state.seasonSection;
    } else {
      els.seasonSectionSelect.classList.add("hidden");
    }

    const visible = getVisibleSeasonEpisodes();
    els.seasonEpisodeList.textContent = "";
    for (const ep of visible) {
      const label = document.createElement("label");
      label.className = "season-ep-item";

      const left = document.createElement("span");
      left.className = "season-ep-left";

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = state.seasonSelected.has(ep.index);
      cb.disabled = state.seasonJobRunning;
      cb.addEventListener("change", () => {
        if (cb.checked) {
          state.seasonSelected.add(ep.index);
        } else {
          state.seasonSelected.delete(ep.index);
        }
        updateExtractSeasonBtn();
      });
      left.appendChild(cb);

      const idxSpan = document.createElement("span");
      idxSpan.className = "season-ep-index";
      idxSpan.textContent = `#${ep.index}`;
      left.appendChild(idxSpan);

      const titleSpan = document.createElement("span");
      titleSpan.className = "season-ep-title";
      titleSpan.textContent = ep.title || ep.bvid;
      left.appendChild(titleSpan);

      const right = document.createElement("span");
      right.className = "season-ep-right";

      if (secCount > 1) {
        const secBadge = document.createElement("span");
        secBadge.className = "badge badge-neutral";
        secBadge.textContent = ep.section_title;
        right.appendChild(secBadge);
      }
      if (ep.is_multi_page) {
        const mpBadge = document.createElement("span");
        mpBadge.className = "badge badge-blue";
        mpBadge.textContent = `${ep.videos}P`;
        right.appendChild(mpBadge);
      }

      const metaSpan = document.createElement("span");
      metaSpan.className = "season-ep-meta";
      metaSpan.textContent = `${formatDuration(ep.duration)} · ${ep.bvid}`;
      right.appendChild(metaSpan);

      const stInfo = state.seasonEpisodeStatuses[ep.index];
      if (stInfo && SEASON_EP_STATUS_UI[stInfo.status]) {
        const ui = SEASON_EP_STATUS_UI[stInfo.status];
        const stBadge = document.createElement("span");
        stBadge.className = `badge ${ui.cls}`;
        stBadge.textContent = ui.text;
        if (stInfo.error) stBadge.title = stInfo.error;
        right.appendChild(stBadge);
      }

      label.appendChild(left);
      label.appendChild(right);
      els.seasonEpisodeList.appendChild(label);
    }

    updateExtractSeasonBtn();
  }

  function stopSeasonPolling() {
    if (state.seasonPollTimer) {
      clearTimeout(state.seasonPollTimer);
      state.seasonPollTimer = null;
    }
  }

  function setBusyExtractControls(busy) {
    state.seasonJobRunning = busy;
    els.btnQueryInfo.disabled = busy;
    els.btnExtractSub.disabled = busy;
    els.btnSeasonSelectAll.disabled = busy;
    els.btnSeasonSelectNone.disabled = busy;
    els.btnSeasonSelectInvert.disabled = busy;
    els.seasonSectionSelect.disabled = busy;
    els.seasonPageModeSelect.disabled = busy;
    updateExtractSeasonBtn();
  }

  function applySeasonJobSnapshot(snap) {
    const total = Number(snap.total) || 0;
    const completed = Number(snap.completed) || 0;
    const pct = total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0;

    els.seasonProgressPanel.classList.remove("hidden");
    els.seasonProgressFill.style.width = `${pct}%`;
    els.seasonProgressBar.setAttribute("aria-valuenow", String(pct));
    els.seasonProgressStats.textContent =
      `${completed}/${total} · 成功 ${snap.succeeded || 0} · 缓存 ${snap.cached || 0} · 失败 ${snap.failed || 0}`;

    if (snap.state === "running") {
      const curText = snap.current_bvid
        ? `正在提取 #${snap.current_index} ${snap.current_bvid} · ${(snap.current_title || "").slice(0, 26)}`
        : "正在准备合集任务…";
      els.seasonProgressText.textContent = curText;
    } else if (snap.state === "completed") {
      const elapsedTip =
        typeof snap.elapsed_seconds === "number" && Number.isFinite(snap.elapsed_seconds)
          ? `（耗时 ${formatElapsed(snap.elapsed_seconds)}）`
          : "";
      els.seasonProgressText.textContent = `合集提取完成${elapsedTip}`;
    } else {
      els.seasonProgressText.textContent = `合集任务异常：${snap.error || "未知错误"}`;
    }

    if (Array.isArray(snap.episodes)) {
      const statusMap = {};
      for (const ep of snap.episodes) {
        statusMap[ep.index] = { status: ep.status, error: ep.error || "" };
      }
      state.seasonEpisodeStatuses = statusMap;
      if (state.lastVideo && state.lastVideo.season && state.lastVideo.season.id === snap.season_id) {
        renderSeasonPanel();
      }
    }

    if (Array.isArray(snap.logs) && snap.logs.length > 0) {
      els.logContent.textContent = snap.logs.join("\n");
      els.logPanel.classList.remove("hidden");
      els.logContent.scrollTop = els.logContent.scrollHeight;
    }
  }

  function scheduleSeasonPoll(jobId) {
    stopSeasonPolling();
    state.seasonPollTimer = setTimeout(async () => {
      await pollSeasonStatus(jobId);
    }, 1000);
  }

  async function pollSeasonStatus(jobId) {
    try {
      const params = new URLSearchParams({ job_id: jobId });
      const snap = await apiJson(`/api/season/status?${params.toString()}`);
      applySeasonJobSnapshot(snap);
      if (snap.state === "running") {
        scheduleSeasonPoll(jobId);
        return;
      }
      stopSeasonPolling();
      setBusyExtractControls(false);
      renderSeasonPanel();

      if (snap.state === "completed") {
        const elapsedTip =
          typeof snap.elapsed_seconds === "number" && Number.isFinite(snap.elapsed_seconds)
            ? `，总耗时 ${formatElapsed(snap.elapsed_seconds)}`
            : "";
        const fbType = snap.failed > 0 && snap.succeeded === 0 && snap.cached === 0 ? "error" : "success";
        setFeedback(
          els.extractFeedback,
          fbType,
          `合集提取完成：成功 ${snap.succeeded} · 缓存命中 ${snap.cached} · 失败 ${snap.failed}${elapsedTip}。`
        );
        if (Array.isArray(snap.results) && snap.results.length > 0) {
          state.results = snap.results;
          state.activeResultIdx = 0;
          renderResultCard();
        }
        await loadHistory(false);
      } else {
        setFeedback(els.extractFeedback, "error", snap.error || "合集提取异常中断");
      }
    } catch (err) {
      stopSeasonPolling();
      setBusyExtractControls(false);
      renderSeasonPanel();
      setFeedback(els.extractFeedback, "error", `获取合集进度失败：${err.message}`);
    }
  }

  function updateVideoNoSubAsrTip() {
    const video = state.lastVideo;
    const hasMissingSub = Boolean(
      video && Array.isArray(video.pages) && video.pages.some((p) => !p.has_subtitle)
    );
    const shouldShow =
      hasMissingSub &&
      !state.fasterWhisperAvailable &&
      !state.hasEnvAsrKey;
    els.videoNoSubAsrTip.classList.toggle("hidden", !shouldShow);
    if (!shouldShow) return;
    if (state.localAsrState === "installing") {
      els.videoNoSubAsrTipText.textContent = "正在安装本地 faster-whisper，完成后即可直接提取无字幕分P…";
      els.btnQuickInstallLocalAsr.disabled = true;
      els.btnQuickInstallLocalAsr.textContent = "安装中…";
    } else {
      els.videoNoSubAsrTipText.textContent = "检测到有分P无字幕，且未检测到本地 ASR 或 API Key。";
      els.btnQuickInstallLocalAsr.disabled = false;
      els.btnQuickInstallLocalAsr.textContent = "一键安装本地 ASR";
    }
  }

  function getActiveResult() {
    return state.results[state.activeResultIdx] || null;
  }

  function getActiveContentText(item) {
    if (!item) return "";
    if (state.activeView === "srt") return item.srt || "";
    if (state.activeView === "json") return JSON.stringify(item.metadata || {}, null, 2);
    return item.txt || "";
  }

  function renderResultCard() {
    const item = getActiveResult();
    if (!item) {
      els.resultCard.classList.add("hidden");
      return;
    }

    const meta = item.metadata || {};
    els.resultCard.classList.remove("hidden");

    // 元信息栏
    els.resultMetaBar.textContent = "";
    const addBadge = (text, cls) => {
      const span = document.createElement("span");
      span.className = `badge ${cls}`;
      span.textContent = text;
      els.resultMetaBar.appendChild(span);
    };
    const addText = (text) => {
      const span = document.createElement("span");
      span.textContent = text;
      els.resultMetaBar.appendChild(span);
    };

    addBadge(meta.bvid || "未知BV", "badge-blue mono");
    if (meta.season && meta.season.index) {
      const sBadge = document.createElement("span");
      sBadge.className = "badge badge-pink";
      sBadge.textContent = `合集 #${meta.season.index}`;
      if (meta.season.title) sBadge.title = meta.season.title;
      els.resultMetaBar.appendChild(sBadge);
    }
    addBadge(`P${meta.page || 1}`, "badge-neutral");
    const srcText = SOURCE_LABELS[meta.source] || meta.source || "未知来源";
    addBadge(srcText, meta.source === "bilibili_subtitle" ? "badge-green" : "badge-amber");
    if (meta.timestamp_mode === "estimated") {
      addBadge("估算时间戳", "badge-neutral");
    } else if (meta.timestamp_mode === "exact" && meta.source === "asr_faster_whisper") {
      addBadge("真实时间戳", "badge-green");
    }
    if (item.cached) {
      addBadge("缓存命中", "badge-pink");
    }
    if (typeof meta.elapsed_seconds === "number" && Number.isFinite(meta.elapsed_seconds)) {
      const badge = document.createElement("span");
      badge.className = "badge badge-neutral";
      badge.textContent = `耗时 ${formatElapsed(meta.elapsed_seconds)}`;
      const t = meta.timing || {};
      const parts = [];
      if (typeof t.subtitle_seconds === "number") parts.push(`字幕下载 ${formatElapsed(t.subtitle_seconds)}`);
      if (typeof t.download_seconds === "number") parts.push(`音频下载 ${formatElapsed(t.download_seconds)}`);
      if (typeof t.asr_seconds === "number") parts.push(`ASR ${formatElapsed(t.asr_seconds)}`);
      if (typeof t.total_seconds === "number") parts.push(`总计 ${formatElapsed(t.total_seconds)}`);
      if (parts.length > 0) badge.title = parts.join(" · ");
      els.resultMetaBar.appendChild(badge);
    }
    if (meta.asr_batch_size && meta.asr_batch_size > 1) {
      addBadge(`batch=${meta.asr_batch_size}`, "badge-blue");
    }
    if (meta.subtitle_lang) {
      addText(`轨道：${meta.subtitle_lang}`);
    }
    addText(`${meta.title || ""} · UP：${meta.author || "未知"}`);

    // 分P标签切换
    if (state.results.length > 1) {
      els.resultPageTabs.classList.remove("hidden");
      els.resultPageTabs.textContent = "";
      state.results.forEach((r, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = idx === state.activeResultIdx ? "page-tab-btn active" : "page-tab-btn";
        const rMeta = r.metadata || {};
        if (rMeta.season && rMeta.season.index) {
          btn.textContent = `#${rMeta.season.index} ${rMeta.bvid || ""} P${rMeta.page || 1} · ${(rMeta.part || "").slice(0, 12)}`;
        } else {
          btn.textContent = `P${rMeta.page || idx + 1} · ${(rMeta.part || "").slice(0, 18)}`;
        }
        btn.addEventListener("click", () => {
          state.activeResultIdx = idx;
          renderResultCard();
        });
        els.resultPageTabs.appendChild(btn);
      });
    } else {
      els.resultPageTabs.classList.add("hidden");
    }

    // 视图 tab 状态
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const isActive = btn.dataset.view === state.activeView;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-selected", String(isActive));
    });

    const content = getActiveContentText(item);
    els.resultPreview.textContent = content || "（内容为空）";
    els.resultStats.textContent = `${item.line_count || 0} 行 · ${item.char_count || 0} 字符`;

    // 下载链接
    els.btnDownloadSrt.href = buildDownloadUrl(item.folder_name, "subtitle.srt", state.folderToken);
    els.btnDownloadTxt.href = buildDownloadUrl(item.folder_name, "subtitle.txt", state.folderToken);
    els.btnDownloadJson.href = buildDownloadUrl(item.folder_name, "metadata.json", state.folderToken);
    els.btnDownloadSrt.classList.toggle("hidden", !item.has_srt || !state.folderToken);
    els.btnDownloadTxt.classList.toggle("hidden", !item.has_txt || !state.folderToken);
    els.btnDownloadJson.classList.toggle("hidden", !state.folderToken);
  }

  function updateAsrProviderUi(syncDefaultModel = false) {
    const provider = els.asrProviderSelect.value;
    const isLocalOnly = provider === "faster-whisper";
    const isCloudOnly = provider === "siliconflow";

    els.asrKeyField.classList.toggle("hidden", isLocalOnly);
    els.asrModelField.classList.toggle("hidden", isLocalOnly);
    els.asrProviderField.classList.toggle("field-wide", isLocalOnly);
    els.localAsrOptions.classList.toggle("hidden", isCloudOnly);

    if (syncDefaultModel) {
      const current = els.asrModelInput.value.trim();
      if (isCloudOnly && !current) {
        els.asrModelInput.value = state.defaultCloudModel;
      } else if (!isCloudOnly && current === state.defaultCloudModel) {
        els.asrModelInput.value = "";
      }
    }

    if (isCloudOnly) {
      els.asrModelInput.placeholder = state.defaultCloudModel;
      els.asrModelHint.textContent = `默认：${state.defaultCloudModel}`;
      els.asrModelHint.className = "field-subhint";
    } else {
      els.asrModelInput.placeholder = `留空默认 ${state.defaultCloudModel}`;
      els.asrModelHint.textContent = "自动模式下仅在走硅基流动时使用；走本地时使用下方下拉模型";
      els.asrModelHint.className = "field-subhint";
    }

    els.asrLocalModelHint.textContent = state.hasEnvAsrModelDir
      ? "已检测到 BILI_ASR_MODEL_DIR，将使用自定义目录缓存模型"
      : "首次使用自动下载到 Hugging Face 默认缓存";

    if (isLocalOnly && !state.fasterWhisperAvailable) {
      els.asrProviderHint.textContent = "未检测到 faster-whisper，请先执行：pip install faster-whisper";
      els.asrProviderHint.className = "field-subhint is-error";
    } else if (isLocalOnly && state.fasterWhisperAvailable) {
      els.asrProviderHint.textContent = "已检测到 faster-whisper，首次使用会自动下载模型";
      els.asrProviderHint.className = "field-subhint is-ok";
    } else if (provider === "auto" && state.fasterWhisperAvailable) {
      els.asrProviderHint.textContent = "本地 faster-whisper 已就绪，无 Key 时会自动走本地识别";
      els.asrProviderHint.className = "field-subhint is-ok";
    } else if (provider === "auto") {
      els.asrProviderHint.textContent = "如需免 Key 本地转写，可安装：pip install faster-whisper";
      els.asrProviderHint.className = "field-subhint";
    } else {
      els.asrProviderHint.textContent = "将使用硅基流动 API（纯文本按句估算时间戳）";
      els.asrProviderHint.className = "field-subhint";
    }
  }

  function focusLocalAsrInstallCard() {
    els.advancedBox.open = true;
    els.localAsrInstallCard.scrollIntoView({ behavior: "smooth", block: "center" });
    if (!els.btnInstallLocalAsr.classList.contains("hidden") && !els.btnInstallLocalAsr.disabled) {
      els.btnInstallLocalAsr.focus();
    }
  }

  function stopLocalAsrPolling() {
    if (state.localAsrPollTimer) {
      clearTimeout(state.localAsrPollTimer);
      state.localAsrPollTimer = null;
    }
  }

  function applyLocalAsrStatus(statusData, notifyOnFinish = false) {
    const prevState = state.localAsrState;
    const installed = Boolean(statusData.installed);
    const installState = statusData.state || (installed ? "installed" : "idle");
    state.fasterWhisperAvailable = installed;
    state.localAsrState = installState;

    els.localAsrPill.classList.remove("is-ok", "is-warn", "is-info", "is-error");
    els.localAsrInstallCard.classList.remove("is-installed", "is-installing", "is-error");

    if (installState === "installing") {
      els.localAsrPill.textContent = "本地 ASR 安装中…";
      els.localAsrPill.classList.add("is-info");
      els.localAsrInstallCard.classList.add("is-installing");
      els.localAsrStateBadge.className = "badge badge-blue";
      els.localAsrStateBadge.textContent = "安装中…";
      els.localAsrStateDesc.textContent =
        statusData.message || "正在安装 faster-whisper，首次下载可能需要 1-3 分钟，请勿关闭服务…";
      els.btnInstallLocalAsr.classList.remove("hidden");
      els.btnInstallLocalAsr.disabled = true;
      els.btnInstallLocalAsr.textContent = "正在安装…";
      els.btnUninstallLocalAsr.classList.add("hidden");
      els.btnRefreshLocalAsr.disabled = true;
    } else if (installState === "uninstalling") {
      els.localAsrPill.textContent = "本地 ASR 卸载中…";
      els.localAsrPill.classList.add("is-info");
      els.localAsrInstallCard.classList.add("is-installing");
      els.localAsrStateBadge.className = "badge badge-blue";
      els.localAsrStateBadge.textContent = "卸载中…";
      els.localAsrStateDesc.textContent =
        statusData.message || "正在从当前环境卸载 faster-whisper，请稍候…";
      els.btnInstallLocalAsr.classList.add("hidden");
      els.btnUninstallLocalAsr.classList.remove("hidden");
      els.btnUninstallLocalAsr.disabled = true;
      els.btnUninstallLocalAsr.textContent = "正在卸载…";
      els.btnRefreshLocalAsr.disabled = true;
    } else if (installed) {
      els.localAsrPill.textContent = "本地 ASR 已就绪";
      els.localAsrPill.classList.add("is-ok");
      els.localAsrInstallCard.classList.add("is-installed");
      els.localAsrStateBadge.className = "badge badge-green";
      els.localAsrStateBadge.textContent = "已安装";
      els.localAsrStateDesc.textContent =
        statusData.message || "faster-whisper 已就绪，无字幕视频可免 Key 本地转写（真实时间戳，无需重启服务）。";
      els.btnInstallLocalAsr.classList.add("hidden");
      els.btnInstallLocalAsr.disabled = false;
      els.btnInstallLocalAsr.textContent = "一键安装 faster-whisper";
      els.btnUninstallLocalAsr.classList.remove("hidden");
      els.btnUninstallLocalAsr.disabled = false;
      els.btnUninstallLocalAsr.textContent = "卸载";
      els.btnRefreshLocalAsr.disabled = false;
    } else if (installState === "error") {
      els.localAsrPill.textContent = "本地 ASR 操作失败 · 点击查看";
      els.localAsrPill.classList.add("is-error");
      els.localAsrInstallCard.classList.add("is-error");
      els.localAsrStateBadge.className = "badge badge-amber";
      els.localAsrStateBadge.textContent = "操作失败";
      els.localAsrStateDesc.textContent =
        statusData.error || statusData.message || "操作失败，请检查网络或查看日志后重试。";
      els.btnInstallLocalAsr.classList.remove("hidden");
      els.btnInstallLocalAsr.disabled = false;
      els.btnInstallLocalAsr.textContent = "重试安装";
      els.btnUninstallLocalAsr.classList.add("hidden");
      els.btnRefreshLocalAsr.disabled = false;
    } else {
      els.localAsrPill.textContent = "本地 ASR 未安装 · 点击安装";
      els.localAsrPill.classList.add("is-warn");
      els.localAsrStateBadge.className = "badge badge-amber";
      els.localAsrStateBadge.textContent = "未安装";
      els.localAsrStateDesc.textContent =
        statusData.message || "点击一键安装到当前运行环境（内置 PyAV，无需单独安装 ffmpeg）；若网络较慢，可先在下方填写 HTTP 代理。";
      els.btnInstallLocalAsr.classList.remove("hidden");
      els.btnInstallLocalAsr.disabled = false;
      els.btnInstallLocalAsr.textContent = "一键安装 faster-whisper";
      els.btnUninstallLocalAsr.classList.add("hidden");
      els.btnRefreshLocalAsr.disabled = false;
    }

    if (statusData.env_label || statusData.model_cache_hint) {
      const parts = [];
      if (statusData.env_label) parts.push(`包环境：${statusData.env_label}`);
      if (statusData.model_cache_hint) parts.push(`模型缓存：${statusData.model_cache_hint}`);
      els.localAsrEnvMeta.textContent = parts.join(" · ");
      els.localAsrEnvMeta.classList.remove("hidden");
    } else {
      els.localAsrEnvMeta.classList.add("hidden");
    }

    const logs = Array.isArray(statusData.logs) ? statusData.logs : [];
    const isBusyState = installState === "installing" || installState === "uninstalling";
    if (logs.length > 0 && (isBusyState || installState === "error" || state.localAsrInstallingStarted)) {
      els.localAsrInstallLog.textContent = logs.join("\n");
      els.localAsrInstallLog.classList.remove("hidden");
      els.localAsrInstallLog.scrollTop = els.localAsrInstallLog.scrollHeight;
    } else if (logs.length === 0) {
      els.localAsrInstallLog.classList.add("hidden");
      els.localAsrInstallLog.textContent = "";
    }

    if (notifyOnFinish && (prevState === "installing" || prevState === "uninstalling") && !isBusyState) {
      if (prevState === "installing" && installed) {
        showToast("本地 ASR 安装成功，现可直接提取无字幕视频");
      } else if (prevState === "uninstalling" && !installed && installState === "idle") {
        showToast("已从当前环境卸载 faster-whisper");
      } else if (installState === "error") {
        showToast("本地 ASR 操作失败，请查看日志");
      }
    }

    updateAsrProviderUi(false);
    updateVideoNoSubAsrTip();
  }

  function scheduleLocalAsrPoll() {
    stopLocalAsrPolling();
    state.localAsrPollTimer = setTimeout(async () => {
      await fetchLocalAsrStatus(false, true);
    }, 1500);
  }

  async function fetchLocalAsrStatus(refresh = false, isPoll = false) {
    try {
      const url = refresh ? "/api/local-asr/status?refresh=1" : "/api/local-asr/status";
      const data = await apiJson(url);
      applyLocalAsrStatus(data, isPoll);
      if (data.state === "installing" || data.state === "uninstalling") {
        scheduleLocalAsrPoll();
      } else {
        stopLocalAsrPolling();
        if (refresh) {
          showToast(data.installed ? "已检测到 faster-whisper，本地 ASR 可用" : "当前环境仍未检测到 faster-whisper");
        }
      }
    } catch (err) {
      if (isPoll) {
        stopLocalAsrPolling();
      }
      showToast(`检测本地 ASR 失败: ${err.message}`);
    }
  }

  async function handleInstallLocalAsr() {
    els.advancedBox.open = true;
    els.localAsrInstallCard.scrollIntoView({ behavior: "smooth", block: "center" });
    els.btnInstallLocalAsr.disabled = true;
    els.btnQuickInstallLocalAsr.disabled = true;
    state.localAsrInstallingStarted = true;
    try {
      const resp = await fetch("/api/local-asr/install", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proxy: els.proxyInput.value.trim() }),
      });
      const data = await resp.json();
      if (resp.status === 409) {
        applyLocalAsrStatus(data, false);
        scheduleLocalAsrPoll();
        showToast("正在安装中，已继续同步进度");
        return;
      }
      if (!resp.ok || data.ok === false) {
        throw new Error(data.error || `请求失败 (HTTP ${resp.status})`);
      }
      applyLocalAsrStatus(data, false);
      if (data.already_installed) {
        showToast("本地 ASR 已安装，无需重复安装");
        return;
      }
      showToast("已开始安装 faster-whisper，完成后即可直接使用");
      scheduleLocalAsrPoll();
    } catch (err) {
      els.btnInstallLocalAsr.disabled = false;
      els.btnQuickInstallLocalAsr.disabled = false;
      setFeedback(els.extractFeedback, "error", `启动安装失败：${err.message}`);
    }
  }

  async function handleUninstallLocalAsr() {
    const confirmed = window.confirm(
      "确定从当前 Python 环境卸载 faster-whisper 吗？\n\n注：仅卸载 faster-whisper 包，不会误删共享依赖；已下载的模型缓存（如 Hugging Face 默认缓存或 BILI_ASR_MODEL_DIR）也不会自动删除。"
    );
    if (!confirmed) return;

    els.advancedBox.open = true;
    els.btnUninstallLocalAsr.disabled = true;
    state.localAsrInstallingStarted = true;
    try {
      const resp = await fetch("/api/local-asr/uninstall", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await resp.json();
      if (resp.status === 409) {
        applyLocalAsrStatus(data, false);
        scheduleLocalAsrPoll();
        showToast("正在处理中，已继续同步进度");
        return;
      }
      if (!resp.ok || data.ok === false) {
        throw new Error(data.error || `请求失败 (HTTP ${resp.status})`);
      }
      applyLocalAsrStatus(data, false);
      if (data.already_uninstalled) {
        showToast("当前环境未安装 faster-whisper，无需卸载");
        return;
      }
      showToast("已开始卸载 faster-whisper");
      scheduleLocalAsrPoll();
    } catch (err) {
      els.btnUninstallLocalAsr.disabled = false;
      setFeedback(els.extractFeedback, "error", `启动卸载失败：${err.message}`);
    }
  }

  async function loadConfig() {
    try {
      const cfg = await apiJson("/api/config");
      els.versionPill.textContent = `v${cfg.version}`;
      state.defaultCloudModel = cfg.default_asr_model || state.defaultCloudModel;
      state.defaultLocalModel = cfg.default_local_asr_model || state.defaultLocalModel;
      state.fasterWhisperAvailable = Boolean(cfg.faster_whisper_available);
      state.hasEnvAsrKey = Boolean(cfg.has_env_asr_key);
      state.hasEnvAsrModelDir = Boolean(cfg.has_env_asr_model_dir);

      if (Array.isArray(cfg.local_asr_models) && cfg.local_asr_models.length > 0) {
        els.asrLocalModelSelect.textContent = "";
        for (const item of cfg.local_asr_models) {
          const opt = document.createElement("option");
          opt.value = item.value;
          opt.textContent = item.label;
          els.asrLocalModelSelect.appendChild(opt);
        }
      }
      if (
        state.defaultLocalModel &&
        [...els.asrLocalModelSelect.options].some((o) => o.value === state.defaultLocalModel)
      ) {
        els.asrLocalModelSelect.value = state.defaultLocalModel;
      }

      if (cfg.default_asr_provider) {
        els.asrProviderSelect.value = cfg.default_asr_provider;
      }
      if (cfg.default_local_asr_device) {
        els.asrDeviceSelect.value = cfg.default_local_asr_device;
      }
      if (cfg.default_local_asr_compute_type) {
        els.asrComputeTypeSelect.value = cfg.default_local_asr_compute_type;
      }
      if (Array.isArray(cfg.local_asr_languages) && cfg.local_asr_languages.length > 0) {
        els.asrLanguageSelect.textContent = "";
        for (const item of cfg.local_asr_languages) {
          const opt = document.createElement("option");
          opt.value = item.value;
          opt.textContent = item.label;
          els.asrLanguageSelect.appendChild(opt);
        }
      }
      if (
        cfg.default_local_asr_language &&
        [...els.asrLanguageSelect.options].some((o) => o.value === cfg.default_local_asr_language)
      ) {
        els.asrLanguageSelect.value = cfg.default_local_asr_language;
      }

      const populateSelect = (el, items, defaultVal) => {
        if (!el || !Array.isArray(items) || items.length === 0) return;
        el.textContent = "";
        for (const item of items) {
          const opt = document.createElement("option");
          opt.value = String(item.value);
          opt.textContent = item.label;
          el.appendChild(opt);
        }
        if (defaultVal !== undefined && defaultVal !== null) {
          const target = String(defaultVal);
          if ([...el.options].some((o) => o.value === target)) {
            el.value = target;
          }
        }
      };
      if (typeof cfg.default_local_asr_vad_filter === "boolean") {
        els.asrVadInput.checked = cfg.default_local_asr_vad_filter;
      }

      populateSelect(
        els.asrBatchSizeSelect,
        cfg.local_asr_batch_sizes,
        cfg.default_local_asr_batch_size
      );
      populateSelect(
        els.asrBeamSizeSelect,
        cfg.local_asr_beam_sizes,
        cfg.default_local_asr_beam_size
      );
      populateSelect(
        els.prefetchSelect,
        cfg.prefetch_options,
        cfg.default_prefetch
      );

      els.ytdlpPill.textContent = cfg.ytdlp_available ? "yt-dlp 已就绪" : "yt-dlp 未安装（可选）";
      if (cfg.ytdlp_available) {
        els.ytdlpPill.classList.add("is-ok");
      }

      if (cfg.has_env_asr_key) {
        els.asrKeyEnvHint.textContent = "已检测到环境变量 SILICONFLOW_API_KEY（留空即可直接使用）";
        els.asrKeyEnvHint.classList.add("is-ok");
      }
      if (cfg.has_env_proxy) {
        els.proxyEnvHint.textContent = "已检测到环境变量 BILI_PROXY（留空即可直接使用）";
        els.proxyEnvHint.classList.add("is-ok");
      }
      updateAsrProviderUi(true);
      await fetchLocalAsrStatus(false, false);
    } catch (err) {
      els.localAsrPill.textContent = "本地 ASR 状态未知";
      els.ytdlpPill.textContent = "服务状态未知";
      showToast(`读取配置失败: ${err.message}`);
    }
  }

  async function handlePickFolder() {
    els.btnPickFolder.disabled = true;
    els.btnClearFolder.disabled = true;
    const prevText = els.btnPickFolder.textContent;
    els.btnPickFolder.textContent = "等待选择…";
    try {
      const data = await apiJson("/api/select-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (data.cancelled) {
        showToast("已取消选择文件夹");
        return;
      }
      state.folderToken = data.folder_token;
      state.folderName = data.folder_name;
      updateFolderPickerUi(false);
      showToast(`已选择输出文件夹：${state.folderName}`);
      await loadHistory(false);
    } catch (err) {
      els.btnPickFolder.textContent = prevText;
      showToast(err.message);
    } finally {
      els.btnPickFolder.disabled = false;
      els.btnClearFolder.disabled = false;
      updateFolderPickerUi(false);
    }
  }

  function handleTokenInvalidError(message) {
    if (message && message.includes("重新选择")) {
      clearSelectedFolder();
      updateFolderPickerUi(true);
    }
  }

  async function loadHistory(isManual = false) {
    if (!state.folderToken) {
      els.historyEmpty.textContent = "选择输出文件夹后，可在此查看或刷新已保存的字幕记录。";
      els.historyEmpty.classList.remove("hidden");
      els.historyList.classList.add("hidden");
      els.historyList.textContent = "";
      if (isManual) {
        updateFolderPickerUi(true);
        showToast("请先选择输出文件夹");
        els.btnPickFolder.focus();
      }
      return;
    }
    const params = new URLSearchParams({ folder_token: state.folderToken });
    try {
      const data = await apiJson(`/api/history?${params.toString()}`);
      const items = data.items || [];
      if (items.length === 0) {
        els.historyEmpty.textContent = "该输出文件夹下暂无已保存的字幕记录。";
        els.historyEmpty.classList.remove("hidden");
        els.historyList.classList.add("hidden");
        els.historyList.textContent = "";
        return;
      }
      els.historyEmpty.classList.add("hidden");
      els.historyList.classList.remove("hidden");
      els.historyList.textContent = "";

      for (const it of items) {
        const row = document.createElement("div");
        row.className = "history-item";

        const main = document.createElement("div");
        main.className = "history-item-main";

        const title = document.createElement("div");
        title.className = "history-item-title";
        title.textContent = `${it.title || it.folder_name}`;
        main.appendChild(title);

        const meta = document.createElement("div");
        meta.className = "history-item-meta";
        const bvBadge = document.createElement("span");
        bvBadge.className = "badge badge-blue mono";
        bvBadge.textContent = it.bvid || "—";
        meta.appendChild(bvBadge);

        if (it.season && it.season.index) {
          const sBadge = document.createElement("span");
          sBadge.className = "badge badge-pink";
          sBadge.textContent = `合集 #${it.season.index}`;
          if (it.season.title) sBadge.title = it.season.title;
          meta.appendChild(sBadge);
        }

        const pBadge = document.createElement("span");
        pBadge.className = "badge badge-neutral";
        pBadge.textContent = `P${it.page || 1}`;
        meta.appendChild(pBadge);

        const srcBadge = document.createElement("span");
        srcBadge.className = it.source === "bilibili_subtitle" ? "badge badge-green" : "badge badge-amber";
        srcBadge.textContent = SOURCE_LABELS[it.source] || it.source || "未知";
        meta.appendChild(srcBadge);

        const extra = document.createElement("span");
        const elapsedText =
          typeof it.elapsed_seconds === "number" && Number.isFinite(it.elapsed_seconds)
            ? ` · 耗时 ${formatElapsed(it.elapsed_seconds)}`
            : "";
        extra.textContent = `${it.author || "未知UP"} · ${formatTimeAgo(it.updated_at)}${elapsedText}`;
        meta.appendChild(extra);
        main.appendChild(meta);

        const actions = document.createElement("div");
        actions.className = "history-item-actions";

        const viewBtn = document.createElement("button");
        viewBtn.type = "button";
        viewBtn.className = "btn btn-secondary btn-sm";
        viewBtn.textContent = "查看";
        viewBtn.addEventListener("click", () => openHistoryItem(it.folder_name));
        actions.appendChild(viewBtn);

        const deleteBtn = document.createElement("button");
        deleteBtn.type = "button";
        deleteBtn.className = "btn btn-danger-ghost btn-sm";
        deleteBtn.textContent = "删除";
        deleteBtn.addEventListener("click", () => deleteHistoryItem(it, deleteBtn));
        actions.appendChild(deleteBtn);

        row.appendChild(main);
        row.appendChild(actions);
        els.historyList.appendChild(row);
      }
    } catch (err) {
      handleTokenInvalidError(err.message);
      if (isManual) {
        showToast(`刷新历史失败: ${err.message}`);
      }
    }
  }

  async function openHistoryItem(folderName) {
    const params = new URLSearchParams({ folder: folderName, folder_token: state.folderToken });
    try {
      const data = await apiJson(`/api/history/item?${params.toString()}`);
      state.results = [data.item];
      state.activeResultIdx = 0;
      renderResultCard();
      els.resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      handleTokenInvalidError(err.message);
      showToast(`打开记录失败: ${err.message}`);
    }
  }

  async function deleteHistoryItem(item, btn) {
    if (!state.folderToken) {
      showToast("请先选择输出文件夹");
      return;
    }
    const label = item.title || item.folder_name;
    const pageTag = item.page ? ` (P${item.page})` : "";
    const confirmed = window.confirm(
      `确定删除本地已保存字幕「${label}」${pageTag} 吗？\n\n文件夹：${item.folder_name}\n此操作会永久删除该字幕目录及其中的字幕文件，无法恢复。`
    );
    if (!confirmed) return;

    btn.disabled = true;
    btn.textContent = "删除中…";
    try {
      await apiJson("/api/history/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          folder: item.folder_name,
          folder_token: state.folderToken,
        }),
      });
      const prevLen = state.results.length;
      const nextResults = state.results.filter((r) => r.folder_name !== item.folder_name);
      if (nextResults.length !== prevLen) {
        state.results = nextResults;
        if (state.activeResultIdx >= state.results.length) {
          state.activeResultIdx = Math.max(0, state.results.length - 1);
        }
        renderResultCard();
      }
      showToast(`已删除「${label}」`);
      await loadHistory(false);
    } catch (err) {
      handleTokenInvalidError(err.message);
      btn.disabled = false;
      btn.textContent = "删除";
      showToast(`删除失败: ${err.message}`);
    }
  }

  async function handleQueryVideoInfo() {
    const raw = els.targetInput.value.trim();
    if (!raw) {
      setFeedback(els.extractFeedback, "error", "请先输入 BV 号或 B站视频链接。");
      return;
    }

    els.btnQueryInfo.disabled = true;
    els.btnExtractSub.disabled = true;
    setFeedback(els.extractFeedback, "info", "正在查询视频信息与字幕轨道…");
    try {
      const data = await apiJson("/api/video-info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          input: raw,
          proxy: els.proxyInput.value.trim(),
          ssl_verify: !els.noSslVerifyInput.checked,
        }),
      });
      renderVideoInfo(data.video);
      if (data.parsed && data.parsed.page) {
        const pageStr = String(data.parsed.page);
        if ([...els.pageSelect.options].some((o) => o.value === pageStr)) {
          els.pageSelect.value = pageStr;
        }
      }
      setFeedback(els.extractFeedback, "success", `查询成功：${data.video.bvid}（共 ${data.video.page_count} 个分P）`);
    } catch (err) {
      setFeedback(els.extractFeedback, "error", err.message);
    } finally {
      els.btnQueryInfo.disabled = false;
      els.btnExtractSub.disabled = false;
    }
  }

  function buildExtractOptionsPayload() {
    return {
      folder_token: state.folderToken,
      asr_provider: els.asrProviderSelect.value,
      asr_key: els.asrKeyInput.value.trim(),
      asr_model: els.asrModelInput.value.trim(),
      asr_local_model: els.asrLocalModelSelect.value,
      asr_device: els.asrDeviceSelect.value,
      asr_compute_type: els.asrComputeTypeSelect.value,
      asr_language: els.asrLanguageSelect.value || "zh-hans",
      asr_batch_size: Number(els.asrBatchSizeSelect.value || 4),
      asr_beam_size: Number(els.asrBeamSizeSelect.value || 5),
      asr_vad_filter: els.asrVadInput.checked,
      prefetch: Number(els.prefetchSelect.value !== "" ? els.prefetchSelect.value : 2),
      proxy: els.proxyInput.value.trim(),
      use_ytdlp: els.useYtdlpInput.checked,
      ssl_verify: !els.noSslVerifyInput.checked,
      use_cache: els.useCacheInput.checked,
    };
  }

  async function handleExtractSeason() {
    const video = state.lastVideo;
    if (!video || !video.season) {
      setFeedback(els.extractFeedback, "error", "请先查询一个属于合集的视频。");
      return;
    }
    if (!state.folderToken) {
      setFeedback(els.extractFeedback, "error", "请先选择输出文件夹（必选）。");
      updateFolderPickerUi(true);
      els.btnPickFolder.focus();
      return;
    }
    const episodes = [...state.seasonSelected].sort((a, b) => a - b);
    if (episodes.length === 0) {
      setFeedback(els.extractFeedback, "error", "请至少勾选 1 个合集视频。");
      return;
    }

    setBusyExtractControls(true);
    renderSeasonPanel();
    setFeedback(els.extractFeedback, "info", `正在启动合集提取（共 ${episodes.length} 集）…`);
    els.logPanel.classList.add("hidden");

    try {
      const resp = await fetch("/api/season/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          input: video.bvid,
          episodes,
          page_mode: els.seasonPageModeSelect.value || "1",
          ...buildExtractOptionsPayload(),
        }),
      });
      const data = await resp.json();
      if (resp.status === 409 && data.job_id) {
        state.seasonJobId = data.job_id;
        applySeasonJobSnapshot(data);
        showToast("已有合集任务正在运行，已同步进度");
        scheduleSeasonPoll(data.job_id);
        return;
      }
      if (!resp.ok || data.ok === false) {
        throw new Error(data.error || `请求失败 (HTTP ${resp.status})`);
      }
      state.seasonJobId = data.job_id;
      applySeasonJobSnapshot(data);
      scheduleSeasonPoll(data.job_id);
    } catch (err) {
      handleTokenInvalidError(err.message);
      setBusyExtractControls(false);
      renderSeasonPanel();
      setFeedback(els.extractFeedback, "error", err.message);
    }
  }

  async function handleExtractSubtitle() {
    const raw = els.targetInput.value.trim();
    if (!raw) {
      setFeedback(els.extractFeedback, "error", "请先输入 BV 号或 B站视频链接。");
      els.targetInput.focus();
      return;
    }

    if (!state.folderToken) {
      setFeedback(els.extractFeedback, "error", "请先选择输出文件夹（必选）。");
      updateFolderPickerUi(true);
      els.btnPickFolder.focus();
      return;
    }

    els.btnQueryInfo.disabled = true;
    els.btnExtractSub.disabled = true;
    els.btnExtractSeason.disabled = true;
    setFeedback(els.extractFeedback, "info", "正在提取字幕，若需 ASR 转写可能需要数十秒，请稍候…");
    els.seasonProgressPanel.classList.add("hidden");
    els.logPanel.classList.add("hidden");

    try {
      const payload = {
        input: raw,
        page: els.pageSelect.value,
        ...buildExtractOptionsPayload(),
      };
      const data = await apiJson("/api/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      els.logContent.textContent = (data.logs || []).join("\n");
      els.logPanel.classList.remove("hidden");
      const elapsedTip =
        typeof data.elapsed_seconds === "number" && Number.isFinite(data.elapsed_seconds)
          ? `，总耗时 ${formatElapsed(data.elapsed_seconds)}`
          : "";
      setFeedback(els.extractFeedback, "success", `提取完成，共处理 ${data.results.length} 个分P${elapsedTip}。`);

      state.results = data.results || [];
      state.activeResultIdx = 0;
      renderResultCard();
      await loadHistory(false);
    } catch (err) {
      handleTokenInvalidError(err.message);
      setFeedback(els.extractFeedback, "error", err.message);
      if (err.message && err.message.includes("faster-whisper") && !state.fasterWhisperAvailable) {
        focusLocalAsrInstallCard();
      }
    } finally {
      els.btnQueryInfo.disabled = false;
      els.btnExtractSub.disabled = false;
      updateExtractSeasonBtn();
    }
  }

  // 事件绑定
  els.bvRawInput.addEventListener("input", handleBvLiveInput);
  els.bvRawInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      extractBvViaApi();
    }
  });
  els.btnExtractBv.addEventListener("click", extractBvViaApi);

  els.autoLinkBv.addEventListener("change", () => {
    if (els.autoLinkBv.checked && state.lastExtracted) {
      syncExtractedToTarget(state.lastExtracted, true);
      showToast(`已开启自动联动并同步 ${state.lastExtracted.bvid}`);
    } else if (!els.autoLinkBv.checked) {
      showToast("已关闭自动联动，BV 号提取模块当前独立运行");
    }
    updateLinkUi();
  });

  els.btnPasteBv.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      els.bvRawInput.value = text;
      handleBvLiveInput();
    } catch {
      showToast("浏览器未授权读取剪贴板，请直接按 Ctrl+V 粘贴");
      els.bvRawInput.focus();
    }
  });

  els.btnClearBv.addEventListener("click", () => {
    els.bvRawInput.value = "";
    hideBvResult();
    setFeedback(els.bvFeedback, "", "");
    els.bvRawInput.focus();
  });

  els.btnCopyBv.addEventListener("click", () => {
    if (state.lastExtracted) {
      copyText(state.lastExtracted.bvid, `已复制 BV 号: ${state.lastExtracted.bvid}`);
    }
  });

  els.btnCopyCanonical.addEventListener("click", () => {
    if (state.lastExtracted) {
      copyText(state.lastExtracted.canonical_url, "已复制纯净视频链接");
    }
  });

  els.btnUseBv.addEventListener("click", () => {
    if (!state.lastExtracted) return;
    syncExtractedToTarget(state.lastExtracted, false);
    showToast(`已同步 ${state.lastExtracted.bvid}`);
    els.extractCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });

  els.targetInput.addEventListener("input", updateTargetHint);
  els.targetInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      handleQueryVideoInfo();
    }
  });

  els.btnPickFolder.addEventListener("click", handlePickFolder);
  els.btnClearFolder.addEventListener("click", clearSelectedFolder);

  els.btnQueryInfo.addEventListener("click", handleQueryVideoInfo);
  els.btnExtractSub.addEventListener("click", handleExtractSubtitle);

  els.seasonSectionSelect.addEventListener("change", () => {
    state.seasonSection = els.seasonSectionSelect.value;
    renderSeasonPanel();
  });
  els.btnSeasonSelectAll.addEventListener("click", () => {
    for (const ep of getVisibleSeasonEpisodes()) {
      state.seasonSelected.add(ep.index);
    }
    renderSeasonPanel();
  });
  els.btnSeasonSelectNone.addEventListener("click", () => {
    for (const ep of getVisibleSeasonEpisodes()) {
      state.seasonSelected.delete(ep.index);
    }
    renderSeasonPanel();
  });
  els.btnSeasonSelectInvert.addEventListener("click", () => {
    for (const ep of getVisibleSeasonEpisodes()) {
      if (state.seasonSelected.has(ep.index)) {
        state.seasonSelected.delete(ep.index);
      } else {
        state.seasonSelected.add(ep.index);
      }
    }
    renderSeasonPanel();
  });
  els.btnExtractSeason.addEventListener("click", handleExtractSeason);

  els.localAsrPill.addEventListener("click", focusLocalAsrInstallCard);
  els.btnInstallLocalAsr.addEventListener("click", handleInstallLocalAsr);
  els.btnUninstallLocalAsr.addEventListener("click", handleUninstallLocalAsr);
  els.btnQuickInstallLocalAsr.addEventListener("click", handleInstallLocalAsr);
  els.btnRefreshLocalAsr.addEventListener("click", () => fetchLocalAsrStatus(true, false));

  els.asrProviderSelect.addEventListener("change", () => updateAsrProviderUi(true));

  els.btnToggleAsrKey.addEventListener("click", () => {
    const isPassword = els.asrKeyInput.type === "password";
    els.asrKeyInput.type = isPassword ? "text" : "password";
    els.btnToggleAsrKey.textContent = isPassword ? "隐藏" : "显示";
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeView = btn.dataset.view;
      renderResultCard();
    });
  });

  els.btnCopyResult.addEventListener("click", () => {
    const item = getActiveResult();
    if (!item) return;
    const text = getActiveContentText(item);
    if (!text) {
      showToast("当前内容为空");
      return;
    }
    copyText(text, `已复制 ${state.activeView.toUpperCase()} 内容`);
  });

  els.btnRefreshHistory.addEventListener("click", () => loadHistory(true));

  // 初始化
  updateLinkUi();
  updateFolderPickerUi(false);
  updateAsrProviderUi(false);
  loadConfig();
})();

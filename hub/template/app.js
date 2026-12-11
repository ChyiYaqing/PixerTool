(function () {
  "use strict";

  const STORAGE_LANG_KEY = "pixer_hub_lang";
  const SAFE_APP_ID_RE = /^[a-z0-9][a-z0-9-]{1,38}$/;
  const SAFE_SHA256_RE = /^[0-9a-f]{64}$/;

  const I18N = {
    en: {
      pageTitle: 'Pixer Hub — 7.8" E-Paper Community Gallery',
      skipToContent: "Skip to gallery",
      brandSubtitle: "E-Paper Screen Registry",
      submitApp: "Submit App",
      github: "GitHub",
      scaleFit: "Fit",
      scaleActual: 'Actual 7.8" (158mm)',
      openFullPng: "Open Full PNG ↗",
      scaleNote:
        "Rendered at physical 158mm active width (CSS mm varies slightly by display DPI). Scroll horizontally inside the stage if wider than your viewport.",
      cmdPreviewLabel: "Zero-execution preview on frame",
      cmdInstallLabel: "Install & verified run",
      cmdSimLabel: "Offline simulator render",
      copy: "Copy",
      copied: "Copied",
      copyPreview: "Copy preview",
      downloadZip: "Download ZIP",
      viewSource: "Source Code",
      configTitle: "Configuration Options",
      colOption: "Option",
      colType: "Type",
      colDefault: "Default",
      colDescription: "Description",
      searchLabel: "Search community apps",
      searchPlaceholder: "Search by name, id, author, or tag…",
      filterOffline: "Offline only",
      filterZeroDep: "Zero-dep",
      tagAll: "All",
      emptyTitle: "No matching screens found",
      emptyHint: "Try clearing a tag or broadening your search term.",
      resetFilters: "Reset filters",
      footerNote:
        "Static archival registry built by pixer-hub. Previews are deterministic 1872×1404 4-bit grayscale renders verified in CI.",
      modalKicker: "Community Contribution",
      modalTitle: "Submit an App to Pixer Hub",
      modalIntro:
        "Pixer Hub apps are plain Python modules verified offline by CI and distributed with SHA-256 trust pinning.",
      step1Title: "Scaffold a new app",
      step1Desc: "Generate manifest, starter renderer, README, and license under hub/apps/.",
      step2Title: "Validate manifest & render preview",
      step2Desc:
        "Runs schema checks, advisory scanning, and deterministic 1872×1404 preview rendering.",
      step3Title: "Open a Pull Request",
      step3Desc:
        "Commit your directory under hub/apps/my-screen and open a PR to ChyiYaqing/PixerTool. On merge, GitHub Actions packages the ZIP, generates the preview PNG, and updates this gallery.",
      openPrLink: "Open GitHub Repository",
      close: "Close",
      appCount: (n) => (n === 1 ? "1 app" : `${n} apps`),
      showingCount: (shown, total) =>
        shown === total ? `${total} apps` : `${shown} of ${total} apps`,
      byAuthorLicense: (author, license) => `by ${author} · ${license}`,
      badgeOffline: "Offline",
      badgeNetwork: (hosts) => `Network: ${hosts.join(", ")}`,
      badgeZeroDep: "Zero-dep",
      badgePillow: "Pillow",
      badgeAdvisory: (n) => (n === 1 ? "1 advisory" : `${n} advisories`),
      advisoryHeading: "Static scan advisories",
      orientationLandscape: "1872×1404 · Landscape",
      orientationPortrait: "1404×1872 · Portrait",
      viewingSeal: "On Frame",
      refreshManual: "Manual refresh",
      refreshMinutes: (m) => `Every ${m}m`,
      refreshHours: (h) => (h === 1 ? "Hourly" : `Every ${h}h`),
      refreshDaily: "Daily",
      refreshDays: (d) => `Every ${d}d`,
      announcedCopied: "Copied command to clipboard",
      announcedSelected: (name) => `Selected ${name} on frame stage`,
      catalogMissing:
        "Catalog data could not be loaded. Run `pixer-hub build` to generate index.json and catalog-data.js alongside this page.",
      catalogEmpty: "The catalog currently contains no published apps.",
      previewAlt: (name) => `16-level grayscale e-paper preview of ${name}`,
      emptyDefault: "(empty)",
      cmdUnsafeIdNotice:
        "CLI commands are disabled for this entry because its app identifier failed format validation.",
      cmdUnsafeShaNotice:
        "Verified install and simulator commands are unavailable because the ZIP SHA-256 digest is missing or invalid.",
    },
    zh: {
      pageTitle: 'Pixer Hub — 7.8" 墨水屏社区画廊',
      skipToContent: "跳转到应用画廊",
      brandSubtitle: "7.8 英寸墨水屏应用目录",
      submitApp: "提交应用",
      github: "GitHub",
      scaleFit: "自适应",
      scaleActual: '7.8" 实际尺寸 (158mm)',
      openFullPng: "查看原图 PNG ↗",
      scaleNote:
        "按 158mm 物理可视宽度渲染（不同显示器的 CSS 毫米精度略有差异）。若超出视口可在画框区域横向滚动。",
      cmdPreviewLabel: "零执行直推预览到画框",
      cmdInstallLabel: "安装并校验 SHA-256 运行",
      cmdSimLabel: "离线模拟器本地渲染",
      copy: "复制",
      copied: "已复制",
      copyPreview: "复制预览命令",
      downloadZip: "下载 ZIP",
      viewSource: "查看源码",
      configTitle: "可配置参数",
      colOption: "参数名",
      colType: "类型",
      colDefault: "默认值",
      colDescription: "说明",
      searchLabel: "搜索社区应用",
      searchPlaceholder: "按名称、ID、作者或标签搜索…",
      filterOffline: "仅纯离线",
      filterZeroDep: "零外部依赖",
      tagAll: "全部",
      emptyTitle: "没有找到匹配的屏幕应用",
      emptyHint: "尝试清除筛选标签或更换关键词。",
      resetFilters: "重置筛选",
      footerNote:
        "由 pixer-hub 构建的纯静态归档目录。所有预览图均由 CI 确定性渲染为 1872×1404 16 阶灰度 PNG。",
      modalKicker: "社区贡献",
      modalTitle: "向 Pixer Hub 提交应用",
      modalIntro:
        "Pixer Hub 应用是纯 Python 模块，经 CI 离线校验并通过 SHA-256 信任固定分发。",
      step1Title: "创建应用脚手架",
      step1Desc: "在 hub/apps/ 下生成清单文件、示例渲染脚本、README 与许可证。",
      step2Title: "校验清单并渲染预览",
      step2Desc: "执行 Schema 校验、静态风险提示扫描以及确定性 1872×1404 预览渲染。",
      step3Title: "提交 Pull Request",
      step3Desc:
        "提交 hub/apps/my-screen 目录并向 ChyiYaqing/PixerTool 发起 PR。合并后 GitHub Actions 会自动打包 ZIP、生成预览图并更新本画廊。",
      openPrLink: "前往 GitHub 仓库",
      close: "关闭",
      appCount: (n) => `${n} 个应用`,
      showingCount: (shown, total) =>
        shown === total ? `共 ${total} 个应用` : `显示 ${shown} / ${total} 个应用`,
      byAuthorLicense: (author, license) => `${author} · ${license}`,
      badgeOffline: "纯离线",
      badgeNetwork: (hosts) => `联网：${hosts.join(", ")}`,
      badgeZeroDep: "零依赖",
      badgePillow: "需 Pillow",
      badgeAdvisory: (n) => `${n} 条静态提示`,
      advisoryHeading: "静态扫描提示",
      orientationLandscape: "1872×1404 · 横屏",
      orientationPortrait: "1404×1872 · 竖屏",
      viewingSeal: "当前展示",
      refreshManual: "手动刷新",
      refreshMinutes: (m) => `每 ${m} 分钟`,
      refreshHours: (h) => (h === 1 ? "每小时" : `每 ${h} 小时`),
      refreshDaily: "每日刷新",
      refreshDays: (d) => `每 ${d} 天`,
      announcedCopied: "命令已复制到剪贴板",
      announcedSelected: (name) => `已在画框展示 ${name}`,
      catalogMissing:
        "未能加载目录数据。请运行 `pixer-hub build` 生成 index.json 与 catalog-data.js 后再打开页面。",
      catalogEmpty: "当前目录中尚未发布任何应用。",
      previewAlt: (name) => `${name} 的 16 阶灰度墨水屏预览图`,
      emptyDefault: "（空）",
      cmdUnsafeIdNotice: "该条目的应用 ID 未通过格式校验，已禁用快捷 CLI 命令。",
      cmdUnsafeShaNotice: "该条目缺少有效的 ZIP SHA-256 校验值，已禁用需哈希锁定的安装与模拟命令。",
    },
  };

  function isSafeRelPath(raw) {
    if (typeof raw !== "string" || !raw) return false;
    if (raw.startsWith("/") || raw.endsWith("/") || raw.includes("\\")) return false;
    for (let i = 0; i < raw.length; i += 1) {
      if (raw.charCodeAt(i) < 32) return false;
    }
    const parts = raw.split("/");
    if (parts[0].includes(":")) return false;
    for (let i = 0; i < parts.length; i += 1) {
      if (parts[i] === "" || parts[i] === "." || parts[i] === "..") return false;
    }
    return true;
  }

  function isSafeHttpsUrl(raw) {
    if (typeof raw !== "string" || !raw.startsWith("https://")) return false;
    try {
      const parsed = new URL(raw);
      return parsed.protocol === "https:";
    } catch (_err) {
      return false;
    }
  }

  function normalizeEntry(raw) {
    if (!raw || typeof raw !== "object" || !raw.manifest || typeof raw.manifest !== "object") {
      return null;
    }
    const m = raw.manifest;
    if (typeof m.id !== "string" || !m.id || typeof m.name !== "string") {
      return null;
    }
    const requires = Array.isArray(m.requires)
      ? m.requires.filter((x) => typeof x === "string")
      : [];
    const network = Array.isArray(m.network)
      ? m.network.filter((x) => typeof x === "string")
      : [];
    const tags = Array.isArray(m.tags)
      ? m.tags.filter((x) => typeof x === "string")
      : [];
    const config = Array.isArray(m.config)
      ? m.config
          .filter((c) => c && typeof c === "object" && typeof c.name === "string")
          .map((c) => ({
            name: c.name,
            type: typeof c.type === "string" ? c.type : "string",
            defaultValue: c.default,
            help: typeof c.help === "string" ? c.help : "",
          }))
      : [];
    const advisories = Array.isArray(raw.advisories)
      ? raw.advisories.filter((a) => typeof a === "string")
      : [];

    const idSafe = SAFE_APP_ID_RE.test(m.id);
    const rawSha = typeof raw.zip_sha256 === "string" ? raw.zip_sha256 : "";
    const shaSafe = SAFE_SHA256_RE.test(rawSha);

    return {
      manifest: {
        id: m.id,
        name: m.name,
        version: typeof m.version === "string" ? m.version : "0.0.0",
        summary: typeof m.summary === "string" ? m.summary : "",
        description: typeof m.description === "string" ? m.description : "",
        author: typeof m.author === "string" ? m.author : "Community",
        license: typeof m.license === "string" ? m.license : "MIT",
        requires,
        network,
        orientation: m.orientation === "portrait" ? "portrait" : "landscape",
        refreshMinutes:
          typeof m.refresh_minutes === "number" && Number.isFinite(m.refresh_minutes)
            ? m.refresh_minutes
            : null,
        config,
        tags,
      },
      zipPath: isSafeRelPath(raw.zip_path) ? `./${raw.zip_path}` : "",
      zipSha256: shaSafe ? rawSha : "",
      idSafe,
      shaSafe,
      commandsSafe: idSafe && shaSafe,
      previewPath: isSafeRelPath(raw.preview_path) ? `./${raw.preview_path}` : "",
      advisories,
      sourceUrl: isSafeHttpsUrl(raw.source_url) ? raw.source_url : "",
    };
  }

  function detectInitialLang() {
    try {
      const saved = window.localStorage.getItem(STORAGE_LANG_KEY);
      if (saved === "en" || saved === "zh") return saved;
    } catch (_err) {
      // Ignore storage access restrictions on local file:// contexts.
    }
    const navLang = (navigator.language || "").toLowerCase();
    return navLang.startsWith("zh") ? "zh" : "en";
  }

  function persistLang(lang) {
    try {
      window.localStorage.setItem(STORAGE_LANG_KEY, lang);
    } catch (_err) {
      // Ignore storage access restrictions.
    }
  }

  function buildCommands(entry) {
    const id = entry.manifest.id;
    const sha = entry.zipSha256;
    const idSafe = Boolean(entry.idSafe) && SAFE_APP_ID_RE.test(id);
    const shaSafe = Boolean(entry.shaSafe) && SAFE_SHA256_RE.test(sha);
    return {
      idSafe,
      shaSafe,
      preview: idSafe ? `pixer-hub preview ${id} --host FRAME_IP` : null,
      install:
        idSafe && shaSafe
          ? `pixer-hub install ${id} && pixer-hub run ${id} --host FRAME_IP --firmware partial --trust-sha256 ${sha}`
          : null,
      sim: idSafe && shaSafe ? `pixer-hub run ${id} --sim-dir ./sim_output --trust-sha256 ${sha}` : null,
    };
  }

  function formatRefresh(minutes, dict) {
    if (minutes === null || minutes <= 0) return dict.refreshManual;
    if (minutes % 1440 === 0) {
      const days = minutes / 1440;
      return days === 1 ? dict.refreshDaily : dict.refreshDays(days);
    }
    if (minutes % 60 === 0) {
      return dict.refreshHours(minutes / 60);
    }
    return dict.refreshMinutes(minutes);
  }

  function formatDefaultValue(value, dict) {
    if (value === "") return dict.emptyDefault;
    if (typeof value === "boolean" || typeof value === "number") return String(value);
    if (value === null || value === undefined) return "—";
    return String(value);
  }

  function collectTags(apps) {
    const set = new Set();
    for (let i = 0; i < apps.length; i += 1) {
      const tags = apps[i].manifest.tags;
      for (let j = 0; j < tags.length; j += 1) {
        set.add(tags[j]);
      }
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }

  function filterApps(apps, criteria) {
    const q = criteria.search.trim().toLowerCase();
    return apps.filter((entry) => {
      const m = entry.manifest;
      if (criteria.offlineOnly && m.network.length > 0) return false;
      if (criteria.zeroDepOnly && m.requires.includes("pillow")) return false;
      if (criteria.activeTag && !m.tags.includes(criteria.activeTag)) return false;
      if (!q) return true;
      const haystack = [
        m.id,
        m.name,
        m.summary,
        m.description,
        m.author,
        m.tags.join(" "),
      ]
        .join("\n")
        .toLowerCase();
      return haystack.includes(q);
    });
  }

  async function loadCatalogPayload() {
    try {
      const response = await fetch("./index.json", { cache: "no-store" });
      if (response.ok) {
        const data = await response.json();
        if (data && Array.isArray(data.apps)) {
          return data;
        }
      }
    } catch (_err) {
      // Fall back to catalog-data.js (expected under file://).
    }

    if (window.PIXER_HUB_CATALOG && Array.isArray(window.PIXER_HUB_CATALOG.apps)) {
      return window.PIXER_HUB_CATALOG;
    }
    return null;
  }

  async function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_err) {
        // Fall through to execCommand fallback.
      }
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.pointerEvents = "none";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_err) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  const state = {
    apps: [],
    selectedId: null,
    statusKey: null,
    lang: detectInitialLang(),
    scaleMode: "fit",
    search: "",
    activeTag: null,
    offlineOnly: false,
    zeroDepOnly: false,
  };

  const els = {
    headerAppCount: document.getElementById("header-app-count"),
    langEn: document.getElementById("lang-en"),
    langZh: document.getElementById("lang-zh"),
    openSubmitModal: document.getElementById("open-submit-modal"),
    statusBanner: document.getElementById("status-banner"),
    stageSection: document.getElementById("frame-stage"),
    stageGrid: document.getElementById("stage-grid"),
    pixerBezel: document.getElementById("pixer-bezel"),
    epaperAperture: document.getElementById("epaper-aperture"),
    stagePreviewImg: document.getElementById("stage-preview-img"),
    scaleFit: document.getElementById("scale-fit"),
    scaleActual: document.getElementById("scale-actual"),
    scaleNote: document.getElementById("scale-note"),
    stageOrientation: document.getElementById("stage-orientation"),
    stageFullPng: document.getElementById("stage-full-png"),
    stageAppId: document.getElementById("stage-app-id"),
    stageAppVersion: document.getElementById("stage-app-version"),
    stageAppByline: document.getElementById("stage-app-byline"),
    stageAppTitle: document.getElementById("stage-app-title"),
    stageAppSummary: document.getElementById("stage-app-summary"),
    stageAppDescription: document.getElementById("stage-app-description"),
    stageBadges: document.getElementById("stage-badges"),
    stageAdvisories: document.getElementById("stage-advisories"),
    cmdUnsafeNotice: document.getElementById("cmd-unsafe-notice"),
    cmdPreviewItem: document.getElementById("cmd-preview-item"),
    cmdInstallItem: document.getElementById("cmd-install-item"),
    cmdSimItem: document.getElementById("cmd-sim-item"),
    cmdPreviewText: document.getElementById("cmd-preview-text"),
    cmdInstallText: document.getElementById("cmd-install-text"),
    cmdSimText: document.getElementById("cmd-sim-text"),
    copyPreviewCmd: document.getElementById("copy-preview-cmd"),
    copyInstallCmd: document.getElementById("copy-install-cmd"),
    copySimCmd: document.getElementById("copy-sim-cmd"),
    stageDownloadZip: document.getElementById("stage-download-zip"),
    stageSourceLink: document.getElementById("stage-source-link"),
    stageSha256: document.getElementById("stage-sha256"),
    copyShaBtn: document.getElementById("copy-sha-btn"),
    stageConfigBlock: document.getElementById("stage-config-block"),
    stageConfigBody: document.getElementById("stage-config-body"),
    searchInput: document.getElementById("search-input"),
    searchClear: document.getElementById("search-clear"),
    toggleOffline: document.getElementById("toggle-offline"),
    toggleZeroDep: document.getElementById("toggle-zerodep"),
    filterSummary: document.getElementById("filter-summary"),
    tagRail: document.getElementById("tag-rail"),
    galleryGrid: document.getElementById("gallery-grid"),
    emptyState: document.getElementById("empty-state"),
    resetFiltersBtn: document.getElementById("reset-filters-btn"),
    modalBackdrop: document.getElementById("submit-modal-backdrop"),
    modalDialog: document.getElementById("submit-modal"),
    closeSubmitModal: document.getElementById("close-submit-modal"),
    dismissSubmitModal: document.getElementById("dismiss-submit-modal"),
    liveAnnouncer: document.getElementById("live-announcer"),
  };

  let refreshTimerId = null;
  let lastModalTrigger = null;
  const copyResetTimers = new WeakMap();

  function dict() {
    return I18N[state.lang] || I18N.en;
  }

  function announce(message) {
    els.liveAnnouncer.textContent = "";
    window.setTimeout(() => {
      els.liveAnnouncer.textContent = message;
    }, 20);
  }

  function flashCopyButton(button, labelKey) {
    const t = dict();
    const key = labelKey || "copy";
    const existing = copyResetTimers.get(button);
    if (existing) window.clearTimeout(existing);
    button.classList.add("is-copied");
    button.textContent = t.copied;
    const timer = window.setTimeout(() => {
      button.classList.remove("is-copied");
      button.textContent = dict()[key] || dict().copy;
      copyResetTimers.delete(button);
    }, 1600);
    copyResetTimers.set(button, timer);
  }

  async function handleCopy(text, button, labelKey) {
    if (!text) return;
    const ok = await copyText(text);
    if (ok) {
      flashCopyButton(button, labelKey);
      announce(dict().announcedCopied);
    }
  }

  function triggerEinkRefresh() {
    const prefersReduced =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (prefersReduced) return;

    const aperture = els.epaperAperture;
    if (refreshTimerId) {
      window.clearTimeout(refreshTimerId);
      refreshTimerId = null;
    }
    aperture.classList.remove("is-refreshing");
    void aperture.offsetWidth;
    aperture.classList.add("is-refreshing");
    refreshTimerId = window.setTimeout(() => {
      aperture.classList.remove("is-refreshing");
      refreshTimerId = null;
    }, 460);
  }

  function getSelectedEntry() {
    if (!state.apps.length) return null;
    return state.apps.find((item) => item.manifest.id === state.selectedId) || state.apps[0];
  }

  function readInitialAppIdFromUrl() {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = params.get("app");
    if (fromQuery) return fromQuery;
    const hash = window.location.hash.replace(/^#/, "");
    if (hash && hash !== "top" && hash !== "main-content") {
      return hash.startsWith("app=") ? hash.slice(4) : hash;
    }
    return null;
  }

  function updateUrlHash(appId) {
    try {
      const target = `#${encodeURIComponent(appId)}`;
      if (window.location.hash !== target) {
        window.history.replaceState(null, "", target);
      }
    } catch (_err) {
      // Ignore history restrictions in sandboxed environments.
    }
  }

  function applyStaticTranslations() {
    const t = dict();
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
    document.title = t.pageTitle;

    const nodes = document.querySelectorAll("[data-i18n]");
    for (let i = 0; i < nodes.length; i += 1) {
      const key = nodes[i].getAttribute("data-i18n");
      if (key && typeof t[key] === "string") {
        nodes[i].textContent = t[key];
      }
    }

    els.searchInput.placeholder = t.searchPlaceholder;
    els.langEn.setAttribute("aria-pressed", String(state.lang === "en"));
    els.langZh.setAttribute("aria-pressed", String(state.lang === "zh"));
    els.headerAppCount.textContent = t.appCount(state.apps.length);
    if (state.statusKey && typeof t[state.statusKey] === "string") {
      els.statusBanner.textContent = t[state.statusKey];
      els.statusBanner.hidden = false;
    }
  }

  function renderScaleState() {
    const isActual = state.scaleMode === "actual";
    els.pixerBezel.setAttribute("data-scale", state.scaleMode);
    els.stageGrid.classList.toggle("is-actual-size", isActual);
    els.scaleFit.setAttribute("aria-pressed", String(!isActual));
    els.scaleActual.setAttribute("aria-pressed", String(isActual));
    els.scaleNote.hidden = !isActual;
  }

  function createBadge(text, modifierClass) {
    const span = document.createElement("span");
    span.className = modifierClass ? `meta-badge ${modifierClass}` : "meta-badge";
    span.textContent = text;
    return span;
  }

  function renderStage(options) {
    const animate = Boolean(options && options.animate);
    const entry = getSelectedEntry();
    if (!entry) {
      els.stageSection.hidden = true;
      return;
    }
    els.stageSection.hidden = false;

    const t = dict();
    const m = entry.manifest;
    const cmds = buildCommands(entry);

    els.pixerBezel.setAttribute("data-orientation", m.orientation);
    els.stagePreviewImg.src = entry.previewPath;
    els.stagePreviewImg.alt = t.previewAlt(m.name);
    if (animate) {
      triggerEinkRefresh();
    }

    els.stageOrientation.textContent =
      m.orientation === "portrait" ? t.orientationPortrait : t.orientationLandscape;
    els.stageFullPng.href = entry.previewPath || "#";

    els.stageAppId.textContent = m.id;
    els.stageAppVersion.textContent = `v${m.version}`;
    els.stageAppByline.textContent = t.byAuthorLicense(m.author, m.license);
    els.stageAppTitle.textContent = m.name;
    els.stageAppSummary.textContent = m.summary;
    els.stageAppDescription.textContent = m.description;
    els.stageAppDescription.hidden = !m.description;

    clearChildren(els.stageBadges);
    if (m.network.length === 0) {
      els.stageBadges.appendChild(createBadge(t.badgeOffline, "meta-badge-ink"));
    } else {
      els.stageBadges.appendChild(createBadge(t.badgeNetwork(m.network), "meta-badge-ink"));
    }
    if (m.requires.includes("pillow")) {
      els.stageBadges.appendChild(createBadge(t.badgePillow));
    } else {
      els.stageBadges.appendChild(createBadge(t.badgeZeroDep));
    }
    els.stageBadges.appendChild(createBadge(formatRefresh(m.refreshMinutes, t)));
    if (entry.advisories.length > 0) {
      els.stageBadges.appendChild(
        createBadge(t.badgeAdvisory(entry.advisories.length), "meta-badge-advisory")
      );
    }

    clearChildren(els.stageAdvisories);
    if (entry.advisories.length > 0) {
      const title = document.createElement("p");
      title.className = "advisory-panel-title";
      title.textContent = t.advisoryHeading;
      const list = document.createElement("ul");
      list.className = "advisory-list";
      for (let i = 0; i < entry.advisories.length; i += 1) {
        const li = document.createElement("li");
        li.textContent = entry.advisories[i];
        list.appendChild(li);
      }
      els.stageAdvisories.appendChild(title);
      els.stageAdvisories.appendChild(list);
      els.stageAdvisories.hidden = false;
    } else {
      els.stageAdvisories.hidden = true;
    }

    els.cmdPreviewItem.hidden = !cmds.preview;
    els.cmdPreviewText.textContent = cmds.preview || "";
    els.copyPreviewCmd.disabled = !cmds.preview;

    els.cmdInstallItem.hidden = !cmds.install;
    els.cmdInstallText.textContent = cmds.install || "";
    els.copyInstallCmd.disabled = !cmds.install;

    els.cmdSimItem.hidden = !cmds.sim;
    els.cmdSimText.textContent = cmds.sim || "";
    els.copySimCmd.disabled = !cmds.sim;

    if (!cmds.idSafe) {
      els.cmdUnsafeNotice.textContent = t.cmdUnsafeIdNotice;
      els.cmdUnsafeNotice.hidden = false;
    } else if (!cmds.shaSafe) {
      els.cmdUnsafeNotice.textContent = t.cmdUnsafeShaNotice;
      els.cmdUnsafeNotice.hidden = false;
    } else {
      els.cmdUnsafeNotice.textContent = "";
      els.cmdUnsafeNotice.hidden = true;
    }

    els.stageDownloadZip.href = entry.zipPath || "#";
    els.stageSha256.textContent = cmds.shaSafe ? entry.zipSha256 : "—";
    els.copyShaBtn.hidden = !cmds.shaSafe;
    els.copyShaBtn.disabled = !cmds.shaSafe;

    if (entry.sourceUrl) {
      els.stageSourceLink.href = entry.sourceUrl;
      els.stageSourceLink.hidden = false;
    } else {
      els.stageSourceLink.removeAttribute("href");
      els.stageSourceLink.hidden = true;
    }

    clearChildren(els.stageConfigBody);
    if (m.config.length > 0) {
      for (let i = 0; i < m.config.length; i += 1) {
        const field = m.config[i];
        const tr = document.createElement("tr");

        const tdName = document.createElement("td");
        const codeName = document.createElement("code");
        codeName.textContent = field.name;
        tdName.appendChild(codeName);

        const tdType = document.createElement("td");
        const spanType = document.createElement("span");
        spanType.className = "config-type";
        spanType.textContent = field.type;
        tdType.appendChild(spanType);

        const tdDefault = document.createElement("td");
        const codeDefault = document.createElement("code");
        codeDefault.textContent = formatDefaultValue(field.defaultValue, t);
        tdDefault.appendChild(codeDefault);

        const tdHelp = document.createElement("td");
        tdHelp.textContent = field.help;

        tr.appendChild(tdName);
        tr.appendChild(tdType);
        tr.appendChild(tdDefault);
        tr.appendChild(tdHelp);
        els.stageConfigBody.appendChild(tr);
      }
      els.stageConfigBlock.hidden = false;
    } else {
      els.stageConfigBlock.hidden = true;
    }
  }

  function renderTagRail() {
    const t = dict();
    const tags = collectTags(state.apps);
    clearChildren(els.tagRail);

    const allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "tag-pill";
    allBtn.setAttribute("aria-pressed", String(state.activeTag === null));
    allBtn.textContent = t.tagAll;
    allBtn.addEventListener("click", () => {
      state.activeTag = null;
      renderTagRail();
      renderGallery();
    });
    els.tagRail.appendChild(allBtn);

    for (let i = 0; i < tags.length; i += 1) {
      const tag = tags[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tag-pill";
      btn.setAttribute("aria-pressed", String(state.activeTag === tag));
      btn.textContent = `#${tag}`;
      btn.addEventListener("click", () => {
        state.activeTag = state.activeTag === tag ? null : tag;
        renderTagRail();
        renderGallery();
      });
      els.tagRail.appendChild(btn);
    }
  }

  function selectApp(appId, options) {
    const scrollIfMobile = Boolean(options && options.scrollIfMobile);
    if (state.selectedId === appId) {
      if (scrollIfMobile && window.innerWidth <= 980) {
        els.stageSection.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      return;
    }
    state.selectedId = appId;
    updateUrlHash(appId);
    renderStage({ animate: true });
    renderGallery();

    const selected = getSelectedEntry();
    if (selected) {
      announce(dict().announcedSelected(selected.manifest.name));
    }

    if (scrollIfMobile && window.innerWidth <= 980) {
      const prefersReduced =
        window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      els.stageSection.scrollIntoView({
        behavior: prefersReduced ? "auto" : "smooth",
        block: "start",
      });
    }
  }

  function createCardChip(text, isAdvisory) {
    const span = document.createElement("span");
    span.className = isAdvisory ? "card-chip card-chip-advisory" : "card-chip";
    span.textContent = text;
    return span;
  }

  function renderGallery() {
    const t = dict();
    const filtered = filterApps(state.apps, {
      search: state.search,
      activeTag: state.activeTag,
      offlineOnly: state.offlineOnly,
      zeroDepOnly: state.zeroDepOnly,
    });

    els.filterSummary.textContent = t.showingCount(filtered.length, state.apps.length);
    els.searchClear.hidden = !state.search;
    els.toggleOffline.setAttribute("aria-pressed", String(state.offlineOnly));
    els.toggleZeroDep.setAttribute("aria-pressed", String(state.zeroDepOnly));

    clearChildren(els.galleryGrid);
    if (filtered.length === 0) {
      els.emptyState.hidden = state.apps.length === 0;
      return;
    }
    els.emptyState.hidden = true;

    const fragment = document.createDocumentFragment();
    for (let i = 0; i < filtered.length; i += 1) {
      const entry = filtered[i];
      const m = entry.manifest;
      const isSelected = m.id === state.selectedId;
      const cmds = buildCommands(entry);

      const card = document.createElement("article");
      card.className = isSelected ? "app-card is-selected" : "app-card";

      const frame = document.createElement("div");
      frame.className = "card-frame";

      const aperture = document.createElement("div");
      aperture.className = "card-aperture";

      const img = document.createElement("img");
      img.className = "card-preview";
      img.src = entry.previewPath;
      img.alt = t.previewAlt(m.name);
      img.loading = "lazy";
      img.decoding = "async";
      aperture.appendChild(img);
      frame.appendChild(aperture);

      if (isSelected) {
        const seal = document.createElement("span");
        seal.className = "card-active-seal";
        seal.textContent = t.viewingSeal;
        frame.appendChild(seal);
      }

      const body = document.createElement("div");
      body.className = "card-body";

      const titleRow = document.createElement("div");
      titleRow.className = "card-title-row";

      const titleBtn = document.createElement("button");
      titleBtn.type = "button";
      titleBtn.className = "card-title-btn";
      titleBtn.textContent = m.name;
      titleBtn.setAttribute("aria-pressed", String(isSelected));
      titleBtn.addEventListener("click", () => {
        selectApp(m.id, { scrollIfMobile: true });
      });

      const version = document.createElement("span");
      version.className = "card-version";
      version.textContent = `v${m.version}`;

      titleRow.appendChild(titleBtn);
      titleRow.appendChild(version);

      const author = document.createElement("p");
      author.className = "card-author";
      author.textContent = m.author;

      const summary = document.createElement("p");
      summary.className = "card-summary";
      summary.textContent = m.summary;

      const chips = document.createElement("div");
      chips.className = "card-chips";
      chips.appendChild(
        createCardChip(m.network.length === 0 ? t.badgeOffline : t.badgeNetwork(m.network), false)
      );
      chips.appendChild(
        createCardChip(m.requires.includes("pillow") ? t.badgePillow : t.badgeZeroDep, false)
      );
      chips.appendChild(createCardChip(formatRefresh(m.refreshMinutes, t), false));
      if (entry.advisories.length > 0) {
        chips.appendChild(createCardChip(t.badgeAdvisory(entry.advisories.length), true));
      }

      body.appendChild(titleRow);
      body.appendChild(author);
      body.appendChild(summary);
      body.appendChild(chips);

      const footer = document.createElement("div");
      footer.className = "card-footer";

      const idLabel = document.createElement("span");
      idLabel.className = "card-id";
      idLabel.textContent = m.id;

      footer.appendChild(idLabel);
      if (cmds.preview) {
        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "copy-btn card-copy-btn";
        copyBtn.textContent = t.copyPreview;
        copyBtn.addEventListener("click", (event) => {
          event.stopPropagation();
          handleCopy(cmds.preview, copyBtn, "copyPreview");
        });
        footer.appendChild(copyBtn);
      }

      card.appendChild(frame);
      card.appendChild(body);
      card.appendChild(footer);
      fragment.appendChild(card);
    }

    els.galleryGrid.appendChild(fragment);
  }

  function showStatusBanner(key) {
    state.statusKey = key;
    els.statusBanner.textContent = dict()[key] || "";
    els.statusBanner.hidden = false;
  }

  function openModal(trigger) {
    lastModalTrigger = trigger || document.activeElement;
    els.modalBackdrop.hidden = false;
    document.body.classList.add("modal-open");
    els.closeSubmitModal.focus();
  }

  function closeModal() {
    if (els.modalBackdrop.hidden) return;
    els.modalBackdrop.hidden = true;
    document.body.classList.remove("modal-open");
    if (lastModalTrigger && typeof lastModalTrigger.focus === "function") {
      lastModalTrigger.focus();
    }
    lastModalTrigger = null;
  }

  function trapModalFocus(event) {
    if (event.key !== "Tab" || els.modalBackdrop.hidden) return;
    const focusables = els.modalDialog.querySelectorAll(
      'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])'
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function setLanguage(lang) {
    if (lang !== "en" && lang !== "zh") return;
    state.lang = lang;
    persistLang(lang);
    applyStaticTranslations();
    renderStage({ animate: false });
    renderTagRail();
    renderGallery();
  }

  function bindEvents() {
    els.langEn.addEventListener("click", () => setLanguage("en"));
    els.langZh.addEventListener("click", () => setLanguage("zh"));

    els.scaleFit.addEventListener("click", () => {
      state.scaleMode = "fit";
      renderScaleState();
    });

    els.scaleActual.addEventListener("click", () => {
      state.scaleMode = "actual";
      renderScaleState();
    });

    els.copyPreviewCmd.addEventListener("click", () => {
      const entry = getSelectedEntry();
      const cmd = entry ? buildCommands(entry).preview : null;
      if (cmd) handleCopy(cmd, els.copyPreviewCmd, "copy");
    });

    els.copyInstallCmd.addEventListener("click", () => {
      const entry = getSelectedEntry();
      const cmd = entry ? buildCommands(entry).install : null;
      if (cmd) handleCopy(cmd, els.copyInstallCmd, "copy");
    });

    els.copySimCmd.addEventListener("click", () => {
      const entry = getSelectedEntry();
      const cmd = entry ? buildCommands(entry).sim : null;
      if (cmd) handleCopy(cmd, els.copySimCmd, "copy");
    });

    els.copyShaBtn.addEventListener("click", () => {
      const entry = getSelectedEntry();
      if (entry && entry.shaSafe && SAFE_SHA256_RE.test(entry.zipSha256)) {
        handleCopy(entry.zipSha256, els.copyShaBtn, "copy");
      }
    });

    const modalCopyButtons = els.modalDialog.querySelectorAll("[data-copy-target]");
    for (let i = 0; i < modalCopyButtons.length; i += 1) {
      const btn = modalCopyButtons[i];
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-copy-target");
        const targetEl = targetId ? document.getElementById(targetId) : null;
        if (targetEl) {
          handleCopy(targetEl.textContent, btn, "copy");
        }
      });
    }

    els.searchInput.addEventListener("input", () => {
      state.search = els.searchInput.value;
      renderGallery();
    });

    els.searchClear.addEventListener("click", () => {
      state.search = "";
      els.searchInput.value = "";
      els.searchInput.focus();
      renderGallery();
    });

    els.toggleOffline.addEventListener("click", () => {
      state.offlineOnly = !state.offlineOnly;
      renderGallery();
    });

    els.toggleZeroDep.addEventListener("click", () => {
      state.zeroDepOnly = !state.zeroDepOnly;
      renderGallery();
    });

    els.resetFiltersBtn.addEventListener("click", () => {
      state.search = "";
      state.activeTag = null;
      state.offlineOnly = false;
      state.zeroDepOnly = false;
      els.searchInput.value = "";
      renderTagRail();
      renderGallery();
    });

    els.openSubmitModal.addEventListener("click", () => openModal(els.openSubmitModal));
    els.closeSubmitModal.addEventListener("click", closeModal);
    els.dismissSubmitModal.addEventListener("click", closeModal);

    els.modalBackdrop.addEventListener("click", (event) => {
      if (event.target === els.modalBackdrop) {
        closeModal();
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !els.modalBackdrop.hidden) {
        event.preventDefault();
        closeModal();
        return;
      }
      trapModalFocus(event);
    });
  }

  async function init() {
    bindEvents();
    applyStaticTranslations();
    renderScaleState();

    const payload = await loadCatalogPayload();
    if (!payload) {
      els.stageSection.hidden = true;
      showStatusBanner("catalogMissing");
      return;
    }

    state.apps = payload.apps.map(normalizeEntry).filter(Boolean);
    applyStaticTranslations();

    if (state.apps.length === 0) {
      els.stageSection.hidden = true;
      showStatusBanner("catalogEmpty");
      renderTagRail();
      renderGallery();
      return;
    }

    const requestedId = readInitialAppIdFromUrl();
    const initial =
      (requestedId && state.apps.find((item) => item.manifest.id === requestedId)) ||
      state.apps[0];
    state.selectedId = initial.manifest.id;

    renderStage({ animate: false });
    renderTagRail();
    renderGallery();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

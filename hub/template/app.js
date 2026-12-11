(function () {
  "use strict";

  const STORAGE_LANG_KEY = "pixer_hub_lang";
  const SAFE_APP_ID_RE = /^[a-z0-9][a-z0-9-]{1,38}$/;
  const SAFE_SHA256_RE = /^[0-9a-f]{64}$/;
  const CMD_TABS = ["preview", "install", "sim"];

  const I18N = {
    en: {
      pageTitle: 'Pixer Hub | 7.8" E-Paper Community Gallery',
      skipToContent: "Skip to gallery",
      ariaPrimaryNav: "Primary",
      ariaLanguage: "Language",
      ariaStepScreens: "Step through screens",
      ariaStageScreens: "Available community screens",
      ariaScaleSwitch: "Frame display scale",
      ariaFrameViewport: "Scrollable physical 7.8-inch frame viewport",
      ariaCliCommands: "CLI commands",
      ariaCmdMode: "Command mode",
      ariaCatalogFilters: "Catalog filters",
      ariaClearSearch: "Clear search",
      ariaCapabilityFilters: "Capability filters",
      ariaFilterByTag: "Filter by tag",
      navStage: "Stage",
      navGallery: "Gallery",
      navContribute: "Publish",
      github: "GitHub",
      heroTitle: "Community screens for matte e-paper.",
      heroCopy:
        "Inspect deterministic 1872×1404 grayscale apps on a true-proportion 7.8\u2011inch frame and push any screen to your desk in one command.",
      heroCta: "Inspect on frame",
      prevScreen: "Previous screen",
      nextScreen: "Next screen",
      scaleFit: "Fit view",
      scaleActual: 'Actual 7.8" (158mm)',
      openFullPng: "Open PNG ↗",
      scaleNote:
        "Rendered at physical 158mm active width (CSS mm varies slightly by display DPI). Scroll horizontally inside the plinth if wider than your viewport.",
      cmdTabPreview: "Preview",
      cmdTabInstall: "Install & run",
      cmdTabSim: "Simulator",
      cmdCaptionPreview: "Push the verified preview PNG straight to your frame with zero code execution.",
      cmdCaptionInstall: "Install the package locally and run it on your frame with SHA-256 trust pinning.",
      cmdCaptionSim: "Render the screen locally into an offline simulator directory with SHA-256 verification.",
      copy: "Copy",
      copied: "Copied",
      copyPreview: "Copy preview",
      copyPreviewFor: (name) => `Copy preview command for ${name}`,
      downloadZip: "Download ZIP",
      viewSource: "Source code",
      shaLabel: "ZIP SHA-256 digest",
      configTitle: "Configuration options",
      colOption: "Option",
      colType: "Type",
      colDefault: "Default",
      colDescription: "Description",
      galleryHeading: "Community gallery",
      searchLabel: "Search community apps",
      searchPlaceholder: "Search by name, id, author, or tag...",
      filterOffline: "Offline only",
      filterZeroDep: "Zero-dep",
      tagAll: "All screens",
      emptyTitle: "No matching screens found",
      emptyHint: "Try clearing a tag or broadening your search term.",
      resetFilters: "Reset filters",
      contributeTitle: "Publish your own screen",
      contributeCopy:
        "Pixer Hub apps are plain Python modules checked offline in CI and distributed with SHA-256 trust pinning.",
      step1Title: "Scaffold a new app",
      step1Desc: "Generate the manifest, starter renderer, README, and license under hub/apps/.",
      step2Title: "Validate manifest and preview",
      step2Desc:
        "Run schema checks, static advisory scanning, and deterministic 1872×1404 preview rendering.",
      step3Title: "Open a pull request",
      step3Desc:
        "Submit hub/apps/my-screen to ChyiYaqing/PixerTool. On merge, GitHub Actions packs the ZIP, renders the preview PNG, and updates this gallery.",
      openPrLink: "Open GitHub pull requests",
      footerNote:
        "Static archival registry built by pixer-hub. Previews are deterministic 1872×1404 4-bit grayscale renders verified in CI.",
      appCount: (n) => (n === 1 ? "1 screen" : `${n} screens`),
      showingCount: (shown, total) =>
        shown === total ? `${total} screens` : `${shown} of ${total} screens`,
      byAuthorLicense: (id, version, author, license) => `${id} · v${version} · ${author} · ${license}`,
      badgeOffline: "Offline",
      badgeNetwork: (hosts) => `Network (${hosts.join(", ")})`,
      badgeZeroDep: "Zero-dep",
      badgePillow: "Requires Pillow",
      badgeAdvisory: (n) => (n === 1 ? "1 advisory" : `${n} advisories`),
      advisoryHeading: "Static scan advisories",
      orientationLandscape: "1872 × 1404 · Landscape",
      orientationPortrait: "1404 × 1872 · Portrait",
      viewingSeal: "On frame",
      refreshManual: "Manual refresh",
      refreshMinutes: (m) => `Every ${m}m`,
      refreshHours: (h) => (h === 1 ? "Hourly" : `Every ${h}h`),
      refreshDaily: "Daily",
      refreshDays: (d) => `Every ${d}d`,
      announcedCopied: "Copied to clipboard",
      announcedSelected: (name) => `Selected ${name} on frame stage`,
      catalogMissing:
        "Catalog data could not be loaded. Run `pixer-hub build` to generate index.json and catalog-data.js alongside this page.",
      catalogEmpty: "The catalog currently contains no published screens.",
      previewAlt: (name) => `16-level grayscale e-paper preview of ${name}`,
      emptyDefault: "(empty)",
      missingValue: "None",
      cmdUnsafeIdNotice:
        "CLI commands are disabled for this entry because its app identifier failed format validation.",
      cmdUnsafeShaNotice:
        "Install and simulator commands are unavailable because the ZIP SHA-256 digest is missing or invalid.",
    },
    zh: {
      pageTitle: 'Pixer Hub | 7.8" 墨水屏社区画廊',
      skipToContent: "跳转到应用画廊",
      ariaPrimaryNav: "主导航",
      ariaLanguage: "切换语言",
      ariaStepScreens: "切换上下屏画面",
      ariaStageScreens: "可选社区屏幕列表",
      ariaScaleSwitch: "画框显示比例",
      ariaFrameViewport: "可横向滚动的 7.8 英寸实体画框视口",
      ariaCliCommands: "CLI 命令面板",
      ariaCmdMode: "命令模式切换",
      ariaCatalogFilters: "应用筛选栏",
      ariaClearSearch: "清空搜索关键词",
      ariaCapabilityFilters: "能力筛选项",
      ariaFilterByTag: "按标签筛选",
      navStage: "真机展台",
      navGallery: "作品墙",
      navContribute: "提交应用",
      github: "GitHub",
      heroTitle: "为 7.8 英寸墨水屏而生的社区画廊。",
      heroCopy:
        "在等比例 7.8 英寸哑光画框中预览 1872×1404 确定性灰度应用，一条命令即可安全推送到桌面相框。",
      heroCta: "在真机展台预览",
      prevScreen: "上一个画面",
      nextScreen: "下一个画面",
      scaleFit: "自适应视图",
      scaleActual: '7.8" 实际尺寸 (158mm)',
      openFullPng: "查看原图 PNG ↗",
      scaleNote:
        "按 158mm 物理可视宽度渲染（不同显示器的 CSS 毫米精度略有差异）。若超出视口可在展台内横向滚动。",
      cmdTabPreview: "直推预览",
      cmdTabInstall: "安装运行",
      cmdTabSim: "本地模拟",
      cmdCaptionPreview: "零代码执行，直接将 CI 校验过的预览图推送到桌面画框查看效果。",
      cmdCaptionInstall: "安装应用包到本地，并通过 SHA-256 哈希锁定运行后刷新画框。",
      cmdCaptionSim: "在本地离线模拟器目录渲染输出，同样经过 SHA-256 完整性校验。",
      copy: "复制",
      copied: "已复制",
      copyPreview: "复制预览命令",
      copyPreviewFor: (name) => `复制预览命令：${name}`,
      downloadZip: "下载 ZIP",
      viewSource: "查看源码",
      shaLabel: "ZIP SHA-256 校验值",
      configTitle: "可配置参数",
      colOption: "参数名",
      colType: "类型",
      colDefault: "默认值",
      colDescription: "说明",
      galleryHeading: "社区作品墙",
      searchLabel: "搜索社区应用",
      searchPlaceholder: "按名称、ID、作者或标签搜索...",
      filterOffline: "仅纯离线",
      filterZeroDep: "零外部依赖",
      tagAll: "全部作品",
      emptyTitle: "没有找到匹配的屏幕应用",
      emptyHint: "尝试清除筛选标签或更换关键词。",
      resetFilters: "重置筛选",
      contributeTitle: "发布你的墨水屏应用",
      contributeCopy:
        "Pixer Hub 应用是纯 Python 模块，经 CI 离线校验并通过 SHA-256 信任固定分发。",
      step1Title: "创建应用脚手架",
      step1Desc: "在 hub/apps/ 下生成清单文件、示例渲染脚本、README 与许可证。",
      step2Title: "校验清单并渲染预览",
      step2Desc: "执行 Schema 校验、静态风险扫描以及确定性 1872×1404 预览渲染。",
      step3Title: "提交 Pull Request",
      step3Desc:
        "提交 hub/apps/my-screen 到 ChyiYaqing/PixerTool。合并后 GitHub Actions 自动打包 ZIP、生成预览图并更新本画廊。",
      openPrLink: "前往 GitHub 提交 PR",
      footerNote:
        "由 pixer-hub 构建的纯静态归档目录。所有预览图均由 CI 确定性渲染为 1872×1404 16 阶灰度 PNG。",
      appCount: (n) => `${n} 款屏幕`,
      showingCount: (shown, total) =>
        shown === total ? `共 ${total} 款作品` : `显示 ${shown} / ${total} 款作品`,
      byAuthorLicense: (id, version, author, license) => `${id} · v${version} · ${author} · ${license}`,
      badgeOffline: "纯离线",
      badgeNetwork: (hosts) => `联网 (${hosts.join(", ")})`,
      badgeZeroDep: "零依赖",
      badgePillow: "需 Pillow",
      badgeAdvisory: (n) => `${n} 条静态提示`,
      advisoryHeading: "静态扫描提示",
      orientationLandscape: "1872 × 1404 · 横屏",
      orientationPortrait: "1404 × 1872 · 竖屏",
      viewingSeal: "当前展台",
      refreshManual: "手动刷新",
      refreshMinutes: (m) => `每 ${m} 分钟`,
      refreshHours: (h) => (h === 1 ? "每小时" : `每 ${h} 小时`),
      refreshDaily: "每日刷新",
      refreshDays: (d) => `每 ${d} 天`,
      announcedCopied: "已复制到剪贴板",
      announcedSelected: (name) => `已在真机展台切换至 ${name}`,
      catalogMissing:
        "未能加载目录数据。请运行 `pixer-hub build` 生成 index.json 与 catalog-data.js 后再打开页面。",
      catalogEmpty: "当前目录中尚未发布任何屏幕应用。",
      previewAlt: (name) => `${name} 的 16 阶灰度墨水屏预览图`,
      emptyDefault: "（空）",
      missingValue: "无",
      cmdUnsafeIdNotice: "该条目的应用 ID 未通过格式校验，已禁用快捷 CLI 命令。",
      cmdUnsafeShaNotice: "该条目缺少有效的 ZIP SHA-256 校验值，已禁用需哈希锁定的安装与模拟命令。",
    },
  };

  function isSafeRelPath(raw) {
    if (typeof raw !== "string" || !raw) return false;
    if (
      raw.startsWith("/") ||
      raw.endsWith("/") ||
      raw.includes("\\") ||
      raw.includes("%") ||
      raw.includes("?") ||
      raw.includes("#")
    ) {
      return false;
    }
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
      sim:
        idSafe && shaSafe
          ? `pixer-hub run ${id} --sim-dir ./sim_output --trust-sha256 ${sha}`
          : null,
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
    if (value === null || value === undefined) return dict.missingValue;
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
    const prevFocus = document.activeElement;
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
    if (prevFocus && typeof prevFocus.focus === "function") {
      prevFocus.focus({ preventScroll: true });
    }
    return ok;
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function createCopyIconWrap() {
    const svgNS = "http://www.w3.org/2000/svg";
    const wrap = document.createElement("span");
    wrap.className = "copy-icon-wrap";
    wrap.setAttribute("aria-hidden", "true");

    const copySvg = document.createElementNS(svgNS, "svg");
    copySvg.setAttribute("class", "icon-copy");
    copySvg.setAttribute("width", "14");
    copySvg.setAttribute("height", "14");
    copySvg.setAttribute("viewBox", "0 0 16 16");
    copySvg.setAttribute("fill", "none");

    const rect = document.createElementNS(svgNS, "rect");
    rect.setAttribute("x", "5.25");
    rect.setAttribute("y", "5.25");
    rect.setAttribute("width", "8.5");
    rect.setAttribute("height", "8.5");
    rect.setAttribute("rx", "1.5");
    rect.setAttribute("stroke", "currentColor");
    rect.setAttribute("stroke-width", "1.4");

    const backPath = document.createElementNS(svgNS, "path");
    backPath.setAttribute(
      "d",
      "M10.75 5.25V3.5C10.75 2.81 10.19 2.25 9.5 2.25H3.5C2.81 2.25 2.25 2.81 2.25 3.5V9.5C2.25 10.19 2.81 10.75 3.5 10.75H5.25"
    );
    backPath.setAttribute("stroke", "currentColor");
    backPath.setAttribute("stroke-width", "1.4");

    copySvg.appendChild(rect);
    copySvg.appendChild(backPath);

    const checkSvg = document.createElementNS(svgNS, "svg");
    checkSvg.setAttribute("class", "icon-check");
    checkSvg.setAttribute("width", "14");
    checkSvg.setAttribute("height", "14");
    checkSvg.setAttribute("viewBox", "0 0 16 16");
    checkSvg.setAttribute("fill", "none");

    const checkPath = document.createElementNS(svgNS, "path");
    checkPath.setAttribute("d", "M3.25 8.5L6.5 11.75L12.75 4.75");
    checkPath.setAttribute("stroke", "currentColor");
    checkPath.setAttribute("stroke-width", "1.75");
    checkPath.setAttribute("stroke-linecap", "round");
    checkPath.setAttribute("stroke-linejoin", "round");

    checkSvg.appendChild(checkPath);

    wrap.appendChild(copySvg);
    wrap.appendChild(checkSvg);
    return wrap;
  }

  const state = {
    apps: [],
    selectedId: null,
    statusKey: null,
    lang: detectInitialLang(),
    scaleMode: "fit",
    cmdTab: "preview",
    search: "",
    activeTag: null,
    offlineOnly: false,
    zeroDepOnly: false,
    hasRenderedGalleryOnce: false,
  };

  const els = {
    siteHeader: document.getElementById("site-header"),
    headerAppCount: document.getElementById("header-app-count"),
    langEn: document.getElementById("lang-en"),
    langZh: document.getElementById("lang-zh"),
    statusBanner: document.getElementById("status-banner"),
    stageSection: document.getElementById("frame-stage"),
    stagePrevBtn: document.getElementById("stage-prev-btn"),
    stageNextBtn: document.getElementById("stage-next-btn"),
    stageTabs: document.getElementById("stage-tabs"),
    frameViewport: document.getElementById("frame-viewport"),
    pixerBezel: document.getElementById("pixer-bezel"),
    epaperAperture: document.getElementById("epaper-aperture"),
    stagePreviewImg: document.getElementById("stage-preview-img"),
    scaleFit: document.getElementById("scale-fit"),
    scaleActual: document.getElementById("scale-actual"),
    scaleNote: document.getElementById("scale-note"),
    stageOrientation: document.getElementById("stage-orientation"),
    stageFullPng: document.getElementById("stage-full-png"),
    stageAppTitle: document.getElementById("stage-app-title"),
    stageAppByline: document.getElementById("stage-app-byline"),
    stageAppSummary: document.getElementById("stage-app-summary"),
    stageAppDescription: document.getElementById("stage-app-description"),
    stageMetaLine: document.getElementById("stage-meta-line"),
    stageAdvisories: document.getElementById("stage-advisories"),
    cmdTablist: document.getElementById("cmd-tablist"),
    cmdTabPreview: document.getElementById("cmd-tab-preview"),
    cmdTabInstall: document.getElementById("cmd-tab-install"),
    cmdTabSim: document.getElementById("cmd-tab-sim"),
    cmdTabpanel: document.getElementById("cmd-tabpanel"),
    copyActiveCmd: document.getElementById("copy-active-cmd"),
    activeCmdCaption: document.getElementById("active-cmd-caption"),
    activeCmdPre: document.getElementById("active-cmd-pre"),
    activeCmdText: document.getElementById("active-cmd-text"),
    cmdUnsafeNotice: document.getElementById("cmd-unsafe-notice"),
    stageDownloadZip: document.getElementById("stage-download-zip"),
    stageSourceLink: document.getElementById("stage-source-link"),
    stageSha256: document.getElementById("stage-sha256"),
    copyShaBtn: document.getElementById("copy-sha-btn"),
    stageConfigBlock: document.getElementById("stage-config-block"),
    stageConfigBody: document.getElementById("stage-config-body"),
    gallerySection: document.getElementById("gallery"),
    filterBar: document.getElementById("filter-bar"),
    searchInput: document.getElementById("search-input"),
    searchClear: document.getElementById("search-clear"),
    toggleOffline: document.getElementById("toggle-offline"),
    toggleZeroDep: document.getElementById("toggle-zerodep"),
    filterSummary: document.getElementById("filter-summary"),
    tagRail: document.getElementById("tag-rail"),
    galleryGrid: document.getElementById("gallery-grid"),
    emptyState: document.getElementById("empty-state"),
    resetFiltersBtn: document.getElementById("reset-filters-btn"),
    liveAnnouncer: document.getElementById("live-announcer"),
  };

  let refreshTimerId = null;
  const activeCopyStates = new Map();
  const stageTabButtons = new Map();
  const tagButtons = new Map();
  const galleryExhibits = new Map();

  function dict() {
    return I18N[state.lang] || I18N.en;
  }

  function announce(message) {
    els.liveAnnouncer.textContent = "";
    window.setTimeout(() => {
      els.liveAnnouncer.textContent = message;
    }, 20);
  }

  function resetCopyButton(button) {
    const rec = activeCopyStates.get(button);
    if (rec) {
      window.clearTimeout(rec.timer);
      activeCopyStates.delete(button);
    }
    button.classList.remove("is-copied");
    const labelKey = (rec && rec.labelKey) || button.getAttribute("data-copy-label-key") || "copy";
    const labelEl = button.querySelector(".copy-btn-label") || button;
    const t = dict();
    if (typeof t[labelKey] === "string") {
      labelEl.textContent = t[labelKey];
    }
  }

  function resetAllCopyButtons() {
    for (const button of Array.from(activeCopyStates.keys())) {
      resetCopyButton(button);
    }
  }

  function flashCopyButton(button, labelKey) {
    const t = dict();
    const key = labelKey || "copy";
    button.setAttribute("data-copy-label-key", key);
    const existing = activeCopyStates.get(button);
    if (existing) window.clearTimeout(existing.timer);
    const labelEl = button.querySelector(".copy-btn-label") || button;
    button.classList.add("is-copied");
    labelEl.textContent = t.copied;
    const timer = window.setTimeout(() => {
      resetCopyButton(button);
    }, 1600);
    activeCopyStates.set(button, { timer, labelKey: key });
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

  function safeDecodeUriComponent(raw) {
    try {
      return decodeURIComponent(raw);
    } catch (_err) {
      return raw;
    }
  }

  function readAppIdFromUrl() {
    const rawHash = window.location.hash.replace(/^#/, "");
    if (rawHash.startsWith("app=")) {
      return safeDecodeUriComponent(rawHash.slice(4));
    }
    const params = new URLSearchParams(window.location.search);
    const fromQuery = params.get("app");
    if (fromQuery) return fromQuery;
    if (
      rawHash &&
      rawHash !== "top" &&
      rawHash !== "main-content" &&
      rawHash !== "frame-stage" &&
      rawHash !== "gallery" &&
      rawHash !== "contribute"
    ) {
      return safeDecodeUriComponent(rawHash);
    }
    return null;
  }

  function updateUrlHash(appId) {
    try {
      const targetHash = `#app=${encodeURIComponent(appId)}`;
      const params = new URLSearchParams(window.location.search);
      if (params.has("app")) {
        params.delete("app");
        const nextSearch = params.toString();
        const nextUrl = `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ""}${targetHash}`;
        window.history.replaceState(null, "", nextUrl);
      } else if (window.location.hash !== targetHash) {
        window.history.replaceState(null, "", targetHash);
      }
    } catch (_err) {
      // Ignore history restrictions in sandboxed environments.
    }
  }

  function updateHeaderScrollState() {
    els.siteHeader.classList.toggle("is-scrolled", window.scrollY > 12);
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

    const ariaNodes = document.querySelectorAll("[data-i18n-aria]");
    for (let i = 0; i < ariaNodes.length; i += 1) {
      const key = ariaNodes[i].getAttribute("data-i18n-aria");
      if (key && typeof t[key] === "string") {
        ariaNodes[i].setAttribute("aria-label", t[key]);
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
    els.frameViewport.classList.toggle("is-actual-scroll", isActual);
    if (isActual) {
      els.frameViewport.setAttribute("tabindex", "0");
      els.frameViewport.setAttribute("role", "region");
      els.frameViewport.setAttribute("aria-label", dict().ariaFrameViewport);
    } else {
      els.frameViewport.removeAttribute("tabindex");
      els.frameViewport.removeAttribute("role");
      els.frameViewport.removeAttribute("aria-label");
    }
    els.scaleFit.setAttribute("aria-pressed", String(!isActual));
    els.scaleActual.setAttribute("aria-pressed", String(isActual));
    els.scaleNote.hidden = !isActual;
  }

  function buildStageTabs() {
    clearChildren(els.stageTabs);
    stageTabButtons.clear();
    const fragment = document.createDocumentFragment();
    for (let i = 0; i < state.apps.length; i += 1) {
      const entry = state.apps[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "stage-tab";
      btn.setAttribute("aria-pressed", String(entry.manifest.id === state.selectedId));
      btn.textContent = entry.manifest.name;
      btn.addEventListener("click", () => {
        selectApp(entry.manifest.id, { scrollToStage: false, focusStageTitle: false });
      });
      stageTabButtons.set(entry.manifest.id, btn);
      fragment.appendChild(btn);
    }
    els.stageTabs.appendChild(fragment);
  }

  function syncStageTabs(scrollIntoView) {
    for (const [id, btn] of stageTabButtons.entries()) {
      const isSelected = id === state.selectedId;
      btn.setAttribute("aria-pressed", String(isSelected));
      if (isSelected && scrollIntoView && typeof btn.scrollIntoView === "function") {
        btn.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
  }

  function getCmdTabButton(tabName) {
    if (tabName === "install") return els.cmdTabInstall;
    if (tabName === "sim") return els.cmdTabSim;
    return els.cmdTabPreview;
  }

  function renderCommandDeck(entry, cmds) {
    const t = dict();
    const resolvedCmds = cmds || buildCommands(entry);
    resetCopyButton(els.copyActiveCmd);

    for (let i = 0; i < CMD_TABS.length; i += 1) {
      const name = CMD_TABS[i];
      const btn = getCmdTabButton(name);
      const active = state.cmdTab === name;
      btn.setAttribute("aria-selected", String(active));
      btn.setAttribute("tabindex", active ? "0" : "-1");
    }
    els.cmdTabpanel.setAttribute("aria-labelledby", getCmdTabButton(state.cmdTab).id);

    const captionMap = {
      preview: t.cmdCaptionPreview,
      install: t.cmdCaptionInstall,
      sim: t.cmdCaptionSim,
    };
    els.activeCmdCaption.textContent = captionMap[state.cmdTab] || t.cmdCaptionPreview;

    const activeCmd = resolvedCmds[state.cmdTab] || null;
    if (activeCmd) {
      els.activeCmdPre.hidden = false;
      els.activeCmdText.textContent = activeCmd;
      els.copyActiveCmd.disabled = false;
    } else {
      els.activeCmdPre.hidden = true;
      els.activeCmdText.textContent = "";
      els.copyActiveCmd.disabled = true;
    }

    if (!resolvedCmds.idSafe) {
      els.cmdUnsafeNotice.textContent = t.cmdUnsafeIdNotice;
      els.cmdUnsafeNotice.hidden = false;
    } else if (!resolvedCmds.shaSafe && state.cmdTab !== "preview") {
      els.cmdUnsafeNotice.textContent = t.cmdUnsafeShaNotice;
      els.cmdUnsafeNotice.hidden = false;
    } else {
      els.cmdUnsafeNotice.textContent = "";
      els.cmdUnsafeNotice.hidden = true;
    }
  }

  function renderStage(options) {
    const animate = Boolean(options && options.animate);
    const scrollTab = Boolean(options && options.scrollTab);
    const entry = getSelectedEntry();
    if (!entry) {
      els.stageSection.hidden = true;
      return;
    }
    els.stageSection.hidden = false;

    const t = dict();
    const m = entry.manifest;
    const cmds = buildCommands(entry);

    syncStageTabs(scrollTab);
    resetCopyButton(els.copyShaBtn);

    els.pixerBezel.setAttribute("data-orientation", m.orientation);
    els.stagePreviewImg.width = m.orientation === "portrait" ? 1404 : 1872;
    els.stagePreviewImg.height = m.orientation === "portrait" ? 1872 : 1404;
    if (entry.previewPath) {
      els.stagePreviewImg.src = entry.previewPath;
      els.stagePreviewImg.alt = t.previewAlt(m.name);
      els.stagePreviewImg.hidden = false;
    } else {
      els.stagePreviewImg.removeAttribute("src");
      els.stagePreviewImg.alt = "";
      els.stagePreviewImg.hidden = true;
    }
    if (animate) {
      triggerEinkRefresh();
    }

    els.stageOrientation.textContent =
      m.orientation === "portrait" ? t.orientationPortrait : t.orientationLandscape;

    if (entry.previewPath) {
      els.stageFullPng.href = entry.previewPath;
      els.stageFullPng.hidden = false;
    } else {
      els.stageFullPng.removeAttribute("href");
      els.stageFullPng.hidden = true;
    }

    els.stageAppTitle.textContent = m.name;
    els.stageAppByline.textContent = t.byAuthorLicense(m.id, m.version, m.author, m.license);
    els.stageAppSummary.textContent = m.summary;
    els.stageAppDescription.textContent = m.description;
    els.stageAppDescription.hidden = !m.description;

    const metaParts = [
      m.network.length === 0 ? t.badgeOffline : t.badgeNetwork(m.network),
      m.requires.includes("pillow") ? t.badgePillow : t.badgeZeroDep,
      formatRefresh(m.refreshMinutes, t),
    ];
    if (entry.advisories.length > 0) {
      metaParts.push(t.badgeAdvisory(entry.advisories.length));
    }
    els.stageMetaLine.textContent = metaParts.join(" · ");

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

    renderCommandDeck(entry, cmds);

    if (entry.zipPath) {
      els.stageDownloadZip.href = entry.zipPath;
      els.stageDownloadZip.hidden = false;
    } else {
      els.stageDownloadZip.removeAttribute("href");
      els.stageDownloadZip.hidden = true;
    }

    els.stageSha256.textContent = cmds.shaSafe ? entry.zipSha256 : t.missingValue;
    els.stageSha256.title = cmds.shaSafe ? entry.zipSha256 : "";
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

  function buildTagRail() {
    const t = dict();
    const tags = collectTags(state.apps);
    clearChildren(els.tagRail);
    tagButtons.clear();

    const allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "tag-tab";
    allBtn.setAttribute("aria-pressed", String(state.activeTag === null));
    allBtn.textContent = t.tagAll;
    allBtn.addEventListener("click", () => {
      state.activeTag = null;
      syncTagRail();
      renderGallery();
    });
    tagButtons.set(null, allBtn);
    els.tagRail.appendChild(allBtn);

    for (let i = 0; i < tags.length; i += 1) {
      const tag = tags[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tag-tab";
      btn.setAttribute("aria-pressed", String(state.activeTag === tag));
      btn.textContent = tag;
      btn.addEventListener("click", () => {
        state.activeTag = state.activeTag === tag ? null : tag;
        syncTagRail();
        renderGallery();
      });
      tagButtons.set(tag, btn);
      els.tagRail.appendChild(btn);
    }
  }

  function syncTagRail() {
    const allBtn = tagButtons.get(null);
    if (allBtn) {
      allBtn.textContent = dict().tagAll;
    }
    for (const [tag, btn] of tagButtons.entries()) {
      btn.setAttribute("aria-pressed", String(state.activeTag === tag));
    }
  }

  function updateGallerySelection() {
    const t = dict();
    for (const [id, rec] of galleryExhibits.entries()) {
      const isSelected = id === state.selectedId;
      rec.exhibit.classList.toggle("is-selected", isSelected);
      rec.titleBtn.setAttribute("aria-pressed", String(isSelected));
      rec.status.textContent = isSelected ? t.viewingSeal : `v${rec.version}`;
    }
  }

  function selectApp(appId, options) {
    const scrollToStage = Boolean(options && options.scrollToStage);
    const focusStageTitle = Boolean(options && options.focusStageTitle);
    const scrollTab = Boolean(options && options.scrollTab);
    const updateHash = !options || options.updateHash !== false;
    const changed = state.selectedId !== appId;

    if (changed) {
      state.selectedId = appId;
      if (updateHash) {
        updateUrlHash(appId);
      }
      renderStage({ animate: true, scrollTab });
      updateGallerySelection();
      const selected = getSelectedEntry();
      if (selected) {
        announce(dict().announcedSelected(selected.manifest.name));
      }
    }

    if (scrollToStage) {
      const prefersReduced =
        window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      els.stageSection.scrollIntoView({
        behavior: prefersReduced ? "auto" : "smooth",
        block: "start",
      });
    }

    if (focusStageTitle) {
      els.stageAppTitle.focus({ preventScroll: true });
    }
  }

  function stepStage(delta) {
    if (state.apps.length < 2) return;
    const currentIndex = state.apps.findIndex((item) => item.manifest.id === state.selectedId);
    const startIndex = currentIndex >= 0 ? currentIndex : 0;
    const nextIndex = (startIndex + delta + state.apps.length) % state.apps.length;
    selectApp(state.apps[nextIndex].manifest.id, {
      scrollToStage: false,
      focusStageTitle: false,
      scrollTab: true,
    });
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
    els.toggleOffline.checked = state.offlineOnly;
    els.toggleZeroDep.checked = state.zeroDepOnly;

    els.galleryGrid.classList.toggle("is-initial-load", !state.hasRenderedGalleryOnce);
    state.hasRenderedGalleryOnce = true;

    clearChildren(els.galleryGrid);
    galleryExhibits.clear();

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

      const exhibit = document.createElement("article");
      exhibit.className = isSelected ? "exhibit is-selected" : "exhibit";
      exhibit.setAttribute("data-orientation", m.orientation);
      exhibit.style.setProperty("--stagger", String(Math.min(i, 6)));

      const mat = document.createElement("div");
      mat.className = "exhibit-mat";

      const aperture = document.createElement("div");
      aperture.className = "exhibit-aperture";

      if (entry.previewPath) {
        const img = document.createElement("img");
        img.className = "exhibit-preview";
        img.loading = "lazy";
        img.decoding = "async";
        img.width = m.orientation === "portrait" ? 1404 : 1872;
        img.height = m.orientation === "portrait" ? 1872 : 1404;
        img.alt = t.previewAlt(m.name);
        img.src = entry.previewPath;
        aperture.appendChild(img);
      }
      mat.appendChild(aperture);

      const body = document.createElement("div");
      body.className = "exhibit-body";

      const topRow = document.createElement("div");
      topRow.className = "exhibit-top-row";

      const heading = document.createElement("h3");
      heading.className = "exhibit-heading";

      const titleBtn = document.createElement("button");
      titleBtn.type = "button";
      titleBtn.className = "exhibit-title-btn";
      titleBtn.textContent = m.name;
      titleBtn.setAttribute("aria-pressed", String(isSelected));
      titleBtn.addEventListener("click", () => {
        selectApp(m.id, { scrollToStage: true, focusStageTitle: true, scrollTab: true });
      });
      heading.appendChild(titleBtn);

      const status = document.createElement("span");
      status.className = "exhibit-status";
      status.textContent = isSelected ? t.viewingSeal : `v${m.version}`;

      topRow.appendChild(heading);
      topRow.appendChild(status);

      const summary = document.createElement("p");
      summary.className = "exhibit-summary";
      summary.textContent = m.summary;

      const bottomRow = document.createElement("div");
      bottomRow.className = "exhibit-bottom-row";

      const meta = document.createElement("p");
      meta.className = "exhibit-meta";
      const metaItems = [
        m.author,
        m.network.length === 0 ? t.badgeOffline : t.badgeNetwork(m.network),
        m.requires.includes("pillow") ? t.badgePillow : t.badgeZeroDep,
        formatRefresh(m.refreshMinutes, t),
      ];
      meta.textContent = metaItems.join(" · ");
      if (entry.advisories.length > 0) {
        const sep = document.createTextNode(" · ");
        const adv = document.createElement("span");
        adv.className = "exhibit-meta-advisory";
        adv.textContent = t.badgeAdvisory(entry.advisories.length);
        meta.appendChild(sep);
        meta.appendChild(adv);
      }

      bottomRow.appendChild(meta);

      if (cmds.preview) {
        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "copy-btn copy-btn-subtle exhibit-copy-btn";
        copyBtn.setAttribute("aria-label", t.copyPreviewFor(m.name));
        copyBtn.appendChild(createCopyIconWrap());
        const copyLabel = document.createElement("span");
        copyLabel.className = "copy-btn-label";
        copyLabel.textContent = t.copyPreview;
        copyBtn.appendChild(copyLabel);
        copyBtn.addEventListener("click", (event) => {
          event.stopPropagation();
          handleCopy(cmds.preview, copyBtn, "copyPreview");
        });
        bottomRow.appendChild(copyBtn);
      }

      body.appendChild(topRow);
      body.appendChild(summary);
      body.appendChild(bottomRow);

      exhibit.appendChild(mat);
      exhibit.appendChild(body);
      fragment.appendChild(exhibit);

      galleryExhibits.set(m.id, { exhibit, titleBtn, status, version: m.version });
    }

    els.galleryGrid.appendChild(fragment);
  }

  function showStatusBanner(key) {
    state.statusKey = key;
    els.statusBanner.textContent = dict()[key] || "";
    els.statusBanner.hidden = false;
  }

  function setLanguage(lang) {
    if (lang !== "en" && lang !== "zh") return;
    state.lang = lang;
    persistLang(lang);
    resetAllCopyButtons();
    applyStaticTranslations();
    renderScaleState();
    renderStage({ animate: false });
    syncTagRail();
    renderGallery();
  }

  function setCommandTab(tab, focusButton) {
    if (!CMD_TABS.includes(tab)) return;
    state.cmdTab = tab;
    const entry = getSelectedEntry();
    if (entry) {
      renderCommandDeck(entry);
    }
    if (focusButton) {
      getCmdTabButton(tab).focus();
    }
  }

  function handleCmdTabKeydown(event) {
    const idx = CMD_TABS.indexOf(state.cmdTab);
    if (idx < 0) return;
    let nextIdx = null;
    if (event.key === "ArrowRight") {
      nextIdx = (idx + 1) % CMD_TABS.length;
    } else if (event.key === "ArrowLeft") {
      nextIdx = (idx - 1 + CMD_TABS.length) % CMD_TABS.length;
    } else if (event.key === "Home") {
      nextIdx = 0;
    } else if (event.key === "End") {
      nextIdx = CMD_TABS.length - 1;
    }
    if (nextIdx !== null) {
      event.preventDefault();
      setCommandTab(CMD_TABS[nextIdx], true);
    }
  }

  function bindEvents() {
    window.addEventListener("scroll", updateHeaderScrollState, { passive: true });
    updateHeaderScrollState();

    window.addEventListener("hashchange", () => {
      const requestedId = readAppIdFromUrl();
      if (!requestedId) return;
      const match = state.apps.find((item) => item.manifest.id === requestedId);
      if (match && match.manifest.id !== state.selectedId) {
        selectApp(match.manifest.id, {
          scrollToStage: false,
          focusStageTitle: false,
          scrollTab: true,
          updateHash: false,
        });
      }
    });

    els.langEn.addEventListener("click", () => setLanguage("en"));
    els.langZh.addEventListener("click", () => setLanguage("zh"));

    els.stagePrevBtn.addEventListener("click", () => stepStage(-1));
    els.stageNextBtn.addEventListener("click", () => stepStage(1));

    els.scaleFit.addEventListener("click", () => {
      state.scaleMode = "fit";
      renderScaleState();
    });

    els.scaleActual.addEventListener("click", () => {
      state.scaleMode = "actual";
      renderScaleState();
    });

    els.cmdTabPreview.addEventListener("click", () => setCommandTab("preview", false));
    els.cmdTabInstall.addEventListener("click", () => setCommandTab("install", false));
    els.cmdTabSim.addEventListener("click", () => setCommandTab("sim", false));
    els.cmdTablist.addEventListener("keydown", handleCmdTabKeydown);

    els.copyActiveCmd.addEventListener("click", () => {
      const entry = getSelectedEntry();
      const cmds = entry ? buildCommands(entry) : null;
      const text = cmds ? cmds[state.cmdTab] : null;
      if (text) handleCopy(text, els.copyActiveCmd, "copy");
    });

    els.copyShaBtn.addEventListener("click", () => {
      const entry = getSelectedEntry();
      if (entry && entry.shaSafe && SAFE_SHA256_RE.test(entry.zipSha256)) {
        handleCopy(entry.zipSha256, els.copyShaBtn, "copy");
      }
    });

    const staticCopyButtons = document.querySelectorAll("[data-copy-target]");
    for (let i = 0; i < staticCopyButtons.length; i += 1) {
      const btn = staticCopyButtons[i];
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

    els.toggleOffline.addEventListener("change", () => {
      state.offlineOnly = els.toggleOffline.checked;
      renderGallery();
    });

    els.toggleZeroDep.addEventListener("change", () => {
      state.zeroDepOnly = els.toggleZeroDep.checked;
      renderGallery();
    });

    els.resetFiltersBtn.addEventListener("click", () => {
      state.search = "";
      state.activeTag = null;
      state.offlineOnly = false;
      state.zeroDepOnly = false;
      els.searchInput.value = "";
      syncTagRail();
      renderGallery();
      els.searchInput.focus();
    });
  }

  async function init() {
    bindEvents();
    applyStaticTranslations();
    renderScaleState();

    const payload = await loadCatalogPayload();
    if (!payload) {
      els.stageSection.hidden = true;
      els.gallerySection.hidden = true;
      showStatusBanner("catalogMissing");
      return;
    }

    state.apps = payload.apps.map(normalizeEntry).filter(Boolean);
    applyStaticTranslations();

    if (state.apps.length === 0) {
      els.stageSection.hidden = true;
      els.gallerySection.hidden = true;
      showStatusBanner("catalogEmpty");
      return;
    }

    els.gallerySection.hidden = false;
    const requestedId = readAppIdFromUrl();
    const initial =
      (requestedId && state.apps.find((item) => item.manifest.id === requestedId)) ||
      state.apps[0];
    state.selectedId = initial.manifest.id;

    buildStageTabs();
    buildTagRail();
    renderStage({ animate: false });
    renderGallery();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

(() => {
  const $ = (id) => document.getElementById(id);

  const state = {
    fileId: null,
    filename: "",
    meta: null,
    presets: {},
    subtitles: [],
    batchFiles: [],
    system: null,
    camBox: { x: 0.02, y: 0.04, w: 0.25, h: 0.30 },
    gameBox: { x: 0.16, y: 0.0, w: 0.68, h: 1.0 },
    frameMode: "webcam_top",
    editorFrameMode: "webcam_top",
    retTopSource: "crop",
    retShape: "circle",
    activeTab: "editor",
    rubupEnabled: false,
    rubupTime: 2.0,
  };

  // --- Tabs ---
  function switchTab(target) {
    state.activeTab = target;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === target);
    });
    const isBatch = target === "batch";
    const isYoutube = target === "youtube";
    const isRetention = target === "retention";
    const isEditorOrRet = !isBatch && !isYoutube;
    $("tab-editor").classList.toggle("hidden", !isEditorOrRet);
    $("tab-youtube").classList.toggle("hidden", !isYoutube);
    $("tab-batch").classList.toggle("hidden", !isBatch);
    $("editorFrameCard").classList.toggle("hidden", isRetention);
    $("retentionCard").classList.toggle("hidden", !isRetention);

    if (isRetention) {
      if (state.frameMode !== "retention_ball") {
        state.editorFrameMode = state.frameMode;
      }
      state.frameMode = "retention_ball";
      resetRetentionSim();
      startRetentionLoop();
    } else if (target === "editor") {
      if (state.frameMode === "retention_ball") {
        state.frameMode = state.editorFrameMode || "webcam_top";
      }
      stopRetentionLoop();
    } else {
      stopRetentionLoop();
    }
    syncUIState();
    drawPreview();
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // --- Helpers ---
  const fmtTime = (sec) => {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const rem = (s % 60).toFixed(1).padStart(4, "0");
    return `${String(m).padStart(2, "0")}:${rem}`;
  };

  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));

  function readSettings() {
    return {
      frame_mode: state.frameMode,
      webcam_ratio: Number($("webcamRatio").value),
      cam_box: { ...state.camBox },
      game_box: { ...state.gameBox },
      game_zoom: Number($("gameZoom").value),
      blur_enabled: $("blurEnabled").checked,
      blur_strength: Number($("blurStrength").value),
      no_blur_fit: $("noBlurFit").value,
      seam_divider: $("seamDivider").checked,
      sub_enabled: $("subEnabled").checked,
      sub_model: $("subModel").value,
      sub_font: $("subFont").value,
      sub_font_size: Number($("subFontSize").value),
      sub_y_pct: Number($("subY").value),
      sub_censor: $("subCensor").checked,
      sub_highlight_color: $("subColor").value,
      hook_enabled: $("hookEnabled").checked,
      hook_text: $("hookText").value,
      hook_style: $("hookStyle").value,
      hook_font_size: Number($("hookFontSize").value),
      hook_y_pct: Number($("hookY").value),
      silence_remove: $("silenceRemove").checked,
      silence_db: Number($("silenceDb").value),
      silence_min_dur: Number($("silenceMinDur").value),
      fx_progress: false,
      fx_sharpen: false,
      fx_vignette: false,
      fx_grain: false,
      fx_zoom: false,
      trim_start: Number($("trimStart").value),
      trim_end: Number($("trimEnd").value),
      ret_top_ratio: Number($("retTopRatio").value),
      ret_top_source: state.retTopSource,
      ret_shape: state.retShape,
      ret_layers: Number($("retLayers").value),
      ret_line_width: Number($("retLineWidth").value),
      ret_rot_speed: Number($("retRotSpeed").value),
      ret_alt_dir: $("retAltDir").checked,
      ret_gap_deg: Number($("retGapDeg").value),
      ret_ball_speed: Number($("retBallSpeed").value),
      ret_gravity: Number($("retGravity").value),
      ret_ball_size: Number($("retBallSize").value),
      ret_trail: $("retTrail").checked,
      ret_glow: $("retGlow").checked,
      ret_rainbow: $("retRainbow").checked,
      ret_reverse_on_break: $("retReverseOnBreak").checked,
      ret_layer_color: $("retLayerColor").value,
      ret_ball_color: $("retBallColor").value,
      rubup_enabled: state.rubupEnabled,
      rubup_time: state.rubupTime,
    };
  }

  function applySettings(s) {
    if (!s) return;
    state.frameMode = s.frame_mode || "webcam_top";
    if (state.frameMode === "retention_ball" && state.activeTab !== "retention") {
      switchTab("retention");
    } else if (state.frameMode !== "retention_ball" && state.activeTab === "retention") {
      state.editorFrameMode = state.frameMode;
      switchTab("editor");
    }

    document.querySelectorAll("#frameModeGroup .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mode === state.frameMode);
    });

    if (s.cam_box) state.camBox = { ...s.camBox };
    if (s.game_box) state.gameBox = { ...s.gameBox };

    $("webcamRatio").value = s.webcam_ratio ?? 30;
    $("gameZoom").value = s.game_zoom ?? 100;
    $("blurEnabled").checked = s.blur_enabled ?? true;
    $("blurStrength").value = s.blur_strength ?? 55;
    $("noBlurFit").value = s.no_blur_fit ?? "crop";
    $("seamDivider").checked = Boolean(s.seam_divider);

    $("subEnabled").checked = s.sub_enabled ?? true;
    if (s.sub_model) $("subModel").value = s.sub_model;
    if (s.sub_font) $("subFont").value = s.sub_font;
    $("subFontSize").value = s.sub_font_size ?? 62;
    $("subY").value = s.sub_y_pct ?? 31;
    $("subCensor").checked = s.sub_censor ?? true;
    setPickerColor("subColor", s.sub_highlight_color || "#FFE600");

    $("hookEnabled").checked = Boolean(s.hook_enabled);
    $("hookText").value = s.hook_text || "";
    $("hookStyle").value = s.hook_style || "white_box";
    $("hookFontSize").value = s.hook_font_size ?? 44;
    $("hookY").value = s.hook_y_pct ?? 12;

    $("silenceRemove").checked = Boolean(s.silence_remove);
    $("silenceDb").value = s.silence_db ?? -35;
    $("silenceMinDur").value = s.silence_min_dur ?? 0.7;

    if ($("fxProgress")) $("fxProgress").checked = false;
    if ($("fxSharpen")) $("fxSharpen").checked = false;
    if ($("fxVignette")) $("fxVignette").checked = false;
    if ($("fxGrain")) $("fxGrain").checked = false;
    if ($("fxZoom")) $("fxZoom").checked = false;

    $("retTopRatio").value = s.ret_top_ratio ?? 35;
    state.retTopSource = s.ret_top_source || "crop";
    document.querySelectorAll("#retTopSourceGroup .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.retsrc === state.retTopSource);
    });
    state.retShape = s.ret_shape || "circle";
    document.querySelectorAll("#retShapeGroup .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.shape === state.retShape);
    });
    $("retLayers").value = s.ret_layers ?? 12;
    $("retLineWidth").value = s.ret_line_width ?? 6;
    $("retRotSpeed").value = s.ret_rot_speed ?? 1.4;
    $("retAltDir").checked = Boolean(s.ret_alt_dir);
    $("retGapDeg").value = s.ret_gap_deg ?? 52;
    $("retBallSpeed").value = s.ret_ball_speed ?? 1.3;
    $("retGravity").value = s.ret_gravity ?? 0.85;
    $("retBallSize").value = s.ret_ball_size ?? 16;
    $("retTrail").checked = s.ret_trail ?? true;
    $("retGlow").checked = s.ret_glow ?? true;
    $("retRainbow").checked = Boolean(s.ret_rainbow);
    $("retReverseOnBreak").checked = Boolean(s.ret_reverse_on_break);
    setPickerColor("retLayerColor", s.ret_layer_color || "#FF3B1F");
    setPickerColor("retBallColor", s.ret_ball_color || "#FFFFFF");

    syncAllCustomSelects();
    syncUIState();
    syncOverlayBoxes();
    resetRetentionSim();
    drawPreview();
  }

  function syncUIState() {
    const rInt = (id) => Math.round(Number($(id).value));
    $("webcamRatioVal").textContent = `${rInt("webcamRatio")}%`;
    $("gameZoomVal").textContent = `${rInt("gameZoom")}%`;
    $("blurStrengthVal").textContent = `${rInt("blurStrength")}%`;
    $("hookSizeVal").textContent = rInt("hookFontSize");
    $("hookYVal").textContent = `${rInt("hookY")}%`;
    $("subSizeVal").textContent = rInt("subFontSize");
    $("subYVal").textContent = `${rInt("subY")}%`;

    const rTop = Number($("retTopRatio").value);
    $("retRatioVal").textContent = `${rTop}% / ${100 - rTop}%`;
    $("retLayersVal").textContent = $("retLayers").value;
    $("retLineWVal").textContent = $("retLineWidth").value;
    $("retRotVal").textContent = Number($("retRotSpeed").value).toFixed(1);
    $("retGapVal").textContent = `${$("retGapDeg").value}°`;
    $("retBallSpdVal").textContent = `${Number($("retBallSpeed").value).toFixed(1)}x`;
    $("retBallSizeVal").textContent = $("retBallSize").value;
    $("retGravVal").textContent = Number($("retGravity").value).toFixed(2);

    const isWebcamTop = state.frameMode === "webcam_top";
    const isRetention = state.frameMode === "retention_ball";
    const isFull = state.frameMode === "full_frame";
    $("webcamRatioWrap").classList.toggle("open", isWebcamTop);
    $("camBoxEl").classList.toggle("hidden", !(isWebcamTop || (isRetention && state.retTopSource === "crop")));
    $("gameBoxEl").classList.toggle("hidden", isFull || isRetention);

    const blurOn = $("blurEnabled").checked;
    $("blurStrengthWrap").classList.toggle("open", blurOn);
    $("noBlurFitWrap").classList.toggle("open", !blurOn && !isFull);

    $("hookOpts").classList.toggle("open", $("hookEnabled").checked);
    $("silenceOpts").classList.toggle("open", $("silenceRemove").checked);

    const ts = Number($("trimStart").value) || 0;
    const te = Number($("trimEnd").value) || 0;
    $("clipLenLabel").textContent = `${Math.max(0, te - ts).toFixed(1)} с`;

    $("camXNum").value = (state.camBox.x * 100).toFixed(1);
    $("camYNum").value = (state.camBox.y * 100).toFixed(1);
    $("camWNum").value = (state.camBox.w * 100).toFixed(1);
    $("camHNum").value = (state.camBox.h * 100).toFixed(1);

    document.querySelectorAll('input[type="range"]').forEach((r) => {
      const min = Number(r.min) || 0;
      const max = Number(r.max) || 100;
      const val = Number(r.value) || 0;
      const pct = max > min ? ((val - min) / (max - min)) * 100 : 0;
      r.style.setProperty("--pct", `${pct}%`);
    });
  }

  // --- Custom Animated Dropdowns & Color Picker ---
  const customSelectInstances = [];
  let activeMenuCloser = null;

  function closeAllFloatingMenus() {
    if (activeMenuCloser) {
      activeMenuCloser();
      activeMenuCloser = null;
    }
  }

  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest(".cselect") && !e.target.closest(".cselect-menu") && !e.target.closest(".cpicker") && !e.target.closest(".cpicker-popover")) {
      closeAllFloatingMenus();
    }
  });
  window.addEventListener("resize", closeAllFloatingMenus);

  function syncAllCustomSelects() {
    customSelectInstances.forEach((inst) => inst.sync());
  }

  function enhanceSelect(selectEl) {
    if (!selectEl || selectEl.dataset.enhanced) return;
    selectEl.dataset.enhanced = "1";

    const wrap = document.createElement("div");
    wrap.className = "cselect";
    selectEl.parentNode.insertBefore(wrap, selectEl);
    wrap.appendChild(selectEl);
    selectEl.classList.add("cselect-native");

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "cselect-trigger";
    trigger.innerHTML = `<span class="cselect-label"></span><svg class="cselect-arrow" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="6 9 12 15 18 9"/></svg>`;
    wrap.appendChild(trigger);

    const menu = document.createElement("div");
    menu.className = "cselect-menu";
    document.body.appendChild(menu);

    const labelSpan = trigger.querySelector(".cselect-label");

    const sync = () => {
      const opts = Array.from(selectEl.options);
      const selectedOpt = opts.find((o) => o.value === selectEl.value) || opts[0];
      labelSpan.textContent = selectedOpt ? selectedOpt.textContent : "—";
      menu.innerHTML = "";
      opts.forEach((o) => {
        const item = document.createElement("div");
        item.className = `cselect-option ${o.value === selectEl.value ? "selected" : ""}`;
        item.innerHTML = `<span>${o.textContent}</span><svg class="cselect-check" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8"><polyline points="20 6 9 17 4 12"/></svg>`;
        item.addEventListener("click", () => {
          selectEl.value = o.value;
          selectEl.dispatchEvent(new Event("change", { bubbles: true }));
          sync();
          close();
        });
        menu.appendChild(item);
      });
    };

    const close = () => {
      wrap.classList.remove("open");
      menu.classList.remove("open");
      if (activeMenuCloser === close) activeMenuCloser = null;
    };

    const open = () => {
      closeAllFloatingMenus();
      sync();
      const rect = trigger.getBoundingClientRect();
      menu.style.width = `${Math.max(rect.width, 160)}px`;
      const spaceBelow = window.innerHeight - rect.bottom;
      if (spaceBelow < 180 && rect.top > 200) {
        menu.style.top = "auto";
        menu.style.bottom = `${window.innerHeight - rect.top + 6}px`;
        menu.style.transformOrigin = "bottom center";
      } else {
        menu.style.bottom = "auto";
        menu.style.top = `${rect.bottom + 6}px`;
        menu.style.transformOrigin = "top center";
      }
      menu.style.left = `${clamp(rect.left, 8, window.innerWidth - Math.max(rect.width, 160) - 8)}px`;
      wrap.classList.add("open");
      requestAnimationFrame(() => menu.classList.add("open"));
      activeMenuCloser = close;
    };

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      if (wrap.classList.contains("open")) close();
      else open();
    });

    selectEl.addEventListener("change", sync);
    const mo = new MutationObserver(sync);
    mo.observe(selectEl, { childList: true });

    const inst = { sync };
    customSelectInstances.push(inst);
    sync();
  }

  function hsvToHex(h, s, v) {
    const c = v * s;
    const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    const m = v - c;
    let r = 0, g = 0, b = 0;
    if (h < 60) [r, g, b] = [c, x, 0];
    else if (h < 120) [r, g, b] = [x, c, 0];
    else if (h < 180) [r, g, b] = [0, c, x];
    else if (h < 240) [r, g, b] = [0, x, c];
    else if (h < 300) [r, g, b] = [x, 0, c];
    else [r, g, b] = [c, 0, x];
    const toHex = (n) => Math.round((n + m) * 255).toString(16).padStart(2, "0").toUpperCase();
    return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
  }

  function hexToHsv(hex) {
    const clean = hex.replace("#", "");
    if (clean.length !== 6) return { h: 54, s: 1, v: 1 };
    const r = parseInt(clean.slice(0, 2), 16) / 255;
    const g = parseInt(clean.slice(2, 4), 16) / 255;
    const b = parseInt(clean.slice(4, 6), 16) / 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b);
    const d = max - min;
    let h = 0;
    if (d !== 0) {
      if (max === r) h = 60 * (((g - b) / d) % 6);
      else if (max === g) h = 60 * ((b - r) / d + 2);
      else h = 60 * ((r - g) / d + 4);
    }
    if (h < 0) h += 360;
    return { h, s: max === 0 ? 0 : d / max, v: max };
  }

  const colorPickers = {};

  function setPickerColor(prefix, hex) {
    const clean = /^#[0-9A-Fa-f]{6}$/.test(hex) ? hex.toUpperCase() : "#FFFFFF";
    $(prefix).value = clean;
    $(`${prefix}Swatch`).style.background = clean;
    $(`${prefix}Swatch`).style.boxShadow = `0 0 10px ${clean}55`;
    $(`${prefix}Hex`).textContent = clean;
    const p = colorPickers[prefix];
    if (p) {
      p.hsv = hexToHsv(clean);
      p.syncUI();
    }
    drawPreview();
  }

  function initCustomColorPicker(prefix, defaultHex, presets) {
    const picker = $(`${prefix}Picker`);
    const btn = $(`${prefix}Btn`);
    const pop = document.createElement("div");
    pop.className = "cpicker-popover";
    const dotsHtml = presets.map((c) => `<button type="button" class="cpicker-dot" data-c="${c}" style="background:${c}"></button>`).join("");
    pop.innerHTML = `
      <div class="cpicker-sv">
        <div class="cpicker-sv-white"></div>
        <div class="cpicker-sv-black"></div>
        <div class="cpicker-cursor"></div>
      </div>
      <input class="cpicker-hue" type="range" min="0" max="359" value="54" />
      <div class="cpicker-presets">${dotsHtml}</div>
      <input class="cpicker-hexinput" type="text" maxlength="7" value="${defaultHex}" />
    `;
    document.body.appendChild(pop);

    const sv = pop.querySelector(".cpicker-sv");
    const cursor = pop.querySelector(".cpicker-cursor");
    const hue = pop.querySelector(".cpicker-hue");
    const hexIn = pop.querySelector(".cpicker-hexinput");

    const pObj = {
      hsv: hexToHsv(defaultHex),
      syncUI: () => {
        sv.style.background = `hsl(${pObj.hsv.h}, 100%, 50%)`;
        hue.value = Math.round(pObj.hsv.h);
        cursor.style.left = `${pObj.hsv.s * 100}%`;
        cursor.style.top = `${(1 - pObj.hsv.v) * 100}%`;
        hexIn.value = $(prefix).value;
      },
    };
    colorPickers[prefix] = pObj;

    const pickSV = (e) => {
      const r = sv.getBoundingClientRect();
      pObj.hsv.s = clamp((e.clientX - r.left) / r.width, 0, 1);
      pObj.hsv.v = clamp(1 - (e.clientY - r.top) / r.height, 0, 1);
      setPickerColor(prefix, hsvToHex(pObj.hsv.h, pObj.hsv.s, pObj.hsv.v));
    };

    sv.addEventListener("mousedown", (e) => {
      e.preventDefault();
      pickSV(e);
      const mv = (ev) => pickSV(ev);
      const up = () => {
        window.removeEventListener("mousemove", mv);
        window.removeEventListener("mouseup", up);
      };
      window.addEventListener("mousemove", mv);
      window.addEventListener("mouseup", up);
    });

    hue.addEventListener("input", () => {
      pObj.hsv.h = Number(hue.value);
      setPickerColor(prefix, hsvToHex(pObj.hsv.h, pObj.hsv.s, pObj.hsv.v));
    });

    pop.querySelectorAll(".cpicker-dot").forEach((dot) => {
      dot.addEventListener("click", () => setPickerColor(prefix, dot.dataset.c));
    });

    hexIn.addEventListener("change", () => setPickerColor(prefix, hexIn.value.trim()));

    const close = () => {
      picker.classList.remove("open");
      pop.classList.remove("open");
      if (activeMenuCloser === close) activeMenuCloser = null;
    };

    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (picker.classList.contains("open")) {
        close();
        return;
      }
      closeAllFloatingMenus();
      pObj.syncUI();
      const rect = btn.getBoundingClientRect();
      pop.style.left = `${clamp(rect.left, 8, window.innerWidth - 246)}px`;
      if (window.innerHeight - rect.bottom < 250 && rect.top > 260) {
        pop.style.top = "auto";
        pop.style.bottom = `${window.innerHeight - rect.top + 6}px`;
        pop.style.transformOrigin = "bottom left";
      } else {
        pop.style.bottom = "auto";
        pop.style.top = `${rect.bottom + 6}px`;
        pop.style.transformOrigin = "top left";
      }
      picker.classList.add("open");
      requestAnimationFrame(() => pop.classList.add("open"));
      activeMenuCloser = close;
    });

    setPickerColor(prefix, defaultHex);
  }

  // --- Load System & Presets ---
  async function init() {
    document.querySelectorAll("select").forEach(enhanceSelect);
    initCustomColorPicker("subColor", "#FFE600", ["#FFE600", "#22FF88", "#FF4458", "#38BDF8", "#C084FC", "#FFFFFF"]);
    initCustomColorPicker("retLayerColor", "#FF3B1F", ["#FF3B1F", "#38BDF8", "#22FF88", "#A855F7", "#FFE600", "#FF4458"]);
    initCustomColorPicker("retBallColor", "#FFFFFF", ["#FFFFFF", "#FFE600", "#38BDF8", "#22FF88", "#FF4458", "#F472B6"]);

    try {
      const sysRes = await fetch("/api/system");
      const sys = await sysRes.json();
      state.system = sys;
      $("outputDirInput").value = sys.output_dir || "";
      $("subModel").value = sys.recommended_whisper || "base";
      $("batchModelSelect").value = sys.recommended_whisper || "base";
      syncAllCustomSelects();
      if ($("hwBadge")) $("hwBadge").textContent = `Энкодер: ${sys.selected_encoder}`;
    } catch {
      if ($("hwBadge")) $("hwBadge").textContent = "Сервер запущен";
    }

    syncUIState();
    renderAETimeline();
    pollQueue();
    setInterval(pollQueue, 1200);
    drawPreview();
  }

  // --- Segmented Frame Mode ---
  document.querySelectorAll("#frameModeGroup .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.frameMode = btn.dataset.mode;
      document.querySelectorAll("#frameModeGroup .seg-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      syncUIState();
      drawPreview();
    });
  });

  // Bind all settings controls to live preview update
  [
    "webcamRatio", "gameZoom", "blurEnabled", "blurStrength", "noBlurFit",
    "seamDivider", "hookEnabled", "hookText", "hookStyle", "hookFontSize",
    "hookY", "subEnabled", "subFont", "subFontSize", "subY", "subColor", "subCensor",
    "silenceRemove", "trimStart", "trimEnd",
    "retTopRatio", "retLayers", "retLineWidth", "retRotSpeed", "retGapDeg",
    "retBallSpeed", "retBallSize", "retGravity", "retAltDir", "retRainbow",
    "retTrail", "retGlow", "retReverseOnBreak",
  ].forEach((id) => {
    $(id).addEventListener("input", () => {
      if (id === "retLayers" || id === "retBallSize" || id === "retTopRatio") resetRetentionSim();
      syncUIState();
      if (id === "trimStart" || id === "trimEnd") renderAETimeline();
      drawPreview();
    });
    $(id).addEventListener("change", () => {
      if (id === "retLayers" || id === "retBallSize" || id === "retTopRatio") resetRetentionSim();
      syncUIState();
      if (id === "trimStart" || id === "trimEnd") renderAETimeline();
      drawPreview();
    });
  });

  // Retention controls & quick presets
  document.querySelectorAll("#retTopSourceGroup .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.retTopSource = btn.dataset.retsrc;
      document.querySelectorAll("#retTopSourceGroup .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      syncUIState();
      drawPreview();
    });
  });

  document.querySelectorAll("#retShapeGroup .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.retShape = btn.dataset.shape;
      document.querySelectorAll("#retShapeGroup .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      resetRetentionSim();
      drawPreview();
    });
  });

  const RET_QUICK_PRESETS = {
    fire_rings: {
      ret_shape: "circle", ret_layers: 15, ret_line_width: 5, ret_rot_speed: 1.5,
      ret_alt_dir: false, ret_gap_deg: 46, ret_ball_speed: 1.4, ret_gravity: 0.9,
      ret_ball_size: 14, ret_trail: true, ret_glow: true, ret_rainbow: false,
      ret_layer_color: "#FF3B1F", ret_ball_color: "#FFFFFF",
    },
    neon_cube: {
      ret_shape: "square", ret_layers: 11, ret_line_width: 6, ret_rot_speed: 1.2,
      ret_alt_dir: true, ret_gap_deg: 54, ret_ball_speed: 1.3, ret_gravity: 0.75,
      ret_ball_size: 16, ret_trail: true, ret_glow: true, ret_rainbow: false,
      ret_layer_color: "#38BDF8", ret_ball_color: "#FFE600",
    },
    rainbow_hex: {
      ret_shape: "hexagon", ret_layers: 12, ret_line_width: 6, ret_rot_speed: 1.6,
      ret_alt_dir: true, ret_gap_deg: 52, ret_ball_speed: 1.4, ret_gravity: 0.85,
      ret_ball_size: 15, ret_trail: true, ret_glow: true, ret_rainbow: true,
      ret_layer_color: "#22FF88", ret_ball_color: "#FFFFFF",
    },
    cyber_tri: {
      ret_shape: "triangle", ret_layers: 10, ret_line_width: 6, ret_rot_speed: -1.4,
      ret_alt_dir: false, ret_gap_deg: 56, ret_ball_speed: 1.2, ret_gravity: 0.7,
      ret_ball_size: 15, ret_trail: true, ret_glow: true, ret_rainbow: false,
      ret_layer_color: "#C084FC", ret_ball_color: "#22FF88",
    },
  };

  document.querySelectorAll("#retQuickPresets [data-ret-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = RET_QUICK_PRESETS[btn.dataset.retPreset];
      if (!p) return;
      applySettings({ ...readSettings(), ...p, frame_mode: "retention_ball" });
    });
  });

  ["camXNum", "camYNum", "camWNum", "camHNum"].forEach((id) => {
    $(id).addEventListener("input", () => {
      state.camBox.x = clamp((Number($("camXNum").value) || 0) / 100, 0, 0.95);
      state.camBox.y = clamp((Number($("camYNum").value) || 0) / 100, 0, 0.95);
      state.camBox.w = clamp((Number($("camWNum").value) || 10) / 100, 0.05, 1 - state.camBox.x);
      state.camBox.h = clamp((Number($("camHNum").value) || 10) / 100, 0.05, 1 - state.camBox.y);
      syncOverlayBoxes();
      drawPreview();
    });
  });

  // --- Video Upload & Global / Stage Drag-and-Drop ---
  const dropZone = $("dropZone");
  const stageWrap = $("stageWrap");
  const stageDropHint = $("stageDropHint");
  const fileInput = $("fileInput");

  dropZone.addEventListener("click", () => fileInput.click());
  stageDropHint.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) handleSingleUpload(fileInput.files[0]);
  });

  let dragCounter = 0;
  const setDragActive = (active) => {
    dropZone.classList.toggle("dragover", active);
    stageWrap.classList.toggle("dragover", active);
    if (state.activeTab === "batch") $("batchDropZone").classList.toggle("dragover", active);
  };

  document.addEventListener("dragenter", (e) => {
    e.preventDefault();
    dragCounter += 1;
    setDragActive(true);
  });
  document.addEventListener("dragover", (e) => {
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
  });
  document.addEventListener("dragleave", (e) => {
    e.preventDefault();
    dragCounter = Math.max(0, dragCounter - 1);
    if (dragCounter === 0) setDragActive(false);
  });
  document.addEventListener("drop", (e) => {
    e.preventDefault();
    dragCounter = 0;
    setDragActive(false);
    const files = e.dataTransfer && e.dataTransfer.files;
    if (!files || !files.length) return;
    if (state.activeTab === "batch") {
      addBatchFiles(files);
    } else {
      handleSingleUpload(files[0]);
    }
  });

  async function handleSingleUpload(file) {
    $("fileNameLabel").textContent = `Загрузка ${file.name}...`;
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("/api/upload", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      $("fileNameLabel").textContent = err.detail || "Ошибка загрузки";
      return;
    }
    const data = await res.json();
    state.fileId = data.file_id;
    state.filename = data.filename;
    state.meta = data.meta;
    state.subtitles = [];
    $("subsEditor").innerHTML = "";
    $("peaksList").innerHTML = "";
    $("peaksList").classList.add("hidden");

    $("fileNameLabel").textContent = data.filename;
    $("fileDurationBadge").textContent = `${data.meta.width}x${data.meta.height} · ${fmtTime(data.meta.duration)}`;

    $("trimStart").value = 0;
    $("trimEnd").value = Math.min(data.meta.duration, 60).toFixed(1);
    syncUIState();

    const vid = $("sourceVideo");
    vid.src = data.video_url;
    vid.onloadeddata = () => {
      vid.currentTime = Math.min(2.0, data.meta.duration * 0.15);
      $("stageDropHint").classList.add("hidden");
      $("overlayLayer").classList.remove("hidden");
      syncOverlayBoxes();
      renderAETimeline();
      drawPreview();
    };

  function enableEditorControls(hasAudio) {
    $("btnPlayPause").disabled = false;
    $("btnTimelinePlay").disabled = false;
    $("btnJumpStart").disabled = false;
    $("btnJumpEnd").disabled = false;
    $("btnSetIn").disabled = false;
    $("btnSetOut").disabled = false;
    $("btnAddRubup").disabled = false;
    $("btnDetectWebcam").disabled = false;
    $("btnFindPeaks").disabled = !hasAudio;
    $("btnTranscribe").disabled = !hasAudio;
    $("btnRender").disabled = false;
    $("detectMsg").textContent = hasAudio
      ? "Перетащите рамки или нажмите «Найти вебку (YuNet)»"
      : "Видео без звука (автосубтитры недоступны)";
  }

    enableEditorControls(data.meta.has_audio);

    loadTimelineAssets(data.file_id, data.meta.duration);
  }

  // --- After Effects Multi-Track Timeline & Video Player ---
  const video = $("sourceVideo");
  let rafId = null;

  async function loadTimelineAssets(fileId, duration) {
    $("aeFilmstrip").innerHTML = "";
    $("aeWaveform").innerHTML = "";
    buildRulerTicks(duration);
    try {
      const res = await fetch(`/api/timeline-data/${fileId}`);
      if (!res.ok) return;
      const data = await res.json();
      const strip = $("aeFilmstrip");
      strip.innerHTML = "";
      (data.thumbs || []).forEach((src) => {
        const img = document.createElement("img");
        img.src = src;
        img.draggable = false;
        strip.appendChild(img);
      });
      const wave = $("aeWaveform");
      wave.innerHTML = "";
      (data.waveform || []).forEach((v) => {
        const bar = document.createElement("div");
        bar.className = "ae-wave-bar";
        bar.style.height = `${Math.max(10, Math.round(v * 100))}%`;
        wave.appendChild(bar);
      });
    } catch {
      // Non-fatal if filmstrip failed
    }
  }

  function buildRulerTicks(duration) {
    const ruler = $("aeRuler");
    ruler.innerHTML = "";
    const dur = Math.max(1, Number(duration) || 0);
    const step = dur <= 15 ? 2 : (dur <= 45 ? 5 : (dur <= 120 ? 10 : 30));
    for (let t = 0; t <= dur; t += step) {
      const tick = document.createElement("div");
      tick.className = "ae-tick";
      tick.style.left = `${(t / dur) * 100}%`;
      tick.textContent = fmtTime(t).slice(0, 5);
      ruler.appendChild(tick);
    }
  }

  function updatePlayheadUI() {
    const dur = Math.max(0.1, Number(state.meta?.duration || video.duration || 1));
    const cur = clamp(video.currentTime || 0, 0, dur);
    $("aePlayhead").style.left = `${(cur / dur) * 100}%`;
    $("timeReadout").textContent = `${fmtTime(cur)} / ${fmtTime(dur)}`;
    highlightActiveSubBlock(cur);
  }

  function highlightActiveSubBlock(curTime) {
    const ts = Number($("trimStart").value) || 0;
    const rel = curTime - ts;
    document.querySelectorAll(".ae-sub-block").forEach((el) => {
      const s = Number(el.dataset.s);
      const e = Number(el.dataset.e);
      el.classList.toggle("active", rel >= s && rel <= e);
    });
  }

  function renderAETimeline() {
    const dur = Math.max(0.1, Number(state.meta?.duration || 60));
    const ts = clamp(Number($("trimStart").value) || 0, 0, dur);
    const te = clamp(Number($("trimEnd").value) || dur, ts + 0.1, dur);

    const hasMedia = Boolean(state.meta);
    $("aeTrimRange").classList.toggle("hidden", !hasMedia);
    const leftPct = (ts / dur) * 100;
    const rightPct = (te / dur) * 100;
    const widthPct = Math.max(1, rightPct - leftPct);

    $("aeTrimRange").style.left = `${leftPct}%`;
    $("aeTrimRange").style.width = `${widthPct}%`;
    $("aeDimLeft").style.width = `${leftPct}%`;
    $("aeDimRight").style.width = `${Math.max(0, 100 - rightPct)}%`;
    $("aeTrimBadge").textContent = `Обрезка: ${fmtTime(ts)} → ${fmtTime(te)}`;

    const showRubup = hasMedia && state.rubupEnabled;
    $("aeRubupMarker").classList.toggle("hidden", !showRubup);
    $("aeRubupBadge").classList.toggle("hidden", !showRubup);
    if (showRubup) {
      const absRubup = clamp(ts + state.rubupTime, ts, te);
      $("aeRubupMarker").style.left = `${(absRubup / dur) * 100}%`;
      $("aeRubupBadge").textContent = `RubUP @ ${fmtTime(state.rubupTime)} ✕`;
    }

    // Track 2: Subtitles layer blocks
    const lane = $("aeSubsLane");
    lane.querySelectorAll(".ae-sub-block").forEach((el) => el.remove());
    $("aeSubsEmpty").classList.toggle("hidden", state.subtitles.length > 0);

    state.subtitles.forEach((ch, idx) => {
      const absStart = clamp(ts + ch.start, 0, dur);
      const absEnd = clamp(ts + ch.end, absStart + 0.12, dur);
      const blk = document.createElement("div");
      blk.className = "ae-sub-block";
      blk.style.left = `${(absStart / dur) * 100}%`;
      blk.style.width = `${Math.max(1.2, ((absEnd - absStart) / dur) * 100)}%`;
      blk.textContent = ch.text;
      blk.title = `${ch.text} (${ch.start.toFixed(1)}s — ${ch.end.toFixed(1)}s)`;
      blk.dataset.s = ch.start;
      blk.dataset.e = ch.end;

      blk.addEventListener("mousedown", (e) => {
        e.stopPropagation();
        const rect = lane.getBoundingClientRect();
        const startX = e.clientX;
        const origS = ch.start;
        const origE = ch.end;
        const span = origE - origS;
        const clipLen = Math.max(0.5, te - ts);
        let moved = false;

        const mv = (ev) => {
          const dt = ((ev.clientX - startX) / rect.width) * dur;
          if (Math.abs(dt) > 0.05) moved = true;
          const ns = clamp(origS + dt, 0, Math.max(0, clipLen - span));
          const ne = ns + span;
          const delta = ns - ch.start;
          ch.start = Number(ns.toFixed(3));
          ch.end = Number(ne.toFixed(3));
          if (Array.isArray(ch.words)) {
            ch.words.forEach((w) => {
              w.start = Number((w.start + delta).toFixed(3));
              w.end = Number((w.end + delta).toFixed(3));
            });
          }
          blk.style.left = `${((ts + ch.start) / dur) * 100}%`;
          blk.dataset.s = ch.start;
          blk.dataset.e = ch.end;
          drawPreview();
        };
        const up = () => {
          window.removeEventListener("mousemove", mv);
          window.removeEventListener("mouseup", up);
          if (!moved && state.meta) {
            video.currentTime = clamp(ts + ch.start + 0.05, 0, dur);
          } else {
            renderSubtitlesEditor();
          }
        };
        window.addEventListener("mousemove", mv);
        window.addEventListener("mouseup", up);
      });

      lane.appendChild(blk);
    });

    updatePlayheadUI();
  }

  function togglePlay() {
    if (!state.fileId) return;
    if (video.paused) {
      video.play();
      $("btnPlayPause").textContent = "⏸ Пауза";
      $("btnTimelinePlay").innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14"/><rect x="14" y="5" width="4" height="14"/></svg>`;
      rafId = requestAnimationFrame(tickVideo);
    } else {
      video.pause();
      $("btnPlayPause").textContent = "▶ Плей / Пауза";
      $("btnTimelinePlay").innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>`;
      if (rafId) cancelAnimationFrame(rafId);
    }
  }

  function tickVideo() {
    if (!video.paused && !video.ended) {
      updatePlayheadUI();
      drawPreview();
      rafId = requestAnimationFrame(tickVideo);
    }
  }

  $("btnPlayPause").addEventListener("click", togglePlay);
  $("btnTimelinePlay").addEventListener("click", togglePlay);

  $("btnJumpStart").addEventListener("click", () => {
    if (state.meta) video.currentTime = Number($("trimStart").value) || 0;
  });
  $("btnJumpEnd").addEventListener("click", () => {
    if (state.meta) video.currentTime = Number($("trimEnd").value) || state.meta.duration;
  });
  $("btnSetIn").addEventListener("click", () => {
    if (!state.meta) return;
    const te = Number($("trimEnd").value) || state.meta.duration;
    $("trimStart").value = clamp(video.currentTime, 0, Math.max(0, te - 0.5)).toFixed(1);
    syncUIState();
    renderAETimeline();
  });
  $("btnSetOut").addEventListener("click", () => {
    if (!state.meta) return;
    const ts = Number($("trimStart").value) || 0;
    $("trimEnd").value = clamp(video.currentTime, Math.min(state.meta.duration, ts + 0.5), state.meta.duration).toFixed(1);
    syncUIState();
    renderAETimeline();
  });

  $("btnAddRubup").addEventListener("click", () => {
    if (!state.meta) return;
    const ts = Number($("trimStart").value) || 0;
    const te = Number($("trimEnd").value) || state.meta.duration;
    const clipLen = Math.max(0.5, te - ts);
    state.rubupEnabled = true;
    state.rubupTime = Number(clamp(video.currentTime - ts, 0.2, Math.max(0.2, clipLen - 0.2)).toFixed(2));
    renderAETimeline();
  });

  $("aeRubupBadge").addEventListener("click", () => {
    state.rubupEnabled = false;
    renderAETimeline();
  });

  // Keyboard shortcuts (Space, I, O)
  document.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (!state.meta) return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePlay();
    } else if (e.key === "i" || e.key === "I" || e.key === "ш" || e.key === "Ш") {
      $("btnSetIn").click();
    } else if (e.key === "o" || e.key === "O" || e.key === "щ" || e.key === "Щ") {
      $("btnSetOut").click();
    }
  });

  video.addEventListener("seeked", () => {
    updatePlayheadUI();
    drawPreview();
  });

  // Timeline Trim Range Drag (Left handle, Right handle, Move range)
  function attachTrimDrag(el, mode) {
    el.addEventListener("mousedown", (e) => {
      if (!state.meta) return;
      e.stopPropagation();
      e.preventDefault();
      const dur = state.meta.duration;
      const rect = $("aeLanes").getBoundingClientRect();
      const startX = e.clientX;
      const initS = Number($("trimStart").value) || 0;
      const initE = Number($("trimEnd").value) || dur;
      const span = initE - initS;

      const mv = (ev) => {
        const dt = ((ev.clientX - startX) / rect.width) * dur;
        let ns = initS, ne = initE;
        if (mode === "left") {
          ns = clamp(initS + dt, 0, initE - 0.5);
          video.currentTime = ns;
        } else if (mode === "right") {
          ne = clamp(initE + dt, initS + 0.5, dur);
          video.currentTime = ne;
        } else {
          ns = clamp(initS + dt, 0, Math.max(0, dur - span));
          ne = ns + span;
        }
        $("trimStart").value = ns.toFixed(1);
        $("trimEnd").value = ne.toFixed(1);
        syncUIState();
        renderAETimeline();
      };
      const up = () => {
        window.removeEventListener("mousemove", mv);
        window.removeEventListener("mouseup", up);
      };
      window.addEventListener("mousemove", mv);
      window.addEventListener("mouseup", up);
    });
  }
  attachTrimDrag($("aeTrimLeft"), "left");
  attachTrimDrag($("aeTrimRight"), "right");
  attachTrimDrag($("aeTrimRange"), "move");

  // Playhead Scrubbing on Ruler / Video Lane
  const scrubHandler = (e) => {
    if (!state.meta) return;
    if (e.target.closest(".ae-trim-range") || e.target.closest(".ae-sub-block")) return;
    const rect = $("aeLanes").getBoundingClientRect();
    const dur = state.meta.duration;
    const seek = (ev) => {
      const pct = clamp((ev.clientX - rect.left) / rect.width, 0, 1);
      video.currentTime = pct * dur;
      updatePlayheadUI();
    };
    seek(e);
    const mv = (ev) => seek(ev);
    const up = () => {
      window.removeEventListener("mousemove", mv);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", mv);
    window.addEventListener("mouseup", up);
  };
  $("aeRuler").addEventListener("mousedown", scrubHandler);
  $("aeVideoLane").addEventListener("mousedown", scrubHandler);
  $("aeSubsLane").addEventListener("mousedown", scrubHandler);

  // --- Interactive Draggable & Resizable Boxes ---
  function syncOverlayBoxes() {
    const place = (el, box) => {
      el.style.left = `${box.x * 100}%`;
      el.style.top = `${box.y * 100}%`;
      el.style.width = `${box.w * 100}%`;
      el.style.height = `${box.h * 100}%`;
    };
    place($("camBoxEl"), state.camBox);
    place($("gameBoxEl"), state.gameBox);
  }

  function makeBoxInteractive(el, boxKey) {
    let dragMode = null; // "move" or handle dir ("nw","ne","sw","se")
    let startX = 0;
    let startY = 0;
    let initBox = null;

    el.addEventListener("mousedown", (e) => {
      e.stopPropagation();
      e.preventDefault();
      const handle = e.target.closest(".resize-handle");
      dragMode = handle ? handle.dataset.dir : "move";
      startX = e.clientX;
      startY = e.clientY;
      initBox = { ...state[boxKey] };

      const onMove = (ev) => {
        const rect = $("overlayLayer").getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return;
        const dx = (ev.clientX - startX) / rect.width;
        const dy = (ev.clientY - startY) / rect.height;
        const b = { ...initBox };

        if (dragMode === "move") {
          b.x = clamp(initBox.x + dx, 0, 1 - initBox.w);
          b.y = clamp(initBox.y + dy, 0, 1 - initBox.h);
        } else {
          if (dragMode.includes("e")) b.w = clamp(initBox.w + dx, 0.05, 1 - initBox.x);
          if (dragMode.includes("s")) b.h = clamp(initBox.h + dy, 0.05, 1 - initBox.y);
          if (dragMode.includes("w")) {
            const nx = clamp(initBox.x + dx, 0, initBox.x + initBox.w - 0.05);
            b.w = initBox.w + (initBox.x - nx);
            b.x = nx;
          }
          if (dragMode.includes("n")) {
            const ny = clamp(initBox.y + dy, 0, initBox.y + initBox.h - 0.05);
            b.h = initBox.h + (initBox.y - ny);
            b.y = ny;
          }
        }
        state[boxKey] = b;
        syncOverlayBoxes();
        syncUIState();
        drawPreview();
      };

      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  }

  makeBoxInteractive($("camBoxEl"), "camBox");
  makeBoxInteractive($("gameBoxEl"), "gameBox");

  // --- YuNet Detect Webcam ---
  $("btnDetectWebcam").addEventListener("click", async () => {
    if (!state.fileId) return;
    $("detectMsg").textContent = "Поиск лица (YuNet)...";
    const res = await fetch("/api/detect-webcam", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_id: state.fileId, timestamp: video.currentTime || 2.0 }),
    });
    const data = await res.json();
    $("detectMsg").textContent = data.message || "Готово";
    if (data.found && data.box) {
      state.camBox = data.box;
      syncOverlayBoxes();
      syncUIState();
      drawPreview();
    }
  });

  // --- Audio Peaks ---
  $("btnFindPeaks").addEventListener("click", async () => {
    if (!state.fileId) return;
    $("btnFindPeaks").disabled = true;
    $("btnFindPeaks").textContent = "Анализ...";
    try {
      const res = await fetch("/api/find-peaks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_id: state.fileId }),
      });
      const data = await res.json();
      const box = $("peaksList");
      box.innerHTML = "";
      if (!data.peaks || !data.peaks.length) {
        box.innerHTML = '<span style="font-size:11px;color:var(--muted)">Явных пиков не найдено</span>';
      } else {
        data.peaks.forEach((p) => {
          const b = document.createElement("button");
          b.className = "peak-chip";
          b.textContent = `🔥 ${fmtTime(p.peak_time)} (${p.score}%)`;
          b.title = `Обрезка ${p.start}с — ${p.end}с`;
          b.addEventListener("click", () => {
            $("trimStart").value = p.start;
            $("trimEnd").value = p.end;
            video.currentTime = p.peak_time;
            syncUIState();
            renderAETimeline();
          });
          box.appendChild(b);
        });
      }
      box.classList.remove("hidden");
    } finally {
      $("btnFindPeaks").disabled = false;
      $("btnFindPeaks").textContent = "Найти пики";
    }
  });

  // --- Whisper Transcription ---
  $("btnTranscribe").addEventListener("click", async () => {
    if (!state.fileId) return;
    $("btnTranscribe").disabled = true;
    $("subStatus").textContent = "Извлечение аудио и распознавание Whisper...";
    try {
      const res = await fetch("/api/transcribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          file_id: state.fileId,
          trim_start: Number($("trimStart").value),
          trim_end: Number($("trimEnd").value),
          model: $("subModel").value,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Ошибка распознавания");
      state.subtitles = data.chunks || [];
      renderSubtitlesEditor();
      renderAETimeline();
      drawPreview();
      $("subStatus").textContent = `Распознано фраз: ${state.subtitles.length}. Можно поправить текст ниже.`;
    } catch (e) {
      $("subStatus").textContent = e.message;
    } finally {
      $("btnTranscribe").disabled = false;
    }
  });

  function renderSubtitlesEditor() {
    const container = $("subsEditor");
    container.innerHTML = "";
    state.subtitles.forEach((ch, idx) => {
      const row = document.createElement("div");
      row.className = "sub-row";
      const t = document.createElement("span");
      t.className = "sub-time";
      t.textContent = `${ch.start.toFixed(1)}-${ch.end.toFixed(1)}`;
      const inp = document.createElement("input");
      inp.type = "text";
      inp.value = ch.text;
      inp.addEventListener("input", () => {
        state.subtitles[idx].text = inp.value;
        renderAETimeline();
        drawPreview();
      });
      row.appendChild(t);
      row.appendChild(inp);
      container.appendChild(row);
    });
  }

  // --- Live 9:16 Preview Canvas (270 x 480 = 1/4 of 1080x1920) ---
  function drawCroppedCover(ctx, src, sx, sy, sw, sh, dx, dy, dw, dh) {
    const srcRatio = sw / sh;
    const dstRatio = dw / dh;
    let rx = sx, ry = sy, rw = sw, rh = sh;
    if (srcRatio > dstRatio) {
      rw = sh * dstRatio;
      rx = sx + (sw - rw) / 2;
    } else {
      rh = sw / dstRatio;
      ry = sy + (sh - rh) / 2;
    }
    ctx.drawImage(src, rx, ry, rw, rh, dx, dy, dw, dh);
  }

  function drawCroppedContain(ctx, src, sx, sy, sw, sh, dx, dy, dw, dh) {
    const scale = Math.min(dw / sw, dh / sh);
    const rw = sw * scale;
    const rh = sh * scale;
    const rx = dx + (dw - rw) / 2;
    const ry = dy + (dh - rh) / 2;
    ctx.drawImage(src, sx, sy, sw, sh, rx, ry, rw, rh);
  }

  // --- Live Retention Ball Physics Preview (scaled to 270x480 canvas = 1/4 of 1080x1920) ---
  let retSim = null;
  let retRafId = null;
  let retLastTs = 0;

  function resetRetentionSim() {
    const CH = 480;
    const CW = 270;
    const topH = Math.round(CH * (Number($("retTopRatio").value || 35) / 100));
    const botH = CH - topH;
    const cx = CW * 0.5;
    const cy = topH + botH * 0.5;
    const ballR = Math.max(2, Number($("retBallSize").value || 16) / 4);
    const maxR = Math.min(CW, botH) * 0.44;
    const sidesMap = { square: 4, hexagon: 6, triangle: 3 };
    let minR = Math.max(ballR * 2.8, maxR * 0.18);
    if (state.retShape !== "circle") {
      const sides = sidesMap[state.retShape] || 4;
      const inr = Math.cos(Math.PI / sides);
      minR = Math.min(maxR * 0.65, Math.max((ballR * 2.8) / Math.max(0.45, inr), maxR * 0.24));
    }
    const n = Math.max(3, Math.min(24, Number($("retLayers").value || 12)));
    const alt = $("retAltDir").checked;
    const spd = Number($("retBallSpeed").value || 1.3);
    const baseAng = -Math.PI * 0.25;
    const baseU = 0.15;
    const launchAng = baseAng + Math.PI + (Math.random() - 0.5) * 2.4;
    const baseSpd = (55 + Math.random() * 24) * spd;

    const layers = [];
    for (let i = 0; i < n; i++) {
      const frac = i / Math.max(1, n - 1);
      layers.push({
        r: minR + (maxR - minR) * frac,
        angle: baseAng + i * 0.14,
        gapU: (baseU + i * 0.025) % 1.0,
        dir: alt && i % 2 === 1 ? -1 : 1,
        alive: true,
      });
    }
    retSim = {
      cx, cy, topH, botH, layers,
      shapeRot: 0, spinSign: 1,
      bx: cx + (Math.random() - 0.5) * minR * 0.42,
      by: cy + (Math.random() - 0.5) * minR * 0.42,
      vx: Math.cos(launchAng) * baseSpd,
      vy: Math.sin(launchAng) * baseSpd,
      trail: [], frameTick: 0,
    };
  }

  $("btnRetRandomize").addEventListener("click", () => {
    resetRetentionSim();
    drawPreview();
  });

  function startRetentionLoop() {
    if (retRafId) return;
    retLastTs = performance.now();
    const tick = (now) => {
      if (state.frameMode !== "retention_ball") {
        retRafId = null;
        return;
      }
      const dt = Math.min(0.033, Math.max(0.004, (now - retLastTs) / 1000));
      retLastTs = now;
      stepRetentionSim(dt);
      drawPreview();
      retRafId = requestAnimationFrame(tick);
    };
    retRafId = requestAnimationFrame(tick);
  }

  function stopRetentionLoop() {
    if (retRafId) {
      cancelAnimationFrame(retRafId);
      retRafId = null;
    }
  }

  function polySegsPerimeter(cx, cy, radius, sides, shapeRot, gapU, gapFracTotal) {
    const baseOffset = sides === 3 ? -Math.PI / 2 : (sides === 4 ? -Math.PI / 4 : 0);
    const verts = [];
    for (let k = 0; k < sides; k++) {
      const a = shapeRot + baseOffset + (2 * Math.PI * k) / sides;
      verts.push([cx + radius * Math.cos(a), cy + radius * Math.sin(a)]);
    }

    const gCenter = ((gapU % 1) + 1) % 1;
    const gHalf = clamp(gapFracTotal * 0.5, 0.02, 0.35);
    const g0 = gCenter - gHalf;
    const g1 = gCenter + gHalf;
    const cuts = [];
    if (g0 < 0) {
      cuts.push([0, g1], [1 + g0, 1]);
    } else if (g1 > 1) {
      cuts.push([0, g1 - 1], [g0, 1]);
    } else {
      cuts.push([g0, g1]);
    }

    const segs = [];
    const span = 1 / sides;
    for (let k = 0; k < sides; k++) {
      const p1 = verts[k], p2 = verts[(k + 1) % sides];
      const eu0 = k * span, eu1 = (k + 1) * span;
      let pieces = [[eu0, eu1]];
      for (const [c0, c1] of cuts) {
        const nextP = [];
        for (const [a, b] of pieces) {
          if (c1 <= a || c0 >= b) nextP.push([a, b]);
          else {
            if (c0 > a) nextP.push([a, c0]);
            if (c1 < b) nextP.push([c1, b]);
          }
        }
        pieces = nextP;
      }
      for (const [a, b] of pieces) {
        if (b - a < 1e-4) continue;
        const t0 = (a - eu0) / span;
        const t1 = (b - eu0) / span;
        segs.push([
          [p1[0] + (p2[0] - p1[0]) * t0, p1[1] + (p2[1] - p1[1]) * t0],
          [p1[0] + (p2[0] - p1[0]) * t1, p1[1] + (p2[1] - p1[1]) * t1],
        ]);
      }
    }
    return segs;
  }

  function perturbSimVel() {
    const jitter = (Math.random() - 0.5) * 0.22;
    const c = Math.cos(jitter), s = Math.sin(jitter);
    const nvx = retSim.vx * c - retSim.vy * s;
    const nvy = retSim.vx * s + retSim.vy * c;
    retSim.vx = nvx;
    retSim.vy = nvy;
  }

  function stepRetentionSim(dtFrame) {
    if (!retSim) resetRetentionSim();
    const s = readSettings();
    const ballR = Math.max(2, s.ret_ball_size / 4);
    const grav = 245 * s.ret_gravity;
    const maxV = 220 * s.ret_ball_speed;
    const minV = 65 * s.ret_ball_speed;
    const gapHalf = (s.ret_gap_deg * Math.PI / 180) * 0.5;
    const gapFracTotal = s.ret_gap_deg / 360;
    const sidesMap = { square: 4, hexagon: 6, triangle: 3 };
    const substeps = 4;
    const dt = dtFrame / substeps;
    retSim.frameTick += 1;

    for (let st = 0; st < substeps; st++) {
      if (s.ret_shape === "circle") {
        retSim.layers.forEach((lyr, i) => {
          lyr.dir = s.ret_alt_dir && i % 2 === 1 ? -1 : 1;
          if (lyr.alive) lyr.angle += s.ret_rot_speed * lyr.dir * retSim.spinSign * dt;
        });
      } else {
        retSim.shapeRot += s.ret_rot_speed * 0.38 * retSim.spinSign * dt;
        retSim.layers.forEach((lyr, i) => {
          lyr.dir = s.ret_alt_dir && i % 2 === 1 ? -1 : 1;
          if (lyr.alive) {
            lyr.gapU = (((lyr.gapU + s.ret_rot_speed * 0.14 * lyr.dir * retSim.spinSign * dt) % 1) + 1) % 1;
          }
        });
      }

      retSim.vy += grav * dt;
      retSim.bx += retSim.vx * dt;
      retSim.by += retSim.vy * dt;

      const lyr = retSim.layers.find((l) => l.alive);
      if (!lyr) {
        resetRetentionSim();
        return;
      }

      let brokeLayer = false;
      if (s.ret_shape === "circle") {
        const dx = retSim.bx - retSim.cx;
        const dy = retSim.by - retSim.cy;
        const dist = Math.hypot(dx, dy);
        if (dist + ballR >= lyr.r) {
          const theta = Math.atan2(dy, dx);
          let diff = (theta - lyr.angle + Math.PI) % (2 * Math.PI) - Math.PI;
          if (diff < -Math.PI) diff += 2 * Math.PI;
          if (Math.abs(diff) <= gapHalf) {
            lyr.alive = false;
            brokeLayer = true;
          } else if (dist > 1e-4) {
            const nx = -dx / dist, ny = -dy / dist;
            const dot = retSim.vx * nx + retSim.vy * ny;
            if (dot < 0) {
              retSim.vx = (retSim.vx - 2 * dot * nx) * 1.01;
              retSim.vy = (retSim.vy - 2 * dot * ny) * 1.01;
              perturbSimVel();
            }
            const ov = dist + ballR - lyr.r;
            retSim.bx += nx * ov;
            retSim.by += ny * ov;
          }
        }
      } else {
        const sides = sidesMap[s.ret_shape] || 4;
        const inradius = lyr.r * Math.cos(Math.PI / sides);
        const dist = Math.hypot(retSim.bx - retSim.cx, retSim.by - retSim.cy);
        const segs = polySegsPerimeter(retSim.cx, retSim.cy, lyr.r, sides, retSim.shapeRot, lyr.gapU, gapFracTotal);
        let hit = false;
        for (const [p1, p2] of segs) {
          const ex = p2[0] - p1[0], ey = p2[1] - p1[1];
          const len2 = ex * ex + ey * ey;
          if (len2 < 1e-4) continue;
          const t = clamp(((retSim.bx - p1[0]) * ex + (retSim.by - p1[1]) * ey) / len2, 0, 1);
          const cxp = p1[0] + t * ex, cyp = p1[1] + t * ey;
          const cdx = retSim.bx - cxp, cdy = retSim.by - cyp;
          const cd = Math.hypot(cdx, cdy);
          if (cd < ballR && cd > 1e-4) {
            hit = true;
            const nx = cdx / cd, ny = cdy / cd;
            const dot = retSim.vx * nx + retSim.vy * ny;
            if (dot < 0) {
              retSim.vx = (retSim.vx - 2 * dot * nx) * 1.01;
              retSim.vy = (retSim.vy - 2 * dot * ny) * 1.01;
              perturbSimVel();
            }
            retSim.bx += nx * (ballR - cd);
            retSim.by += ny * (ballR - cd);
          }
        }
        if (!hit && dist > inradius + ballR * 1.25 && dist > lyr.r * 0.96) {
          lyr.alive = false;
          brokeLayer = true;
        }
      }

      if (brokeLayer && s.ret_reverse_on_break) {
        retSim.spinSign *= -1;
      }

      const spd = Math.hypot(retSim.vx, retSim.vy);
      if (spd > maxV) {
        retSim.vx = (retSim.vx / spd) * maxV;
        retSim.vy = (retSim.vy / spd) * maxV;
      } else if (spd < minV && spd > 1e-3) {
        retSim.vx = (retSim.vx / spd) * minV;
        retSim.vy = (retSim.vy / spd) * minV;
      }
    }

    if (s.ret_trail) {
      retSim.trail.push([retSim.bx, retSim.by]);
      if (retSim.trail.length > 16) retSim.trail.shift();
    } else {
      retSim.trail = [];
    }
  }

  function drawRetentionZone(ctx, dx, dy, dw, dh, s) {
    if (!retSim) resetRetentionSim();
    ctx.save();
    ctx.beginPath();
    ctx.rect(dx, dy, dw, dh);
    ctx.clip();
    ctx.fillStyle = "#000";
    ctx.fillRect(dx, dy, dw, dh);

    const ballR = Math.max(2, s.ret_ball_size / 4);
    const lw = Math.max(1, s.ret_line_width / 4);
    const gapRad = (s.ret_gap_deg * Math.PI) / 180;
    const gapFracTotal = s.ret_gap_deg / 360;
    const sidesMap = { square: 4, hexagon: 6, triangle: 3 };

    if (s.ret_glow) ctx.shadowBlur = 10;

    retSim.layers.forEach((lyr, i) => {
      if (!lyr.alive) return;
      const col = s.ret_rainbow ? `hsl(${(i * 22 + retSim.frameTick * 1.5) % 360}, 90%, 58%)` : s.ret_layer_color;
      ctx.strokeStyle = col;
      ctx.shadowColor = col;
      ctx.lineWidth = lw;
      ctx.lineCap = "round";
      if (s.ret_shape === "circle") {
        ctx.beginPath();
        ctx.arc(retSim.cx, retSim.cy, lyr.r, lyr.angle + gapRad * 0.5, lyr.angle + Math.PI * 2 - gapRad * 0.5);
        ctx.stroke();
      } else {
        const sides = sidesMap[s.ret_shape] || 4;
        const segs = polySegsPerimeter(retSim.cx, retSim.cy, lyr.r, sides, retSim.shapeRot, lyr.gapU, gapFracTotal);
        ctx.beginPath();
        segs.forEach(([p1, p2]) => {
          ctx.moveTo(p1[0], p1[1]);
          ctx.lineTo(p2[0], p2[1]);
        });
        ctx.stroke();
      }
    });

    if (s.ret_trail && retSim.trail.length > 1) {
      ctx.shadowBlur = 0;
      retSim.trail.forEach(([tx, ty], idx) => {
        const a = (idx + 1) / retSim.trail.length;
        ctx.globalAlpha = a * 0.45;
        ctx.fillStyle = s.ret_ball_color;
        ctx.beginPath();
        ctx.arc(tx, ty, Math.max(1, ballR * 0.7 * a), 0, Math.PI * 2);
        ctx.fill();
      });
      ctx.globalAlpha = 1;
    }

    ctx.fillStyle = s.ret_ball_color;
    ctx.shadowColor = s.ret_ball_color;
    ctx.beginPath();
    ctx.arc(retSim.bx, retSim.by, ballR, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawPreview() {
    const canvas = $("previewCanvas");
    const ctx = canvas.getContext("2d");
    const CW = canvas.width;  // 270
    const CH = canvas.height; // 480

    ctx.fillStyle = "#08090c";
    ctx.fillRect(0, 0, CW, CH);

    const hasVideo = video.readyState >= 2 && video.videoWidth > 0;
    const s = readSettings();

    if (s.frame_mode === "retention_ball") {
      const topH = Math.round(CH * (s.ret_top_ratio / 100));
      const botH = CH - topH;

      if (hasVideo) {
        const vw = video.videoWidth;
        const vh = video.videoHeight;
        ctx.save();
        ctx.beginPath();
        ctx.rect(0, 0, CW, topH);
        ctx.clip();
        if (s.ret_top_source === "crop") {
          drawCroppedCover(
            ctx, video,
            s.cam_box.x * vw, s.cam_box.y * vh, s.cam_box.w * vw, s.cam_box.h * vh,
            0, 0, CW, topH
          );
        } else {
          drawCroppedContain(ctx, video, 0, 0, vw, vh, 0, 0, CW, topH);
        }
        ctx.restore();
      } else {
        ctx.fillStyle = "#141720";
        ctx.fillRect(0, 0, CW, topH);
        ctx.fillStyle = "#6b7280";
        ctx.font = "600 11px Manrope, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("Верх: вебка / видео", CW / 2, topH / 2);
      }

      drawRetentionZone(ctx, 0, topH, CW, botH, s);

      if (s.seam_divider) {
        ctx.fillStyle = "rgba(255,255,255,0.85)";
        ctx.fillRect(0, topH - 1, CW, 2);
      }
    } else if (hasVideo) {
      const vw = video.videoWidth;
      const vh = video.videoHeight;

      const zoom = Math.max(1, s.game_zoom / 100);
      let gnx = s.game_box.x, gny = s.game_box.y, gnw = s.game_box.w, gnh = s.game_box.h;
      if (zoom > 1.01) {
        const gcx = gnx + gnw / 2, gcy = gny + gnh / 2;
        gnw /= zoom; gnh /= zoom;
        gnx = clamp(gcx - gnw / 2, 0, 1 - gnw);
        gny = clamp(gcy - gnh / 2, 0, 1 - gnh);
      }
      const gx = gnx * vw, gy = gny * vh, gw = gnw * vw, gh = gnh * vh;

      const drawZone = (sx, sy, sw, sh, dx, dy, dw, dh) => {
        ctx.save();
        ctx.beginPath();
        ctx.rect(dx, dy, dw, dh);
        ctx.clip();
        if (s.blur_enabled) {
          const pxBlur = Math.round((s.blur_strength / 100) * 14);
          ctx.filter = pxBlur > 0 ? `blur(${pxBlur}px)` : "none";
          drawCroppedCover(ctx, video, sx, sy, sw, sh, dx - 12, dy - 12, dw + 24, dh + 24);
          ctx.filter = "none";
          drawCroppedContain(ctx, video, sx, sy, sw, sh, dx, dy, dw, dh);
        } else if (s.no_blur_fit === "crop") {
          drawCroppedCover(ctx, video, sx, sy, sw, sh, dx, dy, dw, dh);
        } else {
          ctx.fillStyle = "#000";
          ctx.fillRect(dx, dy, dw, dh);
          drawCroppedContain(ctx, video, sx, sy, sw, sh, dx, dy, dw, dh);
        }
        ctx.restore();
      };

      if (s.frame_mode === "webcam_top") {
        const topH = Math.round(CH * (s.webcam_ratio / 100));
        const botH = CH - topH;

        ctx.save();
        ctx.beginPath();
        ctx.rect(0, 0, CW, topH);
        ctx.clip();
        drawCroppedCover(
          ctx, video,
          s.cam_box.x * vw, s.cam_box.y * vh, s.cam_box.w * vw, s.cam_box.h * vh,
          0, 0, CW, topH
        );
        ctx.restore();

        drawZone(gx, gy, gw, gh, 0, topH, CW, botH);

        if (s.seam_divider) {
          ctx.fillStyle = "rgba(255,255,255,0.85)";
          ctx.fillRect(0, topH - 1, CW, 2);
        }
      } else if (s.frame_mode === "no_webcam") {
        drawZone(gx, gy, gw, gh, 0, 0, CW, CH);
      } else {
        // full_frame
        const fnw = 1 / zoom, fnh = 1 / zoom;
        const fnx = (1 - fnw) / 2, fny = (1 - fnh) / 2;
        drawZone(fnx * vw, fny * vh, fnw * vw, fnh * vh, 0, 0, CW, CH);
      }
    } else {
      ctx.fillStyle = "#2b303c";
      ctx.font = "12px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Предпросмотр 9:16", CW / 2, CH / 2);
    }

    // Vignette preview
    if (s.fx_vignette) {
      const grad = ctx.createRadialGradient(CW / 2, CH / 2, CW * 0.25, CW / 2, CH / 2, CH * 0.65);
      grad.addColorStop(0, "rgba(0,0,0,0)");
      grad.addColorStop(1, "rgba(0,0,0,0.55)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, CW, CH);
    }

    const getCanvasFont = (fontKey, px) => {
      switch (fontKey) {
        case "dela": return `900 ${px}px "Dela Gothic One", sans-serif`;
        case "russo": return `800 ${px}px "Russo One", sans-serif`;
        case "bebas": return `800 ${Math.round(px * 1.15)}px "Bebas Neue", sans-serif`;
        case "impact": return `900 ${px}px Impact, sans-serif`;
        case "arial_black": return `900 ${px}px "Arial Black", sans-serif`;
        default: return `800 ${px}px "Montserrat", sans-serif`;
      }
    };

    // Hook Header preview
    if (s.hook_enabled && s.hook_text.trim()) {
      const fSize = Math.max(8, Math.round(s.hook_font_size / 4));
      ctx.font = getCanvasFont(s.sub_font, fSize);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const words = s.hook_text.trim().toUpperCase().split(/\s+/);
      const lines = [];
      let cur = "";
      words.forEach((w) => {
        const test = (cur + " " + w).trim();
        if (ctx.measureText(test).width > CW - 34 && cur) {
          lines.push(cur);
          cur = w;
        } else {
          cur = test;
        }
      });
      if (cur) lines.push(cur);

      let hy = (s.hook_y_pct / 100) * CH;
      const lineH = fSize + 8;
      lines.forEach((ln) => {
        const tw = ctx.measureText(ln).width;
        if (s.hook_style === "white_box" || s.hook_style === "black_box") {
          ctx.fillStyle = s.hook_style === "white_box" ? "rgba(255,255,255,0.95)" : "rgba(15,16,20,0.92)";
          ctx.beginPath();
          ctx.roundRect((CW - tw - 14) / 2, hy - lineH / 2, tw + 14, lineH, 4);
          ctx.fill();
          ctx.fillStyle = s.hook_style === "white_box" ? "#111" : "#fff";
          ctx.fillText(ln, CW / 2, hy + 1);
        } else {
          ctx.lineWidth = 3;
          ctx.strokeStyle = "#000";
          ctx.strokeText(ln, CW / 2, hy);
          ctx.fillStyle = "#fff";
          ctx.fillText(ln, CW / 2, hy);
        }
        hy += lineH + 3;
      });
    }

    // Subtitles preview
    if (s.sub_enabled) {
      let activePhrase = "ПРИМЕР СУБТИТРОВ";
      let activeWordIdx = 1;
      if (state.subtitles.length && hasVideo) {
        const relT = Math.max(0, video.currentTime - s.trim_start);
        const found = state.subtitles.find((c) => relT >= c.start && relT <= c.end) || state.subtitles[0];
        if (found && found.text) {
          activePhrase = found.text.toUpperCase();
          activeWordIdx = 0;
        }
      }
      const words = activePhrase.split(/\s+/);
      const subFs = Math.max(10, Math.round(s.sub_font_size / 4));
      ctx.font = getCanvasFont(s.sub_font, subFs);
      ctx.textBaseline = "middle";
      const sy = (s.sub_y_pct / 100) * CH;
      const widths = words.map((w) => ctx.measureText(w + " ").width);
      const totalW = widths.reduce((a, b) => a + b, 0);
      let x = (CW - totalW) / 2;
      ctx.textAlign = "left";
      words.forEach((w, idx) => {
        ctx.lineWidth = 3.5;
        ctx.strokeStyle = "#000";
        ctx.strokeText(w, x, sy);
        ctx.fillStyle = idx === activeWordIdx ? s.sub_highlight_color : "#fff";
        ctx.fillText(w, x, sy);
        x += widths[idx];
      });
    }

    // Progress bar preview
    if (s.fx_progress) {
      ctx.fillStyle = "#ff4d5a";
      ctx.fillRect(0, CH - 3, CW * 0.45, 3);
    }
  }

  // --- Output Folder & Queue ---
  $("btnChooseFolder").addEventListener("click", async () => {
    const res = await fetch("/api/choose-folder", { method: "POST" });
    if (res.ok) {
      const data = await res.json();
      $("outputDirInput").value = data.output_dir;
    }
  });

  $("btnOpenOutput").addEventListener("click", async () => {
    await fetch("/api/open-output", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: $("outputDirInput").value }),
    });
  });

  $("btnRender").addEventListener("click", async () => {
    if (!state.fileId) return;
    await fetch("/api/queue/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_id: state.fileId,
        output_dir: $("outputDirInput").value,
        settings: readSettings(),
        subtitles: state.subtitles.length ? state.subtitles : null,
      }),
    });
    pollQueue();
  });

  $("btnClearQueue").addEventListener("click", async () => {
    await fetch("/api/queue/clear", { method: "POST" });
    pollQueue();
  });

  async function pollQueue() {
    try {
      const res = await fetch("/api/queue");
      const data = await res.json();
      const jobs = data.jobs || [];
      renderQueueInto($("queueList"), jobs);
      renderQueueInto($("batchQueueMirror"), jobs);
      if ($("ytQueueMirror")) renderQueueInto($("ytQueueMirror"), jobs);
    } catch {
      // Ignore transient poll hiccup
    }
  }

  function renderQueueInto(container, jobs) {
    container.innerHTML = "";
    if (!jobs.length) {
      container.innerHTML = '<div style="font-size:11px;color:var(--muted);">Очередь пуста</div>';
      return;
    }
    jobs.forEach((j) => {
      const div = document.createElement("div");
      div.className = "queue-item";
      const top = document.createElement("div");
      top.className = "row-between";
      top.innerHTML = `<span style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:190px;">${j.filename}</span><span style="font-size:11px;color:${j.status === "error" ? "#f87171" : j.status === "done" ? "#4ade80" : "var(--muted)"};">${j.stage}</span>`;
      const track = document.createElement("div");
      track.className = "progress-track";
      const fill = document.createElement("div");
      fill.className = `progress-fill ${j.status === "done" ? "done" : ""}`;
      fill.style.width = `${j.progress || 0}%`;
      track.appendChild(fill);
      div.appendChild(top);
      div.appendChild(track);
      if (j.error) {
        const err = document.createElement("div");
        err.style.fontSize = "10px";
        err.style.color = "#f87171";
        err.textContent = j.error;
        div.appendChild(err);
      }
      container.appendChild(div);
    });
  }

  // --- Batch Tab ("Готовые клипы") ---
  const bZone = $("batchDropZone");
  const bInput = $("batchFileInput");
  bZone.addEventListener("click", () => bInput.click());
  bInput.addEventListener("change", () => addBatchFiles(bInput.files));

  function addBatchFiles(fileList) {
    Array.from(fileList).forEach((f) => state.batchFiles.push(f));
    renderBatchFiles();
  }

  function renderBatchFiles() {
    const box = $("batchFilesList");
    box.innerHTML = "";
    state.batchFiles.forEach((f, idx) => {
      const row = document.createElement("div");
      row.className = "batch-file-row";
      row.innerHTML = `<span>${f.name} (${(f.size / 1024 / 1024).toFixed(1)} МБ)</span>`;
      const rm = document.createElement("button");
      rm.className = "btn btn-sm";
      rm.textContent = "✕";
      rm.addEventListener("click", () => {
        state.batchFiles.splice(idx, 1);
        renderBatchFiles();
      });
      row.appendChild(rm);
      box.appendChild(row);
    });
    $("batchStatus").textContent = state.batchFiles.length
      ? `Выбрано файлов: ${state.batchFiles.length}`
      : "Файлы не выбраны";
    $("btnRunBatch").disabled = state.batchFiles.length === 0;
  }

  $("btnRunBatch").addEventListener("click", async () => {
    if (!state.batchFiles.length) return;
    $("btnRunBatch").disabled = true;
    const batchSettings = {
      ...readSettings(),
      sub_model: $("batchModelSelect").value,
    };

    const items = [];
    for (let i = 0; i < state.batchFiles.length; i++) {
      const f = state.batchFiles[i];
      $("batchStatus").textContent = `Загрузка ${i + 1}/${state.batchFiles.length}: ${f.name}...`;
      const fd = new FormData();
      fd.append("file", f);
      const up = await fetch("/api/upload", { method: "POST", body: fd });
      if (!up.ok) continue;
      const data = await up.json();
      items.push({
        file_id: data.file_id,
        settings: {
          ...batchSettings,
          trim_start: 0,
          trim_end: data.meta.duration,
        },
        subtitles: null,
      });
    }

    if (items.length) {
      await fetch("/api/queue/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items,
          output_dir: $("outputDirInput").value,
        }),
      });
      state.batchFiles = [];
      renderBatchFiles();
      $("batchStatus").textContent = `В очередь добавлено клипов: ${items.length}`;
      pollQueue();
    } else {
      $("batchStatus").textContent = "Не удалось загрузить файлы";
    }
    $("btnRunBatch").disabled = state.batchFiles.length === 0;
  });

  // --- YouTube AI Clipper (SupoClip) ---
  let ytClipCount = 3;
  const ytCountRange = $("ytCountRange");
  if (ytCountRange) {
    ytClipCount = Math.round(Number(ytCountRange.value)) || 3;
    ytCountRange.addEventListener("input", () => {
      ytClipCount = Math.round(Number(ytCountRange.value)) || 3;
      $("ytCountVal").textContent = String(ytClipCount);
    });
  }

  function openYtClipInEditor(c) {
    state.fileId = c.file_id;
    state.filename = c.filename;
    state.meta = c.meta;
    state.subtitles = (c.chunks || [])
      .filter((ch) => ch.end >= c.start && ch.start <= c.end)
      .map((ch) => ({
        ...ch,
        start: Math.max(0, Number((ch.start - c.start).toFixed(3))),
        end: Math.max(0.1, Number((ch.end - c.start).toFixed(3))),
        words: (ch.words || []).map((w) => ({
          ...w,
          start: Math.max(0, Number((w.start - c.start).toFixed(3))),
          end: Math.max(0.05, Number((w.end - c.start).toFixed(3))),
        })),
      }));
    $("fileNameLabel").textContent = c.filename;
    $("fileDurationBadge").textContent = `${c.meta.width}x${c.meta.height} · ${fmtTime(c.meta.duration)}`;
    $("trimStart").value = c.start;
    $("trimEnd").value = c.end;
    $("hookEnabled").checked = true;
    $("hookText").value = c.title;
    const vid = $("sourceVideo");
    const applyLoaded = () => {
      vid.currentTime = c.start;
      $("stageDropHint").classList.add("hidden");
      $("overlayLayer").classList.remove("hidden");
      syncOverlayBoxes();
      renderAETimeline();
      drawPreview();
    };
    vid.onloadeddata = applyLoaded;
    if (vid.getAttribute("src") !== c.video_url) {
      vid.src = c.video_url;
      vid.load();
    } else if (vid.readyState >= 2) {
      applyLoaded();
    }
    enableEditorControls(c.meta && c.meta.has_audio !== false);
    try { renderSubtitlesEditor(); } catch {}
    loadTimelineAssets(c.file_id, c.meta.duration);
    switchTab("editor");
  }

  const btnClearEditor = $("btnClearEditor");
  if (btnClearEditor) {
    btnClearEditor.addEventListener("click", () => {
      state.fileId = null;
      state.filename = "";
      state.meta = null;
      state.subtitles = [];
      const vid = $("sourceVideo");
      vid.pause();
      vid.removeAttribute("src");
      vid.load();
      $("fileNameLabel").textContent = "Выбери или перетащи видео";
      $("fileDurationBadge").textContent = "";
      $("trimStart").value = 0;
      $("trimEnd").value = 0;
      $("hookText").value = "";
      $("stageDropHint").classList.remove("hidden");
      $("overlayLayer").classList.add("hidden");
      $("aeFilmstrip").innerHTML = "";
      $("aeWaveform").innerHTML = "";
      renderSubtitlesEditor();
      drawPreview();
    });
  }

  function renderYtClipsList(clips) {
    const card = $("ytResultsCard");
    const list = $("ytResultsList");
    if (!list) return;
    if (card) card.classList.remove("hidden");
    list.innerHTML = "";
    if (!clips || !clips.length) {
      list.innerHTML = `<div class="muted" style="font-size:12px;">Сохранённых клипов пока нет.</div>`;
      return;
    }
    clips.forEach((c) => {
      const dur = Math.max(1, Math.round((c.end || 0) - (c.start || 0)));
      const row = document.createElement("div");
      row.className = "batch-file-row";
      row.style.alignItems = "center";
      row.style.gap = "10px";

      const info = document.createElement("div");
      info.style.cssText = "display:flex;flex-direction:column;gap:3px;flex:1;min-width:0;";

      const titleLine = document.createElement("div");
      titleLine.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;";

      const titleSpan = document.createElement("span");
      titleSpan.style.cssText = "font-weight:700;color:#fff;font-size:13px;";
      titleSpan.textContent = c.title;

      const editLink = document.createElement("button");
      editLink.type = "button";
      editLink.textContent = "изм.";
      editLink.style.cssText = "background:none;border:none;color:var(--muted);font-size:11px;text-decoration:underline;cursor:pointer;padding:0;";
      editLink.addEventListener("click", () => {
        const inp = document.createElement("input");
        inp.type = "text";
        inp.value = c.title;
        inp.className = "input";
        inp.style.cssText = "padding:2px 8px;font-size:12px;height:24px;max-width:320px;";
        const saveTitle = async () => {
          const nextTitle = inp.value.trim() || c.title;
          c.title = nextTitle;
          titleSpan.textContent = nextTitle;
          titleLine.replaceChild(titleSpan, inp);
          editLink.style.display = "";
          if (c.id) {
            await fetch(`/api/yt/clips/${c.id}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ title: nextTitle }),
            }).catch(() => {});
          }
        };
        inp.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter") saveTitle();
          if (ev.key === "Escape") {
            titleLine.replaceChild(titleSpan, inp);
            editLink.style.display = "";
          }
        });
        inp.addEventListener("blur", saveTitle);
        editLink.style.display = "none";
        titleLine.replaceChild(inp, titleSpan);
        inp.focus();
        inp.select();
      });

      titleLine.appendChild(titleSpan);
      titleLine.appendChild(editLink);

      const metaLine = document.createElement("span");
      metaLine.style.cssText = "font-size:11px;color:var(--muted);";
      metaLine.textContent = `${fmtTime(c.start)} → ${fmtTime(c.end)} · ${dur} сек${c.reason ? " · " + c.reason : ""}`;

      info.appendChild(titleLine);
      info.appendChild(metaLine);

      const actions = document.createElement("div");
      actions.style.cssText = "display:flex;gap:6px;flex-shrink:0;";

      const openBtn = document.createElement("button");
      openBtn.className = "btn btn-sm";
      openBtn.textContent = "Открыть в редакторе";
      openBtn.addEventListener("click", () => openYtClipInEditor(c));

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm";
      delBtn.style.cssText = "color:#ff6b6b;border-color:rgba(255,107,107,0.35);";
      delBtn.textContent = "Удалить";
      delBtn.addEventListener("click", async () => {
        if (c.id) {
          await fetch(`/api/yt/clips/${c.id}`, { method: "DELETE" }).catch(() => {});
        }
        row.remove();
        if (!list.children.length) {
          list.innerHTML = `<div class="muted" style="font-size:12px;">Сохранённых клипов пока нет.</div>`;
        }
      });

      actions.appendChild(openBtn);
      actions.appendChild(delBtn);
      row.appendChild(info);
      row.appendChild(actions);
      list.appendChild(row);
    });
  }

  async function loadSavedYtClips() {
    try {
      const res = await fetch("/api/yt/clips");
      if (!res.ok) return;
      const data = await res.json();
      renderYtClipsList(data.clips || []);
    } catch {}
  }
  loadSavedYtClips();

  $("btnYtRun").addEventListener("click", async () => {
    const url = $("ytUrlInput").value.trim();
    const apiKey = $("ytApiKey").value.trim();
    if (!url) { $("ytStatus").textContent = "Укажите ссылку на видео"; return; }
    if (!apiKey) { $("ytStatus").textContent = "Введите API-ключ"; return; }

    $("btnYtRun").disabled = true;
    $("ytStatus").textContent = "Подготовка к скачиванию...";
    const ytPoll = setInterval(async () => {
      try {
        const pr = await fetch("/api/yt/progress");
        if (pr.ok) {
          const pj = await pr.json();
          if (pj.message) $("ytStatus").textContent = pj.message;
        }
      } catch {}
    }, 700);
    try {
      const res = await fetch("/api/yt/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          provider: $("ytProvider").value,
          api_key: apiKey,
          clip_count: ytClipCount,
          model: $("ytWhisperModel").value,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Ошибка анализа");

      const clips = data.clips || [];
      $("ytResultsCard").classList.remove("hidden");
      const list = $("ytResultsList");
      list.innerHTML = "";

      const baseSettings = readSettings();
      await loadSavedYtClips();
      const queueItems = [];

      clips.forEach((c) => {
        const clipSubs = (data.chunks || [])
          .filter((ch) => ch.end >= c.start && ch.start <= c.end)
          .map((ch) => ({
            ...ch,
            start: Math.max(0, Number((ch.start - c.start).toFixed(3))),
            end: Math.max(0.1, Number((ch.end - c.start).toFixed(3))),
            words: (ch.words || []).map((w) => ({
              ...w,
              start: Math.max(0, Number((w.start - c.start).toFixed(3))),
              end: Math.max(0.05, Number((w.end - c.start).toFixed(3))),
            })),
          }));

        queueItems.push({
          file_id: data.file_id,
          settings: {
            ...baseSettings,
            frame_mode: "full_frame",
            trim_start: c.start,
            trim_end: c.end,
            hook_enabled: true,
            hook_text: c.title,
            sub_enabled: true,
          },
          subtitles: clipSubs,
        });
      });

      if ($("ytAutoRender").checked && queueItems.length) {
        await fetch("/api/queue/add", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            items: queueItems,
            output_dir: $("outputDirInput").value,
          }),
        });
        pollQueue();
        $("ytStatus").textContent = `Найдено клипов: ${clips.length} — отправлены в очередь рендера!`;
      } else {
        $("ytStatus").textContent = `Найдено клипов: ${clips.length}. Нажмите «Открыть в редакторе».`;
      }
    } catch (e) {
      $("ytStatus").textContent = e.message;
    } finally {
      clearInterval(ytPoll);
      $("btnYtRun").disabled = false;
    }
  });

  const btnFxTest = $("btnFxTest");
  const fxTestModal = $("fxTestModal");
  const btnFxTestClose = $("btnFxTestClose");
  if (btnFxTest && fxTestModal) {
    btnFxTest.addEventListener("click", () => fxTestModal.classList.remove("hidden"));
    if (btnFxTestClose) {
      btnFxTestClose.addEventListener("click", () => fxTestModal.classList.add("hidden"));
    }
    fxTestModal.addEventListener("click", (e) => {
      if (e.target === fxTestModal) fxTestModal.classList.add("hidden");
    });
  }

  const dotCanvas = $("dotMatrixBg");
  if (dotCanvas) {
    const dctx = dotCanvas.getContext("2d");
    let dtPhase = 0;
    const drawDots = () => {
      const w = dotCanvas.width;
      const h = dotCanvas.height;
      dctx.clearRect(0, 0, w, h);
      const step = 6;
      for (let x = 12; x < w - 8; x += step) {
        for (let y = 5; y < h - 4; y += step) {
          const dx1 = (x - w * 0.62) / 56;
          const dy1 = (y - h * 0.48) / 20;
          const dx2 = (x - w * 0.78) / 46;
          const dy2 = (y - h * 0.52) / 18;
          const d1 = Math.exp(-(dx1 * dx1 + dy1 * dy1));
          const d2 = Math.exp(-(dx2 * dx2 + dy2 * dy2));
          const wave = 0.85 + 0.15 * Math.sin(dtPhase + x * 0.05 + y * 0.08);
          const v = Math.min(1, (d1 + d2 * 0.9) * wave);
          if (v > 0.08) {
            dctx.fillStyle = `rgba(255,255,255,${(v * 0.85).toFixed(2)})`;
            dctx.beginPath();
            dctx.arc(x, y, 0.5 + v * 1.6, 0, Math.PI * 2);
            dctx.fill();
          }
        }
      }
      dtPhase += 0.035;
      requestAnimationFrame(drawDots);
    };
    requestAnimationFrame(drawDots);
  }

  function syncSidebarIndicator() {
    const ind = $("sidebarIndicator");
    const active = document.querySelector(".sidebar-nav .tab-btn.active");
    if (ind && active) {
      ind.style.transform = `translateY(${active.offsetTop}px)`;
    }
  }
  document.querySelectorAll(".sidebar-nav .tab-btn").forEach((b) => {
    b.addEventListener("click", () => requestAnimationFrame(syncSidebarIndicator));
  });
  syncSidebarIndicator();

  init();
})();

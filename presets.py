from __future__ import annotations

import json
from typing import Any

from config import PRESETS_PATH

DEFAULT_SETTINGS: dict[str, Any] = {
    "frame_mode": "webcam_top",  # webcam_top | no_webcam | full_frame
    "webcam_ratio": 30,          # 20..45 (% of 1920 height)
    "cam_box": {"x": 0.02, "y": 0.04, "w": 0.25, "h": 0.30},
    "game_box": {"x": 0.16, "y": 0.0, "w": 0.68, "h": 1.0},
    "game_zoom": 100,            # 100..200 (%)
    "blur_enabled": True,
    "blur_strength": 55,         # 0..100
    "no_blur_fit": "crop",       # crop | black
    "seam_divider": False,
    "sub_enabled": True,
    "sub_model": "base",         # tiny | base | small | large-v3-turbo
    "sub_font": "montserrat",    # montserrat | dela | russo | bebas | impact | arial_black
    "sub_font_size": 62,
    "sub_y_pct": 31,             # 5..95 (% of height)
    "sub_censor": True,
    "sub_highlight_color": "#FFE600",
    "hook_enabled": False,
    "hook_text": "",
    "hook_style": "white_box",   # white_box | black_box | outline
    "hook_font_size": 44,
    "hook_y_pct": 12,
    "silence_remove": False,
    "silence_db": -35,
    "silence_min_dur": 0.7,
    "fx_progress": True,
    "fx_sharpen": False,
    "fx_vignette": False,
    "fx_grain": False,
    "fx_zoom": False,
    "ret_top_ratio": 35,
    "ret_top_source": "crop",    # crop | full
    "ret_shape": "circle",       # circle | square | hexagon | triangle
    "ret_layers": 12,
    "ret_line_width": 6,
    "ret_rot_speed": 1.4,
    "ret_alt_dir": False,
    "ret_gap_deg": 52,
    "ret_ball_speed": 1.3,
    "ret_gravity": 0.85,
    "ret_ball_size": 16,
    "ret_trail": True,
    "ret_glow": True,
    "ret_rainbow": False,
    "ret_reverse_on_break": False,
    "ret_layer_color": "#FF3B1F",
    "ret_ball_color": "#FFFFFF",
}

STARTER_PRESETS: dict[str, dict[str, Any]] = {
    "Вебка слева сверху (30/70)": {
        **DEFAULT_SETTINGS,
        "cam_box": {"x": 0.015, "y": 0.03, "w": 0.24, "h": 0.28},
    },
    "Вебка справа сверху (30/70)": {
        **DEFAULT_SETTINGS,
        "cam_box": {"x": 0.745, "y": 0.03, "w": 0.24, "h": 0.28},
    },
    "Без вебки (вертикальный кроп + блюр)": {
        **DEFAULT_SETTINGS,
        "frame_mode": "no_webcam",
        "sub_y_pct": 72,
    },
    "Весь кадр 16:9 + размытые края": {
        **DEFAULT_SETTINGS,
        "frame_mode": "full_frame",
        "sub_y_pct": 75,
    },
}


def _ensure_file() -> dict[str, dict[str, Any]]:
    if not PRESETS_PATH.exists():
        PRESETS_PATH.write_text(
            json.dumps(STARTER_PRESETS, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return dict(STARTER_PRESETS)
    try:
        data = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return dict(STARTER_PRESETS)


def list_presets() -> dict[str, dict[str, Any]]:
    raw = _ensure_file()
    return {k: {**DEFAULT_SETTINGS, **v} for k, v in raw.items()}


def save_preset(name: str, settings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Имя пресета не может быть пустым")
    presets = _ensure_file()
    presets[clean_name] = {**DEFAULT_SETTINGS, **settings}
    PRESETS_PATH.write_text(
        json.dumps(presets, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return list_presets()


def delete_preset(name: str) -> dict[str, dict[str, Any]]:
    presets = _ensure_file()
    if name in presets:
        del presets[name]
        PRESETS_PATH.write_text(
            json.dumps(presets, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return list_presets()

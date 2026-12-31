"""Redraw Fig. 1 (system overview) at Springer LNCS print width (122 mm).

Saves figures/fig1_system_architecture_v2.pdf and .png (300 dpi). Needs the detector weights and the images of the
test sites, which are not in this repository.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

# Use abspath (not resolve) so the ASCII junction path is preserved for OpenCV.
SCRIPT_PATH = Path(os.path.abspath(__file__))
ROOT = SCRIPT_PATH.parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.patches as patches  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from config import DATA, INFER  # noqa: E402
from edge.benchmark import _build_runner  # noqa: E402

OUT_DIR = SCRIPT_PATH.parent
HIL_SITES = ROOT / "runs" / "paper" / "hil_sites_100"
MODEL_DIR = ROOT / "weights" / "yolo26n_pothole_640_ncnn_model"

# Exact Springer LNCS text width (122 mm).
W_MM = 122.0
H_MM = 43.2

# Palette matching the existing figure (line / fill / pill).
BLUE, BLUE_BG, BLUE_PILL = "#0072B2", "#F2F7FC", "#E6F1FA"
GREEN, GREEN_BG, GREEN_PILL = "#009E73", "#F1FAF7", "#DCFCE7"
ORANGE, ORANGE_BG = "#D55E00", "#FFF8EB"
AMBER, CYAN_PILL, CYAN_EDGE = "#E69F00", "#E5F6FD", "#0284C7"
INDIGO, INDIGO_BG = "#332288", "#F4F6FB"
TEXT_COL, MUTED_COL, BORDER_GREY, ROAD_GREY = "#1E293B", "#475569", "#CBD5E1", "#94A3B8"
DET_ORANGE = "#FF5A1F"


def _run_detector(sample_imgs: list[Path]) -> list[tuple[list[dict[str, Any]], int, int]]:
    """Run the actual YOLO26n NCNN detector on the two sample views."""
    if not all(p.is_file() for p in sample_imgs) or not MODEL_DIR.exists():
        raise FileNotFoundError("Sample views or YOLO26n NCNN model directory missing.")
    try:
        runner = _build_runner(
            MODEL_DIR,
            "cpu",
            640,
            prefer_ncnn=True,
            conf_thresholds=dict(INFER.conf_thresholds),
            iou_thres=INFER.iou,
        )
    except Exception:
        runner = _build_runner(
            MODEL_DIR,
            "cpu",
            640,
            prefer_ncnn=False,
            conf_thresholds=dict(INFER.conf_thresholds),
            iou_thres=INFER.iou,
        )

    valid_classes = set(DATA.classes)
    results: list[tuple[list[dict[str, Any]], int, int]] = []
    for path in sample_imgs:
        with Image.open(path) as im:
            w, h = im.size
        dets = [d for d in runner(path) if d["cls"] in valid_classes]
        if not dets:
            raise RuntimeError(f"Detector returned no valid detections for {path}")
        results.append((dets, w, h))
    return results


def _round_box(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fc: str = "#FFFFFF",
    ec: str = BORDER_GREY,
    lw: float = 0.85,
    ls: str = "-",
    rounding: float = 0.9,
    zorder: int = 2,
) -> None:
    ax.add_patch(
        patches.FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle=f"round,pad=0.0,rounding_size={rounding}",
            facecolor=fc,
            edgecolor=ec,
            linewidth=lw,
            linestyle=ls,
            zorder=zorder,
        )
    )


def _badge(ax: plt.Axes, cx: float, cy: float, num: str, color: str, r: float = 1.30) -> None:
    ax.add_patch(patches.Circle((cx, cy), r, facecolor=color, edgecolor="none", zorder=6))
    ax.text(
        cx,
        cy - 0.04,
        num,
        color="#FFFFFF",
        fontsize=6.6,
        fontweight="bold",
        ha="center",
        va="center",
        zorder=7,
    )


def _arrow(
    ax: plt.Axes,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    color: str = TEXT_COL,
    lw: float = 1.15,
    ms: float = 6.8,
    zorder: int = 5,
) -> None:
    ax.add_patch(
        patches.FancyArrowPatch(
            (x0, y0),
            (x1, y1),
            arrowstyle="-|>",
            mutation_scale=ms,
            linewidth=lw,
            color=color,
            shrinkA=0.0,
            shrinkB=0.0,
            zorder=zorder,
        )
    )


def _drone_icon(ax: plt.Axes, cx: float, cy: float, scale: float = 0.72) -> None:
    for dx, dy in [(-1, -1), (-1, 1), (1, -1), (1, 1)]:
        ax.plot([cx, cx + dx * scale], [cy, cy + dy * scale], color=BLUE, lw=0.95, zorder=7)
        ax.add_patch(
            patches.Circle(
                (cx + dx * scale, cy + dy * scale),
                scale * 0.42,
                facecolor="#FFFFFF",
                edgecolor=BLUE,
                lw=0.7,
                zorder=8,
            )
        )
    ax.add_patch(
        patches.FancyBboxPatch(
            (cx - scale * 0.32, cy - scale * 0.45),
            scale * 0.64,
            scale * 0.90,
            boxstyle="round,pad=0.0,rounding_size=0.20",
            facecolor=BLUE,
            edgecolor=BLUE,
            lw=0.45,
            zorder=9,
        )
    )


def _diversion_icon(ax: plt.Axes, x0: float, y0: float, w: float, h: float) -> None:
    """Mini schematic: UAV returning to base diverted mid-return to a new damage report."""
    base_x, base_y = x0 + 1.8, y0 + 1.55
    uav_x, uav_y = x0 + w * 0.54, y0 + h - 1.45
    site_x, site_y = x0 + w - 1.5, y0 + 1.75
    # Dashed return path toward base
    ax.plot([uav_x - 1.1, base_x + 0.55], [uav_y - 0.65, base_y + 0.35], color=ROAD_GREY, lw=1.05, ls="--", zorder=4)
    # Solid indigo diversion arrow from mid-return to new site
    ax.add_patch(
        patches.FancyArrowPatch(
            (uav_x + 0.9, uav_y - 0.55),
            (site_x - 0.65, site_y + 0.45),
            arrowstyle="-|>",
            mutation_scale=6.4,
            linewidth=1.25,
            color=INDIGO,
            shrinkA=0.0,
            shrinkB=0.0,
            zorder=6,
        )
    )
    ax.scatter([base_x], [base_y], s=28, marker="^", color=BLUE, zorder=6)
    ax.scatter([site_x], [site_y], s=24, color=ORANGE, edgecolor="#FFFFFF", linewidth=0.5, zorder=6)
    _drone_icon(ax, uav_x, uav_y, scale=0.64)


def _battery_icon(ax: plt.Axes, x0: float, y0: float, w: float, h: float) -> None:
    """Mini flat battery icon with charge level and 25% reserve threshold line."""
    bw, bh = w - 2.0, 4.1
    bx, by = x0 + 0.6, y0 + (h - bh) / 2.0
    # Battery terminal cap on right
    ax.add_patch(
        patches.FancyBboxPatch(
            (bx + bw, by + bh * 0.28),
            0.85,
            bh * 0.44,
            boxstyle="round,pad=0.0,rounding_size=0.18",
            facecolor=TEXT_COL,
            edgecolor="none",
            zorder=4,
        )
    )
    # Battery body outline
    _round_box(ax, bx, by, bw, bh, fc="#FFFFFF", ec=TEXT_COL, lw=0.95, rounding=0.45, zorder=4)
    # Reserve zone (25%, soft amber) and remaining charge (green)
    pad = 0.45
    inner_w, inner_h = bw - 2 * pad, bh - 2 * pad
    res_w = inner_w * 0.28
    chg_w = inner_w * 0.42
    ax.add_patch(patches.Rectangle((bx + pad, by + pad), res_w, inner_h, facecolor=AMBER, edgecolor="none", zorder=5))
    ax.add_patch(
        patches.Rectangle(
            (bx + pad + res_w + 0.2, by + pad), chg_w, inner_h, facecolor=GREEN, edgecolor="none", zorder=5
        )
    )
    # Dashed reserve threshold line
    rx = bx + pad + res_w + 0.1
    ax.plot([rx, rx], [by - 0.55, by + bh + 0.55], color=ORANGE, lw=0.95, ls="--", zorder=6)


def _place_thumb(
    ax: plt.Axes,
    img_path: Path,
    dets: list[dict[str, Any]],
    orig_w: int,
    orig_h: int,
    x0: float,
    y0: float,
    size: float,
    label: str,
) -> None:
    crop_pad = 72
    x_min, y_min = crop_pad, crop_pad
    x_max, y_max = orig_w - crop_pad, orig_h - crop_pad
    crop_w, crop_h = x_max - x_min, y_max - y_min
    with Image.open(img_path) as im:
        cropped = np.asarray(im.convert("RGB").crop((x_min, y_min, x_max, y_max)))
    ax.imshow(cropped, extent=(x0, x0 + size, y0, y0 + size), origin="upper", zorder=4, aspect="auto")
    ax.add_patch(patches.Rectangle((x0, y0), size, size, fill=False, edgecolor=TEXT_COL, linewidth=0.75, zorder=6))
    drawn = 0
    for d in dets:
        bx1, by1, bx2, by2 = d["box_xyxy"]
        ix1, iy1, ix2, iy2 = max(x_min, bx1), max(y_min, by1), min(x_max, bx2), min(y_max, by2)
        if ix2 <= ix1 + 32 or iy2 <= iy1 + 32:
            continue
        rx = x0 + ((ix1 - x_min) / crop_w) * size
        ry = y0 + (1.0 - (iy2 - y_min) / crop_h) * size
        rw = ((ix2 - ix1) / crop_w) * size
        rh = ((iy2 - iy1) / crop_h) * size
        # Thin white halo keeps detection boxes legible in black-and-white print.
        ax.add_patch(patches.Rectangle((rx, ry), rw, rh, fill=False, edgecolor="#FFFFFF", linewidth=1.55, zorder=6.8))
        ax.add_patch(patches.Rectangle((rx, ry), rw, rh, fill=False, edgecolor=DET_ORANGE, linewidth=1.10, zorder=7.2))
        drawn += 1
        if drawn >= 3:
            break
    ax.text(
        x0 + size / 2.0,
        y0 + size + 0.42,
        label,
        fontsize=6.5,
        fontweight="bold",
        color=TEXT_COL,
        ha="center",
        va="bottom",
        zorder=7,
    )


def build_figure() -> plt.Figure:
    sample_imgs = [
        HIL_SITES / "site_00_pos" / "view_0.jpg",
        HIL_SITES / "site_00_pos" / "view_1.jpg",
    ]
    det_results = _run_detector(sample_imgs)

    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial"],
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )

    fig = plt.figure(figsize=(W_MM / 25.4, H_MM / 25.4), facecolor="#FFFFFF")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0.0, W_MM)
    ax.set_ylim(-0.6, H_MM - 0.6)
    ax.set_aspect("equal")
    ax.axis("off")

    # -------------------------------------------------------------------------
    # Zone 1 (top-left): Simulated UAV Fleet (dashed blue)
    # -------------------------------------------------------------------------
    z1_x, z1_y, z1_w, z1_h = 0.35, 13.75, 55.35, 28.55
    _round_box(ax, z1_x, z1_y, z1_w, z1_h, fc=BLUE_BG, ec=BLUE, lw=1.2, ls="--", rounding=1.1, zorder=1)
    ax.text(
        z1_x + 1.3,
        40.50,
        "SIMULATED UAV FLEET  (District 1, HCMC)",
        fontsize=7.0,
        fontweight="bold",
        color=BLUE,
        ha="left",
        va="center",
        zorder=5,
    )

    # Card 1: Reports & Base (larger road map, symbol-keyed minimal labels)
    c1_x, c1_y, c1_w, c1_h = 1.35, 14.50, 15.8, 24.55
    _round_box(ax, c1_x, c1_y, c1_w, c1_h, rounding=0.85)
    _badge(ax, c1_x + 1.85, 37.35, "1", BLUE, r=1.28)
    ax.text(
        c1_x + 3.65,
        37.35,
        "Reports",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )

    # Larger road network map with report dots and base triangle
    ox, oy, ow, oh = c1_x + 1.1, 27.15, c1_w - 2.2, 8.05
    for (x0, y0), (x1, y1) in [
        [(ox + 0.45, oy + 0.9), (ox + ow - 0.55, oy + oh - 0.7)],
        [(ox + 0.55, oy + oh * 0.68), (ox + ow - 0.45, oy + oh * 0.34)],
        [(ox + ow * 0.32, oy + 0.35), (ox + ow * 0.48, oy + oh - 0.35)],
        [(ox + ow * 0.72, oy + 0.35), (ox + ow * 0.62, oy + oh - 0.4)],
    ]:
        ax.plot([x0, x1], [y0, y1], color=ROAD_GREY, lw=1.0, zorder=3)
    for px, py in [
        (ox + ow * 0.30, oy + oh * 0.62),
        (ox + ow * 0.69, oy + oh * 0.72),
        (ox + ow * 0.55, oy + oh * 0.30),
    ]:
        ax.scatter([px], [py], s=20, color=ORANGE, edgecolor="#FFFFFF", linewidth=0.55, zorder=5)
    ax.scatter([ox + ow * 0.20], [oy + oh * 0.24], s=26, marker="^", color=BLUE, zorder=5)

    # Compact symbol-keyed label under map
    ax.scatter([c1_x + 3.45], [24.65], s=17, color=ORANGE, edgecolor="#FFFFFF", linewidth=0.45, zorder=5)
    ax.text(c1_x + 4.85, 24.65, "Damage", fontsize=6.5, color=MUTED_COL, ha="left", va="center", zorder=5)

    ax.plot([c1_x + 1.4, c1_x + c1_w - 1.4], [22.15, 22.15], color=BORDER_GREY, lw=0.75, zorder=3)
    ax.scatter([c1_x + 4.35], [19.85], s=20, marker="^", color=BLUE, zorder=5)
    ax.text(
        c1_x + 5.85, 19.85, "Base", fontsize=6.6, fontweight="bold", color=TEXT_COL, ha="left", va="center", zorder=5
    )
    ax.text(c1_x + c1_w / 2.0, 16.90, "Battery swap", fontsize=6.5, color=MUTED_COL, ha="center", va="center", zorder=5)

    _arrow(ax, c1_x + c1_w, 26.8, c1_x + c1_w + 2.15, 26.8, color=BLUE, ms=6.6)

    # Card 2: Orbit (<= 8 views) with larger orbit and larger road photos
    c2_x, c2_y, c2_w, c2_h = 19.30, 14.50, 35.45, 24.55
    _round_box(ax, c2_x, c2_y, c2_w, c2_h, rounding=0.85)
    _badge(ax, c2_x + 1.85, 37.35, "2", BLUE, r=1.28)
    ax.text(
        c2_x + 3.65,
        37.35,
        "Orbit (\u2264 8 views)",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )

    # Larger orbit drawing with 8 viewpoints and quadcopter
    ocx, ocy, orad = c2_x + 5.35, 28.65, 3.85
    ax.add_patch(patches.Circle((ocx, ocy), orad, facecolor="none", edgecolor=BLUE, lw=0.95, ls="--", zorder=3))
    ax.add_patch(
        patches.Rectangle(
            (ocx - 1.15, ocy - 1.15), 2.3, 2.3, facecolor="#64748B", edgecolor=TEXT_COL, lw=0.55, zorder=3
        )
    )
    ax.plot([ocx - 0.80, ocx + 0.80], [ocy, ocy], color="#FFFFFF", lw=0.75, ls="--", zorder=4)
    for k in range(8):
        ang = np.deg2rad(145 - k * 45)
        wx, wy = ocx + orad * np.cos(ang), ocy + orad * np.sin(ang)
        if k in (0, 1):
            ax.scatter([wx], [wy], s=21, color=GREEN, edgecolor="#FFFFFF", linewidth=0.55, zorder=6)
        else:
            ax.scatter([wx], [wy], s=16, facecolor="#FFFFFF", edgecolor=ROAD_GREY, linewidth=0.8, zorder=5)
    _drone_icon(
        ax, ocx + (orad + 0.55) * np.cos(np.deg2rad(77.5)), ocy + (orad + 0.55) * np.sin(np.deg2rad(77.5)), scale=0.68
    )

    # Minimal 1-line threshold key under orbit
    ax.scatter([ocx - 3.35], [21.55], s=18, color=GREEN, edgecolor="#FFFFFF", linewidth=0.45, zorder=6)
    ax.text(ocx - 2.15, 21.55, "Strong", fontsize=6.5, color=MUTED_COL, ha="left", va="center", zorder=5)

    # Larger road photos with real NCNN detections
    thumb_sz = 10.95
    t1_x, t2_x, t_y = c2_x + 11.45, c2_x + 23.55, 21.50
    _place_thumb(
        ax, sample_imgs[0], det_results[0][0], det_results[0][1], det_results[0][2], t1_x, t_y, thumb_sz, "View 1"
    )
    _place_thumb(
        ax, sample_imgs[1], det_results[1][0], det_results[1][1], det_results[1][2], t2_x, t_y, thumb_sz, "View 2"
    )
    ax.text(
        (t1_x + t2_x + thumb_sz) / 2.0,
        17.75,
        "2 strong detections:\nend the orbit (ET)",
        fontsize=6.5,
        fontweight="bold",
        color=GREEN,
        ha="center",
        va="center",
        linespacing=1.18,
        zorder=5,
    )

    # -------------------------------------------------------------------------
    # Cross-zone Wireless Radio Link (Zone 1 -> Zone 2)
    # -------------------------------------------------------------------------
    by = 32.55
    bx0, bw = 56.6, 8.0
    ax.plot([c2_x + c2_w, bx0], [by, by], color=BLUE, lw=1.25, zorder=4)
    _round_box(ax, bx0, by - 2.45, bw, 4.9, fc=BLUE_PILL, ec=BLUE, lw=0.9, rounding=0.65, zorder=5)
    ax.text(
        bx0 + bw / 2.0,
        by + 0.04,
        "Radio\nlink",
        fontsize=6.5,
        fontweight="bold",
        color=BLUE,
        ha="center",
        va="center",
        linespacing=1.08,
        zorder=6,
    )
    for rad in (1.1, 1.8, 2.5):
        ax.add_patch(
            patches.Arc(
                (bx0 + bw / 2.0, by + 2.7),
                rad * 2.0,
                rad * 1.45,
                angle=0,
                theta1=38,
                theta2=142,
                color=GREEN,
                lw=0.95,
                zorder=5,
            )
        )
    _arrow(ax, bx0 + bw, by, 66.6, by, color=GREEN, lw=1.35, ms=7.2, zorder=6)
    ax.text(
        bx0 + bw / 2.0,
        by - 3.8,
        "40 ms",
        fontsize=6.5,
        fontweight="bold",
        color=GREEN,
        ha="center",
        va="center",
        zorder=6,
    )

    # -------------------------------------------------------------------------
    # Zone 2 (top-right): Physical Gateway (solid green)
    # -------------------------------------------------------------------------
    z2_x, z2_y, z2_w, z2_h = 65.5, 13.75, 56.15, 28.55
    _round_box(ax, z2_x, z2_y, z2_w, z2_h, fc=GREEN_BG, ec=GREEN, lw=1.3, rounding=1.1, zorder=1)
    ax.text(
        z2_x + 1.3,
        40.50,
        "PHYSICAL GATEWAY  (Pi 3B V1.2)",
        fontsize=7.0,
        fontweight="bold",
        color=GREEN,
        ha="left",
        va="center",
        zorder=5,
    )

    # Card 3: Queue (taller, more prominent slots)
    c3_x, c3_y, c3_w, c3_h = 66.6, 25.60, 16.1, 13.45
    _round_box(ax, c3_x, c3_y, c3_w, c3_h, rounding=0.85)
    _badge(ax, c3_x + 1.80, 37.35, "3", GREEN, r=1.28)
    ax.text(
        c3_x + 3.65,
        37.35,
        "Queue",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    slot_w, slot_h, slot_gap = 2.35, 3.15, 0.45
    slots_total = 5 * slot_w + 4 * slot_gap
    sx0 = c3_x + (c3_w - slots_total) / 2.0
    for idx, sc in enumerate([BLUE, AMBER, GREEN, "#FFFFFF", "#FFFFFF"]):
        sx = sx0 + idx * (slot_w + slot_gap)
        ax.add_patch(
            patches.FancyBboxPatch(
                (sx, 31.85),
                slot_w,
                slot_h,
                boxstyle="round,pad=0.0,rounding_size=0.34",
                facecolor=sc,
                edgecolor=TEXT_COL if idx < 3 else ROAD_GREY,
                lw=0.78,
                ls="-" if idx < 3 else "--",
                zorder=4,
            )
        )
    ax.text(
        c3_x + c3_w / 2.0,
        28.60,
        "One image\nat a time",
        fontsize=6.5,
        color=MUTED_COL,
        ha="center",
        va="center",
        linespacing=1.12,
        zorder=5,
    )

    _arrow(ax, c3_x + c3_w, 32.55, c3_x + c3_w + 2.1, 32.55, color=TEXT_COL, ms=6.6)

    # YOLO26n (NCNN) Worker Card (roomier 3 stacked mode bars)
    cy_x, cy_y, cy_w, cy_h = 84.8, 25.60, 35.8, 13.45
    _round_box(ax, cy_x, cy_y, cy_w, cy_h, rounding=0.85)
    ax.text(
        cy_x + 1.25,
        37.50,
        "YOLO26n (NCNN)",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    pill_x, pill_w, pill_h = cy_x + 0.85, cy_w - 1.7, 2.85
    for py, pfc, pec, ptxt in [
        (33.15, BLUE_PILL, BLUE, "640 px, 4 threads (default)"),
        (29.75, CYAN_PILL, CYAN_EDGE, "320 px, 4 threads (busy)"),
        (26.35, GREEN_PILL, GREEN, "320 px, 2 or 1 threads (warm)"),
    ]:
        _round_box(ax, pill_x, py, pill_w, pill_h, fc=pfc, ec=pec, lw=0.78, rounding=0.50, zorder=3)
        ax.text(
            pill_x + pill_w / 2.0,
            py + pill_h / 2.0 + 0.03,
            ptxt,
            fontsize=6.5,
            fontweight="bold",
            color=TEXT_COL,
            ha="center",
            va="center",
            zorder=4,
        )

    # Card 4: Adaptive-GW Controller (2 crisp rule lines, generous breathing room)
    c4_x, c4_y, c4_w, c4_h = 66.6, 14.50, 54.0, 8.05
    _round_box(ax, c4_x, c4_y, c4_w, c4_h, fc=ORANGE_BG, ec=ORANGE, lw=1.05, rounding=0.85)
    _badge(ax, c4_x + 1.80, 21.05, "4", ORANGE, r=1.24)
    ax.text(
        c4_x + 3.65,
        21.05,
        "Adaptive-GW Controller",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    bullets = [
        "\u2022 q \u2265 1 or T \u2265 72 \u00b0C: 320 px (warm: fewer threads)",
        "\u2022 Uncertain, cool and idle: repeat at 640 px",
    ]
    for i, line in enumerate(bullets):
        ax.text(
            c4_x + 1.15,
            18.40 - i * 2.45,
            line,
            fontsize=6.5,
            color=TEXT_COL,
            ha="left",
            va="center",
            zorder=5,
        )

    # Internal arrows between Queue / YOLO and Adaptive-GW Controller
    _arrow(ax, 74.65, c3_y, 74.65, c4_y + c4_h, color=MUTED_COL, lw=1.05, ms=6.6)
    ax.text(
        75.8,
        24.08,
        "q",
        fontsize=6.6,
        fontweight="bold",
        fontstyle="italic",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )

    _arrow(ax, 92.2, c4_y + c4_h, 92.2, cy_y, color=ORANGE, lw=1.1, ms=6.6)
    ax.text(
        93.3, 24.08, "size, threads", fontsize=6.5, fontweight="bold", color=ORANGE, ha="left", va="center", zorder=5
    )

    _arrow(ax, 113.5, cy_y, 113.5, c4_y + c4_h, color=GREEN, lw=1.05, ms=6.6)
    ax.text(
        114.6,
        24.08,
        "T",
        fontsize=6.6,
        fontweight="bold",
        fontstyle="italic",
        color=GREEN,
        ha="left",
        va="center",
        zorder=5,
    )

    # -------------------------------------------------------------------------
    # Zone 3 (bottom): Single-Stop Diversion Dispatcher (solid indigo)
    # -------------------------------------------------------------------------
    z3_x, z3_y, z3_w, z3_h = 2.0, -0.35, 118.0, 11.00
    _round_box(ax, z3_x, z3_y, z3_w, z3_h, fc=INDIGO_BG, ec=INDIGO, lw=1.25, rounding=1.1, zorder=1)
    _badge(ax, z3_x + 2.05, 8.98, "5", INDIGO, r=1.18)
    ax.text(
        z3_x + 3.85,
        8.98,
        "SINGLE-STOP DIVERSION DISPATCHER  (SSD)",
        fontsize=7.0,
        fontweight="bold",
        color=INDIGO,
        ha="left",
        va="center",
        zorder=5,
    )

    # Left card inside Zone 3: mini diversion schematic + minimal text
    d1_x, d1_y, d1_w, d1_h = 3.15, 0.18, 55.45, 7.12
    _round_box(ax, d1_x, d1_y, d1_w, d1_h, rounding=0.75)
    _diversion_icon(ax, d1_x + 1.4, d1_y + 0.45, 15.2, d1_h - 0.9)
    ax.plot([d1_x + 17.8, d1_x + 17.8], [d1_y + 1.0, d1_y + d1_h - 1.0], color=BORDER_GREY, lw=0.7, zorder=3)
    ax.text(
        d1_x + 19.6,
        5.95,
        "Earliest-arrival dispatch",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    ax.text(
        d1_x + 19.6,
        3.70,
        "One site at a time; can divert",
        fontsize=6.5,
        color=MUTED_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    ax.text(d1_x + 19.6, 1.50, "a UAV flying home", fontsize=6.5, color=MUTED_COL, ha="left", va="center", zorder=5)

    # Arrow from right card to left card
    _arrow(ax, 63.4, d1_y + d1_h / 2.0, d1_x + d1_w, d1_y + d1_h / 2.0, color=INDIGO, lw=1.25, ms=7.6)

    # Right card inside Zone 3: mini battery-reserve icon + minimal text
    d2_x, d2_y, d2_w, d2_h = 63.4, 0.18, 55.45, 7.12
    _round_box(ax, d2_x, d2_y, d2_w, d2_h, rounding=0.75)
    _battery_icon(ax, d2_x + 2.2, d2_y + 0.45, 12.6, d2_h - 0.9)
    ax.plot([d2_x + 16.4, d2_x + 16.4], [d2_y + 1.0, d2_y + d2_h - 1.0], color=BORDER_GREY, lw=0.7, zorder=3)
    ax.text(
        d2_x + 18.2,
        5.95,
        "Feasibility & state",
        fontsize=6.8,
        fontweight="bold",
        color=TEXT_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    ax.text(
        d2_x + 18.2,
        3.70,
        "Battery reserve & battery swap",
        fontsize=6.5,
        color=MUTED_COL,
        ha="left",
        va="center",
        zorder=5,
    )
    ax.text(
        d2_x + 18.2,
        1.50,
        "Expected queue & chip temp.",
        fontsize=6.5,
        color=MUTED_COL,
        ha="left",
        va="center",
        zorder=5,
    )

    # -------------------------------------------------------------------------
    # Cross-zone feedback arrows (Zone 3 <-> Zones 1 & 2)
    # -------------------------------------------------------------------------
    _arrow(ax, 12.5, z3_y + z3_h, 12.5, z1_y, color=INDIGO, lw=1.25, ms=7.6)
    ax.text(
        13.8, 12.20, "Assign / divert", fontsize=6.5, fontweight="bold", color=INDIGO, ha="left", va="center", zorder=6
    )

    _arrow(ax, 34.5, z1_y, 34.5, z3_y + z3_h, color=BLUE, lw=1.25, ms=7.6)
    ax.text(
        35.8, 12.20, "Dwell, battery", fontsize=6.5, fontweight="bold", color=BLUE, ha="left", va="center", zorder=6
    )

    _arrow(ax, 87.5, z2_y, 87.5, z3_y + z3_h, color=GREEN, lw=1.25, ms=7.6)
    ax.text(
        88.8, 12.20, "q, chip temp. T", fontsize=6.5, fontweight="bold", color=GREEN, ha="left", va="center", zorder=6
    )

    return fig


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fig = build_figure()
    pdf_path = OUT_DIR / "fig1_system_architecture_v2.pdf"
    png_path = OUT_DIR / "fig1_system_architecture_v2.png"
    fig.savefig(pdf_path, dpi=600)
    fig.savefig(png_path, dpi=300)
    plt.close(fig)
    print(f"Wrote {pdf_path}")
    print(f"Wrote {png_path}")


if __name__ == "__main__":
    main()

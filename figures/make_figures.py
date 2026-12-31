"""Draw Figs. 2, 3 and 4 of the paper from the saved logs, at Springer LNCS size.

Run from the repo root: python figures/make_figures.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.text import Text  # noqa: E402

from run import plot_paper_figures as ppf  # noqa: E402

OUT = Path(__file__).resolve().parent
DATA = ROOT / "runs" / "paper"
TRACE = ROOT / "runs" / "corrected" / "secondary_checks" / "fig4_trace.json"
PI_LOGS = ROOT / "runs" / "pi_logs"

_subplots, _savefig = plt.subplots, Figure.savefig


def _use_arial(fig: Figure) -> None:
    for t in fig.findobj(Text):
        t.set_fontfamily("Arial")
        t.set_math_fontfamily("stixsans")


def _axis_fonts(fig: Figure, size: float) -> None:
    for ax in fig.axes:
        ax.title.set_fontsize(size + 0.3)
        ax.xaxis.label.set_fontsize(size)
        ax.yaxis.label.set_fontsize(size)
        ax.tick_params(labelsize=size - 0.5, pad=2, length=2.5)
        ax.xaxis.labelpad = ax.yaxis.labelpad = 2
    fig.align_ylabels()


def tweak_fig2(fig: Figure) -> None:
    ax_t, ax_ht = fig.axes[0], fig.axes[1]
    handles, labels = ax_t.get_legend_handles_labels()
    ax_t.get_legend().remove()
    ax_ht.get_legend().remove()
    h2, l2 = ax_ht.get_legend_handles_labels()
    ax_ht.legend(h2[:2], l2[:2], loc="lower right", fontsize=6.5, borderpad=0.3, labelspacing=0.2, handlelength=1.4)
    ax_t.set_title("Open-air vs. sealed box (25 °C room)")
    ax_ht.set_title("Shared HTTP gateway (c=3)")
    fig.axes[2].set_xlabel("Sustained burst time (min)")
    fig.axes[3].set_xlabel("Concurrent burst time (min)")
    _axis_fonts(fig, 7.0)
    for line in fig.findobj(plt.Line2D):
        line.set_linewidth(line.get_linewidth() * 0.75)
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=4,
        fontsize=6.5,
        frameon=False,
        handlelength=1.8,
        columnspacing=1.2,
        labelspacing=0.2,
        borderaxespad=0.0,
    )
    _use_arial(fig)
    fig.tight_layout(pad=0.2, h_pad=0.4, w_pad=0.8, rect=(0, 0.115, 1, 1))


def tweak_half(fig: Figure) -> None:
    """Half-width panels, placed side by side in the paper."""
    ax = fig.axes[0]
    handles, labels = ax.get_legend_handles_labels()
    ax.get_legend().remove()
    _axis_fonts(fig, 7.0)
    for line in fig.findobj(plt.Line2D):
        line.set_linewidth(line.get_linewidth() * 0.7)
    fig.legend(
        handles,
        labels,
        loc="upper center",
        ncol=3,
        fontsize=6.3,
        frameon=False,
        handlelength=1.2,
        columnspacing=0.7,
        handletextpad=0.35,
        labelspacing=0.2,
        borderaxespad=0.0,
    )
    _use_arial(fig)
    fig.tight_layout(pad=0.2, h_pad=0.4, rect=(0, 0, 1, 0.87))


def render(tweak, size, draw) -> None:
    done: set[int] = set()

    def savefig(self, *args, **kwargs):
        if id(self) not in done:
            done.add(id(self))
            tweak(self)
        kwargs["pad_inches"] = 0.01
        return _savefig(self, *args, **kwargs)

    def subplots(*args, **kwargs):
        if size:
            kwargs["figsize"] = size
        return _subplots(*args, **kwargs)

    plt.subplots, Figure.savefig = subplots, savefig
    try:
        res = draw()
    finally:
        plt.subplots, Figure.savefig = _subplots, _savefig
    if not res:
        raise SystemExit(f"{tweak.__name__}: source data missing, nothing drawn")
    print("wrote", res[-1].name)


def main() -> None:
    ppf._apply_ieee_style()
    render(
        tweak_fig2,
        (4.80, 2.45),
        lambda: ppf.plot_pi_thermal_characterization(PI_LOGS, OUT, thermal_json=DATA / "thermal_params.json"),
    )
    render(tweak_half, (2.34, 1.95), lambda: ppf.plot_live_hil_comparison(DATA / "live_hil_100_c3_cold", OUT))
    render(tweak_half, (2.34, 1.95), lambda: ppf.plot_gateway_trace_comparison(TRACE, OUT))
    for suffix in ("pdf", "png"):
        (OUT / f"fig3_gateway_trace_comparison.{suffix}").replace(OUT / f"fig4_gateway_trace.{suffix}")
        (OUT / f"fig7_live_hil_validation.{suffix}").replace(OUT / f"fig3_live_hil_validation.{suffix}")


if __name__ == "__main__":
    main()

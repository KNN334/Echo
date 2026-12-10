"""Rebuild the README cohort figure from CAMUS sequences and original metadata."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("MPLCONFIGDIR", str(ROOT / ".work" / "matplotlib"))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def collect_statistics(data_root: Path) -> dict:
    prepared = data_root / "processed" / "camus_video"
    raw = data_root / "raw" / "camus_video"
    manifest_path = prepared / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    patients = {}
    split_counts = {split: Counter() for split in ("train", "val", "test")}
    quality = {view: Counter() for view in ("2CH", "4CH")}
    frame_counts = []
    source_digest = hashlib.sha256()

    for case in sorted(manifest["cases"], key=lambda item: item["case_id"]):
        metadata_path = prepared / (case["case_id"] + ".json")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        patient_id, view, split = (
            metadata["patient_id"], metadata["view"], metadata["split"]
        )
        config_path = raw / patient_id / ("Info_" + view + ".cfg")
        config = dict(
            line.strip().split(":", 1)
            for line in config_path.read_text(encoding="utf-8-sig").splitlines()
            if ":" in line
        )
        config = {key.strip(): value.strip() for key, value in config.items()}
        for source in (metadata_path, config_path):
            source_digest.update(source.relative_to(data_root).as_posix().encode())
            source_digest.update(hashlib.sha256(source.read_bytes()).digest())

        frames = metadata["frame_count"]
        labeled_frames = metadata["labeled_frames"]
        assert metadata["case_id"] == case["case_id"]
        assert (patient_id, view, split, frames) == (
            case["patient_id"], case["view"], case["split"], case["frame_count"],
        )
        assert int(config["NbFrame"]) == frames
        assert set(labeled_frames) == set(case["labeled_frames"]) == {0, frames - 1}
        assert metadata["phases"] == {phase: int(config[phase]) - 1 for phase in ("ED", "ES")}
        assert metadata["sequence_type"] == "half_sequence"
        assert not metadata["complete_cycle_verified"]
        assert config["ImageQuality"] in ("Good", "Medium", "Poor")
        ef = float(config["EF"])
        assert np.isfinite(ef) and 0 <= ef <= 100

        patient = patients.setdefault(patient_id, {"split": split, "ef": ef, "views": []})
        assert patient["split"] == split and patient["ef"] == ef
        assert view not in patient["views"]
        patient["views"].append(view)
        split_counts[split].update({view: 1, "cines": 1, "frames": frames,
                                    "labeled_frames": len(labeled_frames)})
        quality[view][config["ImageQuality"]] += 1
        frame_counts.append(frames)

    assert len(patients) == manifest["patients"]
    for patient in patients.values():
        assert set(patient["views"]) == {"2CH", "4CH"}
        split_counts[patient["split"]]["patients"] += 1

    ef_counts = Counter()
    for patient in patients.values():
        ef = patient["ef"]
        group = "ge_50" if ef >= 50 else "40_to_50" if ef >= 40 else "lt_40"
        ef_counts[group] += 1
    total = sum(split_counts.values(), Counter())
    return {
        "dataset": "CAMUS",
        "paper_doi": "10.1109/TMI.2019.2900516",
        "license": "CC BY-NC-SA 4.0",
        "counting_units": {"ef": "one record per patient, checked across views",
                           "image_quality": "one record per cine and view"},
        "splits": {split: dict(counts) for split, counts in split_counts.items()},
        "total": dict(total),
        "unlabeled_frames": total["frames"] - total["labeled_frames"],
        "frames_per_cine": {"minimum": min(frame_counts), "maximum": max(frame_counts),
                            "mean": float(np.mean(frame_counts))},
        "ef_groups": dict(ef_counts),
        "image_quality": {view: dict(counts) for view, counts in quality.items()},
        "sequence_type": "half_sequence",
        "verified_complete_cycles": 0,
        "provenance": {
            "manifest": "processed/camus_video/manifest.json",
            "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            "case_and_config_files_checked": 2 * len(manifest["cases"]),
            "case_and_config_digest_sha256": source_digest.hexdigest(),
            "digest_rule": "sorted case ID; relative POSIX path then SHA-256 bytes for case JSON and view CFG",
        },
    }


def plot_overview(statistics: dict, output: Path, alignment_auditor: Path | None) -> None:
    plt.style.use(ROOT / "style" / "paper.mplstyle")
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
                         "font.size": 9, "axes.labelsize": 9, "xtick.labelsize": 8,
                         "ytick.labelsize": 9, "legend.fontsize": 8,
                         "pdf.fonttype": 42, "svg.fonttype": "none",
                         "svg.hashsalt": "camus_dataset_overview"})
    fig = plt.figure(figsize=(183 / 25.4, 146 / 25.4), facecolor="white")
    fig.text(0.5, 0.95, "CAMUS dataset overview", ha="center", fontsize=13,
             fontweight="bold")
    table = fig.add_axes((0.055, 0.69, 0.89, 0.21))
    table.set(xlim=(0, 6), ylim=(0, 1))
    table.axis("off")
    for y, linewidth in ((0.96, 1.2), (0.47, 0.65), (0.08, 1.2)):
        table.plot((0, 6), (y, y), color="#222222", linewidth=linewidth)
    headers = ("Patients", "A2C\ncines", "A4C\ncines", "Total\ncines",
               "Total\nframes", "Expert-labeled\nframes")
    totals = statistics["total"]
    values = (totals["patients"], totals["2CH"], totals["4CH"], totals["cines"],
              totals["frames"], totals["labeled_frames"])
    for index, (header, value) in enumerate(zip(headers, values)):
        table.text(index + 0.5, 0.71, header, ha="center", va="center", fontsize=8.5)
        table.text(index + 0.5, 0.27, f"{value:,}", ha="center", va="center",
                   fontsize=11)

    donut = fig.add_axes((0.055, 0.20, 0.40, 0.40))
    bars = fig.add_axes((0.60, 0.20, 0.345, 0.40))
    for axis, letter, title in ((donut, "a", "Patient EF distribution"),
                                (bars, "b", "Image quality by view")):
        axis.annotate(letter, (0, 1), xycoords="axes fraction", xytext=(0, 15),
                      textcoords="offset points", fontweight="bold", fontsize=10)
        axis.annotate(title, (0, 1), xycoords="axes fraction", xytext=(12, 15),
                      textcoords="offset points", fontsize=9)

    ef_values = [statistics["ef_groups"][key] for key in ("ge_50", "40_to_50", "lt_40")]
    ef_colors = ("#D5D0E7", "#CCE2EB", "#D8E9D2")
    wedges, _, _ = donut.pie(
        ef_values, colors=ef_colors, startangle=90, counterclock=False,
        wedgeprops={"width": 0.39, "linewidth": 0},
        autopct="%1.1f%%", pctdistance=0.80, textprops={"fontsize": 9},
    )
    width, height = fig.get_size_inches()
    half_width = 1.25 * width / height
    donut.set(xlim=(-half_width, half_width), ylim=(-1.25, 1.25),
              aspect="equal", adjustable="box")
    donut.text(0, 0.10, f"{totals['patients']:,}", ha="center", fontsize=19,
               fontweight="bold")
    donut.text(0, -0.15, "patients", ha="center", fontsize=9)
    labels = ("EF ≥ 50%", "40% ≤ EF < 50%", "EF < 40%")
    donut.legend(wedges, [f"{label}  (n = {count})" for label, count in zip(labels, ef_values)],
                 loc="upper center", bbox_to_anchor=(0.5, -0.10), handlelength=1.2,
                 labelspacing=0.65)

    qualities = ("Good", "Medium", "Poor")
    positions = np.arange(len(qualities))
    height = 0.28
    for offset, view, display, color in ((-height / 2, "2CH", "A2C", "#D5D0E7"),
                                         (height / 2, "4CH", "A4C", "#CCE2EB")):
        counts = [statistics["image_quality"][view][quality] for quality in qualities]
        rectangles = bars.barh(positions + offset, counts, height=height,
                                label=display, color=color)
        bars.bar_label(rectangles, padding=4, fontsize=8)
    bars.set(yticks=positions, yticklabels=qualities, xlim=(0, 340),
             xticks=(0, 100, 200, 300), xlabel="Number of cines")
    bars.invert_yaxis()
    bars.tick_params(axis="y", length=0, pad=7)
    bars.spines["left"].set_visible(False)
    bars.legend(loc="upper center", bbox_to_anchor=(0.5, -0.23), ncol=2,
                 handlelength=1.2, columnspacing=1.5)
    fig.canvas.draw()

    if alignment_auditor:
        sys.path.insert(0, str(alignment_auditor))
        from audit_panel_alignment import require_matplotlib_panel_alignment

        require_matplotlib_panel_alignment(
            fig, json_out=output / "panel_alignment.json", exclude_axes=[table],
            panel_ids={donut: "a", bars: "b"}, row_groups=[["a", "b"]],
            require_panel_labels=True, strict=True,
        )
    svg_path = output / "camus_dataset_overview.svg"
    fig.savefig(svg_path, facecolor="white", metadata={"Date": None})
    svg_lines = svg_path.read_text(encoding="utf-8").splitlines()
    svg_path.write_text("\n".join(line.rstrip() for line in svg_lines) + "\n",
                        encoding="utf-8", newline="\n")
    fig.savefig(output / "camus_dataset_overview.pdf", facecolor="white",
                metadata={"CreationDate": None})
    fig.savefig(output / "camus_dataset_overview.png", dpi=600, facecolor="white")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "reports" / "dataset_overview")
    parser.add_argument("--alignment-auditor", type=Path)
    args = parser.parse_args()
    statistics = collect_statistics(args.data_root)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "dataset_statistics.json").write_text(
        json.dumps(statistics, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8", newline="\n",
    )
    plot_overview(statistics, args.output_dir, args.alignment_auditor)
    print(json.dumps({"total": statistics["total"], "ef_groups": statistics["ef_groups"],
                      "image_quality": statistics["image_quality"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

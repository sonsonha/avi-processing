"""Build grouped AVI demo videos from timestamp ranges.

The script cuts source AVI segments with ffmpeg stream copy mode and then
concatenates the clips per group, preserving the original encoded streams.
"""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


REQUIRED_COLUMNS = {"group", "source_video", "start", "end", "id"}
REPORT_COLUMNS = [
    "id",
    "group",
    "source_video",
    "start",
    "end",
    "duration_sec",
    "clip_path",
    "status",
    "error",
]


@dataclass(frozen=True)
class PlanRow:
    row_number: int
    clip_id: str
    group: str
    source_video: str
    start: str
    end: str
    start_sec: float
    end_sec: float
    duration_sec: float
    source_path: Path


@dataclass
class ReportRow:
    clip_id: str
    group: str
    source_video: str
    start: str
    end: str
    duration_sec: float | None
    clip_path: Path | None
    status: str
    error: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cut timestamp ranges from AVI videos and build grouped demo AVI files."
    )
    parser.add_argument("--csv", required=True, help="Path to the CSV timestamp plan.")
    parser.add_argument(
        "--video-root",
        required=True,
        help="Directory containing source .avi files referenced by the CSV.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory where clips, concat lists, reports, and demo videos are written.",
    )
    parser.add_argument(
        "--ffmpeg",
        default="ffmpeg",
        help='ffmpeg binary path. Default: "ffmpeg"',
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing clip and demo video outputs.",
    )
    return parser.parse_args()


def parse_timestamp(value: str) -> float:
    text = value.strip()
    if not text:
        raise ValueError("timestamp is empty")

    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        seconds = float(text)
        if seconds < 0:
            raise ValueError("timestamp cannot be negative")
        return seconds

    parts = text.split(":")
    if len(parts) not in {2, 3}:
        raise ValueError(
            "timestamp must be HH:MM:SS, HH:MM:SS.mmm, MM:SS, or seconds"
        )

    try:
        numbers = [
            float(part) if index == len(parts) - 1 else int(part)
            for index, part in enumerate(parts)
        ]
    except ValueError as exc:
        raise ValueError(f"invalid timestamp: {value}") from exc

    if any(number < 0 for number in numbers):
        raise ValueError("timestamp cannot be negative")

    if len(parts) == 2:
        minutes, seconds = numbers
        hours = 0
    else:
        hours, minutes, seconds = numbers

    if minutes >= 60:
        raise ValueError("minutes must be less than 60")
    if seconds >= 60:
        raise ValueError("seconds must be less than 60")

    return float(hours * 3600 + minutes * 60 + seconds)


def validate_row(row: dict[str, str], row_number: int, video_root: Path) -> PlanRow:
    group = row.get("group", "").strip()
    source_video = row.get("source_video", "").strip()
    start = row.get("start", "").strip()
    end = row.get("end", "").strip()
    clip_id = row.get("id", "").strip()

    if not group:
        raise ValueError("group is empty")
    if not source_video:
        raise ValueError("source_video is empty")
    if not clip_id:
        raise ValueError("id is empty")

    start_sec = parse_timestamp(start)
    end_sec = parse_timestamp(end)
    if end_sec <= start_sec:
        raise ValueError("end must be greater than start")

    source_path = video_root / source_video
    if not source_path.exists():
        raise FileNotFoundError(f"source video not found: {source_path}")
    if not source_path.is_file():
        raise ValueError(f"source video is not a file: {source_path}")

    return PlanRow(
        row_number=row_number,
        clip_id=clip_id,
        group=group,
        source_video=source_video,
        start=start,
        end=end,
        start_sec=start_sec,
        end_sec=end_sec,
        duration_sec=end_sec - start_sec,
        source_path=source_path,
    )


def load_plan(csv_path: Path, video_root: Path) -> tuple[list[PlanRow], list[ReportRow]]:
    if not csv_path.exists():
        raise SystemExit(f"Error: CSV file not found: {csv_path}")
    if not csv_path.is_file():
        raise SystemExit(f"Error: CSV path is not a file: {csv_path}")
    if not video_root.exists():
        raise SystemExit(f"Error: video root not found: {video_root}")
    if not video_root.is_dir():
        raise SystemExit(f"Error: video root is not a directory: {video_root}")

    valid_rows: list[PlanRow] = []
    report_rows: list[ReportRow] = []

    with csv_path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or [])
        missing_columns = sorted(REQUIRED_COLUMNS - fieldnames)
        if missing_columns:
            raise SystemExit(
                "Error: missing required CSV columns: " + ", ".join(missing_columns)
            )

        for row_number, row in enumerate(reader, start=2):
            row_data = {
                key: (value or "") for key, value in row.items() if key is not None
            }
            try:
                plan_row = validate_row(row_data, row_number, video_root)
            except (FileNotFoundError, ValueError) as exc:
                report_rows.append(
                    ReportRow(
                        clip_id=row_data.get("id", "").strip(),
                        group=row_data.get("group", "").strip(),
                        source_video=row_data.get("source_video", "").strip(),
                        start=row_data.get("start", "").strip(),
                        end=row_data.get("end", "").strip(),
                        duration_sec=None,
                        clip_path=None,
                        status="invalid",
                        error=f"row {row_number}: {exc}",
                    )
                )
                continue

            valid_rows.append(plan_row)

    valid_rows.sort(key=lambda row: (row.group, row.source_video, row.start_sec))
    return valid_rows, report_rows


def safe_filename_part(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    return cleaned.strip("._") or "unnamed"


def clip_output_path(row: PlanRow, output_dir: Path) -> Path:
    source_name = safe_filename_part(Path(row.source_video).name)
    start = safe_filename_part(row.start)
    end = safe_filename_part(row.end)
    filename = f"{safe_filename_part(row.clip_id)}_{source_name}_{start}_{end}.avi"
    return output_dir / "clips" / safe_filename_part(row.group) / filename


def cut_clip(
    ffmpeg: str,
    row: PlanRow,
    clip_path: Path,
    overwrite: bool,
) -> None:
    clip_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y" if overwrite else "-n",
        "-ss",
        row.start,
        "-to",
        row.end,
        "-i",
        str(row.source_path),
        "-c",
        "copy",
        str(clip_path),
    ]
    print(f"Cutting {row.clip_id}: {row.source_video} {row.start}-{row.end}", flush=True)
    subprocess.run(command, check=True)


def quote_concat_path(path: Path) -> str:
    return str(path.resolve()).replace("'", "'\\''")


def write_concat_file(group: str, clip_paths: list[Path], output_dir: Path) -> Path:
    concat_dir = output_dir / "concat_lists"
    concat_dir.mkdir(parents=True, exist_ok=True)
    concat_path = concat_dir / f"{safe_filename_part(group)}.txt"
    lines = [f"file '{quote_concat_path(path)}'" for path in clip_paths]
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return concat_path


def concat_group(
    ffmpeg: str,
    group: str,
    concat_list_path: Path,
    output_dir: Path,
    overwrite: bool,
) -> Path:
    output_path = output_dir / f"{safe_filename_part(group)}.avi"
    command = [
        ffmpeg,
        "-y" if overwrite else "-n",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list_path),
        "-c",
        "copy",
        str(output_path),
    ]
    print(f"Concatenating group {group}: {output_path}", flush=True)
    subprocess.run(command, check=True)
    return output_path


def write_report(report_path: Path, rows: list[ReportRow]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REPORT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "id": row.clip_id,
                    "group": row.group,
                    "source_video": row.source_video,
                    "start": row.start,
                    "end": row.end,
                    "duration_sec": (
                        f"{row.duration_sec:.3f}" if row.duration_sec is not None else ""
                    ),
                    "clip_path": str(row.clip_path) if row.clip_path else "",
                    "status": row.status,
                    "error": row.error,
                }
            )


def build_demo_videos(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    video_root = Path(args.video_root)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    valid_rows, report_rows = load_plan(csv_path, video_root)
    if not valid_rows:
        write_report(output_dir / "cut_report.csv", report_rows)
        print("No valid rows to process. Wrote validation report.")
        return 1

    grouped_clips: dict[str, list[Path]] = {}

    for row in valid_rows:
        clip_path = clip_output_path(row, output_dir)
        try:
            cut_clip(args.ffmpeg, row, clip_path, args.overwrite)
            report_rows.append(
                ReportRow(
                    clip_id=row.clip_id,
                    group=row.group,
                    source_video=row.source_video,
                    start=row.start,
                    end=row.end,
                    duration_sec=row.duration_sec,
                    clip_path=clip_path,
                    status="cut",
                    error="",
                )
            )
            grouped_clips.setdefault(row.group, []).append(clip_path)
        except subprocess.CalledProcessError as exc:
            report_rows.append(
                ReportRow(
                    clip_id=row.clip_id,
                    group=row.group,
                    source_video=row.source_video,
                    start=row.start,
                    end=row.end,
                    duration_sec=row.duration_sec,
                    clip_path=clip_path,
                    status="error",
                    error=f"ffmpeg cut failed with exit code {exc.returncode}",
                )
            )

    for group, clip_paths in grouped_clips.items():
        if not clip_paths:
            continue
        try:
            concat_list_path = write_concat_file(group, clip_paths, output_dir)
            concat_group(args.ffmpeg, group, concat_list_path, output_dir, args.overwrite)
        except subprocess.CalledProcessError as exc:
            error = f"ffmpeg concat failed with exit code {exc.returncode}"
            print(f"Error: group {group}: {error}")
            for report_row in report_rows:
                if report_row.group == group and report_row.status == "cut":
                    report_row.status = "error"
                    report_row.error = error

    report_rows.sort(
        key=lambda row: (row.group, row.source_video, row.start, row.clip_id)
    )
    write_report(output_dir / "cut_report.csv", report_rows)
    print(f"Wrote report: {output_dir / 'cut_report.csv'}")
    print("Done.")
    return 0


def main() -> None:
    args = parse_args()
    raise SystemExit(build_demo_videos(args))


if __name__ == "__main__":
    main()

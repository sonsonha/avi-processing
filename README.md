# Rover AVI Processing

Utilities for cutting source rover AVI videos into grouped demo videos without
re-encoding.

## Demo Video Cutting

`scripts/build_demo_videos.py` reads a CSV cut plan, cuts timestamp ranges from
source AVI files, and concatenates the clips into one AVI demo per `group`.

Example:

```bash
python scripts/build_demo_videos.py \
  --csv examples/demo_cut_plan.csv \
  --video-root data/source_videos \
  --output-dir outputs/demo_videos \
  --overwrite
```

Expected output:

```text
outputs/demo_videos/
  01_baseline.avi
  02_hard_cases.avi
  03_unknown_objects.avi
  04_negative_scenes.avi
  cut_report.csv
  clips/
    01_baseline/
    02_hard_cases/
    03_unknown_objects/
    04_negative_scenes/
```

### CSV Format

Required columns:

```text
group,source_video,start,end,id
```

Optional columns:

```text
scenario,objects,note,priority
```

The `group` column decides which final demo video receives the clip. For
example, rows with `group=01_baseline` are concatenated into
`outputs/demo_videos/01_baseline.avi`.

Supported timestamp formats:

```text
HH:MM:SS
HH:MM:SS.mmm
MM:SS
seconds as number, for example 124.5
```

### Quality Preservation

The tool uses ffmpeg stream copy mode for cutting and concatenation:

```text
-c copy
```

It does not re-encode video, so output stays AVI and preserves the original
encoded video/audio streams.

Because stream-copy cuts usually align to nearby keyframes, small timestamp
drift is expected. Frame-perfect cutting is not guaranteed.

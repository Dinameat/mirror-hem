# MirrorHem

**Where does a 72 cm shirt end on a 168 cm body?** With the example measurements in this repository, its hem sits **65.4 cm above the floor**, about 17.5 cm above the knee. In the example portrait that corresponds to pixel row **1120.3**.

MirrorHem estimates the heights of hems, cuffs and trouser legs from three CSV tables. It outputs text, JSON or transparent SVG. The inputs describe a standing person and an image frame numerically. All examples are synthetic.

Created by **Dina Torabi** · [@Dinameat](https://github.com/Dinameat) · [dinacloset.com](https://dinacloset.com) · [GPL-3.0-or-later](LICENSE)

![Detail of the simulated shirt overlay. The sleeve cuff is at row 1019.4 and the hem is at row 1120.3.](examples/ava-detail.svg)

[Full overlay](examples/ava-shirt.svg) · [JSON for the same example](examples/ava-shirt.json) · [Column definitions and formulas](data/data_dictionary.md) · [Changes in 0.1.1](CHANGELOG.md)

## شروع سریع

این ابزار با پایتون ۳٫۹ یا جدیدتر و کتابخانهٔ استاندارد اجرا می‌شود. از پوشه‌ای که پوشهٔ `mirror-hem` داخل آن است، دستورهای زیر را اجرا کنید. اگر از قبل داخل پوشهٔ پروژه هستید، از دستور دوم شروع کنید.

```bash
cd mirror-hem
python3 mirror_hem.py summary
python3 mirror_hem.py edges Ava G01 FR_01 --size M
python3 mirror_hem.py svg Ava G01 FR_01 --size M --out hem.svg
python3 -m unittest discover -s tests -v
```

فایل `hem.svg` را در مرورگر باز کنید. دو خط افقی محل تقریبی سرآستین و پایین پیراهن را نشان می‌دهند. خط‌ها روی زمینهٔ شفاف رسم می‌شوند. برنامه عکس یا ویدئو نمی‌خواند و اندازهٔ مناسب لباس را تعیین نمی‌کند.

عدد ۸۰٫۴ درصد در گزارش نمونه، سهم خط‌هایی است که کامل داخل کادر قرار دارند. از این عدد نمی‌توان دقت پرو یا کیفیت تن‌خور را نتیجه گرفت.

## Run locally

Use Python 3.9+ from the project directory. A maintained Python release is recommended. Running the script requires only the standard library. The source checkout works offline.

```bash
python3 mirror_hem.py edges Ava G01 FR_01 --size M
```

```text
Ava (BP_01) wearing linen shirt (G01) size M on portrait 1080x1920 (FR_01) — 9.17 px/cm
  hem                65.4 cm from the floor  (72 cm from shoulder line)  screen_y 0.6106  y   1120.3 px  inside
      17.5 cm above knee level
  sleeve cuff        76.4 cm from the floor  (61 cm from shoulder line)  screen_y 0.5451  y   1019.4 px  inside
      3 cm below wrist level
```

You can also install the command in an activated virtual environment.

```bash
python3 -m pip install .
mirror-hem summary
mirror-hem --json edges Ava "linen shirt" "portrait 1080x1920" --size M
mirror-hem svg Nora G04 FR_06 --size XL --out trousers.svg
```

The wheel includes all three example tables. A source build needs setuptools 77.0.3 or later and may download build tools. There are no third-party runtime dependencies.

## Commands

| Command | Output |
| --- | --- |
| `profiles` | Synthetic body measurements |
| `frames` | Canvas dimensions and body spans |
| `garments` | Measurements for each garment and size |
| `summary` | Counts, clipping, off-body edges and the frame with the fewest visible lines. JSON also includes every frame's totals. |
| `edges PROFILE GARMENT FRAME [--size SIZE]` | Placement, nearest landmark or wrist, and clipping for each edge |
| `svg PROFILE GARMENT FRAME [--size SIZE] [--out PATH]` | Transparent overlay, printed to stdout or saved with `--out` |

- A lookup accepts an ID or a name. Surrounding whitespace and case are ignored. IDs take precedence over names. If a name matches multiple IDs, use the ID.
- Omitting `--size` selects row `count // 2` within the garment, in CSV order. For XS, S, M, L, XL this gives M. The choice is independent of the body.
- Global options `--profiles PATH`, `--frames PATH`, `--garments PATH` and `--json` work before or after a command. Put `--size` after `edges` or `svg`. Only `svg` accepts `--out`, after the command name.
- `svg --json` includes the placement fields, `svg` and `output_path` (null when writing to stdout). Use a new path or an existing .svg file. The program refuses to overwrite a loaded CSV or its own script.
- A successful command exits with 0. Incorrect command syntax exits with 1. Data, lookup and export errors exit with 2 and a message on stderr.

### Selecting data

Each explicit input path wins. Otherwise a valid `MIRROR_HEM_DATA_DIR` takes precedence. It can name a directory containing `data/garments.csv` or the directory containing `garments.csv` itself. An unrecognised directory is ignored.

From source, MirrorHem first looks for `data/` beside the script, then in the working directory. When installed, it looks for `data/` in the working directory before falling back to the packaged examples. Directory discovery checks for `garments.csv`. Individual listing commands read only the requested table. To use a single custom table, pass its path explicitly.

```bash
python3 mirror_hem.py profiles --profiles data/body_profiles.csv
python3 mirror_hem.py edges Mina G03 FR_04 --size L --json
python3 mirror_hem.py summary --json
```

## From centimetres to pixels

| Quantity | Calculation |
| --- | --- |
| Estimated shoulder height | `0.818 × height_cm` |
| Shirt or dress hem | `shoulder height − length_cm` |
| Sleeve cuff | `shoulder height − sleeve_cm` |
| Distance above wrist | `arm_cm − sleeve_cm` |
| Trouser hem | `body inseam − garment inseam` |
| Scale | `(floor_y_px − head_top_y_px) / height_cm` |
| Pixel row | `floor_y_px − edge height × scale` |
| Horizontal endpoints | `center_x_px ± shoulder_cm × scale / 2` |

The coordinate origin is the upper left of the frame. **`screen_y` is relative to the body span**. Use `y_px / frame.height_px` for a fraction of the full image height. In the opening example the hem has `screen_y = 0.6106`, while its image fraction is about `0.5835`.

The `edges` and `svg` JSON include `line_x_px.left` and `line_x_px.right` for all edges in a placement. They are calculated from the original CSV measurements. Use these values when reproducing the line from JSON. Public measurements are rounded.

An edge is `inside` if its centre stroke lies within the inclusive canvas bounds along its entire length, before display rounding. The line can cross more than one boundary. The dot radius, stroke thickness and text are excluded from this test. An edge is `on_body` if its height lies between the floor and the top of the head. These flags describe different properties.

### Reading the SVG

Dashed lines run across the model's assumed shoulder width. Each has a centre dot and a caption. The renderer chooses the wider margin, reduces the type size when necessary and separates nearby captions. For narrow frames it uses a centred band. Captions for vertically cropped edges move inside the canvas and identify the direction. The lines keep their calculated positions. Fonts and extremely small canvases can affect legibility.

## Tests and example data

```bash
python3 -m unittest discover -s tests -v
```

The 122 tests include an independent rational-arithmetic check of every example placement, JSON and SVG output, exact boundaries, file protection and input errors. The GitHub workflow also installs the command and runs it from a clean directory.

Four profiles × twenty garment-size rows × six frames give 480 placements. Shirts and jackets contribute both a hem and a cuff.

| Frame | Inside | Clipped | Explanation |
| --- | ---: | ---: | --- |
| FR_01, FR_02, FR_03 | 360 | 0 | All 120 lines fit in each frame |
| FR_04 | 0 | 120 | The left endpoint leaves the canvas |
| FR_05 | 119 | 1 | Mina's XL trouser hem falls below the cropped frame |
| FR_06 | 100 | 20 | All trouser hems lie below the frame |
| **Total** | **579** | **141** | **720 edges** |

Seven trouser measurements extend below floor level in each of six frames, giving 42 off-body edges. The 80.4% figure in the summary measures visibility for these particular examples.

## Scope

MirrorHem follows MirrorMap and MirrorOverlay. It uses fixed landmark fractions and assumes both arms hang straight down. It has no camera input, pose estimation, segmentation, pattern geometry, fabric simulation or fit recommendation. It cannot infer garment appearance, body shape or real-world accuracy from the supplied data.

## Author and license

Created by [Dina Torabi](https://github.com/Dinameat). Please retain the attribution and link to [the project](https://github.com/Dinameat/mirror-hem) when adapting it. See [NOTICE](NOTICE), [LICENSE](LICENSE) and [the change log](CHANGELOG.md).

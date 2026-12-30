# MirrorHem data dictionary

All measurements, profiles and frame descriptions in this folder are synthetic. Units are centimetres for lengths and pixels for image coordinates. The landmark ratios are illustrative assumptions from the MirrorMap examples.

## CSV conventions

Use comma-separated UTF-8 text with a header. A byte-order mark and CRLF endings are supported. Header names must be unique and match the required names exactly. Headers may be reordered. Every data row must match the header width, including any extra columns. Extra column values are ignored.

- Values are stripped of surrounding whitespace. Required text fields cannot be blank. Required columns must contain XML-compatible characters.
- Measurements are positive finite decimals. Scientific notation is accepted. The adjusted exponent must be between −50 and 50 and the coefficient must have at most 100 digits. Separators such as underscores are rejected.
- Pixel values use up to 24 ASCII digits with an optional leading minus. Decimal points and plus signs are rejected.
- IDs are unique within each table except for rows describing sizes of the same garment. Two IDs that differ only by case conflict. A lookup tries an ID before a name and ignores case and surrounding spaces. A name shared by multiple IDs requires selection by ID.
- Every table that a command reads needs at least one data row.

## Body profiles

Each row of [body_profiles.csv](body_profiles.csv) describes one standing person with arms down. The extra bust, waist and hip measurements in the example file are ignored.

| Column | Meaning and constraints |
| --- | --- |
| `profile_id` | Unique identifier such as BP_01 |
| `profile_name` | Display name such as Ava |
| `height_cm` | Stature measured from floor to crown |
| `shoulder_cm` | Width across the shoulders |
| `arm_cm` | Shoulder to wrist, strictly below 0.818 times stature |
| `inseam_cm` | Crotch to floor, strictly below 0.530 times stature |

## Frames

Each row of [frames.csv](frames.csv) defines one canvas. The origin is at the upper left. Horizontal coordinates grow to the right, vertical coordinates grow downwards.

| Column | Meaning and constraints |
| --- | --- |
| `frame_id` | Unique identifier such as FR_01 |
| `frame_name` | Descriptive name |
| `width_px`, `height_px` | Positive width and height |
| `head_top_y_px` | Row of the crown, strictly less than both floor row and frame height. Negative values model a cropped head. |
| `floor_y_px` | Positive row of the floor below the crown. Values beyond frame height model cropped feet. |
| `center_x_px` | Body centre in the inclusive interval from 0 to frame width |

## Garments

Each row of [garments.csv](garments.csv) describes one garment in one size.

| Column | Meaning and constraints |
| --- | --- |
| `garment_id` | Identifier shared by all sizes of one design |
| `garment_name` | Same text across all sizes of this ID |
| `garment_type` | Same type across all sizes, stored in lowercase |
| `size` | Unique within the ID ignoring case |
| `length_cm` | Shoulder line down to hem, optional |
| `sleeve_cm` | Shoulder line down to cuff, optional |
| `inseam_cm` | Crotch down to trouser hem, optional |

Give at least one length. All sizes of a design must supply the same set of measurements. The populated columns determine which edges appear. If no size is given, MirrorHem selects the zero-based row at `count // 2` in CSV order for this garment. For four entries it selects the third.

## Body coordinates

The estimated height of each landmark is the stature multiplied by its fraction.

| Landmark | Fraction |
| --- | ---: |
| `top_of_head` | 1.000 |
| `shoulder` | 0.818 |
| `bust` | 0.720 |
| `waist` | 0.620 |
| `hip` | 0.530 |
| `knee` | 0.285 |
| `ankle` | 0.039 |
| `floor` | 0.000 |

The shoulder height minus the garment length gives the hem height. Subtract the sleeve length from shoulder height for the cuff, or the arm length for the wrist. The body inseam minus the garment inseam gives the trouser hem height.

For hems and trouser legs, the closest landmark wins. Ties go to the lower landmark. An absolute gap up to and including 1.5 cm gives an “at” description. Otherwise the program reports the distance and direction. An off-body hem is described relative to the floor or crown. A gap below the floor smaller than 0.05 cm is written as `<0.1 cm below the floor` even though its decimal height rounds to zero.

For a cuff, the description always compares the cuff with the wrist using the same tolerance. A positive `vs_wrist_cm` means the cuff is above the wrist. The cuff has no landmark pair.

## Image coordinates

Let H denote stature, E the edge height, B the body span in pixels and S the shoulder width. MirrorHem uses decimal calculations and rounds half up for reporting. The row is calculated from a single numerator to avoid reusing a rounded ratio.

| Quantity | Expression | Report precision |
| --- | --- | --- |
| B | `floor_y_px − head_top_y_px` | Whole pixel |
| `px_per_cm` | `B / H` | 0.01 |
| `screen_y` | `(H − E) / H` | 0.0001 |
| `y_px` | `(floor_y_px × H − E × B) / H` | 0.1 px |
| `line_x_px.left` | `center_x_px − S × B / (2 × H)` | 0.1 px |
| `line_x_px.right` | `center_x_px + S × B / (2 × H)` | 0.1 px |

Both endpoints must be in the canvas. A line exactly on a boundary counts as inside. The test uses unrounded values, so a rounded coordinate on a boundary can still be marked clipped. The line's thickness, dot radius and caption are excluded. Changing a caption's position never changes the reported edge.

## JSON output

The `edges` and `svg` commands provide `profile`, `garment`, `frame`, `px_per_cm`, `line_x_px` and an `edges` array. The top-level `line_x_px` values apply to every edge in a placement. They preserve the source calculation at display precision. Public measurement fields are rounded to 0.1 cm. The `svg` command adds the document string in `svg` and the path or null in `output_path`.

| Edge field | Meaning |
| --- | --- |
| `edge` | `hem`, `cuff` or `leg` |
| `label` | Human-readable edge name |
| `measurement_cm` | Length used for this edge |
| `reference` | Shoulder line for hem and cuff, crotch for leg |
| `height_from_floor_cm` | Signed height, negative below floor |
| `where` | Descriptive position |
| `between` | Lower and upper neighbours, or null for a cuff or off-body edge. At the knee the pair is ankle and knee. At the floor the pair is floor and ankle. |
| `on_body` | True for heights from zero through stature, inclusive |
| `screen_y` | Fraction of the body span from crown to floor |
| `y_px` | Frame row measured from the top of the image |
| `inside` | True when the full segment lies in the canvas |
| `clipped` | Sides crossed, ordered top, bottom, left, right |
| `vs_wrist_cm` | Cuff height minus wrist height, provided only for cuffs |

The `summary` command counts all combinations of profiles, garment rows and frames. `per_edge` groups the counts by edge type and `per_frame` lists the total and visible counts in each frame. `inside_pct` is the visible fraction expressed as a percentage to one decimal. The frame with the fewest visible lines is `tightest_frame`, with ties broken by ascending frame ID. Each frame has the same number of candidate edges.

## Errors

A syntax mistake exits with 1. Missing or malformed inputs, unknown or ambiguous lookups, invalid sizes and unsuccessful exports exit with 2. Data errors go to stderr with an `Error:` prefix. Malformed record messages include the physical ending line when available. Output cannot replace a loaded input file, the running script or an existing file without the .svg extension.

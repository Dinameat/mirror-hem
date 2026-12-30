# Changes

## 0.1.1 • 2026-12-30

- Compute vertical coordinates from a single numerator and compare it to the frame bounds before division. This preserves points exactly on a boundary.
- Add top-level `line_x_px.left` and `line_x_px.right` to the JSON for `edges` and `svg`. Both come from the original measurements. Older payloads still render from their rounded fields when possible.
- Keep labels readable by choosing a margin, resizing and separating the captions. Off-screen lines keep their coordinates. Their captions identify the side when the row lies above or below the canvas.
- Check output paths against the inputs and program. Replace existing SVG files atomically and protect files with other extensions. Reject XML control characters in required fields. Report physical CSV line numbers and the actual header width.
- Limit measurement precision to 100 coefficient digits. Handle very small positive heights without dividing by the rounded display value.
- Let each listing command read its own table independently. Include all three example CSVs and their dictionary in installed distributions.
- Add 20 regression tests including independent checks of all 480 placements. Extend the GitHub workflow to exercise installation outside the repository.
- Retain the original attribution and license. Use the author's name without a personal email address in distribution metadata.

## 0.1.0

Original educational command-line implementation by Dina Torabi with 102 tests.

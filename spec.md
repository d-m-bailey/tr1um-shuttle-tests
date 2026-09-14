# Script Specification

## Overall flow

The expected end-to-end flow is:

1. Copy submission GDS files into `gds/base`.
2. Run drawing-layer DRC on the GDS files in `gds/base`.
3. Manually update or correct the GDS files in `gds/fix`.
4. Run drawing-layer DRC on the GDS files in `gds/fix`.
5. Convert the fixed GDS files from `gds/fix` to mask-data GDS files in
  `gds/mdp`.
6. Run mask-layer DRC on the `.mdp.gds` files in `gds/mdp`.
7. Perform extraction and LVS using the `gds/fix` and `gds/mdp` data. The
  extraction and LVS programs and their interfaces are not yet defined.

### GDS-to-ORD mapping

The following table maps each drawing GDS filename to the `orderId` from its
source manifest:

| GDS file | ORD |
| --- | --- |
| `tr_1um_ZEP.gds` | `ORD-260820-054538-01` |
| `tr_1um_atmarktechno.gds` | `ORD-260614-000834-01` |
| `tr_1um_fujimoto_kuniaki.gds` | `ORD-260723-215727-01` |
| `tr_1um_fujimoto_kuniaki2.gds` | `ORD-260722-033310-01` |
| `tr_1um_i2c_slave_async.gds` | `ORD-260530-005051-01` |
| `tr_1um_ishikai01.gds` | `ORD-260530-202824-01` |
| `tr_1um_ishikai02.gds` | `ORD-260530-202824-02` |
| `tr_1um_kyoto_ths_01.gds` | `ORD-260605-053628-01` |
| `tr_1um_kyoto_ths_02.gds` | `ORD-260605-053628-02` |
| `tr_1um_sanken.gds` | `ORD-260706-001837-01` |
| `tr_1um_wladek60.gds` | Not found in available manifests |

## `copy_gdsii_drawing_files.py`

### Purpose

Copy every GDSII drawing file named by a `gdsiiDrawingFiles` field in a
`manifest.json` file into one common destination directory.

### Runtime

- Python 3.10 or newer.
- Standard library only.
- The script must work on macOS, Linux, and Windows.

### Inputs

- `project_root` is an optional positional argument. It is the directory to
  search recursively for files named exactly `manifest.json`.
- If `project_root` is omitted, the current working directory is used.
- `--destination` is an optional output directory. If omitted, the output is
  `<project_root>/gds/base`.
- Each relevant manifest must be a JSON object.
- A manifest is relevant only when `gdsiiDrawingFiles` exists and is not empty.
- `gdsiiDrawingFiles` may be one non-empty string or a list of non-empty
  strings.
- Each drawing-file path is resolved relative to the directory containing its
  manifest.

### Copy behavior

- The script must validate every relevant manifest and source file before it
  creates the destination directory or copies any file.
- Every source file is copied with metadata preservation equivalent to
  `shutil.copy2`.
- Output names use only the source path basename, so all files are placed
  directly in the destination directory.
- Existing destination files may be replaced when they refer to the same
  source path, making repeated runs idempotent.
- If two different source files would produce the same destination basename,
  the script must fail instead of overwriting either file.
- Manifests found inside the destination directory are ignored.
- A source path must be a file within `project_root`; absolute paths and paths
  that escape the project root are invalid.

### Errors and exit behavior

- Invalid JSON, a non-object manifest, an invalid field value, a missing source
  file, an unsafe source path, or a destination-name collision must raise a
  clear error and perform no copies.
- A successful run prints one line per copied file and a final count.
- The callable `copy_drawing_files` returns the number of unique destination
  files copied.
- The command-line entry point exits successfully when all files are copied.

### CLI examples

```sh
python3 copy_gdsii_drawing_files.py /path/to/project
python3 copy_gdsii_drawing_files.py /path/to/project --destination /tmp/gds-base
```

## `run_klayout_drc.py`

### Purpose

Run KLayout DRC on every GDS file in a directory and save the resulting report
database beside the input file in `.lyrdb` format.

### Runtime

- Python 3.10 or newer.
- Python standard library only.
- KLayout must be installed and available as `klayout`, or supplied with
  `--klayout`.

### Inputs

- `--gds-dir` selects the input directory. It defaults to `./gds/base`.
- `--rule-dir` selects the directory containing the DRC rule. It defaults to
  `$PDK_ROOT/libs.tech/klayout/tech/drc`.
- `--rule-name` selects the rule file inside `--rule-dir`. It defaults to
  `run.drc`.
- `--klayout` selects the KLayout executable or executable path. It defaults
  to `klayout`.
- Input files are regular files whose suffix is `.gds`, case-insensitively.
- Input files are processed in lexicographic filename order.

### DRC behavior

- The script invokes KLayout in batch mode with the selected rule file.
- Each invocation receives the rule variables `input` and `report`.
- The report path is the input basename with its suffix changed to `.lyrdb`.
- Reports are written directly into `--gds-dir`; existing reports may be
  replaced.
- After all DRC runs succeed, the script writes a JSON summary to
  `--summary`, or to `<gds-dir>/drc_summary.json` when `--summary` is omitted.
- The summary contains one entry per GDS filename. Each entry includes the
  report filename, total violation count, and a mapping of rule category names
  to violation counts.
- A human-readable Markdown summary is also written alongside the JSON,
  replacing its suffix with `.md` (default: `<gds-dir>/drc_summary.md`). If
  the JSON destination already ends in `.md`, append `.md` to avoid overwriting it.
- The Markdown report lists each chip by GDS filename with its error count
  and number of rules with errors, followed by per-chip rule counts. Chips
  with zero errors are explicitly included. A final total summary shows chips
  checked, chips with and without errors, total errors, number of rules with
  errors, and error counts per rule across all chips. Chips and rules are
  sorted by name. An empty input set produces a report with zero totals.
- Neither summary is written when a KLayout invocation fails.
- A KLayout failure stops the run and propagates a non-zero failure.
- Missing input directories or rule files fail before KLayout is invoked.

### Exit behavior

- A successful run prints one line per GDS file and a final processed count.
- A successful run prints both summary paths.
- The callable `run_drc` returns the number of processed GDS files.

### CLI examples

```sh
python3 run_klayout_drc.py
python3 run_klayout_drc.py \
  --rule-dir /path/to/klayout/tech/drc \
  --gds-dir /path/to/project/gds/base
python3 run_klayout_drc.py --summary /tmp/drc-summary.json
```

## GDS-to-MDP mask data conversion

### Purpose

Convert every fixed GDS file in `gds/fix` to the mask-data version expected
for IP62 processing, writing the converted files to `gds/mdp`.

### External converter

- The conversion is performed by
  `$PDK_ROOT/Tools/MDP_TR-1um_to_IP62.py`.
- The converter uses the KLayout rule file
  `$PDK_ROOT/libs.tech/klayout/tech/drc/run_mdp.drc`.
- The converter's runtime dependencies must be installed before conversion
  is attempted.

### Inputs and outputs

- Input files are regular files in `gds/fix` whose suffix is `.gds`,
  case-insensitively.
- Input files are processed in lexicographic filename order.
- Each input GDS is converted to a corresponding output GDS in `gds/mdp`.
- The output keeps the input basename and appends the `.mdp.gds` suffix.
- The destination directory is created if it does not exist.
- Existing output files may be replaced by a repeated conversion.

### Conversion behavior

- Each conversion derives the top-cell name from the input filename by removing
  its final `.gds` suffix. For example, `example.gds` uses `example` as the
  top-cell name.
- Each conversion invokes the external converter with the derived top-cell
  name in the `--top` parameter, followed by the MDP rule file, input GDS file,
  and output GDS file.
- The effective invocation shape is:

  ```sh
  python3 $PDK_ROOT/Tools/MDP_TR-1um_to_IP62.py \
    --top <input-basename> \
    $PDK_ROOT/libs.tech/klayout/tech/drc/run_mdp.drc \
    <input-gds> <output-gds>
  ```

- `<input-basename>` is the input filename with its final `.gds` suffix
  removed.
- A failed conversion stops the process and must not be reported as a
  successful conversion.

### Exit behavior

- A successful run reports each converted file and the final number of files
  written.
- Missing input directories, missing converter or rule files, invalid input
  files, or converter failures must produce a clear non-zero failure.

## `gds_merge.py`

### Purpose

Merge the verified source geometry for each aggregate ORD cell into the top-level
aggregate GDS, with two distinct behaviors selected by `--mode`:

- `replace`: copy the top-cell layer shapes into the target aggregate cell
- `hierarchy`: copy the full source cell tree into the target aggregate cell

This supports both the final MDP replacement workflow and the creation of a
pre-MDP aggregate variant that preserves the original fixed-design hierarchy.

### Runtime

- Python 3.10 or newer.
- The script depends on the KLayout Python API via `import klayout.db as db`.
- It is intended to run in a KLayout-enabled Python environment.

### Inputs

- `gds_top` is a positional argument naming the aggregate GDS file to be
  updated.
- `--gds-dir` / `-d` selects the directory containing the source GDS files to
  merge in. It may point at `gds/mdp`, `gds/fix`, or other compatible GDS
  directories.
- `--manifest` selects the project manifest containing the aggregate ORD to
  cell mapping. It defaults to `../project/manifest.json`.
- `--gds_out` / `-o` selects the output path for the merged GDS. If omitted,
  the input aggregate file is overwritten in place.
- `--mode` selects the merge semantics. Supported values are:
  - `replace` for direct top-cell shape replacement
  - `hierarchy` for copying the full source hierarchy into the target cell

### Aggregate ORD mapping model

The aggregate project manifest is the source of truth for the final cell names.
Each user submission contributes an entry like:

- `orderId`: a submission ORD such as `ORD-260530-005051-01`
- `gdsTopCell`: the aggregate cell name such as `ORD_260530_005051_01`

The source directory may contain files with ordinary `.gds` names, not
necessarily `.mdp.gds` names. The merge logic therefore maps a manifest ORD to
its corresponding local GDS filename by a known mapping such as:

- `ORD-260530-005051-01` -> `tr_1um_i2c_slave_async.gds`
- `ORD-260530-202824-01` -> `tr_1um_ishikai01.gds`
- `ORD-260530-202824-02` -> `tr_1um_ishikai02.gds`
- `ORD-260605-053628-01` -> `tr_1um_kyoto_ths_01.gds`
- `ORD-260605-053628-02` -> `tr_1um_kyoto_ths_02.gds`
- `ORD-260706-001837-01` -> `tr_1um_sanken.gds`
- `ORD-260723-215727-01` -> `tr_1um_fujimoto_kuniaki.gds`
- `ORD-260722-033310-01` -> `tr_1um_fujimoto_kuniaki2.gds`
- `ORD-260820-054538-01` -> `tr_1um_ZEP.gds`
- `ORD-260614-000834-01` -> `tr_1um_atmarktechno.gds`

The mapping is therefore:

- aggregate manifest ORD name -> aggregate cell in `ALL_GDSII_MDP.gds`
- aggregate ORD name -> local source file in the selected GDS directory
- source geometry -> aggregate cell replacement geometry

### Merge behavior

#### `replace` mode

- The script reads the aggregate GDS layout and loads the user entries from the
  project manifest.
- For each manifest entry that has an `orderId` and a `gdsTopCell`, the script
  resolves the matching local source GDS file in the selected directory.
- If the selected source file is missing, the script prints an error and moves
  on to the next entry.
- If the aggregate cell is not present, the script prints an error and moves on.
- When both are valid, the script loads the source file, reads its top cell,
  clears the target aggregate cell, and copies each layer shape from the source
  top cell into the aggregate cell.
- This mode is intended for the final MDP replacement workflow, where the
  verified source geometry should be applied without preserving the original
  subcell tree.

#### `hierarchy` mode

- The script resolves the same source file for each ORD entry.
- It loads the source layout and then copies the source cell tree under the
  target aggregate cell name.
- This preserves the original hierarchy and instance relationships instead of
  replacing only the raw top-level layer shapes.
- This mode is intended for creating a pre-MDP aggregate version that still
  reflects the original fixed-design hierarchy.

### Output behavior

- The merged result is written to the output file path with the standard KLayout
  `Layout.write()` call.
- Re-running the utility replaces the destination output file as needed.
- Successful completion prints each updated aggregate cell and the final saved
  path.

### Exit behavior

- Missing manifest files, unreadable aggregate or source GDS files, or write
  failures must raise a non-zero error.
- A missing mapping or missing local source file is reported as a warning/error
  but does not stop the batch from processing the remaining ORD entries.
- A successful run exits without error and writes the merged aggregate GDS.

### CLI examples

```sh
python3 gds_merge.py ../project/ALL_GDSII_MDP.gds \
  --gds-dir gds/mdp --manifest ../project/manifest.json --mode replace

python3 gds_merge.py ../project/ALL_GDSII_MDP.gds \
  --gds-dir gds/fix --manifest ../project/manifest.json --mode hierarchy \
  --gds_out /tmp/ALL_GDSII_PRE_MDP.gds
```

## Collinear-edge polygon checker

### Purpose

Provide a standalone KLayout-based checker that detects explicit GDS polygons
containing overlapping collinear edges having the same direction and explicit
GDS paths that double back or have an undersized flush at their first or last
segment. The checker is intended to identify duplicated or internally
overlapping geometry that may be invisible in a layout view but can cause
downstream processing errors.

The program is `check_collinear_edges.py`. It is independent of
`run_klayout_drc.py` and is not part of the PDK DRC rule invocation.

### Runtime and inputs

- Python 3.10 or newer.
- KLayout's Python API via `import klayout.db as pya` and `klayout.rdb` for
  report database output.
- The input is one readable GDS file supplied as a positional argument.
- Every cell in the GDS layout is checked.
- Cell-instance transforms are not applied; polygons are checked in each cell's
  local coordinate system.
- Explicit `pya.Polygon` and `pya.Path` shapes are checked. Boxes, text, PCell
  instances, and geometry reached only through hierarchy traversal are ignored.
- Polygon holes have no separate semantic treatment. The polygon's explicit
  edge sequence is analyzed as supplied by KLayout.
- Coordinates are compared exactly in layout database units. No geometric
  tolerance is applied.

### Edge representation

For each explicit polygon, iterate its boundary edges in vertex order,
including the closing edge from the final vertex to the first vertex. Degenerate
zero-length edges are ignored.

For an edge from `(x1, y1)` to `(x2, y2)`:

1. Compute `dx = x2 - x1` and `dy = y2 - y1`.
2. Compute `gcd = gcd(abs(dx), abs(dy))`.
3. Reduce the direction to the minimal signed pair
  `(direction_dy, direction_dx) = (dy / gcd, dx / gcd)`. Canonicalize its
  sign so `direction_dx > 0`, or, for vertical edges, `direction_dx == 0`
  and `direction_dy > 0`. Thus `0` and `180` degrees share a direction key,
  as do `90` and `-90` degrees. This pair, rather than a floating-point
  angle, is the canonical nominal direction key; the edge orientation is
  retained separately by the `forward`/`reversed` flag.
4. Transform both endpoints into a direction-aligned coordinate system using
  exact integer projections. For direction pair `(direction_dy,
  direction_dx)`, define:
  - `along = direction_dx * x + direction_dy * y`
  - `common = direction_dx * y - direction_dy * x`

  These are the original coordinates rotated into the edge frame, scaled by
  the common direction-vector length. The edge is horizontal in this frame;
  no square root or floating-point rotation is required.
5. Use the transformed common coordinate (the equal transformed Y coordinate)
  and `(direction_dy, direction_dx)` as the edge-group keys.
6. Store the transformed minimum and maximum X coordinates as the edge's
  non-common-coordinate interval, together with its original endpoints and a
  direction flag. The direction flag is `forward` when the original edge runs
  from the lower transformed X coordinate to the higher transformed X
  coordinate, and `reversed` otherwise.

For exact grouping, the implementation must use only the reduced,
sign-canonicalized direction pair `(direction_dy, direction_dx)` and must not compare
floating-point angles. The `along` and `common` projection values above are
the exact transformed coordinates used for dictionary keys, sorting, and
overlap checks. Floating-point `atan2` values may be emitted as human-readable
diagnostics only; they must never be dictionary keys, equality tests, or
scan-line ordering criteria.

### Scan-line detection

For each `(direction, common-coordinate)` group:

1. Sort the edge intervals by their minimum non-common coordinate.
2. Sweep the sorted interval endpoints from low to high.
3. Maintain the active forward and reversed edge sets independently.
4. At each interval, report a violation when the newly active interval has a
  nonzero-length overlap with an already active interval of the same
  direction.
5. Identical intervals are violations because their overlap length is
  nonzero.
6. Endpoint-only contact is not a violation. An overlap is valid only when
  `overlap_start < overlap_end`.
7. Opposite-direction overlap is tracked but is not itself a violation; only
  multiple simultaneously active forward edges or multiple simultaneously
  active reversed edges are flagged.
8. Continue scanning after a finding so all violations in all cells and
  polygons are reported.

The checker must not compare edges from different cells or different layers,
and edges from different polygons are not grouped together. The layer and
datatype are part of the source identity for reporting even though the local
polygon scan is performed independently.

### Path checks

For each explicit `pya.Path`, use its centerline point sequence and exact path
width in database units. Path endpoint extensions, round ends, and corner
styles are not inferred; only the stored centerline segments are analyzed.
Before any path check, merge away every zero-length centerline segment by
collapsing consecutive duplicate points. Repeat until no consecutive duplicate
points remain. If this leaves fewer than two points, the path has no segments
and produces no finding. The first and last segments, and all segment indices
reported in findings, refer to this cleaned point sequence. This preprocessing
eliminates zero-length path endpoints before double-back and flush checks.

#### Double-back detection

For every pair of non-adjacent centerline segments in the same path:

1. Group the segments using the same canonical minimal `(dy, dx)` direction
  pair and exact `common` projection used for polygon edges.
2. Compare their transformed `along` intervals.
3. Flag the path when two segments with opposite traversal directions have a
  nonzero-length interval overlap, or when their parallel centerlines have a
  nonzero-length along overlap and are separated by exactly one path width.

   The exact-width comparison uses the canonical direction pair without
   floating-point distance calculation. For direction `(direction_dy,
   direction_dx)`, let `common_delta` be the absolute difference between the
   two exact `common` projection values. The centerline separation is exactly
   one path width when:

   ```text
   common_delta^2 == path_width^2 *
       (direction_dx^2 + direction_dy^2)
   ```

   This catches paths whose drawn boundaries touch when they double back, as
   in a path with parallel reverse segments spaced exactly one width apart.

This detects a path that reverses along an already-used centerline. Endpoint-only
contact is not a double-back. A pair of segments with the same traversal
direction is handled by the polygon-style duplicate-edge check if applicable,
but is not itself a reverse double-back finding. A reverse pair with parallel
centerlines separated by more or less than one width is not an exact-width
double-back finding.

#### First/last-segment flush detection

For the first and last centerline segments, check collinear segments in the
same path that meet or overlap the endpoint segment on its flush boundary.
The flush length is the nonzero overlap length of the centerline intervals,
measured in database units. Flag the path when that flush length is strictly
less than half the stored path width:

```text
0 < flush_length < path_width / 2
```

The comparison is exact using integer arithmetic: when `2 * flush_length <
path_width`, the condition is true. A zero-length endpoint contact is ignored,
and a flush length equal to or greater than half the path width is valid. The
first and last segment are checked independently, and a path may produce both
types of path findings.

Path findings include the path index within the cell/layer shape collection,
the segment indices, original centerline endpoints, path width, direction key,
and overlap or flush interval.

### Violation output

Each finding must report:

- source cell name;
- layer number and datatype;
- polygon index within that cell/layer shape collection;
- both original edge endpoint pairs;
- the canonical nominal angle or direction key;
- the exact common-coordinate key; and
- the nonzero overlap interval in transformed coordinates.

Path findings additionally report the path index, path width, segment indices,
and whether the finding is a `double-back`, `double-back-width`, or `short-flush`
condition.

Output must be deterministic: cells, layers, polygons, and findings are sorted
by stable source order and coordinate values before printing. A summary count
must be printed after all findings.

### Report files and command line

Every run writes both a text report and a KLayout XML report database beside
the input GDS by default. Replace the input's `.gds` suffix with
`.collinear.txt` and `.collinear.lyrdb`, respectively. `--report PATH`
overrides the text report destination; `--lyrdb PATH` independently overrides
the KLayout report destination. Parent directories are created as needed and
existing reports at those paths are replaced. Both reports are written even
when there are no findings. The console prints the findings, summary count,
and both output paths.

The text report groups errors by source cell and numbers errors within each
cell. Each offending polygon or path counts as one error, even when it has
multiple violating edge or segment pairs.

The `.lyrdb` report contains one item per offending polygon or path, matching
the text report's error count. Each item:

- belongs to the original source cell by name;
- uses a category named `Polygon overlaps layer L/D` or
  `Path overlaps layer L/D`, where `L/D` is the layer/datatype;
- includes the same diagnostic text as the text report; and
- contains both full edges from every violating pair as geometric markers.
  For paths, these are centerline segments.

Marker coordinates are cell-local coordinates converted from integer database
units to microns using `layout.dbu`. Instance transforms are not applied and
hierarchy references are not added to the report. When the layout has exactly
one top cell, its name is recorded as the report's top cell name.

Example:

```sh
.venv/bin/python check_collinear_edges.py ../project/ALL_GDSII_MDP.202609-DR3.gds
```

This writes `ALL_GDSII_MDP.202609-DR3.collinear.txt` and
`ALL_GDSII_MDP.202609-DR3.collinear.lyrdb` in `../project`.

### Exit behavior

- Exit `0` when no violations are found.
- Exit nonzero when one or more violations are found.
- Missing, unreadable, or invalid GDS input must also exit nonzero with a clear
  error.
- A finding must not stop scanning; the process fails only after reporting all
  findings.

### Tests

Unit tests are required for the edge grouping and scan-line logic, including:

- overlapping same-direction edges, which must be reported;
- identical same-direction edges, which must be reported;
- overlapping opposite-direction edges, which must not be reported solely for
  being opposite-direction;
- endpoint-only contact, which must not be reported;
- valid adjacent edges with no nonzero overlap;
- arbitrary-angle collinear edges;
- exact-coordinate grouping with no tolerance;
- checking polygons in multiple cells independently; and
- non-polygon shapes being ignored where appropriate;
- paths with a non-adjacent reverse overlap, which must be reported;
- paths with non-adjacent reverse segments separated by exactly one path width,
  which must be reported;
- paths with reverse parallel segments separated by a non-width distance,
  which must not be reported by the exact-width check;
- paths with endpoint flush lengths below half width, which must be reported;
- paths with endpoint flush lengths equal to or above half width, which must
  not be reported; and
- zero-length path endpoint contacts, which must not be reported; and
- saving and reloading a `.lyrdb` report through KLayout, preserving marker
  counts, source cell and top-cell names, diagnostic text, and edge coordinates
  scaled to microns with a non-default database unit.

The tests should exercise both the pure geometry functions and a small GDS
fixture loaded through KLayout.

## Mask-layer DRC

### Purpose

Run the mask-layer DRC rule on every converted `.mdp.gds` file in `gds/mdp`
and save the resulting reports and summary in `gds/mdp`.

### Inputs

- `--gds-dir` selects the directory containing converted mask-data GDS files.
  It defaults to `./gds/mdp`.
- `--rule-dir` selects the directory containing the mask-layer DRC rule. It
  defaults to `$PDK_ROOT/libs.tech/klayout/tech/drc`.
- `--rule-name` selects the rule file inside `--rule-dir`. It defaults to
  `run_IP63.drc`.
- Input files are regular files whose name ends in `.mdp.gds`.
- Input files are processed in lexicographic filename order.

### DRC behavior

- The mask-layer DRC uses the same KLayout batch runner behavior as the
  drawing-layer DRC.
- Each invocation receives the rule variables `input` and `report`.
- The report path is the input basename with its suffix changed to `.lyrdb`.
- Reports are written directly into `gds/mdp`; existing reports may be
  replaced.
- After all DRC runs succeed, the runner writes a JSON summary to
  `gds/mdp/drc_summary.json` and a human-readable summary to
  `gds/mdp/drc_summary.md`, using the same per-chip and total summary format
  as the drawing-layer DRC runner.
- A KLayout failure stops the run, prevents the summary from being written,
  and propagates a non-zero failure.

### Exit behavior

- A successful run reports each processed file, the summary path, and the
  final processed count.
- Missing input directories or rule files fail before KLayout is invoked.

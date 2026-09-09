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
- The summary is not written when a KLayout invocation fails.
- A KLayout failure stops the run and propagates a non-zero failure.
- Missing input directories or rule files fail before KLayout is invoked.

### Exit behavior

- A successful run prints one line per GDS file and a final processed count.
- A successful run prints the summary path.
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
  `gds/mdp/drc_summary.json`.
- A KLayout failure stops the run, prevents the summary from being written,
  and propagates a non-zero failure.

### Exit behavior

- A successful run reports each processed file, the summary path, and the
  final processed count.
- Missing input directories or rule files fail before KLayout is invoked.

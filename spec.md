# Script Specification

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
  `/Users/kanobailey/TR-1um-prod/libs.tech/klayout/tech/drc`.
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

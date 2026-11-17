# Script Specification

## Overall flow

The expected end-to-end flow is:

1. Copy submission GDS files into `gds/base`.
2. Run drawing-layer DRC on the GDS files in `gds/base`.
3. Refresh saved library references from `gds/base` into `gds/fix`, then
   make any additional manual corrections in `gds/fix`.
4. Run drawing-layer DRC on the GDS files in `gds/fix`.
5. Convert the fixed GDS files from `gds/fix` to mask-data GDS files in
  `gds/mdp`.
6. Run mask-layer DRC on the `.mdp.gds` files in `gds/mdp`.
7. Perform extraction and paired netlist LVS using the selected drawing and
  mask-data collections, as specified under Netlist extraction and paired LVS
  comparison below.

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

## File and directory input convention

All commands accepting file or directory inputs follow the same
run-summary location convention; library refresh has no exception.

The scripts use the submission-directory layout and report-location rules
below. Existing flat directories are not automatically migrated.

Use `--input PATH` to select either one supported regular input file or an
input directory. Retain existing positional inputs and directory flags as
compatibility forms as listed below. Explicitly supplying more than one input
selector is an argument error, even if the paths are equal. An omitted default
is not an explicitly supplied selector. Resolve and validate the selected input
before invoking external tools or replacing outputs.

| Script | Directory input | Individual file input | Default input | Compatibility selector |
| --- | --- | --- | --- | --- |
| `copy_gdsii_drawing_files.py` | Project tree; recursively discover `manifest.json` | One manifest JSON or one drawing GDS | Current working directory | Optional `project_root` positional argument, also accepting a file |
| `run_klayout_drc.py` | GDS files in immediate submission subdirectories | One GDS | `./gds/base` | `--gds-dir` (directory only) |
| `update_gds_libraries.py` | GDS files in immediate submission subdirectories | One GDS | `./gds/base` | `--input-dir` (directory only) |
| `convert_gds_to_mdp.py` | GDS files in immediate submission subdirectories | One GDS | `./gds/fix` | `--input-dir` (directory only) |
| `gds_merge.py` | Source GDS files in immediate submission subdirectories | One source GDS to merge | `./gds/mdp` | `--gds-dir` / `-d` (directory only) |
| `check_collinear_edges.py` | GDS files in immediate submission subdirectories | One GDS | None; input required | Existing GDS positional argument, also accepting a directory |
| `update_libraries` helper | Same as library-update script | One GDS | `./gds/base` | Forward supported input selectors to the Python script |

The aggregate positional argument to `gds_merge.py` remains a separate,
individual aggregate GDS file. It does not conflict with `--input`, which selects
source geometry. Manifests, rule files/directories, converter paths, PDK roots,
and output destinations retain their own roles; accepting directory inputs
does not mean running over directories of aggregates, rules, or PDKs.

### Selection and output rules

- A file input processes exactly that file, without searching siblings. A
  selected manifest may intentionally identify multiple drawing files; only
  that manifest's entries are processed.
- For GDS processing, a directory input is a collection root. Discover files
  matching `<input-dir>/<submission>/*.gds`: exactly one subdirectory level,
  sorted by relative path. Do not process root-level GDS files or descend into
  deeper directories. A direct file input remains valid at any depth. The
  copy script retains its recursive manifest search. GDS suffix matching
  is case-insensitive, including `.GDS`; mask-data names may end in `.mdp.gds`.
  Direct manifest inputs must have a `.json` suffix, case-insensitively, and
  satisfy the existing manifest schema.
- Reject missing inputs, unsupported individual file types, special files, and
  directory arguments supplied through directory-only compatibility flags when
  they actually name files. Directory scans ignore unrelated files. Keep each
  script's existing behavior for invalid content and processing failures.
- Preserve both submission-directory names and GDS basenames in output paths,
  applying format-specific suffix changes. See the layout rules below. A single-file run does not modify
  other GDS files or their per-file reports. Reject output paths that alias an
  input through a symlink or hard link. The documented aggregate-in-place merge
  remains permitted, but its source input must not alias its aggregate output.
- JSON/Markdown summaries describe only the selected run. Replace the summary
  pair at the configured destination; do not merge earlier results or include
  stale reports from other files. For a single-file input, put generated MD/JSON
  reports beside the output file. For library refresh this is the output GDS;
  for DRC this is the per-file `.lyrdb` report. For directory input, put run-level
  MD/JSON reports in the output root, not in each submission directory. This rule applies to scripts that
  already produce these formats; it does not add summaries to copy, conversion,
  merge, or collinear checking. Explicit report-path overrides remain available.
- An empty directory succeeds with zero processed inputs. Scripts with run
  summaries write zero totals; per-file-only scripts write no report files.
  A merge with no selected sources leaves the aggregate and output untouched.
- Counts and exit status cover the selected files only. The collinear checker
  must continue to other files after geometric findings and return nonzero if
  any selected file has violations; unreadable/invalid files remain errors.
- Callable entry points must support the same file/directory selection as the
  CLI. Preserve existing directory-call compatibility when evolving signatures.

### Submission directory layout and output routing

The submission directory is the manifest's parent directory name when copying,
and the selected GDS file's parent directory name when processing one file.
In collection mode it is the immediate child directory of the input root.
For example:

```text
../users/ord-1/manifest.json -> gds/base/ord-1/chip.gds
../users/ord-2/manifest.json -> gds/base/ord-2/chip.gds

gds/base/ord-1/chip.gds -> gds/fix/ord-1/chip.gds
gds/base/ord-2/chip.gds -> gds/fix/ord-2/chip.gds
gds/fix/ord-1/chip.gds  -> gds/mdp/ord-1/chip.mdp.gds
```

- Copy, library refresh, and conversion use their existing output-root defaults
  (`gds/base`, `gds/fix`, and `gds/mdp`, respectively). Their GDS outputs always
  go under `<output-root>/<submission>/`, including a single-file run. Create
  missing directories. A library-refresh XOR report stays beside its output GDS.
- DRC and collinear checking accept `--output-dir` as a report root. In directory
  mode it defaults to the input collection root; per-file reports go to
  `<output-root>/<submission>/<GDS-stem>.<report-suffix>`. In file mode,
  per-file reports default to the input GDS's parent; if an output root is
  explicitly supplied, use its `<submission>` subdirectory for per-file reports.
  DRC's MD/JSON run summaries still follow the single-file rule above unless
  `--summary` is explicitly provided.
- Library refresh writes `library_replace_report.md` and `.json` beside the
  output GDS for single-file runs, or in the output root for directory
  runs. Thus a single-file refresh of `gds/base/ord-1/chip.gds` puts its run
  summaries in `gds/fix/ord-1/`, its output GDS in `gds/fix/ord-1/`, and its
  XOR report in `gds/fix/ord-1/`. Single-file summaries contain only the selected
  file's results and must not overwrite previous batch summaries in `gds/fix/`.
  Existing summaries beside the output file may be replaced. Do not move or
  delete reports from earlier runs at other locations.
- In every run summary, identify directory-mode inputs by their relative path,
  such as `ord-1/chip.gds`, not basename alone. Include the submission identity
  in file-mode records as well. Markdown per-file headings and JSON keys must
  distinguish identical basenames in different submissions. Totals count files,
  not unique basenames. Links to GDS/XOR reports must work from the summary's
  actual location.
- File-scoped PCell selectors use `submission/file.gds:BASE->LIBRARY/DECLARATION`
  in directory mode. A bare filename is allowed only when it identifies exactly
  one selected file; reject ambiguous selectors before any output is published.
  In single-file mode the filename alone remains sufficient. Cell glob patterns
  still apply independently to eligible cells in each selected file.
- If manifests from different locations share the same parent-directory name,
  their destination paths can still collide. Detect that before copying; never
  silently merge distinct source files into the same destination path.
- Existing flat directories are not automatically migrated or also scanned.
  An input containing only root-level GDS files selects zero files in directory
  mode; callers may select those files individually during migration.

### Input-selection validation

For every script, test file mode without sibling discovery, directory mode,
empty directories, invalid/missing paths, uppercase supported suffixes,
compatibility selectors, conflicting selectors, and output/input aliases.
Verify exact output names and selected-run summary counts. Test two submission
manifests referencing the same GDS basename, nested output preservation, one-level
GDS discovery (root-level and deeper files excluded), same-basename JSON entries,
single-file MD/JSON placement beside the output file for both DRC and library refresh,
preservation of existing output-root batch summaries during single-file runs,
batch summaries in the output root, ambiguous PCell selectors, and submission-aware ORD resolution. Include a copy run
with one manifest, a direct GDS copy, a merge updating only one mapped ORD,
and a multi-file collinear run with findings in more than one file. Verify
that `update_libraries` forwards selectors without adding a conflicting default.

## `copy_gdsii_drawing_files.py`

### Purpose

Copy every GDSII drawing file named by a `gdsiiDrawingFiles` field in a
`manifest.json` file into one common destination directory.

### Runtime

- Python 3.10 or newer.
- Standard library only.
- The script must work on macOS, Linux, and Windows.

### Inputs

- `--input PATH` or the optional `project_root` positional argument selects a
  project directory, one manifest JSON, or one drawing GDS. These selectors
  are mutually exclusive. If omitted, use the current working directory.
- Directory mode recursively searches for files named exactly `manifest.json`.
  Manifest-file mode reads only the selected manifest. Direct-GDS mode copies
  only that GDS with metadata preservation, without reading manifests.
- The effective project root is the selected directory, or the selected file's
  parent. Use it as the manifest path-containment boundary.
- `--destination` is an optional output directory. If omitted, the output is
  `<effective-project-root>/gds/base`.
- In manifest-driven modes, each relevant manifest must be a JSON object.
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
- Copy each manifest-listed GDS to
  `<destination>/<manifest-parent-directory-name>/<source-basename>`.
  Direct-GDS mode uses the source parent directory name as the submission.
  For example, `../users/ord-1/manifest.json` listing `chip.gds` produces
  `gds/base/ord-1/chip.gds`. A manifest may list several drawings; all belong
  to that manifest's submission directory.
- Existing destination files may be replaced when they refer to the same
  source path, making repeated runs idempotent.
- Identical GDS basenames in different submission directories are valid.
  If two different sources would produce the same full destination path,
  fail before copying anything. Repeated references to the same source and
  destination are deduplicated.
- Manifests found inside the destination directory are ignored.
- A manifest-listed drawing path must resolve to a file within the effective
  project root; absolute paths and paths that escape that root are invalid.
  A directly selected GDS may use an absolute input path.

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

Run KLayout DRC on one selected GDS file or every GDS file in a directory and
save the resulting report
database beside the input file in `.lyrdb` format.

### Runtime

- Python 3.10 or newer.
- Python standard library only.
- KLayout must be installed and available as `klayout`, or supplied with
  `--klayout`.

### Inputs

- `--input PATH` selects a GDS file or directory, defaulting to `./gds/base`.
  Retain `--gds-dir` as a mutually exclusive directory-only selector.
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
- Per-file DRC reports follow the submission-directory routing above;
  `--output-dir` defaults to the input collection root in directory mode.
  In file mode, no sibling GDS files are checked.
- After all DRC runs succeed, the script writes a JSON summary to
  `--summary`, or to `<summary-directory>/drc_summary.json` when `--summary` is omitted.
- Here, `summary-directory` means the output root for a directory run or the
  per-file `.lyrdb` report's parent for a file run. With `--output-dir`, this
  is `<output-dir>/<submission>/`; otherwise it is beside the input GDS.
  The summary contains one entry
  per selected GDS, keyed by submission-relative path rather than basename. Each entry includes the
  report filename, total violation count, and a mapping of rule category names
  to violation counts.
- A human-readable Markdown summary is also written alongside the JSON,
  replacing its suffix with `.md` (default: `<summary-directory>/drc_summary.md`). If
  the JSON destination already ends in `.md`, append `.md` to avoid overwriting it.
- The Markdown report lists each chip by GDS filename with its error count
  and number of rules with errors, followed by per-chip rule counts only for
  files with errors. Do not include links to KLayout reports in Markdown.
  After the totals, group all zero-error files in one final list titled
  `Files without DRC errors`; omit this section when there are none. Do not
  emit individual headings or `No DRC errors.` messages for clean files.
  The initial table still includes every file. The total summary shows chips
  checked, chips with and without errors, total errors, number of rules with
  errors, and error counts per rule across all chips. Chips and rules are
  sorted by name. An empty input set produces a report with zero totals.
- Neither summary is written when a KLayout invocation fails.
- A KLayout failure stops the run and propagates a non-zero failure.
- Missing input paths or rule files fail before KLayout is invoked.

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

## Refresh GDS library references

### Purpose and runtime

`update_gds_libraries.py` refreshes selected library-backed cells from
`gds/base` into `gds/fix`, reports every replacement and unresolved reference,
identifies library candidates for non-library cells, and computes geometric
before/after XOR reports.

Use KLayout's Python APIs without requiring the GUI. Preserve the original
embedded geometry and saved library identity before any library resolution can
modify the input layout in memory. Automatic resolution on initial read must
not bypass the replacement policy or corrupt the before snapshot.

### Mapping direction and terminology

Keep `ORIGINAL->DESTINATION` consistently for `--replace-cell`,
`--replace-library`, and `--replace-pcell`. Read it as “replace ORIGINAL with
DESTINATION.” The left side selects existing input data; the right side names
the library definition to import. Do not reverse the meaning of `->` or accept
`original<-new` as an alternate syntax. `new->original` would select `new` as
the original and is not an inverse spelling. This preserves existing commands.
Help text and malformed-mapping errors must label both sides explicitly; show
`--replace-cell 'ORIGINAL_LOCAL_PATTERN->DESTINATION_LIBRARY/DESTINATION_CELL'`.
Quote the entire mapping in shell examples. Reports must distinguish original
local name, destination library/cell, and final output cell name.

### Inputs and explicit replacement policy

- `--input PATH` selects a GDS file or directory and defaults to `./gds/base`;
  `--output-dir` defaults to `./gds/fix`. Retain `--input-dir` as a mutually
  exclusive directory-only selector. Process only the selected file in file
  mode; in directory mode, process `<input-dir>/<submission>/*.gds`,
  case-insensitively, sorted by relative path.
- Record the resolved input path and its file/directory type in the run
  configuration. PCell selectors follow the submission-qualified rules above.
- `--pdk-root` selects the current PDK checkout, defaulting to `PDK_ROOT`.
  One is required. Load the PDK's
  `libs.tech/klayout/tech/pymacros/TR-1um_libraries.lym` as trusted local code
  to discover current libraries and PCells for technology `TR-1um`.
- Repeatable `--library NAME=GDS_PATH` registers an additional static library
  under its actual name. Duplicate registration names are errors; this option
  must not silently replace or alias an already registered library.
- By default, refresh a saved static library reference only from a current library
  of exactly the same name and its exactly matching original library cell
  name. Use saved identity rather than a potentially renamed local proxy cell.
- Repeatable `--replace-library 'OLD->NEW'` explicitly authorizes replacing
  static references to `OLD` with cells from `NEW`. PCells require separate
  per-cell authorization below, even when a library mapping exists. Example:
  `--replace-library 'LIB->TR-1um_frame'`. No implicit `LIB` alias is created.
  A mapping takes precedence over same-name resolution for that source library.
  Mappings apply once, not transitively. Reject malformed mappings, conflicting
  destinations for one source, and destinations absent from the current catalog.
- A cross-library mapping retains the original library cell name. If that
  destination cell is absent, preserve the embedded source cell and report it
  unresolved; do not fall back to another library or cell name.
- A library is **defunct/unavailable** when its saved name is absent from the
  loaded catalog for the selected technology. This describes availability in
  this run, not proof that the library no longer exists elsewhere. Report it
  even if an explicit mapping successfully replaces its references.
- Report **non-matching references** when a library exists but the requested
  cell/declaration is missing or incompatible, or when a same-name cell exists
  only in a differently named library without an authorized mapping. Group
  records by original library and list every corresponding local cell, saved
  cell name, candidate destination, action, and reason. These classifications
  may overlap; do not double-count their cells in totals.
- Unresolved references are warnings, not a reason to substitute guessed data.
  If no embedded geometry is available to preserve an unresolved reference,
  fail that file instead of claiming a complete output.

### PCells: preserve by default, opt in individually

Do not regenerate or replace any original PCell by default, including PCells
whose saved library name matches an installed library and PCells with no saved
library. Preserve their embedded geometry, except for the empty-cell removal
policy below. `--replace-library`,
`--replace-non-library`, and `--replace-cell` do not authorize PCell replacement.
A parent-library refresh may introduce PCell variants using the parameters
specified by the refreshed parent. This does not authorize modifying unrelated
existing PCell instances. Match variants by original library, normalized base
PCell declaration name, and the complete parameter set, not generated suffixes:

- Reuse an existing variant when all three match and its recursive data is
  equivalent under the dependency-reuse rules below, regardless of `$<number>`.
  Equal parameters alone are insufficient when embedded geometry differs from
  the current declaration. Preserve the original variant and import a separate
  dependency for the refreshed parent in that case.
- If parameters differ, instantiate a separate variant from the parent's base
  declaration and parameter set. Give it a collision-free local name and direct
  the refreshed parent's instances to it. Unrelated instances retain their
  original definitions and parameters.
- Do not count suffix differences, reuse, or new parameter variants as base-PCell
  updates. Continue to report actual parent-cell changes and geometric XOR.
- Summarize created/reused dependency variants by library and base name, without
  suffixed detail rows, in `pcell_dependency_variants`. Report PCell variant
  definition additions/removals separately as counts, not as base-cell updates.
- Where a parent contains only embedded generated geometry with no recoverable
  parameters, do not invent parameters or reuse a variant based on its suffix.
  Apply the dependency data-equivalence check below: reuse an equivalent
  original embedded definition without changing it, or import separately when
  none is equivalent. Identify new imports as created from embedded data
  (`embedded_without_parameters`, a subset of created variants), and summarize
  reuse separately. Geometry/data reuse does not establish parameter identity
  or authorize regeneration. No declaration regeneration is claimed here.
- Direct replacement of an existing PCell still requires `--replace-pcell`.
  Unreferenced old dependencies may be removed when their parent is refreshed;
  original usage counts describe the input and are not output-inventory counts.

- Recognize generated PCell cells even when saved metadata labels them as
  static library cells or omits their identity: match the normalized saved or
  local base name against registered PCell declarations. A numeric suffix alone
  is not sufficient evidence. Preserve these recognized cells and exclude them
  from static replacement and non-library candidate detail lists. Without saved
  parameters, explicit replacement remains unresolved rather than guessing them.
  Preserve any saved library identity; use `none` when no library was saved.
- Include the deduplicated base names in each library's PCell usage summary
  (`base_cells` in JSON), without individual suffixed variant rows. This summary
  is the exception to suppressing unselected declaration names in detailed lists.
- A generated PCell local name may end in `$` followed by digits, such as
  `via_1$3`. Normalize PCell names by removing trailing `$<digits>` suffixes
  (repeatedly if nested suffixes occur); preserve other dollar signs and digits
  belonging to the base name. Thus `via_1`, `via_1$3`, and `via_1$12` share
  the base name `via_1`; the `1` in `via_1` is not removed. Prefer the saved
  declaration identity when available, applying the same normalization.
- Repeatable `--replace-pcell 'FILE.gds:BASE_PCELL->LIBRARY/DECLARATION'`
  explicitly selects a PCell base name in one input file and its destination
  base declaration. Ignore trailing `$<digits>` suffixes on the source selector
  and source PCell names when matching. A selector for `via_1` or `via_1$3`
  therefore selects all variants of that base in the specified file. Use the
  exact submission-qualified input path (or an unambiguous basename); no
  wildcards or selection of every PCell in a library.
- Replacement geometry must be generated from the destination's registered
  PCell base declaration, using each source variant's own saved parameters.
  Never copy geometry from an already generated PCell instantiation as the
  replacement source. The destination must name a registered base declaration;
  reject a generated variant such as `LIBRARY/via_1$3` as a destination instead
  of using its geometry. A plain static cell with the same name is not a PCell
  replacement source.
- The source may have a different saved library name, a defunct library, or no
  library. This option explicitly authorizes the selected cross-library change
  without requiring a separate library mapping. Reject conflicting selections
  after base-name normalization, non-PCell sources, and missing destination declarations. Report unused
  selections when the specified file or cell is absent.
- Retain the selected source variant's saved parameters. Regenerate only if the selected
  destination declaration can accept and reproduce them. Missing parameters,
  incompatibility, or failed generation preserve the embedded definition and
  produce an unresolved record for that explicitly selected source variant.
- For unselected PCells, omit individual local cell names, declaration names,
  parameter values, candidate matches, and per-cell warnings from both report
  formats and console output. Also omit these details from catalog listings,
  replacement tables, dependency listings, and unavailable/non-matching tables.
  Detailed reporting is permitted only for explicitly selected PCells.
- Instead, include a **PCell usage by library** table for each file and for the
  whole run. Group by the original saved library name, using `none` when there
  is no saved library (`null` in JSON). Count distinct original PCell
  base names per original library, not generated variants or placed instances.
  For example, `via_1`, `via_1$3`, and `via_1$12` in one file contribute one
  used base PCell to their library group. Count the same base name in different
  libraries separately. Include counts for used, selected, fully replaced,
  partially replaced, preserved, and unresolved selected base PCells.
  A base is fully replaced only if every selected source variant succeeds;
  partially replaced means some succeed and some are preserved. Preserved
  means no variants were replaced, including unselected bases.
  `used = fully replaced + partially replaced + preserved`. Unresolved selected
  counts bases with at least one unresolved selected variant, not variant rows.
  Run usage totals sum these per-file base counts; repeated suffix variants
  never inflate usage counts. General cell-change/replacement totals elsewhere
  still count actual local cell definitions and must be labeled separately.
- Include library availability in the usage summary: `true` or `false` for a
  named library and `n/a` (`null` in JSON) for `none`. Do not treat an unselected
  PCell base as an unresolved replacement merely because its library is unavailable.
  The absence of a saved library is not an unavailable-library warning.

### Non-library cells

Inspect every original non-library cell, including top cells, against the
current static library cell catalog using suffix-insensitive cell-name matching.
For this comparison only, strip the first `$` and everything following it from
both the original local name and the library cell name. Thus `OSS_PAD`,
`OSS_PAD$2`, `OSS_PAD$8$1`, and `OSS_PAD$copy` have the comparison name
`OSS_PAD`; `OSS_PAD16` remains distinct. Matching is case-sensitive. This
static-cell rule does not change the separate PCell classification policy.

Keep original local names and exact library cell names in reports and
replacement targets; do not rename source cells merely to discover candidates.
Report candidates as `LIBRARY/CELL`, whether replacement is enabled or not.
Deduplicate identical library/cell candidates. A normalized name match is only
a candidate, not evidence of geometric equivalence. If there are multiple
candidates, including multiple suffixed cells within one library, compare their
recursive filled geometry with each candidate, per layer/datatype, in cell-local
physical coordinates. Apply instance transforms/arrays, normalize database units
on an exact common grid, and use KLayout region XOR so equivalent polygon
fracturing matches. Include polygon, box, and path geometry; text and properties
are not part of this geometric match. Do not select a candidate using a rounded
or unrepresentable comparison.

If exactly one candidate matches, retain only that library/cell in the candidate
list in both JSON and Markdown. If zero or multiple candidates match, retain the
full original candidate list. With `--replace-non-library`, a uniquely matching
candidate is eligible for replacement; without it, narrowing changes reporting
only. Explicit cell mappings continue to take precedence. Do not infer
PCell parameters from plain geometry. Cells known from saved metadata to be
unresolved library references are not classified as non-library cells. PCells
with no library are also excluded; handle them under the PCell policy above.

#### Candidate data comparison

For every reported non-library candidate, compare the original cell's data
with the current library candidate, even when there is only one candidate or
replacement is disabled. Add a **Modified** column to the non-library candidate
table. This column describes whether the candidate's data differs from the
original, not whether a replacement was performed:

- `false`: the compared data is the same.
- `true`: the compared data differs.
- `unknown`: comparison could not be completed reliably; report the reason.

Use the same data scope as replacement-action modification reporting: shapes,
text, properties, and instances, ignoring library context metadata. Normalize
database units and local cell identities so a `$` suffix or renamed dependency
alone does not imply a change. Compare referenced cell data as well, so changed
descendant contents are not hidden by identical instance records. Preserve the
distinction between local-definition changes and indirectly affected cells in
the actual replacement results. An unavailable or unrepresentable comparison
must not be reported as unchanged.

Keep the existing geometry-only candidate narrowing rule above. Geometric
equivalence alone does not establish data equality: for example, different text
or properties can yield `Modified: true` despite empty geometry XOR. Candidate
comparison does not authorize replacement or contribute to actual modified-cell
or replacement totals. Replacement-action `modified` continues to describe the
actual saved result.

In JSON, retain the existing `candidates` list and add `candidate_comparisons`,
keyed by each reported `LIBRARY/CELL`, with `modified` (`true`, `false`, or `null`)
and a `reason` when the value is `null`. In Markdown, align one Modified value
with each candidate in list order, using `<br>` between entries in both columns.
Show an unknown comparison's reason alongside its value. These comparisons use
the original input data, before any replacements in the run.

- Default: report candidates and preserve non-library cells.
- `--replace-non-library` enables replacement when there is exactly one
  matching static library cell. Ambiguous matches remain unchanged and are
  reported with all candidates.
- Repeatable `--replace-cell 'LOCAL_PATTERN->LIBRARY/CELL'` explicitly selects
  an exact destination for matching original non-library cells. The source
  pattern supports case-sensitive shell-style globbing: `*` matches zero or
  more characters, `?` matches one character, and `[abc]` / `[!abc]` match
  character classes. Match the entire original local cell name, including its
  `$` suffix; do not normalize names before applying an explicit glob.
- For example, `--replace-cell 'OSS_PAD$*->TR-1um_frame/OSS_PAD'` matches
  `OSS_PAD$2` and `OSS_PAD$8$1`, but not the unsuffixed `OSS_PAD` or `OSS_PAD16`.
  An exact source name remains supported. Quote the full mapping to prevent
  shell expansion of `$`, wildcards, and `>`.
- The destination is a literal existing `LIBRARY/CELL`, with no wildcard
  expansion or captured-suffix substitution. Explicit mappings may choose a
  differently named or geometrically different static cell and authorize
  replacement without `--replace-non-library`. They never authorize PCell
  replacement, including cells classified as generated PCells without metadata.
- Expand patterns against original non-library cells in each selected input
  file only. Imported cells are not matched again. Validate destinations and
  expanded mappings before publishing any output files. If overlapping
  patterns (including exact names) select different destinations for the same
  cell, fail with a conflict; no first-match, last-match, or exact-name priority.
  Multiple patterns selecting the same destination replace that cell only once.
- Report each affected file, the original local name, the exact destination,
  and the matching source pattern(s). Record mappings that match no eligible
  original non-library cells as unused. Pattern matching does not affect the
  suffix-normalized candidate list or geometric candidate narrowing.
- An explicit cell selection takes precedence over automatic unique matching.
  Imported cells are not reconsidered as new replacement candidates.

### Output geometry and change accounting

Preserve input files and output basenames. Create the output directory if
needed; in directory mode reject identical input/output directories, and in
both modes reject output aliases of input files. Existing output GDS and generated reports may be replaced. Rerunning
can overwrite manual corrections in `gds/fix`. A single-file run replaces only
its submission's GDS/XOR pair and the two run summaries beside the output
GDS; the summaries contain only that file's results.

Preserve instance placement, transformations, arrays, instance properties,
database units, and unaffected design data. Preserve top-cell names except
when the top cell itself is selected for replacement with a differently named
destination. Apply the naming and dependency rules below before publishing.

#### Remove empty cells

Before replacement selection and name-collision resolution, delete cells with
no shapes outside TR-1um `prBoundary` (layer/datatype `235/0`), recursively
including their descendants. A boundary rectangle alone is empty; shapes or
text on any other layer/datatype count as content. Retain parents that reach
nonempty descendants. Delete instances of empty cells, then their definitions,
including empty top cells and empty embedded PCells. Cell/instance properties
alone do not make a cell nonempty. Missing/ghost definitions are not evidence
of emptiness and must still pass unresolved-reference validation.

Repeat cleanup after replacement to remove empty imported definitions. Empty
cells are ignored as replacement candidates and name-collision occupants.
Keep the original input snapshot for change accounting and XOR; boundary-only
removal can therefore produce XOR on layer 235/0. Record removed names separately
for the before/after cleanup phases and include an empty-cell removal total.
A deleted name may later be used by a nonempty library replacement, so do not
infer these removals solely from the final cell-name inventory. Exclude deleted
empty tops from the required output top set; report their absence in XOR data.

#### Reuse unchanged dependencies

- Before importing a replacement subcell, look for an equivalent existing
  output definition. Prefer an equivalent original subcell over a newly
  imported copy, including when names differ only by generated suffixes.
  Search deterministically: exact destination name first, then original names
  in lexical order, then previously imported definitions. Memoize comparisons
  and reuse decisions across all replacements in a file.
- Equivalence must include recursive shapes, text, cell/shape/instance
  properties, hierarchy, transforms, and arrays, ignoring library context and
  local cell names. Normalize physical coordinates on an exact common grid.
  Empty filled-geometry XOR alone is insufficient; different text, properties,
  or hierarchy must not be silently discarded. Unknown or unrepresentable
  equality is not proof of equivalence; report why reuse was not established.
- Reuse the existing cell and its existing descendants without clearing,
  copying, renaming, regenerating, or changing their data. For example, when
  both old and new parents reference equivalent `CHILD`, point the refreshed
  parent at original `CHILD`; do not create `CHILD$1` or remove `CHILD`.
- If no equivalent definition exists, import a new dependency. Use its source
  name if available, otherwise a deterministic collision-free name. Never
  overwrite a differing unselected cell. Other parents continue referencing
  their original subcells. Preserve all instance transforms and properties.
- Resolve the complete replacement plan before mutation. An original cell
  selected for another replacement is reusable only if its planned final data
  remains equivalent. Compare against immutable input snapshots; results must
  not depend on selection order. Reject cycles rather than creating them.
- Apply these rules to static and embedded generated dependencies. Live PCell
  dependencies additionally follow the identity/parameter rules above. Keep
  the existing restrictions on reporting unselected PCell details.
- Remove only obsolete dependencies made unreachable by replacement, after
  all reference redirection and reuse decisions. Never remove a reused cell,
  a cell still referenced by an unaffected parent, or an unselected original
  top cell. Preserving old subcells means preserving reused or still-used
  definitions; it does not require retaining unreachable obsolete trees.

#### Destination names in the saved GDS

- A replaced static cell must use the exact destination cell name, excluding
  the library prefix. `OLD->LIB/NEW` produces `NEW`, redirects every reference
  to selected `OLD` to `NEW`, and removes the superseded `OLD` definition.
  Do not retain `OLD` as a wrapper. This applies even if geometry is unchanged,
  and to saved library references whose local proxy name differs from the
  destination name. Unselected reused dependencies retain their original names.
- Multiple original cells selecting the same library/cell share one final
  destination definition; preserve every original placement. Count replacement
  actions per selected original cell, but added output cells only once.
- If the exact destination name already exists with equivalent final data,
  reuse it. If it belongs to differing unselected static data, search every
  static cell in all loaded libraries, regardless of name, for exact recursive
  data equivalence under the dependency-reuse rules. Geometry alone is not
  sufficient. Do not regenerate or implicitly replace PCells in this fallback.
  When matches exist, replace the conflicting definition with a matching
  library definition and redirect all its original instances. Prefer a matching
  cell with the original name, then sort by library and cell name to choose
  deterministically among data-equivalent matches. Report all matching
  library/cell identities, the chosen identity, and `collision-library-match`
  as the replacement reason. Use the matched cell name when free; otherwise
  allocate a deterministic `$<number>` suffix for this recovered definition.
  This is an explicit exception to exact destination naming: the originally
  selected replacement keeps its requested name. Preserve the recovered cell's
  geometry, text, properties, and intended top-level role. The saved GDS remains
  context-free with embedded library geometry; reports retain library identity.
  If no exact match exists or planned descendant changes prevent safe reuse,
  fail that file with a name-collision diagnostic before publishing outputs.
  Do not overwrite the differing data. Conflicting planned definitions for the
  same destination name also fail. Resolve names as a complete plan, allowing
  names vacated by other successful selections without order dependence.
- For explicitly selected PCells, use the destination declaration base name
  with deterministic variant suffixes as needed for distinct parameter sets;
  do not retain a differently named original declaration base. Static-cell
  exact-name requirements do not collapse distinct PCell parameter variants.
- If a selected top cell is renamed, record the original-to-output top mapping
  and preserve its top-level role. Reject a plan that would make an unselected
  original top cease to be a top or introduces unintended top cells. Cleanup
  must use the planned output top set, not a fixed set of original names.
- Record `output_cell` for each replacement and dependency, plus dependency
  action (`reused` or `imported`) and reason. Report original-to-output renames
  separately from data changes: a rename alone is not a geometry modification.
  Keep actual added/removed-name inventories and add rename/reuse/import totals
  that reconcile with them; many originals may map to one output. Reused
  unchanged dependencies must not inflate modified/added/removed counts.

Save GDS2 with `write_context_info = False`. The output contains embedded
geometry and ordinary cells, without library/PCell context information. A
subsequent run on these outputs cannot recover original library identity;
use original submissions in `gds/base` for repeatable refreshes.
Always perform this save for every successfully processed file, including
files with no replacements or data changes; do not copy the original GDS or
skip writing unchanged layouts. Library reports retain the source library and
source cell supplying replacement data, not the final embedded-cell location.
Disabling Save Context must not change report provenance or change accounting.

Distinguish replacement actions from actual changes:

- `replaced`: a source cell was refreshed or explicitly substituted, even if
  its resulting data equals the original.
- `modified`: persisted cell data changed, including shapes, text, properties,
  or instances. Compare cell definitions after normalizing away library context
  metadata; context removal alone does not mark every cell modified.
- List every modified original cell and every added/removed cell, including
  dependent cells, subject to the PCell detail restrictions above. Report cells
  with changed local definitions separately from
  ancestor cells whose effective geometry changes only through descendants.
- Record source/target library identity, source/target cell name, selection
  reason, action, and modification status for every replacement. Count cells
  once per file; instance multiplicity is not a replacement count.

### Before/after XOR without library resolution

For each successfully written `<base>.gds`, write `<base>_xor.lyrdb` in the
output directory. Reload the original and saved output with library resolution
and PCell regeneration disabled, using the geometry embedded in each file.
Perform this in an isolated context that cannot access registered libraries;
merely disabling context writing on the output is not sufficient.

Use the recorded original-to-output top mapping to pair renamed top cells;
compare each original top against its planned output top once. Compare remaining
unpaired names in the union of before/after top cells, reporting missing tops
explicitly, including empty ones. A same-named non-top cell is not a matching
top. Record both top names in the report when renamed. Recursively collect
geometry with instance transforms and arrays applied. Compute the
symmetric difference per layer/datatype on a common exact coordinate grid
using KLayout's built-in `pya.Region` XOR operator (`before_region ^
after_region`). Do not implement a custom geometric XOR algorithm.
Convert polygons, boxes, and path outlines to KLayout regions; merge each side
before XOR so different polygon fracturing does not create false differences.
An absent top cell is compared with an empty region. Ignore KLayout context
metadata cells. Do not silently round coordinates; fail with a clear reason if
an exact common grid cannot be represented.

Write one marker per connected XOR polygon (including its holes), associated
with the top cell and a layer/datatype category. Marker coordinates are in
microns in that top cell's coordinate system. Write a valid empty `.lyrdb` when
there are no differences. Reports include XOR marker counts and area in square
microns per top cell/layer and per file. Summed areas across different layers
or top cells are diagnostic sums, not unique physical chip area. XOR differences
are expected for successful updates and do not by themselves fail the run.
Text and property changes are included in cell-change accounting but excluded
from geometric XOR.

### JSON and Markdown replacement reports

Write `library_replace_report.json` and `library_replace_report.md` in the
output GDS's directory for a single-file run, or the output root for a
directory run. Both represent the same run and information. Use a versioned
JSON schema (`schema_version: 2`) with run configuration, current library
catalog/source paths, applied mappings, per-file records, and a final summary.
The Markdown version presents per-file results first and overall totals last.
Use deterministic filename, library, cell, and layer ordering. In Markdown
table cells, separate multiple cell names or library/cell candidates with `<br>`
line breaks rather than commas. Escape each name before joining so the breaks
render correctly; JSON retains arrays. Apply the same `<br>` separation to
standalone modified, added, removed, and indirectly affected cell lists, rather
than separating their names with commas. PCell
reporting follows the base-name selection and detail restrictions above.

For unavailable-library warnings, emit at most one warning per original
library per file, rather than one warning per cell. Use this exact form:
`Warning: Original library unavailable <library_name>; no authorized destination.`
Emit it only when applicable references have no authorized destination. Keep
the individual static-cell or explicitly selected PCell records in the grouped
issue table, not duplicated in warnings. Unselected PCells appear only in the
usage summary and do not generate this warning. Console and Markdown use the
singular `Warning:` prefix; JSON stores the same deduplicated message.

In unavailable/non-matching tables, use the column **Available**, with `false`
when the original library is unavailable and `true` when it exists. The JSON
field is `available` with the same meaning, replacing `unavailable`; use
`schema_version: 2` for the revised report schema. Availability always describes
the original library, even if an explicit mapping points to an available target.

Each file record contains:

- input/output paths, completion status, warnings, and errors;
- all replacement actions and all modified, added, removed, and indirectly
  affected cells, with original and destination identities where applicable;
- defunct/unavailable libraries and non-matching references grouped by library,
  with the corresponding cells, candidates, outcomes, and reasons;
- every non-library cell with matching candidates, per-candidate data comparison
  results, and its selected action;
- PCell usage by original library, with details only for explicitly selected
  PCells as specified above;
- unchanged replacement counts and unresolved-reference counts;
- XOR report path, marker count, area, and breakdown by top cell/layer.

Totals include files processed/succeeded/failed, original cells examined,
replacements, modified/added/removed/indirectly affected cells, replacements
with unchanged data, unresolved reference cells, non-library cells with
candidates and those replaced, distinct unavailable libraries, XOR markers,
and summed XOR area. Define cell totals as sums of unique cells within each
file; the same cell name in two files counts twice. Unavailable-library totals
are distinct names across the run. Empty input produces both reports with zero
totals. Per-file and overall counts must reconcile. Include the aggregate PCell
usage-by-library table and PCell totals. Unselected PCells contribute to original
cells examined and usage counts, but not replacement or unresolved-reference
counts. Include unavailable named libraries from the PCell usage summary in the
distinct unavailable-library total; exclude the `none` group.

Stage each file's output GDS and XOR report before publishing that pair.
Record file-level failures, continue with independent files, and write both
run reports including failures; exit nonzero if any file failed. Preflight
configuration/catalog errors stop before processing. Failed files must not
publish a new partial pair; explicitly distinguish any pre-existing outputs
from successful outputs of this run.

### Example commands

```sh
# Same-name library refresh only; report plain-cell candidates.
.venv/bin/python update_gds_libraries.py --pdk-root /Users/kanobailey/TR-1um-prod

# Explicitly migrate legacy frame references and replace unique plain-cell matches.
.venv/bin/python update_gds_libraries.py \
  --pdk-root /Users/kanobailey/TR-1um-prod \
  --replace-library 'LIB->TR-1um_frame' \
  --replace-non-library

# Select a specific destination for a plain cell.
.venv/bin/python update_gds_libraries.py \
  --pdk-root /Users/kanobailey/TR-1um-prod \
  --replace-cell 'LOCAL_FRAME->TR-1um_frame/OSS_FRAME'

# Replace suffixed non-library copies of OSS_PAD.
.venv/bin/python update_gds_libraries.py \
  --pdk-root /Users/kanobailey/TR-1um-prod \
  --replace-cell 'OSS_PAD$*->TR-1um_frame/OSS_PAD'

# Regenerate all variants of this PCell base; preserve other PCell bases.
.venv/bin/python update_gds_libraries.py \
  --pdk-root /Users/kanobailey/TR-1um-prod \
  --replace-pcell 'example.gds:via_1->TR-1um/via_1'
```

### Sample Markdown report

The following is illustrative, not measured output. The JSON report contains
the same records and counts as structured data.

```markdown
# Library replacement report

## example.gds — succeeded

Output: example.gds (without context information)
Original cells examined: 9
Explicit library mapping: LIB -> TR-1um_frame

Warning: Original library unavailable OLD_IO; no authorized destination.

### Replacement actions

| Local cell | Original library/cell | Destination | Reason | Data modified |
| --- | --- | --- | --- | --- |
| OSS_FRAME | LIB/OSS_FRAME | TR-1um_frame/OSS_FRAME | Explicit mapping | Yes |
| PAD | TR-1um_frame/PAD | TR-1um_frame/PAD | Same library name | No |

### Modified cells

| Cell | Change |
| --- | --- |
| OSS_FRAME | Local geometry changed by replacement |

Added cells: none. Removed cells: none.
Indirectly affected cells: TOP (descendant geometry changed).

### Defunct/unavailable and non-matching libraries

| Original library | Available | Local cell | Saved cell | Classification | Outcome |
| --- | --- | --- | --- | --- | --- |
| LIB | false | OSS_FRAME | OSS_FRAME | Unavailable original library | Replaced by explicit mapping |
| OLD_IO | false | IO | IO | Unavailable; candidate NEW_IO/IO | Preserved; no authorized mapping |

### Non-library candidates

| Local cell | Candidate | Modified | Action |
| --- | --- | --- | --- |
| LOGO | TR-1um_Characters2/LOGO | false | Preserved; replacement disabled |

### PCell usage by library

| Original library | Available | Base cells | Used bases | Selected bases | Fully replaced | Partially replaced | Preserved | Unresolved selected |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TR-1um | true | res_poly<br>via_1 | 2 | 0 | 0 | 0 | 2 | 0 |
| none | n/a | cont_g | 1 | 0 | 0 | 0 | 1 | 0 |

### Geometric XOR

Report: example_xor.lyrdb

| Top cell | Layer/datatype | Markers | Area (um²) |
| --- | --- | ---: | ---: |
| TOP | 13/0 | 2 | 8.0 |

## Total summary

| Metric | Count |
| --- | ---: |
| Files processed / succeeded / failed | 1 / 1 / 0 |
| Original cells examined | 9 |
| Replaced cells | 2 |
| Modified / added / removed cells | 1 / 0 / 0 |
| Indirectly affected cells | 1 |
| Replacements with unchanged data | 1 |
| Unresolved reference cells | 1 |
| Non-library cells with candidates / replaced | 1 / 0 |
| Distinct unavailable original libraries | 2 |
| PCell bases used / selected / fully replaced / partially replaced / preserved | 3 / 0 / 0 / 0 / 3 |
| Unresolved selected PCell bases | 0 |
| XOR markers | 2 |
| Summed XOR area (um²) | 8.0 |

### Overall PCell usage by library

| Original library | Available | Base cells | Used bases | Selected bases | Fully replaced | Partially replaced | Preserved | Unresolved selected |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TR-1um | true | res_poly<br>via_1 | 2 | 0 | 0 | 0 | 2 | 0 |
| none | n/a | cont_g | 1 | 0 | 0 | 0 | 1 | 0 |

```

The corresponding candidate comparison in JSON is:

```json
{
  "local_cell": "LOGO",
  "candidates": ["TR-1um_Characters2/LOGO"],
  "candidate_comparisons": {
    "TR-1um_Characters2/LOGO": {"modified": false}
  },
  "action": "preserved",
  "reason": "replacement-disabled"
}
```

### Validation requirements

Regression tests for dependency reuse and naming must cover:

- empty and boundary-only cells, recursive empty parents, empty tops, preservation
  of text/drawing content and other datatypes, and cleanup before name collisions;
- identical static subcells, nested dependencies, suffix-different names, and
  sharing across multiple replaced parents without extra copies;
- embedded generated subcells with no parameters; equal-parameter live PCells
  with equal versus differing embedded data;
- nonempty geometry differences and text/property/hierarchy-only differences,
  exact database-unit conversion, and failed equivalence checks;
- an unchanged parent continuing to reference an unchanged old dependency
  when a refreshed parent needs a different version;
- `OLD->LIB/NEW`, equal-geometry renames, many-to-one mappings, existing equal
  destinations, differing-name collisions, and names vacated by replacements;
- collision recovery across all libraries and differently named cells, same-name
  recovery with a suffix, deterministic choice among equal matches, text/property
  mismatch rejection, and unresolved collisions publishing no new output;
- deterministic results under reordered selections, selected dependencies,
  cycle rejection, reference redirection with arrays/transforms/properties,
  and cleanup preserving reused cells and intended top cells;
- renamed top-cell XOR pairing, missing empty tops, PCell destination base
  names and variant suffixes, report parity and reconciled counts; and
- existing mapping syntax retaining its meaning and help/errors explaining
  original versus destination. Do not silently reinterpret reversed syntax.

Save and reload the fixture outputs to verify actual GDS names and references,
not just in-memory plans. A reuse-only refresh must leave original subcell data
unchanged and add no duplicate dependency definitions.

Tests must cover equal and differing non-library candidate data, a single
candidate, multiple candidates with aligned comparison results, text/property
and descendant-only differences, suffix-only identity differences, comparison
failures, and reporting with replacement disabled. Also cover same-name refresh, prohibited implicit cross-library refresh,
explicit mappings from available and defunct libraries, missing destination
cells, PCell preservation by default (including libraryless PCells), parent refreshes
that reuse equal-parameter variants despite suffix differences or create new
variants for changed parameters while preserving unrelated instances, PCell base-name opt-in and compatibility, suffix-normalized matching and
base-name usage counts, generation from declarations rather than generated
variants, preservation of each variant's parameters, partial replacement counts, suppression of unselected
PCell details in both formats and console output, reconciled usage summaries,
deduplicated unavailable-library warnings, `available` field/column semantics,
unique/ambiguous plain-cell candidates and explicit
selection, dependency collisions, instance transforms/arrays, unchanged
replacements, and complete change accounting. Verify input preservation,
context-free outputs, report parity/totals, empty inputs, and failure handling.
Test suffix-insensitive static candidate discovery (including repeated and
nonnumeric `$` suffixes), retention of exact names in reports, glob expansion
against full local names, exact-selector compatibility, overlapping-pattern
conflicts/deduplication, unused patterns, and exclusion of PCells/imported cells.
Test unique, multiple, and absent geometric matches among same-name library
candidates, including hierarchy, database units, and polygon fracturing. Verify
that Markdown table lists render escaped names separated by `<br>` breaks.
XOR tests must demonstrate that old embedded geometry remains the before
snapshot despite loaded newer libraries, that equivalent polygon fracturing
produces no differences, and that actual changes produce correctly positioned
markers and areas on the correct layer. Include hierarchy, paths, multiple
top cells, and database-unit conversion.

## GDS-to-MDP mask data conversion

### Purpose

Convert one fixed GDS file or every GDS file in a selected directory to the
mask-data version expected
for IP62 processing, writing the converted files to `gds/mdp`.

### External converter

- The conversion is performed by
  `$PDK_ROOT/Tools/MDP_TR-1um_to_IP62.py`.
- The converter uses the KLayout rule file
  `$PDK_ROOT/libs.tech/klayout/tech/drc/run_mdp.drc`.
- The converter's runtime dependencies must be installed before conversion
  is attempted.

### Inputs and outputs

- `--input PATH` accepts a regular GDS file or directory, defaulting to
  `./gds/fix`. Retain `--input-dir` as a mutually exclusive directory-only
  selector. `--output-dir` remains an output directory, defaulting to `./gds/mdp`.
- Input GDS suffixes are matched case-insensitively. Directory mode scans only
  immediate files; file mode converts only the specified GDS.
- Input files are processed in lexicographic filename order.
- Each selected GDS is converted to a corresponding GDS in
  `<output-dir>/<submission>/`.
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
- Missing input paths, missing converter or rule files, invalid input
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
- `--input PATH` selects one source GDS or a source directory, defaulting to
  `gds/mdp`. Retain `--gds-dir` / `-d` as a mutually exclusive directory-only
  selector. The aggregate positional argument remains a separate file input.
- Resolve a source by submission directory and filename, never basename alone.
  Match the submission directory to the manifest `orderId`, case-insensitively
  and treating hyphens/underscores equivalently. Select the mapped drawing file
  within that submission; preserve plain-GDS versus `.mdp.gds` conventions.
  Use existing filename mappings only when they identify a unique selected
  source/ORD pair. Multiple drawings within one submission require an explicit
  mapping or single-file selection; never choose the first file arbitrarily.
- File mode processes only that source's uniquely mapped ORD. Unselected entries
  are skipped without missing-source warnings. Reject an unmapped or ambiguous
  selection before modifying the aggregate. Directory-mode merge continues to
  report unresolved mappings while processing independent valid entries.
- Reject a source file that aliases the aggregate input/output. Directory mode
  must also exclude the aggregate input/output from source discovery.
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

Submission subdirectories may contain files with ordinary `.gds` names, not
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

Source identity is the pair of submission directory and filename. Identical
basenames in different submission directories are valid. For a single-file
input, resolve the target in this order:

1. If `--order-id ORD` is supplied, match that manifest `orderId` explicitly.
   This overrides the parent-directory identity and is valid only with a single
   GDS input. Reject empty values and directory inputs before writing anything.
2. Otherwise match the input's parent directory to the manifest `orderId`,
   ignoring case and treating hyphens and underscores as equivalent.
3. Only when the parent directory supplies no ORD identity, use the existing
   filename mapping if it identifies exactly one manifest entry. An ORD-shaped
   directory absent from the manifest is an error, not a filename fallback.

Require exactly one matching manifest entry and a nonempty `gdsTopCell`.
Reject missing or duplicate entries and missing target-cell names before writing
outputs. Errors must identify the selected source path, inferred and explicitly
requested ORD, matching method, manifest path, and specific failure reason,
including candidate ORD/target-cell pairs for ambiguous matches. Directory-mode
warnings must identify the ORD, input root, and candidate source paths.

For a file outside the submission layout, for example:

```sh
python3 gds_merge.py aggregate.gds --input /tmp/chip.mdp.gds \
  --order-id ORD-260530-005051-01 --manifest ../project/manifest.json
```

Test identical basenames in different submission directories, directory identity
precedence over filename mapping, explicit ORD selection, unknown and duplicate
ORD entries, absent `gdsTopCell`, and rejection of `--order-id` with a directory.

The mapping is therefore:

- aggregate manifest ORD name -> aggregate cell in `ALL_GDSII_MDP.gds`
- aggregate ORD name -> local source file in the selected GDS directory
- source geometry -> aggregate cell replacement geometry

### Merge behavior

#### `replace` mode

- The script reads the aggregate GDS layout and loads user and system TEG entries
  from the project manifest. User entries use `orderId`; `type: teg` entries
  use `githubId` (for example `000_system`) as their source-directory identifier.
  No per-directory manifest is required.
- For a TEG entry, select exactly one GDS from the matching source subdirectory;
  its filename may differ from the manifest's original `gdsFile`. Missing or
  ambiguous sources produce a warning and are skipped, without guessing.
  A single GDS whose parent directory matches the TEG `githubId` also maps to
  that entry. `--order-id` remains an explicit user-entry selector.
- For each selected manifest entry that has a source identifier and a `gdsTopCell`,
  resolve the source GDS from the selected directory or use the explicit source
  file. File mode updates only its mapped aggregate cell in either merge mode.
  TEG mapping applies to both `replace` and `hierarchy` modes and uses the
  manifest's `gdsTopCell` (for example `tr_1um_000_system_teg`) as the target.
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
- In directory mode, a missing mapping or missing local source file is reported
  as a warning/error but does not stop processing the remaining ORD entries.
  In single-file mode, an absent or ambiguous ORD mapping is a preflight error.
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
- `--input PATH` accepts one readable GDS file or a directory. The existing
  positional GDS argument remains supported and also accepts a directory;
  supplying both is an error. One input selector is required.
- Directory mode checks `<input-dir>/<submission>/*.gds`, case-insensitively,
  sorted by relative path, with a fresh layout and separate report pair per file.
  Per-file reports follow the `--output-dir` routing above.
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

For each selected GDS, write both a text report and a KLayout XML report database
beside that input GDS by default. Replace the input's `.gds` suffix with
`.collinear.txt` and `.collinear.lyrdb`, respectively. `--report PATH`
overrides the text report destination; `--lyrdb PATH` independently overrides
the KLayout report destination. These explicit report-file overrides are valid
only for a file input; reject them for directory inputs to prevent reports from
overwriting one another. Parent directories are created as needed and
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

## Netlist extraction and paired LVS comparison

### Scope and programs

Add `extract_netlists.py` for standalone GDS-to-SPICE extraction and
`compare_netlists.py` for comparing two existing netlist collections.
Extraction and comparison are independent operations: the comparer never reads
GDS, runs extraction, or accepts extraction-rule options. Extract each input
collection first using the appropriate drawing or mask rule, then compare the
resulting netlists. Support drawing/drawing, mask/mask, and drawing/mask checks
without changing comparison semantics. The purpose is to verify that layout
edits preserve the same circuit. Use KLayout's extraction engine and
the installed PDK SVS rule, not a separate Python comparison or text differences.

Both programs run without the GUI and generate JSON and Markdown summaries.
Do not change existing GDS, DRC reports, or PDK decks. Extraction may replace
its generated `extracted.cir` after successful validation; comparison never
modifies input netlists. Extraction and
comparison use separate processes so library state and rule variables cannot
leak between files or sides. Record the KLayout version used.

### Inputs, recursive discovery, and pairing

- Standalone extraction accepts `--input PATH`, a GDS file or directory.
  Comparison accepts positional `FIRST SECOND`, both directories or both files.
  Both comparison inputs must contain existing extracted netlists. GDS inputs
  to the comparer are errors; extraction must be invoked separately.
- Unlike the existing one-level GDS collection scanners, these new programs
  recursively discover regular files at every depth, including root-level
  files. Do not follow directory symlinks. Preserve relative paths and sort
  deterministically. Ignore unrelated files.
- Recognize `.gds` for extraction, case-insensitively. Directory comparison
  discovers only files named exactly `extracted.cir`, ignoring other circuit
  files and GDS files beside them. Direct netlist-file inputs may use `.spice`,
  `.cir`, `.sp`, or `.extracted`, case-insensitively. These are all SPICE inputs;
  unsupported constructs must produce explicit parse errors, never silently
  omitted devices or unresolved subcircuits.
- Write one `extracted.cir` in each source GDS's parent directory. For example,
  `gds/base/ORD-123/chip.gds` produces `gds/base/ORD-123/extracted.cir`.
  Preflight the complete extraction batch: multiple selected GDS files in one
  directory are an error because they would overwrite the same netlist. Report
  the conflicting source paths before running any extraction. A direct GDS
  selection explicitly chooses the producer when a directory contains siblings.
- Pair directory comparison inputs by exact relative parent directory, with
  `.` representing the root itself. Thus `gds/base/ORD-123/extracted.cir` pairs
  with `gds/fix/ORD-123/extracted.cir`. GDS basenames and `.mdp` suffixes do not
  affect pairing. Directory names are case-sensitive. Do not provide filename
  suffix-normalization options; every discovered netlist has the same name.
- Direct file inputs form one explicit pair regardless of basename.
- Compare all common keys. Report first-only and second-only keys separately,
  including files in directories absent from the other side. Do not silently
  skip them or claim a complete match. Extraction processes all discovered
  inputs independently of whether a comparison counterpart exists.
- Empty collections produce zero totals and an explicit no-pairs message;
  their status is `no-pairs`, not a verified LVS match. Invalid roots, unreadable
  files, unsupported direct-file types, and ambiguous keys are errors.

### Independent extraction configuration

`extract_netlists.py` requires `--input PATH` and `--rule PATH`. It has no
netlist output-directory option: generated netlists always accompany their GDS.
`compare_netlists.py` requires only its two netlist inputs and `--output-dir PATH`.
There is no implicit PDK extraction-rule default. Each extraction invocation
chooses its own rule; two drawing collections may use the same rule, two mask
collections may use the same mask rule, and mixed collections use different
rules. Rule differences never authorize relaxed comparison.

Support repeatable `--rule-var NAME=VALUE` only on `extract_netlists.py`.
Derive the required top-cell name from the GDS filename by removing the
compound `.mdp.gds` suffix when present, otherwise the final `.gds` suffix.
Recognize these suffixes case-insensitively. Match the remaining basename
exactly, including case: both `chip.gds` and `chip.mdp.gds` require `chip`.
Preserve all other basename components; do not strip arbitrary dot suffixes.

Before invoking extraction, require exactly one top cell and require its name
to equal this derived basename. A missing, differently named, or additional top
cell is a per-file extraction error. Report the source path, expected top name,
and actual top-cell names; do not invoke the deck or publish a new netlist for
that file. Record the failed extraction in its manifest and summaries, continue
with independent files, and exit with an error status. Do not rename the cell,
select a same-named non-top cell, or fall back to another top. There is no
`--top-cell` override. Pass the validated derived name as the reserved
`top_cell` rule variable, and require that circuit in the extracted netlist.

The supported rule contract is a KLayout batch-compatible LVS deck accepting
`input`, `top_cell`, `extracted`, `netlist_only`, `no_combine`, and `report` variables.
The runner supplies absolute staged paths, sets `netlist_only=true` and
`no_combine=true` (disable device combining during extraction), and uses
`klayout -b -r RULE -rd NAME=VALUE` through an argument list without shell
interpolation. Reserve these variable names; reject attempts to override them.
Reject duplicate user-variable names and malformed assignments. Omit unused
optional variables rather than passing strings that Ruby may treat as true.
Preserve deck-relative includes; log the command, working directory, and output.

The local drawing deck at `libs.tech/klayout/tech/lvs/run.lvs` exposes this
contract. The local `IP62/run.lvs` currently lacks equivalent batch/netlist-only
configuration. Do not assume it is interchangeable: use an explicitly supplied
compatible wrapper/deck for IP62, or fail with an actionable diagnostic.
Do not edit the PDK or invent extraction rules to make a comparison pass.

The initial strict reader accepts explicit SPICE subcircuits and built-in
M/Q/R/C/D devices, `.SUBCKT`, `.ENDS`, `.END`, and `.GLOBAL`. It rejects
includes, model-definition directives, and undefined X-device models rather than silently discarding their meaning.
Preserve the SPICE produced by the extraction deck unchanged through validation,
hashing, and publication. The LVS setup supports four-terminal `NMOS`, `NMOSE`,
`PMOS`, `MNE`, and `MPE` X instances directly, so do not remove or replace their `X` (or `x`)
instance prefix; for example, `XM$1` remains `XM$1`. Preserve terminal order,
model names, all parameters, whitespace, line endings, and continuation lines.
Existing native M instances also remain unchanged. The netlist hash describes
the unchanged extracted SPICE. Do not emit MOS-prefix conversion messages or
the `mos_instances_converted` field in new extraction manifests. Existing
manifests containing that legacy field remain readable. Previously extracted
M instances are not reverse-converted; rerun extraction to obtain the deck's
current output.

The extraction-validation reader also supports these MOS X calls directly
and interprets them as four-terminal MOS devices with the exact model identity.
Current extraction uses `MNE` in place of `NMOSE` and also emits `MPE`.
Retain `NMOSE` support for older extractions; do not rename models or treat
`NMOSE` and `MNE` as equivalent in the reader. Model equivalence belongs to
the LVS rule file.
Require `L` and `W`; accept `AS`,
`AD`, `PS`, and `PD`, using KLayout's SPICE numeric parsing and SI-to-micron
scaling (areas to square microns). Preserve escaped net names. Compare all six
parameters, including area/perimeter parameters that KLayout normally treats
as secondary. Apply the same parameter policy to native M devices. Reject
unknown parameters, unsupported model calls, and incorrect terminal counts;
do not ignore parameters in strict reader mode. This model-reader adaptation
is explicitly authorized and is not permission to relax connectivity checks.

Parameters on subcircuit instances are valid and must not cause a blanket
fatal error. This includes resistor and CSIO model calls. Pass non-MOS
subcircuit parameters to the KLayout reader for resolution. This removes the
parameter-presence check only: unresolved model definitions and unsupported
reader semantics must still be reported; do not silently ignore parameters.

The extraction-validation reader also recognizes `F_RS`, `F_RR`, and `F_CSIO` as device model
subcircuits without requiring `.SUBCKT` definitions. `F_RS` has terminals
`A B`; `F_RR` and `F_CSIO` have terminals `A B W` (bulk last). Resistor
parameters are `R`, `L`, `W`, and `M`. CSIO parameters are `C`, `A`, `P`,
`L`, `W`, `X`, `Y`, and `M`. Preserve model identities and all terminals;
enable all listed parameters for comparison without added tolerances.
`M` defaults to one and other omitted parameters to zero. Convert SPICE
length/perimeter values to microns and area to square microns. Preserve the
PDK writer's already-micron `X`/`Y` dimensions without additional scaling;
resistance, capacitance, and multiplicity retain their parsed numeric values.
CSIO terminal roles are distinct. Reject unsupported parameters, incorrect
terminal counts, and unrecognized undefined models. Record these mappings
in extraction manifests and comparison configuration. Extracted SPICE remains
unchanged, including its parameterized X-device representation.

Extraction must accept additional instance/device parameters that are not in
the Python reader's parameter lists. Parameter validation belongs to the LVS
rule file. Preserve the extracted SPICE verbatim, including these parameters.
For structural validation and device counts only, the extraction reader may
omit unknown parameters from its temporary in-memory representation. Record
this validation scope in the extraction manifest; successful extraction is not
an LVS pass. Comparison delegates reading and parameter validation to the
installed PDK `run_svs.lvs` deck; the Python extraction reader is not a
comparison preflight check. Terminal-count checks,
required model parameters, syntax checks, and requested-top validation remain.

A zero process exit code is insufficient. Require a newly generated netlist
at the requested path and parse it successfully with KLayout. A missing output,
empty file, missing requested circuit, failed extraction, or parse error is an
extraction error. A parsed netlist with no circuits is also an error; a valid
circuit with zero devices is permitted and must be reported as such. Never
reuse a stale netlist after an unsuccessful run.

### KLayout LVS comparison policy

Run the installed PDK deck `$HOME/TR-1um-prod/libs.tech/klayout/tech/lvs/run_svs.lvs`
for every pair, using a fresh KLayout batch process. `--rule PATH` may select
another compatible PDK SVS deck; `--klayout` selects the executable. Pass absolute
paths via `-rd target_netlist=FIRST`, `-rd schematic=SECOND`, and `-rd report=REPORT`.
Also pass `-rd input=FIRST_GDS` to provide layout context for the LVS engine
without repeating device extraction. Resolve FIRST_GDS from the first netlist's
extraction manifest `source`; without a manifest, require exactly one GDS file
beside that netlist. Missing or ambiguous source GDS files are comparison errors.
Record the selected GDS path and SHA-256 in the comparison result.

`--pre-align-hook FILE` optionally selects a Ruby hook for the installed SVS
deck. Expand `~` and resolve relative paths against the invocation directory;
require an existing file before launching KLayout. Pass its absolute path as
`-rd pre_align_hook=FILE` on the default comparison and every alternate retry.
Protect the hook against output-path collisions and record its path and SHA-256
in summary configuration and each executed attempt. Omit the variable when
no hook is selected. The runner does not modify or generate the PDK deck.

The deck executes the hook in its LVS context after loading both netlists and
before alignment, using `instance_eval(File.read(hook_path), hook_path, 1)`.
Hooks must log every netlist adjustment with the side, circuit, and action using
`puts` or stderr. The runner captures both streams in that attempt's `lvs.log`,
including hook diagnostics and exceptions; arbitrary silent mutations cannot
be inferred by the runner. Hook exceptions fail the attempt through the normal
SVS error handling. Original netlist files remain unchanged.

The supplied `flatten_generated_pins.rb` hook selects non-top circuits with
at least one pin unnamed or named `$` followed by digits (optionally
preceded by a backslash). Selection on either side applies to both sides by
exact circuit name; protect names that are top-level on either side. Collect
selections before flattening, and log candidate pin counts, protected circuits,
and each circuit flattened on each side.

`--alternate-spice-dir DIR` optionally retries a default mismatch with each
SPICE file immediately in DIR, sorted by filename. Each retry starts from the
original first netlist and replaces complete `.SUBCKT`/`.ENDS` blocks by
case-insensitive subcircuit name using that alternate file. If any subcircuit
in an alternate is absent from the original first netlist, silently skip the
entire alternate file: do not run LVS, print a result, or include an attempt
in the summaries. Reject duplicate, nested, or unterminated definitions and
empty alternate definition sets.
Text outside alternate subcircuit blocks is not imported. Original netlists,
manifests, GDS files, and alternates are never modified. Modified netlists live
only in temporary attempt directories. Continue to use the original first GDS
as layout context and verify provenance against the original netlists.

Print the default result and each attempted result as `KEY: STATUS BASENAME`
(omit BASENAME for the default). Stop at the first match. Execution errors in
the default comparison do not trigger retries; errors in an alternate are
reported and remaining alternates are tried. Store alternate logs and reports
under `<output-dir>/KEY/alternates/FILENAME/`. When an alternate matches, JSON and
Markdown summaries report only that successful result, identifying the
alternate, its hash, replaced subcircuits, and modified-netlist hash. If none
matches, report every attempt and its artifacts; the pair is an error if any
attempt errored, otherwise a mismatch. Totals count pairs, not attempts.
The runner does not implement a second comparison engine or custom comparison
reader. Device handling, parameter checks, alignment, simplification, tolerances,
and port policy belong to the PDK deck. Do not override its switches implicitly.
The Python reader used to validate extraction is not used to validate comparison
inputs; retain file existence, hashes, and provenance checks only.

Execute the unmodified deck by its absolute path, preserving its relative include
resolution. Use a separate staged working directory per pair so fixed-name
outputs such as `svs_report.txt` cannot collide across pairs. Save `lvs.log`,
`comparison.lvsdb`, and `svs_report.txt` when produced under
`<output-dir>/<relative-directory>/`. Record actual artifact paths in the
JSON summary and show failure artifact paths in Markdown. No layout marker
coordinates are promised for standalone-netlist comparison.

Use the deck's explicit pass/fail messages with process status: a nonzero exit
or runtime error is an execution error, not a mismatch or match. A zero exit
without a definitive result, or with conflicting results, is also an error.
Recognize the deck's `INFO : Congratulations! Netlists match.` / `Schematic-vs-Schematic
comparison PASSED.` messages and its `ERROR : Netlists don't match` / `Mismatch
found. Generating report...` messages. Never fall back to the former Python
comparer. Preserve logs on failure and distinguish old report artifacts from
new outputs. Record the selected deck path/hash and KLayout version.

Do not edit or repair the PDK deck implicitly. Incompatibilities or runtime errors
in that deck are surfaced in the per-pair log and summary. Counts and detailed
circuit diagnostics are reported only when supplied by the deck; do not invent
per-circuit pass/fail results from console message counts.

### Outputs and summaries

The comparison output root contains comparison diagnostics and summaries only;
it never creates or modifies input netlists. Extraction writes `extracted.cir`
and `extraction.log` beside each selected GDS. Any retained extraction database
also belongs beside that GDS under the reserved name `extraction.lvsdb`.
Stage artifacts in temporary paths and publish successful outputs beside the
source. This in-source output placement is intentional; generated artifacts
are not GDS and must not be selected by subsequent extraction scans.
Reject output paths that alias a source GDS or comparison input through a
symlink or hard link. Comparison artifacts remain beneath its output root,
which must not be nested within either input collection. Explicit summary
paths must also not overwrite any source or per-file artifact.

Write `lvs_summary.json` and `lvs_summary.md` for comparison, and
`extraction_summary.json` / `extraction_summary.md` for standalone extraction.
For directory extraction, put the extraction summaries at the selected input
root; for a direct GDS, put them beside that GDS. Comparison summaries go under
its explicit output root. Support `--summary PATH` to override the JSON destination, deriving the Markdown
path as in the DRC runner. Create parent directories. Atomically publish staged
successful artifacts and summary files. Before processing each comparison key,
delete its previous `lvs.log`, `comparison.lvsdb`, `svs_report.txt`, and entire
`alternates/` result directory, including attempts not used this time. Do this
before per-pair validation so a failed validation cannot leave old results.
Reject cleanup paths that would remove protected inputs or summary files.
Extraction failures must identify pre-existing artifacts as stale rather than
results of this run. Continue with independent
pairs after per-pair errors. Summaries describe only the current invocation.

Use JSON `schema_version: 1` with configuration, ordered per-item records, and
totals. Extraction configuration records its resolved GDS input, rule path and
content hash, rule variables, filename-derived expected top, and KLayout version. Comparison
configuration records both netlist inputs, relative-directory pairing, the SVS
deck path/hash, deck-controlled comparison policy, and KLayout version. Hash the entry deck; do not claim that
this hash covers all included PDK files. Logs retain extraction details.

Also write `extraction_manifest.json` beside each GDS so provenance survives
single-file reruns and custom summary destinations. This per-directory manifest
is authoritative for that `extracted.cir`; run summaries describe only the
current batch and must not override a newer per-directory manifest. Record the
source GDS path/hash as well as netlist path/hash and extraction status.

An extraction manifest is a producer record: record the relative netlist path,
content hash, and success/failure for every attempted input. If a compared
netlist directory contains an extraction manifest, validate the netlist against
it (and the source GDS hash when the source is available) and
report failed, missing, or stale outputs as errors rather than comparing old
artifacts. Discover extraction manifests recursively as well as `extracted.cir`, so
failed extraction directories are reported even when no netlist was published.
Publish a failed-status manifest when extraction fails; a previous netlist
may remain on disk but must not be accepted as a successful current result.
For externally supplied netlists without a manifest, comparison is allowed;
record that extraction provenance was not verified. The comparer must not
restart failed extraction or choose a rule on the user's behalf.

Each comparison record includes its relative key, both netlist paths and hashes,
available extraction provenance and its verification status,
`status` (`match`, `mismatch`, `error`, `only-first`, or `only-second`), circuit
pair results, circuit/net/device counts when provided by the PDK deck, structured diagnostics,
warnings, and errors. Counts are descriptive and are not the equality test.
Extraction records include source, rule, expected and actual top names, output path, counts,
status, log, warnings, and errors.

Totals reconcile discovered files on each side, paired items, matches,
mismatches, errors, and first-only and second-only items. The separate extraction
summary counts discovered GDS files, extraction attempts, successes, and failures.
A failed producer-manifest entry yields one comparison-item error, not both an
error and a mismatch. Count diagnostics separately from failed
pairs and failed circuits; do not present logger message counts as DRC errors.

LVS Markdown item headings, overview labels, and successful-file entries include
the ORD directory identifier and source GDS filename (for example,
`ORD-260530-005051-01 — chip.gds`). Use the first source GDS when available,
otherwise the available extraction manifest; retain the item key if unavailable.
Markdown starts with an overview table of every pair/unpaired item and status,
then details failures, mismatches, and missing counterparts, followed by totals.
Group successful matches in one final list, without repetitive success sections.
Use the same arrangement for standalone extraction failures and successful files.
Escape filenames and diagnostics consistently with the DRC summary. No KLayout
report hyperlinks are required. Keep artifact paths in JSON and plain-text
Markdown fields where useful.

### Exit status and tests

- `0`: at least one comparison pair, all matched, and no unpaired files/errors;
  standalone extraction succeeds for all discovered files, including zero files.
- `1`: LVS mismatches or unpaired files, without execution errors.
- `2`: preflight, extraction, parsing, provenance-validation, or execution errors (highest priority).
- `3`: comparison found no pairs and no unpaired files or errors.

Tests must cover recursive and direct-file discovery, common and missing
subdirectories, directory-based pairing independent of GDS names, multiple GDS
files targeting one `extracted.cir`, case-sensitive directory names,
path safety, independent extraction invocations with distinct rules/variables,
filename-derived top validation (matching, mismatched, missing, multiple tops,
case differences, `.GDS` extensions, and `.mdp.gds` stems), rejection of top-name
overrides, rejection of GDS by the comparer, paths with spaces, failed commands,
stale producer manifests/outputs, source GDS edits after extraction, single-file
reruns superseding older root summaries, external netlists without manifests, and
no-circuit output.
Use small synthetic decks for executable extraction fixtures, not production
PDK availability. Compare equal connectivity with different ordering/net names,
changed connections, parameters, device types, missing or renamed ports/tops,
valid zero-device circuits, unsupported SPICE, and incompatible device models.
Verify deterministic JSON/Markdown parity, reconciled totals, failure-first
presentation, grouped matches, all exit statuses, and continuation after errors.
End-to-end tests must run extraction independently on two collections, then
invoke the comparer using real KLayout APIs. Cover drawing/drawing, mask/mask,
and mixed rule fixtures. In particular, corresponding `gds/base/ORD/chip.gds`
and `gds/fix/ORD/chip.gds` must produce matching extracted netlists when edits
preserve the circuit; a connectivity or device-parameter change must fail.

### Netlist workflow commands

```sh
# Extract original and edited drawing collections independently.
.venv/bin/python extract_netlists.py --input gds/base \
  --rule /path/to/drawing/run.lvs
.venv/bin/python extract_netlists.py --input gds/fix \
  --rule /path/to/drawing/run.lvs

# Confirm corresponding edited layouts still represent the same circuit.
.venv/bin/python compare_netlists.py gds/base gds/fix \
  --output-dir reports/base-vs-fix

# Independently extract mask data, then compare it with drawing extraction.
.venv/bin/python extract_netlists.py --input gds/mdp \
  --rule /path/to/batch-compatible-ip62/run.lvs
.venv/bin/python compare_netlists.py gds/fix gds/mdp \
  --output-dir reports/fix-vs-mdp

# The same comparer handles two separately extracted mask collections.
.venv/bin/python compare_netlists.py gds/mdp-before gds/mdp-after \
  --output-dir reports/mask-before-vs-after
```

Reference: KLayout's [LVS overview](https://www.klayout.de/doc/manual/lvs_overview.html)
and [netlist input/output documentation](https://www.klayout.de/doc-qt5/manual/lvs_io.html).

## Mask-layer DRC

### Purpose

Run the mask-layer DRC rule on every converted `.mdp.gds` file in `gds/mdp`
and save the resulting reports and summary in `gds/mdp`.

### Inputs

- Use the same `run_klayout_drc.py` runner with `--input PATH` selecting one
  `.mdp.gds` file or a directory of mask-data files. The mask workflow passes
  `./gds/mdp` when no other mask input is chosen; the runner's general default
  remains `./gds/base`. `--gds-dir` is retained as a directory-only selector.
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
- Reports follow the DRC submission-directory output routing; existing reports
  may be replaced.
- After all DRC runs succeed, the runner writes a JSON summary to
  `gds/mdp/drc_summary.json` and a human-readable summary to
  `gds/mdp/drc_summary.md`, using the same per-chip and total summary format
  as the drawing-layer DRC runner. For a non-default input location, use the
  output root (directory mode) or per-file `.lyrdb` report's parent (file mode), or the
  explicit `--summary` destination.
  A single-file run summarizes only that file.
- A KLayout failure stops the run, prevents the summary from being written,
  and propagates a non-zero failure.

### Exit behavior

- A successful run reports each processed file, the summary path, and the
  final processed count.
- Missing input paths or rule files fail before KLayout is invoked.

## File and directory invocation examples

These examples illustrate the `--input` interface. Existing
output and PDK/rule options remain available as described above.

```sh
# Copy all project manifests, one manifest, or one drawing file.
python3 copy_gdsii_drawing_files.py --input /path/to/project
python3 copy_gdsii_drawing_files.py --input /path/to/submission/manifest.json --destination gds/base
python3 copy_gdsii_drawing_files.py --input /path/to/submission/chip.gds --destination gds/base

# Drawing-layer DRC.
python3 run_klayout_drc.py --input gds/base
python3 run_klayout_drc.py --input gds/base/ORD-260820-054538-01/tr_1um_ZEP.gds

# Library refresh.
.venv/bin/python update_gds_libraries.py --input gds/base --pdk-root /Users/kanobailey/TR-1um-prod
.venv/bin/python update_gds_libraries.py --input gds/base/ORD-260820-054538-01/tr_1um_ZEP.gds --pdk-root /Users/kanobailey/TR-1um-prod

# MDP conversion (PDK_ROOT supplies the converter/rule defaults).
.venv/bin/python convert_gds_to_mdp.py --input gds/fix
.venv/bin/python convert_gds_to_mdp.py --input gds/fix/ORD-260820-054538-01/tr_1um_ZEP.gds

# Merge sources into one aggregate.
.venv/bin/python gds_merge.py ../project/ALL_GDSII_MDP.gds --input gds/mdp
.venv/bin/python gds_merge.py ../project/ALL_GDSII_MDP.gds --input gds/mdp/ORD-260820-054538-01/tr_1um_ZEP.mdp.gds

# Collinear checks, with per-file reports.
.venv/bin/python check_collinear_edges.py --input gds/fix
.venv/bin/python check_collinear_edges.py --input gds/fix/ORD-260820-054538-01/tr_1um_ZEP.gds

# Mask-layer DRC.
python3 run_klayout_drc.py --input gds/mdp --rule-name run_IP63.drc
python3 run_klayout_drc.py --input gds/mdp/ORD-260820-054538-01/tr_1um_ZEP.mdp.gds --rule-name run_IP63.drc

# Existing helper, retaining its configured PDK and library mapping.
zsh update_libraries --input gds/base
zsh update_libraries --input gds/base/ORD-260820-054538-01/tr_1um_ZEP.gds
```

### `update_libraries` helper behavior

The helper must forward input selection to `update_gds_libraries.py`, preserving
its configured output directory, PDK path, and explicit `LIB->TR-1um_frame`
mapping. Use its default input only when no selector was supplied. Do not
unconditionally append `--input-dir gds/base` when forwarding `--input`.
Do not run the update as part of changing this specification.

## `check_netlist_ports.py`

Accept one positional input: a SPICE netlist file or a directory. Recursively
discover files named exactly `extracted.cir` for directory inputs. Check all
discovered files, including non-ORD directories, without modifying them or
running extraction/LVS. Use the shared extraction-validation reader with
unknown parameters allowed and no simplification or generated-pin creation.
Require exactly one top-level circuit and exactly 16 pins on that circuit.
Print count/total, file, top circuit, observed port count, and PASS/FAIL; list
pin names for count failures. Report malformed netlists and ambiguous top
circuits as errors, continuing to remaining files. Print final counts.
Exit 0 when all pass, 1 for incorrect port counts, 2 for read/structure errors
(taking precedence over count failures), or 3 when no netlists are found.

## `run_cvc.py`

Accept a single extracted SPICE file or recursively discover `extracted.cir`
under a directory. Use `--tech-dir` (default
`/Users/kanobailey/github/extra_be_checks/tech/TR-1um`) for `spi2cdl`, `cvcrc`,
`cvc.models`, and default `cvc.power`; use `--cvc` to select the installed
`cvc_rv` executable. Determine the unique top circuit from the netlist.
Recover its exact case from the converted CDL's `.SUBCKT` declaration before
setting DESIGN_NAME: the KLayout reader normalizes names, but CVC is case
sensitive. Reject absent or ambiguous matching declarations.
Convert with the technology's spi2cdl and publish `extracted.cdl` beside the
input. Run CVC in an isolated working directory with DESIGN_NAME set to the
netlist top, PDK to the technology directory name, and LVS_ROOT to its
parent's parent. Use a local cvc.power when present, otherwise the technology
power file. Preserve input netlists. If CVC exits zero but its report lacks a
completion marker or error total, inspect the exact top-level CDL port names
for joined names such as `P1|VSS`. Create a local cvc.power from the selected
power file: convert the matching supply definition into an alias, for example
`#define VSS power 0.0`, and add `P1|VSS power VSS`. Comment other member
definitions (such as P1) with a leading `#`. Leave existing voltage references
such as `min@VSS` unchanged. Reject an already-defined alias with the same name
rather than creating a duplicate. For groups without a supply, retain the first matching
definition only if all matching settings agree. Reject multiple supply
definitions or ambiguous/conflicting definitions rather than choosing silently.
Only exact member definitions are eligible; wildcard rules are left untouched.
Back up any existing local power file before replacing it. Never modify the
technology power file. Retry CVC once with the adjusted local file, recording
the changes and backup path in JSON and retaining both attempts' process output
in cvc_run.log. Without applicable changes, keep the original incomplete-report
error. A successful retry still requires completion and total markers.
Save CVC-produced cvc.* artifacts beside the input, excluding the staged power
file; save captured process output and errors in cvc_run.log. A completed check
requires zero process exit status and CVC End and Total markers in cvc.log.
Report violations separately from execution errors, continue after per-file
failures, and write cvc_summary.json and cvc_summary.md in the input directory
(or file parent). Print progress and a final count of projects with errors.
Exit 0 for clean checks, 1 for violations, 2 for execution/input errors, and
3 for no input files. Do not run checks merely when installing this program.

CVC summary JSON records whether a non-default (per-directory) cvc.power was
used and the nonzero category lines from the final `CVC: Error Counts` block.
The Markdown overview marks non-default power usage even for successful checks.
For completed checks with violations, per-file details show those nonzero lines
in a text block, excluding `CVC: Total:` and zero-count categories, instead of
status/mismatch and log-path listings. For non-default power files, show a
unified diff against the technology default instead of the local power path,
including for successful checks. Record this diff in JSON at run time so it
describes the configuration used. Explicitly state when a local file has no
content differences. Retain the source power path in JSON for provenance.
Execution errors retain diagnostic messages and log paths.

CVC summary item labels use the source GDS basename (without `.gds`) instead
of `extracted.cir`, retaining the relative submission directory. Prefer the
extraction manifest's source path, then the unique sibling GDS, then the parsed
top name; fall back to the input stem if none is available. Apply the labels
consistently to Markdown, JSON item keys, and console status lines.

For every CVC project with violations or execution errors, include relative
Markdown links to its local cvc.power and the current run's cvc.error when
available. Copy the default power file beside the netlist on failure if no
local file exists; never overwrite existing local definitions. After CVC
execution, decompress cvc.error.gz to cvc.error before publishing artifacts,
retaining the compressed original too. Record the error-file path in JSON.
Do not link stale error files from previous runs when the current run did not
produce one. Preserve power diffs and nonzero error-category details.

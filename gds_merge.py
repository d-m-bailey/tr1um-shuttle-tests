#!/usr/bin/env python3

from input_selection import add_input_arguments, selected_input, gds_inputs, protect_inputs, aliases

import argparse
import json
import os
import re
import sys
from pathlib import Path

import klayout.db as db
from termcolor import cprint


ORDER_TO_LOCAL_GDS = {
    "ORD-260530-005051-01": "tr_1um_i2c_slave_async.gds",
    "ORD-260530-202824-01": "tr_1um_ishikai01.gds",
    "ORD-260530-202824-02": "tr_1um_ishikai02.gds",
    "ORD-260605-053628-01": "tr_1um_kyoto_ths_01.gds",
    "ORD-260605-053628-02": "tr_1um_kyoto_ths_02.gds",
    "ORD-260706-001837-01": "tr_1um_sanken.gds",
    "ORD-260723-215727-01": "tr_1um_fujimoto_kuniaki.gds",
    "ORD-260722-033310-01": "tr_1um_fujimoto_kuniaki2.gds",
    "ORD-260820-054538-01": "tr_1um_ZEP.gds",
    "ORD-260614-000834-01": "tr_1um_atmarktechno.gds",
}


def normalize_name(value: str | None) -> str:
    if value is None:
        return ""
    value = value.strip()
    value = re.sub(r"\.mdp$", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\.gds$", "", value, flags=re.IGNORECASE)
    return re.sub(r"[^A-Za-z0-9_]+", "_", value).strip("_")


def find_gds_files(directory: str | os.PathLike[str], recursive: bool = False):
    """Return .gds files in the given directory."""
    base = Path(directory).resolve()
    return gds_inputs(base)


def load_manifest_entries(manifest_path: Path):
    """Return user and system TEG entries with source-directory mappings."""
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest_data.get("entries", [])
    return [entry for entry in entries if isinstance(entry, dict) and
            ((entry.get("type") == "user" and entry.get("orderId")) or
             (entry.get("type") == "teg" and entry.get("githubId")))]


def submission_id(entry):
    return entry.get('githubId') if entry.get('type') == 'teg' else entry.get('orderId')


def resolve_local_source_path(order_id: str, source_dir: Path) -> Path | None:
    """Map an ORD to the corresponding local GDS file in the selected source directory."""
    local_name = ORDER_TO_LOCAL_GDS.get(order_id)
    candidates: list[Path] = []

    if local_name:
        candidates.append((source_dir / local_name).resolve())

    stem = normalize_name(local_name)
    for file_path in find_gds_files(source_dir, recursive=False):
        if file_path.stem == stem or normalize_name(file_path.stem) == stem:
            candidates.append(file_path.resolve())

    for candidate in candidates:
        if candidate.exists():
            return candidate

    cprint(f"Error: no local GDS source found for {order_id} in {source_dir}; skipping.", "red", attrs=["bold"], file=sys.stderr)
    return None


def copy_cell_shapes(source_cell, target_cell):
    """Clear and replace target cell geometry with the source cell geometry."""
    target_cell.clear()
    for layer_id in source_cell.layout().layer_indices():
        layer_info = source_cell.layout().get_info(layer_id)
        target_layer_id = target_cell.layout().insert_layer(layer_info)
        target_cell.shapes(target_layer_id).insert(source_cell.shapes(layer_id))


def replace_cell_with_source(target_layout, target_cell_name, source_top):
    """Replace a target aggregate cell using the source top-cell geometry."""
    if not target_layout.has_cell(target_cell_name):
        raise KeyError(f"Aggregate cell '{target_cell_name}' not found")
    target_cell = target_layout.cell(target_cell_name)
    copy_cell_shapes(source_top, target_cell)


def copy_cell_hierarchy(target_layout, target_cell_name, source_top):
    """Copy the full source cell hierarchy under the target aggregate cell name."""
    if target_layout.has_cell(target_cell_name):
        target_cell = target_layout.cell(target_cell_name)
        target_cell.clear()
    else:
        target_cell = target_layout.create_cell(target_cell_name)

    try:
        target_cell.copy_tree(source_top)
    except Exception as exc:  # pragma: no cover - runtime API availability is environment-specific
        raise RuntimeError(f"Failed to copy full hierarchy for {target_cell_name}: {exc}") from exc


def merge_manifest_cells_to_aggregate(top_file_path, output_file_path, source_dir, manifest_path, mode, *, order_id=None):
    """Merge source GDS files into the aggregate layout in replace or hierarchy mode."""
    if mode not in {"replace", "hierarchy"}:
        raise ValueError(f"Unsupported mode '{mode}'")

    source_dir = Path(source_dir).resolve()
    top_file_path, output_file_path = Path(top_file_path).resolve(), Path(output_file_path).resolve()
    sources = gds_inputs(source_dir)
    if order_id is not None and (not source_dir.is_file() or not order_id.strip()):
        raise ValueError('--order-id requires a single GDS file and a nonempty ORD')
    if source_dir.is_file():
        protect_inputs([top_file_path, output_file_path], sources)
    else:
        sources = [p for p in sources if not aliases(p, top_file_path) and not aliases(p, output_file_path)]
    manifest_entries = load_manifest_entries(Path(manifest_path))
    def order_key(value):
        return (value or '').replace('-', '_').casefold()

    def mapped_name(order):
        return next((name for key, name in ORDER_TO_LOCAL_GDS.items() if order_key(key) == order_key(order)), None)

    def candidates(entry):
        if entry.get('type') == 'teg':
            return [p for p in sources if p.parent.name == entry['githubId']]
        order = entry.get('orderId')
        submission = [p for p in sources if order_key(p.parent.name) == order_key(order)]
        local_name = mapped_name(order)
        def name_matches(path):
            return normalize_name(path.stem) == normalize_name(local_name)
        if submission:
            if len(submission) == 1:
                return submission
            return [p for p in submission if local_name and name_matches(p)]
        known_orders = {order_key(submission_id(e)) for e in manifest_entries}
        matches = [p for p in sources if local_name and name_matches(p)
                   and order_key(p.parent.name) not in known_orders
                   and not order_key(p.parent.name).startswith('ord_')]
        # Filename fallback must identify both a unique file and a unique ORD.
        owners = [e for e in manifest_entries if local_name and
                  normalize_name(mapped_name(e.get('orderId'))) == normalize_name(local_name)]
        return matches if len(owners) == 1 else []

    selections = [(entry, candidates(entry)) for entry in manifest_entries]
    selections = [(entry, matches if len(matches) == 1 and sum(matches[0] in others for _, others in selections) == 1 else [])
                  for entry, matches in selections]
    if source_dir.is_file():
        inferred = source_dir.parent.name
        requested = order_id if order_id is not None else inferred
        entries = [entry for entry in manifest_entries
                   if ((order_id is not None and entry.get('type') == 'user'
                        and order_key(entry.get('orderId')) == order_key(requested)) or
                       (order_id is None and
                        (entry.get('type') == 'teg' and entry.get('githubId') == inferred or
                         entry.get('type') == 'user' and order_key(entry.get('orderId')) == order_key(inferred))))]
        method = 'explicit --order-id' if order_id is not None else 'submission directory'
        if not entries and order_id is None and not order_key(inferred).startswith('ord_'):
            method = 'filename fallback'
            entries = [entry for entry in manifest_entries
                       if mapped_name(entry.get('orderId')) and
                       normalize_name(source_dir.stem) == normalize_name(mapped_name(entry.get('orderId')))]
        diagnostic = (f'Source {source_dir}; inferred ORD={inferred!r}; '
                      f'requested ORD={requested!r}; matching via {method}; manifest={manifest_path}')
        if len(entries) != 1:
            matches = [(submission_id(entry), entry.get('gdsTopCell')) for entry in entries]
            reason = 'no matching submission entry' if not entries else 'multiple matching submission entries'
            raise ValueError(f'{diagnostic}: {reason}; matches={matches}. '
                             'Check the submission directory and manifest, or use --order-id for an explicit target.')
        if not entries[0].get('gdsTopCell'):
            raise ValueError(f"{diagnostic}: submission {submission_id(entries[0])} has no gdsTopCell")
        selections = [(entries[0], [source_dir])]
    if not sources:
        print('No source GDS files selected; aggregate unchanged.')
        return 0

    target_layout = db.Layout()
    target_layout.read(str(top_file_path))

    processed = 0

    for entry, matches in selections:
        order_id = submission_id(entry)
        target_cell_name = entry.get("gdsTopCell")
        if not target_cell_name:
            cprint(f"Warning: manifest submission {order_id} has no gdsTopCell; skipping.", "yellow", file=sys.stderr)
            continue

        if len(matches) != 1:
            cprint(f'Warning: no unique source for submission {order_id} under {source_dir}; candidates={[str(p) for p in candidates(entry)]}; check submission directories and manifest; skipping.', 'yellow', file=sys.stderr)
            continue
        source_gds_path = matches[0]

        if not target_layout.has_cell(target_cell_name):
            cprint(
                f"Error: aggregate cell '{target_cell_name}' not found in {top_file_path}; skipping.",
                "red",
                attrs=["bold"],
                file=sys.stderr,
            )
            continue

        source_layout = db.Layout()
        source_layout.read(str(source_gds_path))
        source_top = source_layout.top_cell()
        if source_top is None:
            cprint(f"Warning: no top cell in {source_gds_path.name}; skipping.", "yellow", file=sys.stderr)
            continue

        if mode == "replace":
            replace_cell_with_source(target_layout, target_cell_name, source_top)
        else:
            copy_cell_hierarchy(target_layout, target_cell_name, source_top)

        print(f"Updated {target_cell_name} from {source_gds_path.name} [{mode}]")
        processed += 1

    output_file_path.parent.mkdir(parents=True, exist_ok=True)
    target_layout.write(str(output_file_path))
    cprint(f"Successfully saved merged layout to {output_file_path} ({processed} cells updated)", "green")
    return processed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Replace aggregate ORD cells with either the verified shape data or the full source hierarchy from a configurable GDS directory."
    )
    parser.add_argument("gds_top", nargs="?", default="../project/ALL_GDSII_MDP.gds", help="Aggregate GDS file to update.")
    add_input_arguments(parser, legacy=('--gds-dir', '-d'))
    parser.add_argument("--order-id", help="Explicit manifest ORD target for a single --input GDS file")
    parser.add_argument("--manifest", default="../project/manifest.json", help="Project manifest containing ORD-to-cell mapping.")
    parser.add_argument("--gds_out", "-o", help="Output GDS file (default: replace the input aggregate)")
    parser.add_argument(
        "--mode",
        choices=["replace", "hierarchy"],
        default="replace",
        help="replace copies only the top-cell layer shapes; hierarchy copies the full source cell tree.",
    )

    args = parser.parse_args()

    gds_top = Path(args.gds_top).resolve()
    output_path = Path(args.gds_out).resolve() if args.gds_out else gds_top
    source_dir = selected_input(parser, args, Path('gds/mdp'))
    manifest_path = Path(args.manifest).resolve()

    merge_manifest_cells_to_aggregate(gds_top, output_path, source_dir, manifest_path, args.mode, order_id=args.order_id)

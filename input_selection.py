"""Shared file/directory selection and input-preservation checks."""
from pathlib import Path


def add_input_arguments(parser, *, legacy=None, positional=None):
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--input', type=Path, help='Input file or directory')
    if legacy:
        group.add_argument(*legacy, type=Path, dest='legacy_input', help='Input directory (compatibility option)')
    if positional:
        group.add_argument(positional, nargs='?', type=Path, help='Input file or directory')


def selected_input(parser, args, default=None, positional=None):
    legacy = getattr(args, 'legacy_input', None)
    path = args.input or legacy or (getattr(args, positional, None) if positional else None) or default
    if path is None:
        parser.error('an input file or directory is required')
    path = Path(path).resolve()
    if legacy is not None and not path.is_dir():
        parser.error('the compatibility input option requires a directory; use --input for a file')
    if not path.is_dir() and not path.is_file():
        parser.error(f'Input is not a regular file or directory: {path}')
    return path


def gds_inputs(path):
    path = Path(path).resolve()
    if path.is_file():
        if path.suffix.lower() != '.gds':
            raise ValueError(f'Expected a GDS file: {path}')
        return [path]
    if not path.is_dir():
        raise FileNotFoundError(f'Input is not a regular file or directory: {path}')
    files = (p for directory in path.iterdir() if directory.is_dir()
             for p in directory.iterdir() if p.is_file() and p.suffix.lower() == '.gds')
    return sorted(files, key=lambda p: p.relative_to(path).as_posix())


def aliases(first, second):
    first, second = Path(first), Path(second)
    return first.resolve() == second.resolve() or (first.exists() and second.exists() and first.samefile(second))


def protect_inputs(outputs, inputs):
    outputs, inputs = list(outputs), list(inputs)
    for index, output in enumerate(outputs):
        if any(aliases(output, previous) for previous in outputs[:index]):
            raise ValueError(f'Multiple outputs alias the same path: {output}')
        for source in inputs:
            if aliases(output, source):
                raise ValueError(f'Output would overwrite input: {output}')


def submission_path(source):
    """Identify a selected GDS by submission directory and filename."""
    source = Path(source)
    return Path(source.parent.name) / source.name


def report_destination(source, output_dir=None):
    """Choose the per-file report stem, preserving the submission under a root."""
    return Path(output_dir).resolve() / submission_path(source) if output_dir is not None else Path(source)

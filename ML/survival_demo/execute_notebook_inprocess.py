"""Execute a trusted notebook with IPython when kernel sockets are unavailable.

All code cells execute in order in one shared namespace. Rich outputs are
captured as real notebook outputs. This is not a substitute for a Jupyter UI
test, and the execution method is recorded in notebook metadata.
"""
import argparse
import os
import sys
from pathlib import Path

import nbformat
from IPython.core.interactiveshell import InteractiveShell
from IPython.utils.capture import capture_output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('notebook', type=Path)
    args = parser.parse_args()
    path = args.notebook.resolve()
    os.chdir(path.parent)
    sys.path.insert(0, str(path.parent))
    notebook = nbformat.read(path, as_version=4)
    shell = InteractiveShell.instance()
    count = 0
    for index, cell in enumerate(notebook.cells):
        if cell.cell_type != 'code':
            continue
        count += 1
        with capture_output(display=True) as captured:
            result = shell.run_cell(cell.source, store_history=True)
        cell.execution_count = count
        cell.outputs = []
        for name in ['stdout', 'stderr']:
            value = getattr(captured, name)
            if value:
                cell.outputs.append(nbformat.v4.new_output('stream', name=name, text=value))
        for output in captured.outputs:
            cell.outputs.append(nbformat.v4.new_output('display_data', data=output.data, metadata=output.metadata))
        error = result.error_before_exec or result.error_in_exec
        if error:
            raise RuntimeError(f'Cell {index} failed: {error}\n{captured.stdout}\n{captured.stderr}') from error
        print(f'Executed cell {index}: {len(cell.outputs)} outputs', flush=True)
    notebook.metadata['execution_verification'] = {
        'method': 'IPython in-process; isolated kernel sockets unavailable in build environment',
        'all_code_cells_completed': True,
        'code_cells': count,
    }
    nbformat.validate(notebook)
    nbformat.write(notebook, path)
    print(f'Saved {path.name}: {count} code cells completed.')


if __name__ == '__main__':
    main()

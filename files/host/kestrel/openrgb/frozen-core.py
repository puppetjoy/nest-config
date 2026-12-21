#!/usr/bin/python3 -I
"""Keep the existing frozen-core.service as Kestrel's only SDK writer."""
import runpy

if __name__ == '__main__':
    runpy.run_path('/usr/local/lib/plumage/plumage.py')['render']()

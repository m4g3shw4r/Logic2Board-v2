"""Public CLI dispatcher. Keep local document commands free of retrieval dependencies."""
import sys

def main():
    if sys.argv[1:3] == ['kb', 'docs']:
        from src.cli.catalog import main as documents_main
        return documents_main(sys.argv[3:])
    if sys.argv[1:3] == ['kb', 'candidates']:
        from src.cli.candidates import main as candidates_main
        return candidates_main(sys.argv[3:])
    from src.cli._legacy_main import main as legacy_main
    return legacy_main()

def __getattr__(name):
    if name.startswith('__'):
        raise AttributeError(name)
    from importlib import import_module
    return getattr(import_module('src.cli._legacy_main'), name)

if __name__ == '__main__':
    main()

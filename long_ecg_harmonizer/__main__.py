"""python -m long_ecg_harmonizer            -> desktop application
python -m long_ecg_harmonizer <file>     -> desktop application, opening <file>
python -m long_ecg_harmonizer cli ...    -> command-line interface (see cli.py)"""
import sys

if len(sys.argv) > 1 and sys.argv[1] == "cli":
    from .cli import main
    main(sys.argv[2:])
else:
    from .app import main
    sys.exit(main())

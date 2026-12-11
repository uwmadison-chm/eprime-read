"""Logging: the library only logs, and the CLI decides where it goes."""

import logging
import subprocess
import sys

from eprime_read.cli import main


def test_import_configures_nothing_outside_the_package():
    """Importing must not add handlers to the root logger or set its level."""
    code = (
        "import logging, eprime_read;"
        "root = logging.getLogger();"
        "assert not root.handlers, root.handlers;"
        "assert root.level == logging.WARNING;"
        "own = logging.getLogger('eprime_read').handlers;"
        "assert [type(h).__name__ for h in own] == ['NullHandler'], own"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_verbose_reports_debug_detail_on_stderr(inputs, capsys):
    path = inputs / "ASRT_play-8000-2.edat2"
    assert main(["convert", "-v", str(path)]) == 0
    err = capsys.readouterr().err
    assert f"{path}: debug:" in err


def test_default_level_is_quiet_on_a_good_file(inputs, capsys):
    assert main(["convert", str(inputs / "ASRT_play-8000-2.edat2")]) == 0
    assert capsys.readouterr().err == ""


def test_cli_leaves_the_package_logger_level_alone(inputs, capsys):
    main(["convert", str(inputs / "ASRT_play-8000-2.edat2")])
    capsys.readouterr()
    assert logging.getLogger("eprime_read").level == logging.NOTSET

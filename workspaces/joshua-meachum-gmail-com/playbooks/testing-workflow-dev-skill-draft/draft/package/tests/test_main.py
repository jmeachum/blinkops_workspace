from blink_context import make_context
from testing_workflow_dev_skill import main


def test_main_prints_this_worked(capsys):
    main(make_context())
    assert capsys.readouterr().out == "This worked\n"

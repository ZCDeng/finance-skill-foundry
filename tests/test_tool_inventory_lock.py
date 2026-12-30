from tools.tool_inventory import ALLOWED_REMOVALS, collect, removals


def test_preserve_finance_tools():
    assert not (missing := removals(collect())), "\n".join(missing)


def test_missing_control_is_named_and_retired_commands_are_allowed():
    inventory = collect()
    commands = inventory["cli"]["commands"]
    commands[:] = [name for name in commands if name not in ALLOWED_REMOVALS]
    assert not removals(inventory)
    commands.remove("finance-controls-run")
    assert removals(inventory) == ["cli/commands: finance-controls-run"]

"""The assistant can actually declare the same contract the execution layer enforces."""
from foundry.tool_contracts import tools_for_seat


def test_period_contract_and_authorized_repair_tools_are_published():
    definitions = {item["name"]: item for item in tools_for_seat("analysis")}
    for name in ['analysis-save', 'analysis-script', 'analysis-script-start']:
        properties = definitions[name]['parameters']['properties']['spec']['properties']
        assert properties['period_binding']['properties']['mode']['enum'] == ['current']
    assert 'dashboard_repair_read' in definitions
    assert 'dashboard_repair_propose' in definitions
    assert definitions['dashboard_repair_propose']['parameters']['properties']['spec']['required'] == ['run_id', 'spec']

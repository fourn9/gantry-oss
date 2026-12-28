"""Price *one* optional question on reversible work. Never waive a required check."""
from .model import require


def _question(q, weights, costs, scenarios, complete):
    answers = q['responses']
    require(answers.keys() <= scenarios, 'invalid_input', 'Unknown question scenario')
    row = {'id': q['id'], 'to': q['to'], 'recommendation': 'required' if q['mandatory'] else 'unknown'}
    if not complete or set(answers) != scenarios:
        return {**row, 'reason': 'incomplete_estimates'}
    # Joint weights use a common integer denominator. Compare without any
    # rounding, including extremely rare replies and exact indifference.
    scale = 1000 * sum(weights.values())
    before = 1000 * min(sum(weights[s] * cost[s] for s in scenarios) for cost in costs.values())
    after = 0
    for label in set.union(*(set(v) for v in answers.values())):
        after += min(sum(weights[s] * answers[s].get(label, 0) * cost[s] for s in scenarios)
                     for cost in costs.values())
    delay = max(0, q['wait_ms'] - q['overlap_ms'])
    net = before - after - delay * scale
    if not q['mandatory']:
        row['recommendation'] = 'ask' if net > 0 else 'defer' if net < 0 else 'tie'
    return {**row, 'before_ms': before / scale, 'after_ms': after / scale,
            'serial_delay_ms': delay, 'net_ms': net / scale, 'numerator': net, 'denominator': scale}


def price(consultation, scenarios, designs, complete):
    weights = consultation['weights']
    costs = consultation['rework_ms']
    require(weights.keys() <= scenarios and costs.keys() <= designs
            and all(row.keys() <= scenarios for row in costs.values()),
            'invalid_input', 'Unknown design or scenario in consultation')
    available = (complete and set(weights) == scenarios and set(costs) == designs
                 and all(set(row) == scenarios for row in costs.values()))
    rows = [_question(q, weights, costs, scenarios, available) for q in consultation['questions']]
    useful = [r for r in rows if r['recommendation'] == 'ask']
    best = max((r['numerator'] for r in useful), default=None)
    required = [r['id'] for r in rows if r['recommendation'] == 'required']
    return {'questions': rows, 'required': required,
            'best_optional': [] if required else [r['id'] for r in useful if r['numerator'] == best],
            'advisory': True, 'scope': 'One question about reversible preparation at a time. '
            'Re-estimate after a reply. Required work and verification never depend on this estimate.'}

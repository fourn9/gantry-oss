"""Small exact planning problems. Neither computation grants test credit."""
from itertools import combinations


def coverage(portfolio, policies, signals, categories):
    """Find the least charged set serving all observable groups, after observation."""
    rows = portfolio['burden']
    if set(rows) != set(policies):
        return {'status': 'incomplete'}
    rates = portfolio['unit_ms']
    served = {name: {k for k in signals if choices[k]} for name, choices in policies.items()}

    def price(names):
        counts = {'variants': len(names)}
        for key in categories:
            counts[key] = len({v for name in names for v in rows[name][key]})
        setup = sum(rows[name]['setup_ms'] for name in names)
        return counts, setup, setup + sum(rates[k] * v for k, v in counts.items())

    def describe(names):
        counts, setup, total = price(names)
        witness = {}
        for k in signals:
            for name in names:
                if k in served[name]:
                    witness[k] = {'design': name, 'response': policies[name][k][0]}
                    break
        return {'designs': list(names), 'feasible': len(witness) == len(signals), 'by_signal': witness,
                'counts': counts, 'setup_ms': setup, 'total_ms': total}

    existing = describe(sorted(portfolio['existing']))
    options = sorted(policies)
    best = None
    ties = 0
    # At most 4095 subsets. Prefer fewer options then stable ID order on ties.
    for count in range(1, len(options) + 1):
        for subset in combinations(options, count):
            if len(set().union(*(served[name] for name in subset))) != len(signals):
                continue
            cost = price(subset)[2]
            if best is None or cost < best['total_ms']:
                best = describe(subset)
                ties = 1
            elif cost == best['total_ms']:
                ties += 1
    savings = existing['total_ms'] - best['total_ms'] if existing['feasible'] else None
    return {'status': 'covered' if best else 'uncovered', 'existing': existing, 'best': best,
            'tie_count': ties, 'saved_ms': savings,
            'scope': 'Select variant after observation. Unique planned work by ID, no test credit.'}


def settings(axis, groups, complete):
    """Pierce closed integer intervals on a manufacturing grid, with clearance."""
    ranges = axis['ranges']
    if not complete or ranges.keys() != set.union(*groups.values()):
        return {'status': 'incomplete'}
    pitch, origin, margin = (axis[k] for k in ('pitch', 'origin', 'margin'))
    intervals = []
    for signal, scenarios in groups.items():
        left = max(ranges[s][0] for s in scenarios) + margin
        right = min(ranges[s][1] for s in scenarios) - margin
        low = origin - ((origin - left) // pitch) * pitch
        high = origin + ((right - origin) // pitch) * pitch
        intervals.append((high, low, signal))
    blocked = sorted(k for high, low, k in intervals if low > high)
    result = {'unit': axis['unit'], 'blocked_signals': blocked,
              'scope': 'One independent dimension only. Validate the combined design separately.'}
    if blocked:
        return {**result, 'status': 'uncovered'}
    points, choices, witness = [], {}, []
    # Any solution must hit the first interval. Moving such a point right
    # to its end still hits each later interval it previously hit.
    for high, low, signal in sorted(intervals):
        if not points or points[-1] < low:
            points.append(high)
            witness.append(signal)
        choices[signal] = points[-1]
    return {**result, 'status': 'covered', 'settings': points, 'by_signal': choices,
            'disjoint_signals': witness}

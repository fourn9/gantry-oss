"""Find the unfinished inference without resetting completed Bot effects."""
import json


def pending_inference(directory, journal, config):
    if journal['phase'] != 'inference': return None
    from .bot_learning_refresh import active_directory
    learning = active_directory(directory/'learning')
    plan = learning/'plan.json'
    if config.get('experience_learning') and plan.exists():
        saved = json.loads(plan.read_text())
        packet=saved.get('packet', {})
        if config.get('learning_mode') == 'selective' and packet and not packet['recall']['items'] and not packet['recall']['truncated'] and 'result' not in saved:
            return None  # Transport reconciliation, no selection-model invocation exists.
        if 'receipt' not in saved and 'result' not in saved and not (learning/'inference'/'receipt.json').exists():
            return learning/'inference'/'model'
    if config.get('agent_loop'):
        loop = directory/'actions'/'loop.json'
        state = json.loads(loop.read_text()) if loop.exists() else {'next': 0}
        step = directory/'actions'/str(state['next'])
        if (step/'action.json').exists(): return None
        reassess = active_directory(step/'learning')
        if (reassess/'plan.json').exists():
            pending = json.loads((reassess/'plan.json').read_text())
            if 'result' not in pending:
                model = reassess/'inference'/'model'
                return model if (model/'inference.json').exists() and 'receipt' not in pending else None
        return step/'model'
    return directory/'model'

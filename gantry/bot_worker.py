"""Customer-owned persistent Bot runtime. No model is selected implicitly.

The process supervisor (launchd/systemd/container) keeps this worker alive. Core's
submission queue survives its absence; uncertain work requires explicit recovery.
An owner-hashed recovery policy may resume positively identified inference stops.
"""
import fcntl
import json
import os
import signal
import subprocess
import threading
from pathlib import Path

from .client import Client
from .contracts import validate
from .model import Fault, require, uid, digest, canonical
from .monthly_codex import infer_monthly
from .runner import persist, process_env, stop_process


def environment_manifest(config):
    """Commit public local configuration, not credentials, in the runtime declaration."""
    fields = ('backend', 'command', 'executable_hash', 'cad_python', 'verification', 'environment_definition')
    if 'workflow' in config: fields += ('workflow',)
    if config.get('experience_learning'): fields += ('experience_learning',)
    if 'learning_mode' in config: fields += ('learning_mode',)
    if config.get('personal_continuity'): fields += ('personal_continuity',)
    if config.get('agent_loop'): fields += ('agent_loop', 'local_tools', 'tool_runtime', 'sandbox')
    if 'tool_evidence' in config: fields += ('tool_evidence',)
    if 'work_assist' in config: fields += ('work_assist',)
    if 'recovery_policy' in config: fields += ('recovery_policy',)
    return {'name': config['name'], 'backend': config['backend'], 'tools': config.get('tools', []),
            'definition': digest({k: config.get(k) for k in fields})}


def infer_command(config, context, schema, directory):
    argv = config['command']
    require(isinstance(argv, list) and argv and all(isinstance(x, str) and x for x in argv),
            'invalid_input', 'Explicit customer inference argv required')
    executable = Path(argv[0])
    require(executable.is_absolute() and executable.is_file() and not executable.is_symlink(),
            'invalid_input', 'Use an absolute regular inference executable')
    import hashlib
    require(hashlib.sha256(executable.read_bytes()).hexdigest() == config['executable_hash'],
            'stale_basis', 'Inference executable changed; approve a new environment')
    root = Path(directory); root.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker = root / 'inference.json'
    if marker.exists():
        saved = json.loads(marker.read_text())
        require(saved['context'] == context and saved['schema'] == schema, 'idempotency_mismatch', 'Inference input changed')
        require(saved['phase'] == 'completed', 'outcome_unknown', 'Prior inference outcome unknown; explicitly recover')
        return saved['receipt']
    request = canonical({'context': context, 'schema': schema})
    require(len(request.encode()) <= 750000, 'context_limit', 'Narrow the submitted change')
    persist(marker, {'phase': 'started', 'context': context, 'schema': schema})
    # A deliberately installed customer program; this is NOT an OS sandbox.
    # No host credentials or environment are passed. The bridge owns its model login.
    with open(root/'answer.json', 'w') as output, open(root/'stderr.log', 'w') as errors:
        proc = subprocess.Popen(argv, cwd=root, env=process_env({}), stdin=subprocess.PIPE,
            stdout=output, stderr=errors, text=True, start_new_session=True)
        persist(marker, {'phase': 'started', 'context': context, 'schema': schema, 'pid': proc.pid})
        try: proc.communicate(request, timeout=300)
        except subprocess.TimeoutExpired:
            stop_process(proc); raise Fault('provider_timeout', 'Customer inference timed out; inspect the saved receipt')
    require(proc.returncode == 0, 'provider_failed', 'Customer inference failed; inspect private stderr')
    require((root/'answer.json').stat().st_size <= 1024*1024, 'context_limit', 'Inference output exceeds 1 MiB')
    output = json.loads((root/'answer.json').read_text()); validate(output, schema)
    receipt = {'output': output, 'provider': {'kind': 'customer_command', 'executable_hash': config['executable_hash']}}
    persist(marker, {'phase': 'completed', 'context': context, 'schema': schema, 'receipt': receipt})
    return receipt


class BotWorker:
    def __init__(self, client, config, journal, infer_fn=None):
        require(config.get('workflow') in (None, 'bot_development', 'legacy_review'),
                'invalid_input', 'Unknown Bot runtime workflow')
        require(isinstance(config.get('experience_learning', False), bool), 'invalid_input', 'experience_learning must be boolean')
        require(not config.get('experience_learning') or config.get('workflow') == 'bot_development',
                'invalid_input', 'Experience learning belongs to independent Bot development')
        require(config.get('learning_mode', 'always') in ('always', 'selective'), 'invalid_input', 'Unknown learning mode')
        require('learning_mode' not in config or config.get('experience_learning'),
                'invalid_input', 'Learning mode requires experience learning')
        require(isinstance(config.get('personal_continuity', False), bool), 'invalid_input', 'personal_continuity must be boolean')
        require(not config.get('personal_continuity') or config.get('workflow') == 'bot_development',
                'invalid_input', 'Personal continuity belongs to independent Bot development')
        self.client, self.config = client, config
        from .crew_capabilities import validate_runtime
        self.recovery_policy = validate_runtime(config)
        self.bot_id = config['bot_id']
        self.root = Path(journal) / digest(self.bot_id)
        require(not self.root.is_symlink(), 'scope_denied', 'Runtime root must not be a symlink')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        self.runtime = None; self.stop = threading.Event(); self.lost = threading.Event(); self.lock = None
        self.restart = threading.Event()
        self._stop_lock = threading.Lock()
        self._stopped_fence = None
        # The override exists for deterministic acceptance tests, not exposed in CLI.
        self.infer = infer_fn
        if self.infer is None:
            require(config.get('backend') in {'external_agent', 'codex_subscription'}, 'invalid_input', 'Choose a customer inference backend')
            if config['backend'] == 'codex_subscription': self.infer = infer_monthly
            else:
                require(config.get('command') and config.get('executable_hash'), 'invalid_input', 'Install/configure a customer JSON inference bridge first')
                self.infer = lambda ctx, schema, directory: infer_command(config, ctx, schema, directory)

    def __enter__(self):
        self.lock = open(self.root/'runtime.lock', 'a')
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            view = self.client.call('get_persistent_bot', {'bot_id': self.bot_id})
            rt = view['runtime']; expected = digest(environment_manifest(self.config))
            require(rt and rt['environment_hash'] == expected, 'stale_basis', 'Owner must approve this exact environment manifest')
            self.runtime = self.client.call('start_bot_runtime', {'bot_id': self.bot_id, 'version': rt['version'],
                'instance_id': uid('worker'), 'environment_hash': expected})
            persist(self.root/'runtime.json', self.runtime)
            self.thread = threading.Thread(target=self._heartbeat, daemon=True); self.thread.start()
            return self
        except BaseException:
            self.lock.close(); self.lock = None; raise

    def _heartbeat(self):
        while not self.stop.wait(15):
            try: self.client.call('heartbeat_bot_runtime', {'bot_id': self.bot_id, 'fence': self.runtime['fence']})
            except Exception:
                # Do not begin more work after communication/authority loss. Core
                # also rejects stale fences before edits, verification and return.
                self.lost.set(); return

    def tick(self):
        require(self.runtime and not self.lost.is_set(), 'runtime_offline', 'Reconnect the stopped runtime first')
        self.client.call('heartbeat_bot_runtime', {'bot_id': self.bot_id, 'fence': self.runtime['fence']})
        results = []; after = None
        recovered = set()
        if self.config.get('workflow') == 'bot_development':
            cursor = None
            while True:
                page = self.client.call('list_bot_handoffs', {'bot_id':self.bot_id, **({'after':cursor} if cursor else {})})
                for h in page['items']:
                    if h['to_bot_id'] == self.bot_id and h['phase'] == 'ready':
                        try:
                            results.append(self.client.call('accept_bot_handoff', {'handoff_id':h['id'],
                                'version':h['version'], 'runtime_fence':self.runtime['fence']},
                                'handoff-accept:'+h['id']+':'+str(h['version'])))
                        except Fault as exc:
                            results.append({'handoff_id':h['id'],'status':'held','reason':exc.code})
                cursor = page['next_cursor']
                if not cursor: break
        if self.config.get('personal_continuity'):
            cursor = None; wakes = []
            while True:
                page = self.client.call('poll_bot_continuations', {'bot_id': self.bot_id,
                    'runtime_fence': self.runtime['fence'], **({'after': cursor} if cursor else {})})
                wakes.extend(page['items']); cursor = page['next_cursor']
                if not cursor: break
            persist(self.root/'continuations.json', {'items': wakes})
            results.extend(item for item in wakes if item['status'] == 'blocked')
        if self.config.get('experience_learning'):
            from .bot_learning_runtime import drain_reflections
            delay = self.config.get('work_assist', {}).get('reflection_delay_seconds', 0)
            results.extend(drain_reflections(self.client, self.bot_id, self.infer, self.root/'learning',
                                             delay_seconds=delay))
        while True:
            page = self.client.call('bot_inbox', {'bot_id': self.bot_id, **({'after': after} if after else {})})
            for job in page['jobs']:
                workflow = job.get('workflow', 'legacy_review')
                if self.config.get('workflow') and workflow != self.config['workflow']:
                    continue
                if job['status'] != 'pending':
                    if self.recovery_policy and workflow == 'bot_development':
                        from .bot_auto_recovery import recover_held
                        result = recover_held(self, job)
                        results.append(result)
                        if result.get('task'):
                            recovered.add(job['id'])
                    else:
                        results.append({'job_id': job['id'], 'status': 'held', 'reason': 'explicit_recovery_required'})
                    continue
                require(not self.lost.is_set(), 'runtime_offline', 'Runtime heartbeat lost')
                try:
                    if workflow == 'bot_development':
                        from .bot_execution import process_bot_task
                        result = process_bot_task(self.client, job, self.root/'jobs', self.infer, self.runtime['fence'], loop_config=self.config)
                    else:
                        from .mentor_daemon import process_job
                        result = process_job(self.client, job['id'], self.root/'jobs', self.infer,
                            self.config.get('cad_python'), self.config.get('verification'), self.runtime['fence'])
                except (Fault, OSError, ValueError) as exc:
                    result = {'job_id': job['id'], 'status': 'held',
                              'reason': exc.code if isinstance(exc, Fault) else type(exc).__name__}
                results.append(result)
                if self.config.get('experience_learning'):
                    results.extend(drain_reflections(self.client, self.bot_id, self.infer, self.root/'learning',
                                                     delay_seconds=delay))
            after = page['next_cursor']
            if not after: break
        if self.recovery_policy and self.config.get('experience_learning') and not self.restart.is_set():
            # A successful recovery can write a report just like fresh work.
            # Drain its new reflections after assignments, before retrying older
            # failures. A host stopping after this tick must not miss the report.
            if recovered and not self.lost.is_set():
                results.extend(drain_reflections(self.client, self.bot_id, self.infer,
                                                 self.root/'learning', task_ids=recovered, delay_seconds=delay))
            from .bot_auto_recovery import retry_reflection
            retry_reflection(self, results)
        persist(self.root/'last-tick.json', {'bot_id': self.bot_id, 'results': results})
        return results

    def recover_reflection(self, reflection_id, reason, retry_inference=False):
        require(self.runtime and not self.lost.is_set(), 'runtime_offline', 'Runtime is offline')
        require(self.config.get('experience_learning'), 'mode_disabled', 'Enable experience learning first')
        from .bot_reflection_recovery import recover_reflection
        return recover_reflection(self.client, self.bot_id, reflection_id, self.infer,
                                  self.root/'learning', reason, retry_inference)

    def recover(self, job_id, reason, retry_inference=False, collect_interrupted_verification=False):
        require(self.runtime and not self.lost.is_set(), 'runtime_offline', 'Runtime is offline')
        workflow = 'bot_development' if job_id.startswith('btask_') else 'legacy_review'
        require(not self.config.get('workflow') or self.config['workflow'] == workflow,
                'scope_denied', 'Recovery belongs to another workflow; use its original worker and journal')
        if workflow == 'bot_development':
            require(not collect_interrupted_verification,
                    'invalid_input', 'Legacy verification recovery does not apply to independent Bot tasks')
            from .bot_execution import recover_bot_task
            return recover_bot_task(self.client, job_id, self.root/'jobs', self.runtime['fence'], self.infer, reason,
                                    loop_config=self.config, retry_inference=retry_inference)
        from .mentor_recovery import recover_job
        from .mentor_daemon import process_job
        result = recover_job(self.client, job_id, self.root/'jobs', reason,
            retry_inference=retry_inference, collect_interrupted_verification=collect_interrupted_verification,
            runtime_fence=self.runtime['fence'])
        if result['status'] == 'completed': return result
        saved = json.loads((self.root/'jobs'/digest(job_id)/'job.json').read_text())
        if saved['job'].get('bot_execution', {}).get('runtime_fence') != self.runtime['fence']:
            # A prior recovery committed but its acknowledgement was lost. First
            # reconcile that same durable request, then fence the confirmed stopped
            # predecessor to this runtime without another inference reservation.
            recover_job(self.client, job_id, self.root/'jobs', reason, runtime_fence=self.runtime['fence'])
        return process_job(self.client, job_id, self.root/'jobs', self.infer,
            self.config.get('cad_python'), self.config.get('verification'), self.runtime['fence'])

    def stop_runtime(self):
        """The setup host and the worker thread share one durable shutdown."""
        with self._stop_lock:
            fence = self.runtime['fence']
            if fence != self._stopped_fence:
                self.client.call('stop_bot_runtime', {'bot_id': self.bot_id, 'fence': fence},
                                 'setup-worker-stop:' + digest([self.bot_id, fence]))
                self._stopped_fence = fence

    def __exit__(self, *args):
        self.stop.set()
        if self.runtime:
            self.thread.join(timeout=1)
            try: self.stop_runtime()
            except Exception as exc:
                # Preserve an uncertain shutdown without treating the job as complete.
                persist(self.root/'shutdown.json', {'status': 'lease_expiry_required',
                    'reason': exc.code if isinstance(exc, Fault) else type(exc).__name__})
        if self.lock: self.lock.close()


def configured_client(config):
    token_file = Path(config['token_file'])
    require(token_file.is_file() and not token_file.is_symlink(), 'invalid_input', 'Regular private token file required')
    require(token_file.stat().st_mode & 0o077 == 0, 'unauthorized', 'Token file must be owner-only (chmod 600)')
    return Client(config['url'], token_file.read_text().strip())


def run_bot(config, journal, iterations=0, interval=10):
    require(type(iterations) is int and iterations >= 0 and 1 <= interval <= 60, 'invalid_input', 'Invalid polling settings')
    done = threading.Event(); previous = signal.signal(signal.SIGTERM, lambda *_: done.set())
    count = 0
    try:
        with BotWorker(configured_client(config), config, journal) as worker:
            while not done.is_set() and (iterations == 0 or count < iterations):
                result = worker.tick(); print(json.dumps({'bot_id': worker.bot_id, 'results': result}), flush=True)
                require(not worker.restart.is_set(), 'runtime_reconnect_required',
                        'Safe recovery needs a fresh fence; the configured supervisor may restart this worker')
                count += 1
                if iterations == 0 or count < iterations: done.wait(interval)
    except KeyboardInterrupt: pass
    finally: signal.signal(signal.SIGTERM, previous)


def service_manifest(config_path, journal, executable, platform, workflow=None):
    """Generate an opt-in user service; never install or launch it behind the owner."""
    config = Path(config_path).expanduser().resolve()
    require(config.is_file(), 'not_found', 'Worker configuration file required')
    if workflow:
        require(json.loads(config.read_text()).get('workflow') == workflow,
                'scope_denied', 'Set the explicit workflow in the saved config before creating a service')
    command = Path(executable).expanduser().absolute()
    require(command.is_file(), 'not_found', 'Installed Gantry executable required')
    root = Path(journal).expanduser().resolve()
    args = [str(command), 'bot-worker', '--config', str(config), '--journal', str(root)]
    if platform == 'launchd':
        import plistlib
        return plistlib.dumps({'Label': 'dev.gantry.bot.' + digest(str(config))[:12],
            'ProgramArguments': args, 'RunAtLoad': True, 'KeepAlive': True,
            'ThrottleInterval': 30, 'ProcessType': 'Background', 'Umask': 0o077}).decode()
    require(platform == 'systemd', 'invalid_input', 'Use launchd or systemd')
    def quote(arg):
        require(not any(c in arg for c in '\n\r\x00'), 'invalid_input', 'Invalid service path')
        return '"' + arg.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '$$') + '"'
    return ('[Unit]\nDescription=Gantry customer Bot\nAfter=network-online.target\n\n[Service]\nType=simple\n'
            + 'ExecStart=' + ' '.join(quote(a) for a in args)
            + '\nRestart=on-failure\nRestartSec=30\nUMask=0077\nNoNewPrivileges=yes\n\n[Install]\nWantedBy=default.target\n')

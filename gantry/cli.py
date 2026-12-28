"""Use python -m gantry. CLI commands go through the same HTTP authorization as MCP."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys

from .client import Client
from .model import Fault
from .service import Service, token_hash


def main(service=None):
    parser = argparse.ArgumentParser(description=("Gantry Crew: delegated Bot development" if service == 'bots' else
        "Gantry Ledger: development state and review" if service == 'review' else "Gantry robot design ledger"))
    parser.add_argument("--url", default=os.getenv("GANTRY_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--token-file", default=os.getenv("GANTRY_TOKEN_FILE"))
    sub = parser.add_subparsers(dest="command", required=True)
    connect = sub.add_parser('connect', help='Discover a local project and approve one scoped agent connection')
    connect.add_argument('root', nargs='?', default='.')
    connect.add_argument('--mode', choices=['record-only', 'work-capable'], default='work-capable')
    connect.add_argument('--client', choices=['claude', 'codex', 'cursor', 'generic'], default='generic')
    connect.add_argument('--path', action='append', help='Relative file or directory/ scope; default is discovered files only')
    connect.add_argument('--write-path', action='append', help='Writable subset of --path; use to keep acceptance tests read-only')
    connect.add_argument('--test-command', action='append', help='NAME=JSON_ARGV; explicitly replaces detected commands')
    connect.add_argument('--ttl', type=int, help='Optional lifetime in seconds for a new connection; no automatic expiry by default')
    connect.add_argument('--prepare', action='store_true', help='Only save and display a plan; no token activated')
    connect.add_argument('--approve', help='Exact plan hash, for an owner who already reviewed a prepared plan')
    connect.add_argument('--goal', help='Delegated development goal')
    connect.add_argument('--done', action='append', help='Completion condition; repeat as needed')
    connect.add_argument('--constraint', action='append', help='Fixed constraint')
    connect.add_argument('--hold', action='append', help='Hold condition requiring owner decision')
    connect.add_argument('--progress-path', help='Read-only finite scenario plan for --goal and --done')
    connect.add_argument('--mentor', choices=['client', 'codex-subscription'], default='client')
    disconnect = sub.add_parser('disconnect', help='Revoke this project connection; preserve audit history')
    disconnect.add_argument('root', nargs='?', default='.')
    project = sub.add_parser('project', help='Use scoped project operations with the agent credential')
    project.add_argument('action', choices=['status', 'read', 'edit', 'test', 'checkpoint', 'audit',
        'work', 'prepare-candidate', 'check-saved',
        'submit', 'review', 'respond', 'assumption', 'branch', 'mentor-prepare', 'mentor-finish', 'mentor-run', 'mentor-recover',
        'team', 'bot', 'messages', 'memories', 'remember', 'message', 'resolve', 'unlimit'])
    project.add_argument('--root', default='.')
    project.add_argument('--input', help='JSON arguments file; - reads stdin')
    project.add_argument('--request-id', help='Stable ID for safe retries')
    project_mcp = sub.add_parser('project-mcp', help='Serve only the scoped local project tools over stdio')
    project_mcp.add_argument('--root', required=True)
    from .onboarding_cli import add_parser as add_onboarding_parser
    add_onboarding_parser(sub)
    from .crew_setup_cli import add_parser as add_crew_setup_parser
    add_crew_setup_parser(sub)
    from .crew_setup_host_cli import add_parser as add_crew_setup_host_parser
    add_crew_setup_host_parser(sub)
    workspace = sub.add_parser('workspace', help='Connect saved CAD/code files to shared Studio work')
    workspace.add_argument('action', choices=['import','attach','status','sync','saved-event','receive-events','watch','share','continue'])
    workspace.add_argument('--event-kind', choices=['fusion-saved','rosbag-closed'])
    workspace.add_argument('--event-path', help='Workspace-relative versioned export or closed recording')
    workspace.add_argument('--source-revision', help='Immutable producer version or recording identifier')
    workspace.add_argument('--sha256', help='Digest of the finalized bytes reported by the producer')
    workspace.add_argument('--follow', action='store_true', help='Keep receiving queued producer events')
    workspace.add_argument('--root', default='.')
    workspace.add_argument('--manifest', help='Project mapping JSON for import')
    workspace.add_argument('--apply', action='store_true', help='Upload the inspected import scope; default is preview')
    workspace.add_argument('--work-id')
    workspace.add_argument('--write-path', action='append', help='Scope for the new continuation work')
    workspace.add_argument('--dependency', action='append', help='Exact baseline input path for the new work')
    workspace.add_argument('--state-id', help='Exact shared state to continue')
    workspace.add_argument('--destination', help='New directory for continuation bundle')
    workspace.add_argument('--title', default='Continue shared work')
    workspace.add_argument('--summary', default='Saved external edits')
    workspace.add_argument('--rationale', default='External tool save; intent not inferred')
    workspace.add_argument('--unfinished', action='append')
    workspace.add_argument('--note', default='')
    workspace.add_argument('--context', help='Updated versioned context JSON for sync; never automatically inferred')
    workspace.add_argument('--interval', type=float, default=2)
    workspace.add_argument('--iterations', type=int, default=0, help='Watch ticks; zero runs until stopped')
    init = sub.add_parser("init", help="Local, one-time initialization")
    init.add_argument("--data", default=".gantry")
    init.add_argument("--actor", default="admin")
    init.add_argument("--feedback", choices=["off","statistics","diagnostics"], help="Explicit optional feedback choice; noninteractive default is off")
    init.add_argument("--consent-seconds", type=int, help="Explicit multi-zone consent period; unset blocks multi-zone review")
    serve = sub.add_parser("serve", help="Start authenticated HTTP API")
    serve.add_argument("--data", default=".gantry")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    cloud = sub.add_parser('serve-cloud', help='Serve separately provisioned cloud workspaces; run behind TLS')
    cloud.add_argument('--root', required=True)
    cloud.add_argument('--host', default='127.0.0.1')
    cloud.add_argument('--port', type=int, default=8765)
    call = sub.add_parser("call", help="Call an API operation")
    call.add_argument("operation")
    call.add_argument("--input", default="-", help="JSON file; '-' reads stdin")
    call.add_argument("--key", help="Reuse this key when retrying a write")
    mcp = sub.add_parser("mcp", help="Serve MCP over stdio; connects to HTTP API")
    from .agent_connection import PROFILES
    mcp.add_argument('--profile', choices=sorted(PROFILES), default='read-only')
    mcp.add_argument('--require-agent', action='store_true', help='Reject human/admin credentials')
    config = sub.add_parser('agent-config', help='Generate a portable MCP config without editing client settings')
    config.add_argument('--client', choices=['claude','cursor','codex','generic'], required=True)
    config.add_argument('--profile', choices=sorted(PROFILES), default='read-only')
    config.add_argument('--agent-token-file', required=True)
    config.add_argument('--executable', required=True, help='Absolute path to installed gantry executable')
    config.add_argument('--output', required=True)
    request = sub.add_parser('agent-request', help='Create a dedicated token and an unsigned principal proposal for owner review')
    request.add_argument('--name', required=True)
    request.add_argument('--profile', choices=sorted(PROFILES), required=True)
    request.add_argument('--zone', default='root')
    request.add_argument('--expires-days', type=int, default=30)
    request.add_argument('--output-token', required=True)
    request.add_argument('--output-proposal', required=True)
    usage = sub.add_parser('usage', help='Opt-in local statistics; never automatically sent')
    usage.add_argument('action', choices=['enable','disable','status','export','summarize'])
    usage.add_argument('--data', default='.gantry')
    usage.add_argument('--output')
    usage.add_argument('--input', nargs='+')
    cred = sub.add_parser("credential", help="Generate a local token and its public hash for a principal proposal")
    cred.add_argument("--output", required=True)
    restore = sub.add_parser("restore-backup", help="Offline import to an empty ledger")
    restore.add_argument("--data", required=True); restore.add_argument("--input", required=True)
    export = sub.add_parser("export", help="Export verified events and artifacts")
    export.add_argument("--output", required=True)
    artifact = sub.add_parser("restore-artifact")
    artifact.add_argument("revision_id"); artifact.add_argument("--destination", required=True)
    git = sub.add_parser("capture-git")
    git.add_argument("--repository", required=True); git.add_argument("--work-id", required=True)
    git.add_argument("--zone", default="root"); git.add_argument("--base")
    watch = sub.add_parser("watch-files", help="Record saved CAD/code files; no editor automation")
    watch.add_argument("--root", required=True); watch.add_argument("--files", nargs="+", required=True)
    watch.add_argument("--work-id", required=True); watch.add_argument("--zone", default="root")
    watch.add_argument("--journal", required=True); watch.add_argument("--once", action="store_true")
    worker = sub.add_parser("development-worker", help="One milestone/contract scheduling iteration")
    worker.add_argument("--session-id", required=True)
    worker.add_argument("--config", required=True, help="JSON with recipes and optional mentor provider argv")
    worker.add_argument("--journal", required=True)
    worker.add_argument("--contract-id", help="Run or resume a specific saved contract")
    worker.add_argument("--confirm-stopped", help="Reconcile an uncertain --contract-id after confirming the process stopped; provide reason")
    product_worker = sub.add_parser('product-worker', help='Outbound cloud Mentor, GitHub sync or customer-PC runner')
    product_worker.add_argument('--kind', choices=['mentor', 'runner', 'sync'], required=True)
    product_worker.add_argument('--config', required=True)
    product_worker.add_argument('--journal', required=True)
    product_worker.add_argument('--iterations', type=int, default=1)
    product_worker.add_argument('--interval', type=int, default=30)
    product_worker.add_argument('--worker-id')
    review = sub.add_parser('prepare-change-review', help='Claim a submitted PR and export Core context; no model invocation')
    review.add_argument('--submission-id', required=True)
    review.add_argument('--journal', required=True)
    finish_review = sub.add_parser('finish-change-review', help='Save the structured Mentor answer for a prepared PR')
    finish_review.add_argument('--journal', required=True)
    finish_review.add_argument('--input', required=True)
    mentor_daemon = sub.add_parser('mentor-worker', help='PR-triggered team worker using official Codex ChatGPT login')
    mentor_daemon.add_argument('--config', required=True)
    mentor_daemon.add_argument('--journal', required=True)
    mentor_daemon.add_argument('--iterations', type=int, default=1)
    mentor_daemon.add_argument('--interval', type=int, default=10)
    bot_service = sub.add_parser('bot-service', help='Generate an opt-in user service; does not install/start it')
    bot_service.add_argument('--config', required=True)
    bot_service.add_argument('--journal', required=True)
    bot_service.add_argument('--executable', required=True)
    bot_service.add_argument('--platform', required=True, choices=['launchd', 'systemd'])
    bot_service.add_argument('--output', required=True)
    bot_worker = sub.add_parser('bot-worker', help='Run one persistent Bot using an explicitly configured customer agent')
    bot_worker.add_argument('--config', required=True)
    bot_worker.add_argument('--journal', required=True)
    bot_worker.add_argument('--iterations', type=int, default=0)
    bot_worker.add_argument('--interval', type=int, default=10)
    bot_worker.add_argument('--manifest', action='store_true', help='Print the public environment manifest for owner approval; do not execute')
    bot_worker.add_argument('--recover-job', help='Explicitly recover and finish one interrupted job')
    bot_worker.add_argument('--recover-reflection', help='Recover one held reflection from its original private journal')
    bot_worker.add_argument('--confirm-stopped', help='Reason confirming old processes have stopped')
    bot_worker.add_argument('--retry-inference', action='store_true')
    bot_worker.add_argument('--collect-interrupted-verification', action='store_true')
    evaluation = sub.add_parser('evaluate-learning', help='Paired isolated Bot experience experiment (uses your ChatGPT login)')
    evaluation.add_argument('--case', required=True, help='Trusted experiment JSON; selected source and acceptance verifier')
    evaluation.add_argument('--learning-mode', choices=['always','selective'], default='always')
    evaluation.add_argument('--training-case', help='Generate lessons from this separate case before evaluating --case; both start with experiences=[]')
    evaluation.add_argument('--output', required=True, help='New private directory, outside the source project')
    evaluation.add_argument('--model', required=True)
    evaluation.add_argument('--reasoning-effort', required=True, choices=['minimal','low','medium','high','xhigh'])
    evaluation.add_argument('--max-calls', required=True, type=int, help='Per-arm inference calls including planning/reflection')
    evaluation.add_argument('--seconds', required=True, type=int, help='Per-arm total wall-clock limit, setup excluded')
    evaluation.add_argument('--repetitions', type=int, default=1)
    evaluation.add_argument('--seed', type=int, default=0)
    evaluation.add_argument('--live-codex', action='store_true', required=True,
        help='Explicitly send selected inputs to official Codex using ChatGPT subscription; no API-key fallback')
    evaluation_report = sub.add_parser('learning-evaluation-report', help='Regenerate paired report without inference')
    evaluation_report.add_argument('directory')
    recover_mentor = sub.add_parser('recover-mentor-job', help='Recover a stopped worker from its private journal; never blindly rerun a tool')
    recover_mentor.add_argument('--job-id', required=True)
    recover_mentor.add_argument('--journal', required=True)
    recover_mentor.add_argument('--confirm-stopped', required=True, help='Reason confirming the previous worker/processes stopped')
    recover_mentor.add_argument('--retry-inference', action='store_true', help='Explicit new model attempt; charges existing job allowance')
    recover_mentor.add_argument('--collect-interrupted-verification', action='store_true', help='Save partial verifier output as unknown; do not rerun it')
    analyst = sub.add_parser('autonomy-worker', help='Continuously analyze Incoming and development milestones')
    analyst.add_argument('--config', required=True)
    analyst.add_argument('--journal', required=True)
    analyst.add_argument('--worker-id', required=True)
    analyst.add_argument('--iterations', type=int, default=0, help='0 runs until SIGTERM')
    analyst.add_argument('--interval', type=int, default=15)
    observe = sub.add_parser("observe-development", help="Import a completed external trial; mark intermediate history missing")
    observe.add_argument("--session-id", required=True)
    observe.add_argument("--root", required=True)
    observe.add_argument("--journal", required=True)
    observe.add_argument("--hypothesis", required=True)
    observe.add_argument("--rationale", required=True)
    observe.add_argument("--summary", required=True)
    observe.add_argument("--exit-code", type=int, required=True)
    capture = sub.add_parser('capture-workspace', help='Capture a saved workspace, excluding common credential files')
    capture.add_argument('--root', required=True); capture.add_argument('--key', required=True)
    capture.add_argument('--zone', default='root')
    checkpoint = sub.add_parser('checkpoint-workspace', help='Automatically save a change checkpoint')
    checkpoint.add_argument('--change-id', required=True); checkpoint.add_argument('--version', type=int, required=True)
    checkpoint.add_argument('--root', required=True); checkpoint.add_argument('--key', required=True)
    checkpoint.add_argument('--summary', required=True); checkpoint.add_argument('--rationale', required=True)
    checkpoint.add_argument('--unfinished', action='append', default=[])
    checkpoint.add_argument('--engineering-review', help='Carry Mentor-inferred roles/checks from this completed review')
    checkpoint.add_argument('--status', choices=['working', 'paused', 'completed', 'failed'], default='working')
    resume = sub.add_parser('restore-development-state', help='Restore saved bytes and continuation context into a new bundle')
    resume.add_argument('state_id'); resume.add_argument('--destination', required=True); resume.add_argument('--key', required=True)
    from .feedback import add_parser as feedback_parser
    feedback_parser(sub)
    if service:
        common = {'workspace', 'serve-cloud', 'init', 'serve', 'call', 'mcp', 'agent-config', 'agent-request', 'credential',
                  'export', 'restore-backup', 'capture-workspace', 'restore-development-state', 'restore-artifact'}
        allowed = common | ({'crew-setup', 'crew-setup-host', 'bot-worker', 'bot-service', 'evaluate-learning', 'learning-evaluation-report'} if service == 'bots' else
            {'connect', 'disconnect', 'project', 'project-mcp', 'mentor-worker', 'recover-mentor-job'})
        for name in list(sub.choices):
            if name not in allowed: del sub.choices[name]
        sub._choices_actions[:] = [action for action in sub._choices_actions if action.dest in allowed]
        mcp.set_defaults(profile='bot' if service == 'bots' else 'review')
        config.set_defaults(profile='bot' if service == 'bots' else 'review')
    args = parser.parse_args()
    try:
        if args.command == 'evaluate-learning':
            from .learning_evaluation import run_evaluation
            options = dict(model=args.model, reasoning_effort=args.reasoning_effort,
                max_calls=args.max_calls, seconds=args.seconds, repetitions=args.repetitions, seed=args.seed, learning_mode=args.learning_mode)
            if args.training_case:
                from .learning_transfer import run_transfer_evaluation
                report = run_transfer_evaluation(args.training_case, [args.case], args.output, **options)
                result = {'report': str(Path(args.output).resolve()/'transfer.json'), 'status': report['status'],
                    'generated_lesson_count': len(report['generated_lessons']),
                    'summaries': [r['summary'] for r in report['evaluations']]}
            else:
                report = run_evaluation(args.case, args.output, **options)
                result = {'report': str(Path(args.output).resolve()/'report.md'), 'summary': report['summary']}
        elif args.command == 'learning-evaluation-report':
            from .learning_evaluation_report import regenerate
            result = regenerate(args.directory)['summary']
        elif args.command == 'connect':
            from .project_connect import connect as connect_project
            commands = None
            if args.test_command:
                commands = {}
                for value in args.test_command:
                    name, raw = value.split('=', 1)
                    commands[name] = {'argv': json.loads(raw), 'timeout_seconds': 60}
            def confirm(preview):
                print(json.dumps(preview, indent=2), file=sys.stderr)
                if not sys.stdin.isatty(): return False
                print('Approve this connection? [y/N] ', end='', file=sys.stderr, flush=True)
                return sys.stdin.readline().strip().lower() == 'y'
            delegation = None
            if args.goal or args.done or args.constraint or args.hold or args.progress_path or args.mentor != 'client':
                from .model import require
                require(args.goal and args.done, 'invalid_input', 'Provide --goal and at least one --done')
                delegation = {'goal': args.goal, 'done': args.done,
                    'constraints': args.constraint or ['No changed requirements or hardware operation'],
                    'hold': args.hold or ['An owner-only decision is necessary'], 'max_reviews': None,
                    'max_tests': None, 'max_branches': 3, 'mentor': args.mentor}
                if args.progress_path is not None:
                    delegation['progress_path'] = args.progress_path
            result = connect_project(args.root, mode=args.mode, paths=args.path, commands=commands,
                client=args.client, ttl=args.ttl, prepare=args.prepare, approval=args.approve, confirm=confirm,
                delegation=delegation, write_paths=args.write_path)
        elif args.command == 'disconnect':
            from .project_connect import disconnect as disconnect_project
            result = disconnect_project(args.root)
        elif args.command == 'project-mcp':
            from .project_mcp import run as project_run
            project_run(args.root); return
        elif args.command == 'project':
            from .project_connect import Project, owner_client
            project = Project(args.root)
            if args.action == 'unlimit':
                result = owner_client(project.meta).call('remove_connection_limits',
                    {'connection_id': project.receipt['connection_id']}, args.request_id or secrets.token_hex(16))
            elif args.action == 'team':
                from .model import require
                require(args.input, 'invalid_input', 'Provide owner-reviewed {version, profiles} JSON with --input')
                payload = json.loads(sys.stdin.read() if args.input == '-' else Path(args.input).read_text())
                require(set(payload) == {'version', 'profiles'}, 'invalid_input', 'Expected version and profiles')
                result = owner_client(project.meta).call('configure_connection_team',
                    {**payload, 'connection_id': project.receipt['connection_id']}, args.request_id or secrets.token_hex(16))
            elif args.action == 'audit':
                result = owner_client(project.meta).call('inspect_connection', {'connection_id': project.receipt['connection_id']})
                result['history'] = owner_client(project.meta).call('history', {'limit': 500})
            else:
                payload = json.loads(sys.stdin.read() if args.input == '-' else Path(args.input).read_text()) if args.input else {}
                from .project_mcp import dispatch
                if args.action not in {'status', 'work', 'review', 'bot', 'messages', 'memories', 'mentor-prepare', 'mentor-finish', 'mentor-run', 'mentor-recover'}:
                    payload['request_id'] = args.request_id or payload.get('request_id') or secrets.token_hex(16)
                result = dispatch(project, 'project_'+args.action.replace('-', '_'), payload)
        elif args.command == 'feedback':
            from .feedback import command
            result = command(args)
        elif args.command == 'agent-config':
            from .agent_connection import connection_config
            raw = connection_config(args.client,args.url,args.agent_token_file,args.profile,args.executable)
            with open(args.output,'x') as f:
                os.chmod(args.output,0o600); f.write(raw)
            result={'config':str(Path(args.output).absolute()),'credentials_embedded':False,'client_settings_modified':False}
        elif args.command == 'agent-request':
            import time
            from .model import identifier, require
            identifier(args.name); identifier(args.zone)
            require(1 <= args.expires_days <= 365,'invalid_input','Expiry must be 1–365 days')
            require(not Path(args.output_token).exists() and not Path(args.output_proposal).exists(), 'conflict','Use new output paths')
            token=secrets.token_urlsafe(32)
            require(args.profile != 'platform', 'scope_denied', 'Request a project-scoped service-platform identity with workspace request')
            permissions=['read'] if args.profile=='read-only' else ['read','record','propose','work'] if args.profile in {'developer', 'bot','engineering'} else ['read','propose']
            proposal={'title':'Delegate '+args.name,'changes':[{'id':args.name,'type':'principal','zone':args.zone,'data':{
                'kind':'agent','permissions':permissions,'zones':[args.zone], 'token_hash':token_hash(token),
                'allowed_commands':sorted(PROFILES[args.profile]),'expires_at':int(time.time()*1000)+args.expires_days*86400000}}]}
            for name,content in [(args.output_token,token+'\n'),(args.output_proposal,json.dumps(proposal,indent=2)+'\n')]:
                with open(name,'x') as f: os.chmod(name,0o600); f.write(content)
            result={'token_file':str(Path(args.output_token).absolute()),'proposal_file':str(Path(args.output_proposal).absolute()),
                    'active':False,'next':'Owner submits, reviews and commits the principal proposal; then delegates project/session participation.'}
        elif args.command == 'usage':
            from .usage_metrics import UsageMetrics,summarize
            metrics=UsageMetrics(args.data)
            if args.action in {'enable','disable'}: result=metrics.configure(args.action=='enable')
            elif args.action=='status': result={'local_collection':metrics.enabled(),'automatic_transmission':False}
            elif args.action=='summarize':
                if not args.input: raise Fault('invalid_input','Provide aggregate reports with --input')
                result=summarize([json.loads(Path(p).read_text()) for p in args.input])
            else:
                if not args.output: raise Fault('invalid_input','Choose a preview file with --output')
                with open(args.output,'x') as f:
                    os.chmod(args.output,0o600); json.dump(metrics.report(),f,indent=2)
                result={'preview_file':str(Path(args.output).absolute()),'sent':False,
                        'next':'Inspect this report and share voluntarily through your chosen channel.'}
        elif args.command == 'crew-setup-host':
            from .crew_setup_host_cli import run as run_crew_setup_host
            run_crew_setup_host(args); return
        elif args.command == 'bot-service':
            from .bot_worker import service_manifest
            content = service_manifest(args.config, args.journal, args.executable, args.platform,
                workflow='bot_development' if service == 'bots' else None)
            with open(args.output, 'x') as f:
                os.chmod(args.output, 0o600); f.write(content)
            result = {'service_file': str(Path(args.output).absolute()), 'installed': False, 'started': False}
        elif args.command == 'bot-worker':
            from .bot_worker import run_bot, BotWorker, configured_client, environment_manifest
            config = json.loads(Path(args.config).read_text())
            if service == 'bots':
                if config.get('workflow') not in (None, 'bot_development'):
                    raise Fault('scope_denied', 'This runtime belongs to another workflow; keep its original entry point')
                config['workflow'] = 'bot_development'
            if args.recover_job and args.recover_reflection: raise Fault('invalid_input', 'Choose one recovery target')
            if args.manifest:
                result = environment_manifest(config)
            elif args.recover_reflection:
                with BotWorker(configured_client(config), config, args.journal) as worker:
                    result = worker.recover_reflection(args.recover_reflection, args.confirm_stopped, args.retry_inference)
            elif args.recover_job:
                with BotWorker(configured_client(config), config, args.journal) as worker:
                    result = worker.recover(args.recover_job, args.confirm_stopped,
                        args.retry_inference, args.collect_interrupted_verification)
            else:
                run_bot(config, args.journal, args.iterations, args.interval); return
        elif args.command == "init":
            result = Service(args.data).bootstrap(args.actor, args.consent_seconds)
            path = Path(args.data).resolve() / "admin.token"
            with open(path, "x") as f:
                os.chmod(path, 0o600); f.write(result.pop("token") + "\n")
            result["token_file"] = str(path)
            from .feedback import onboarding
            result["feedback"] = onboarding(args.data,args.feedback)
        elif args.command == "serve":
            from .server import serve
            serve(args.data, args.host, args.port); return
        elif args.command == 'serve-cloud':
            from .server import serve_cloud
            serve_cloud(args.root, args.host, args.port); return
        elif args.command == "credential":
            token = secrets.token_urlsafe(32)
            with open(args.output, "x") as f:
                os.chmod(args.output, 0o600); f.write(token + "\n")
            result = {"token_hash": token_hash(token), "token_file": str(Path(args.output).resolve())}
        elif args.command == "restore-backup":
            from .backup import restore_backup
            result = restore_backup(args.data, json.loads(Path(args.input).read_text()))
        else:
            token = Path(args.token_file).read_text().strip() if args.token_file else os.getenv("GANTRY_TOKEN", "")
            client = Client(args.url, token)
            if args.command == 'mcp' and args.profile in {'engineering','platform'}:
                from .api import EngineeringClient, PlatformClient
                client = (EngineeringClient if args.profile == 'engineering' else PlatformClient)(args.url,token)
            if args.command == 'onboard':
                from .onboarding_cli import run as run_onboarding
                print(json.dumps(run_onboarding(client,args),ensure_ascii=False,indent=2)); return
            if args.command == 'crew-setup':
                from .crew_setup_cli import run as run_crew_setup
                print(json.dumps(run_crew_setup(client,args),ensure_ascii=False,indent=2)); return
            if args.command == 'workspace':
                from .workspace import Workspace, import_workspace, continue_workspace, watch_workspace
                from .model import require
                if args.action == 'import':
                    require(args.manifest,'invalid_input','Provide --manifest project.json')
                    result=import_workspace(client,args.root,json.loads(Path(args.manifest).read_text()),args.apply)
                elif args.action == 'continue':
                    require(args.work_id and args.state_id and args.destination,'invalid_input','Provide --work-id, --state-id and --destination')
                    result=continue_workspace(client,args.work_id,args.state_id,args.destination,args.title,args.write_path,args.dependency)
                else:
                    workspace=Workspace(client,args.root)
                    if args.action == 'attach':
                        require(args.work_id,'invalid_input','Provide --work-id')
                        result=workspace.bind(args.work_id)
                    elif args.action == 'status': result=workspace.status()
                    elif args.action == 'sync': result=workspace.sync(args.summary,args.rationale,args.unfinished,json.loads(Path(args.context).read_text()) if args.context else None)
                    elif args.action == 'saved-event':
                        from .workspace_events import source_event
                        result=workspace.sync(event=source_event(args.event_kind,args.event_path,args.source_revision,args.sha256))
                    elif args.action == 'receive-events':
                        from .workspace_events import receive_events, follow_events
                        if args.follow:
                            try:
                                for row in follow_events(workspace,args.interval,args.iterations):
                                    print(json.dumps(row),flush=True)
                            except KeyboardInterrupt: pass
                            return
                        result=receive_events(workspace)
                        if any(item['status']=='held' for item in result):
                            print(json.dumps(result,indent=2))
                            raise SystemExit(1)
                    elif args.action == 'share': result=workspace.share(args.note)
                    else:
                        try:
                            for event in watch_workspace(workspace,args.interval,args.iterations):
                                print(json.dumps(event,ensure_ascii=False),flush=True)
                        except KeyboardInterrupt: pass
                        return
                print(json.dumps(result,ensure_ascii=False,indent=2)); return
            if args.command == "mcp":
                from .mcp import run
                run(client,args.profile,args.require_agent); return
            if args.command == 'prepare-change-review':
                from .review_worker import prepare_review
                result = prepare_review(client, args.submission_id, args.journal)
                print(json.dumps(result['context'], ensure_ascii=False, indent=2)); return
            if args.command == 'finish-change-review':
                from .review_worker import finish_review
                result = finish_review(client, args.journal, json.loads(Path(args.input).read_text()))
                print(json.dumps(result, ensure_ascii=False, indent=2)); return
            if args.command == 'mentor-worker':
                from .mentor_daemon import run_mentor
                run_mentor(json.loads(Path(args.config).read_text()), args.journal, args.iterations, args.interval); return
            if args.command == 'recover-mentor-job':
                from .mentor_recovery import recover_job
                result = recover_job(client, args.job_id, args.journal, args.confirm_stopped,
                    retry_inference=args.retry_inference,
                    collect_interrupted_verification=args.collect_interrupted_verification)
                print(json.dumps(result, ensure_ascii=False, indent=2)); return
            if args.command == 'autonomy-worker':
                from .autonomy_worker import run_analyst
                run_analyst(client, json.loads(Path(args.config).read_text()), args.journal,
                            args.worker_id, args.iterations, args.interval)
                return
            if args.command == 'product-worker':
                from .product_worker import run_worker
                run_worker(client, args.kind, json.loads(Path(args.config).read_text()), args.journal,
                           args.iterations, args.interval, args.worker_id)
                return
            if args.command == 'capture-workspace':
                from .continuity_adapter import capture_workspace
                artifact, missing = capture_workspace(client, args.root, args.key, args.zone)
                result = {'artifact': artifact, 'missing': missing}
            elif args.command == 'checkpoint-workspace':
                from .continuity_adapter import checkpoint_workspace
                result = checkpoint_workspace(client, args.change_id, args.version, args.root,
                    args.summary, args.rationale, args.unfinished, args.status, args.key, args.engineering_review)
            elif args.command == 'restore-development-state':
                from .continuity_adapter import restore_development_state
                result = restore_development_state(client, args.state_id, args.destination, args.key)
            elif args.command == "development-worker":
                from .runner import tick, run_contract, recover_run
                config = json.loads(Path(args.config).read_text())
                if args.confirm_stopped:
                    if not args.contract_id: raise Fault("invalid_input", "--confirm-stopped requires --contract-id")
                    result = recover_run(client, args.contract_id, config.get("recipes", {}), Path(args.journal) / "runs", args.confirm_stopped)
                else:
                    result = (run_contract(client, args.contract_id, config.get("recipes", {}), Path(args.journal) / "runs")
                          if args.contract_id else tick(client, args.session_id, config.get("mentor"),
                                                        config.get("recipes", {}), args.journal))
            elif args.command == "observe-development":
                from .runner import observe_saved_development
                result = observe_saved_development(client, args.session_id, args.root, args.journal,
                    args.hypothesis, args.rationale, args.summary, args.exit_code)
            elif args.command == "export":
                result = client.call("export")
                with open(args.output, "x") as f:
                    os.chmod(args.output, 0o600); json.dump(result, f, ensure_ascii=False)
                result = {"backup_file": str(Path(args.output).resolve()), "checkpoint": result["checkpoint"]}
            elif args.command == "restore-artifact":
                from .adapters import restore_files
                result = restore_files(client, args.revision_id, args.destination)
            elif args.command == "capture-git":
                from .adapters import capture_git
                result = capture_git(client, args.repository, args.work_id, args.zone, args.base)
            elif args.command == "watch-files":
                from .adapters import watch_saved_files
                result = watch_saved_files(client, args.root, args.files, args.work_id, args.zone, args.journal, once=args.once)
            else:
                data = json.load(sys.stdin) if args.input == "-" else json.loads(Path(args.input).read_text())
                result = client.call(args.operation, data, args.key)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (Fault, OSError, ValueError) as exc:
        print(json.dumps({"error": exc.as_dict() if isinstance(exc, Fault) else str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)


def review_main():
    main(service='review')


def bots_main():
    main(service='bots')


if __name__ == "__main__": main()

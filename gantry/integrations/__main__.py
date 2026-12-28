"""Capture selected external records locally, then publish a reviewed immutable bundle."""
import argparse
import json
import sys
from pathlib import Path
from ..model import Fault
from .bundle import make_bundle, write_bundle, read_bundle, read_file
from .transport import parse_json


def load(path,default=None):
    if path is None: return default
    p=Path(path); return parse_json(read_file(p.parent,p.name))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    sub.add_parser('catalog')
    pull=sub.add_parser('pull',help='Read one explicit remote object/window; never remote writes')
    pull.add_argument('--config',required=True)
    related=sub.add_parser('pull-related',help='Capture bounded Notion descendants or Slack pages/threads; resumable')
    related.add_argument('--config',required=True);related.add_argument('--resume')
    related.add_argument('--max-requests',type=int,default=20);related.add_argument('--max-depth',type=int,default=6)
    binary=sub.add_parser('pull-file',help='Capture selected Drive/SharePoint file bytes and bracket revision checks')
    binary.add_argument('--config',required=True)
    local=sub.add_parser('capture',help='Preserve explicitly selected saved files')
    local.add_argument('--provider',required=True); local.add_argument('--root',required=True)
    local.add_argument('--path',action='append',required=True); local.add_argument('--cells',help='JSON worksheet -> cell addresses')
    kicad=sub.add_parser('check-kicad', help='Run KiCad ERC/DRC on a scratch copy of a trusted local design')
    kicad.add_argument('--root', required=True)
    kicad.add_argument('--document', required=True)
    kicad.add_argument('--dependency', action='append', default=[])
    kicad.add_argument('--executable', required=True, help='Absolute path to installed kicad-cli')
    mcap=sub.add_parser('capture-mcap', help='Capture a saved recording and its recorder-reported index')
    mcap.add_argument('--root', required=True)
    mcap.add_argument('--path', required=True)
    step=sub.add_parser('capture-step', help='Import a trusted STEP and reopen it in macOS FreeCAD')
    step.add_argument('--root', required=True)
    step.add_argument('--path', required=True)
    step.add_argument('--freecad-app', default='/Applications/FreeCAD.app')
    onnx=sub.add_parser('capture-onnx', help='Inspect the interface and preserve a selected ONNX model')
    onnx.add_argument('--root', required=True)
    onnx.add_argument('--path', required=True)
    for cmd in (pull,local,related,binary,kicad,mcap,step,onnx):
        cmd.add_argument('--source-id',required=True); cmd.add_argument('--output',required=True)
        cmd.add_argument('--requirements',help='JSON array of requirement_id/revision_id references')
        if cmd in (pull,local):
            cmd.add_argument('--select',help='JSON filename -> JSON pointers; original bytes remain saved')
    inspect=sub.add_parser('inspect'); inspect.add_argument('--bundle',required=True)
    prepare=sub.add_parser('prepare-write',help='Read a target and save a reviewable native update plan')
    for name in ('config','change','reason','credential-ref','output'): prepare.add_argument('--'+name,required=True)
    prepare.add_argument('--requirements',help='JSON requirement/revision references')
    apply=sub.add_parser('apply-write',help='Apply an exact plan once and read back the selected fields')
    apply.add_argument('--expect-plan',required=True,help='Exact plan_hash returned by prepare-write')
    apply.add_argument('--allow-nonatomic',action='store_true',help='Acknowledge preflight-only concurrency protection')
    reconcile=sub.add_parser('reconcile-write',help='Read an uncertain result again; never resend the write')
    export=sub.add_parser('export-write',help='Export before/after/write evidence for Core publication')
    export.add_argument('--output',required=True)
    for cmd in (apply,reconcile,export):
        cmd.add_argument('--plan',required=True); cmd.add_argument('--journal',required=True)
    for cmd in (apply,reconcile): cmd.add_argument('--credential-ref',required=True)
    pub=sub.add_parser('publish')
    for name in ('bundle','url','token-file','state-id','change-id','key'): pub.add_argument('--'+name,required=True)
    pub.add_argument('--version',type=int,required=True)
    pub.add_argument('--object-id',help='Stable component ID for a versioned external capture')
    pub.add_argument('--job-id',help='Capture run identifier, used with --object-id')
    pub.add_argument('--attempts',help='Optional JSON array of externally reported attempts, with --job-id')
    args=p.parse_args(argv)
    try:
        if args.action=='catalog':
            from .catalog import catalog
            result=catalog()
        elif args.action=='inspect': result=read_bundle(args.bundle)['manifest']
        elif args.action=='prepare-write':
            from .writes import prepare
            result=prepare(load(args.config),load(args.change),args.reason,load(args.requirements,[]),
                           args.output,args.credential_ref)
        elif args.action=='apply-write':
            from .writes import apply
            result=apply(args.plan,args.expect_plan,args.journal,args.credential_ref,args.allow_nonatomic)
            # Full native bodies stay in private evidence, not terminal logs.
            result={k:v for k,v in result.items() if k not in {'response','after'}}
        elif args.action=='reconcile-write':
            from .writes import reconcile
            result=reconcile(args.plan,args.journal,args.credential_ref)
            result={k:v for k,v in result.items() if k not in {'response','after'}}
        elif args.action=='export-write':
            from .writes import evidence
            bundle=evidence(args.plan,args.journal);write_bundle(args.output,bundle)
            result={'bundle':str(Path(args.output).absolute()),'outcome':bundle['manifest']['source']['outcome'],'published':False}
        elif args.action=='publish':
            from ..client import Client
            from .publication import publish
            result=publish(Client(args.url,Path(args.token_file).read_text().strip()),args.state_id,args.change_id,
                           args.version,args.bundle,args.key,object_id=args.object_id,job_id=args.job_id,
                           attempts=load(args.attempts))
        else:
            refs=load(args.requirements,[]); selectors=load(getattr(args,'select',None),{})
            if args.action=='capture-onnx':
                from .onnx_capture import capture_onnx
                bundle=capture_onnx(args.root,args.path,args.source_id,refs)
            elif args.action=='capture-step':
                from .freecad_step import capture_step
                bundle=capture_step(args.root,args.path,args.freecad_app,args.source_id,refs)
            elif args.action=='check-kicad':
                from .kicad import check_kicad
                bundle=check_kicad(args.root,args.document,args.dependency,args.executable,args.source_id,refs)
            elif args.action=='capture-mcap':
                from .mcap_capture import capture_mcap
                bundle=capture_mcap(args.root,args.path,args.source_id,refs)
            elif args.action=='pull-file':
                from .files import capture_file
                bundle=capture_file(load(args.config),args.source_id,refs)
            elif args.action=='pull-related':
                from .collections import capture_collection
                bundle=capture_collection(load(args.config),args.source_id,refs,max_requests=args.max_requests,
                    max_depth=args.max_depth,resume=args.resume)
            elif args.action=='pull':
                from .providers import fetch
                cap=fetch(load(args.config))
                name='response.bin' if cap['provider']=='google-drive' else 'response.json'
                bundle=make_bundle(cap['provider'],args.source_id,{name:cap['raw']},refs,selectors,
                    source={**cap['source'],'revision_semantics':cap['revision_semantics'],'continuation':cap['continuation']},
                    missing=cap['missing'],source_revision=cap['source_revision'])
            else:
                from .local import capture_exports
                bundle=capture_exports(args.provider,args.source_id,args.root,args.path,refs,selectors,load(args.cells))
            write_bundle(args.output,bundle)
            result={'bundle':str(Path(args.output).absolute()),'provider':bundle['manifest']['provider'],
                    'files':len(bundle['files']),'missing':bundle['manifest']['missing'],'published':False}
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except Fault as exc:
        print(json.dumps({'error':exc.code,'message':exc.message}),file=sys.stderr);return 1
    except (OSError,ValueError,TypeError,KeyError):
        print(json.dumps({'error':'invalid_input','message':'Check paths and bounded JSON configuration; no credentials logged'}),file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())

"""Pure artifact inheritance. Publication and checkpointing have separate guards."""
import stat
from .model import digest, require
from .manifest_store import index_child
from .development import in_scope
from .tool_inputs import _portable


def bound_artifact(core,s,actor,revision,zone):
    artifact = core._dev_artifact(s,revision)
    current = s['entries'].get(artifact['id'])
    require(current and current['zone']==zone==artifact['zone'],
            'scope_denied','Publication may not inherit another zone')
    core.zone_write(actor,zone)
    return artifact['data']['files']


def verify_files(core,s,actor,zone,files):
    """A mutable local blob store cannot certify integrity from size or mtime."""
    sources = {}
    checked = set()
    for info in files.values():
        for part in info.get('chunks',[]):
            ref = part['revision_id']
            if ref not in sources:
                sources[ref] = bound_artifact(core,s,actor,ref,zone)
            original = sources[ref].get(part['path'])
            require(original and 'chunks' not in original and original['hash']==part['hash']
                    and original['size']==part['size'], 'integrity_error','Inherited part mismatch')
        # Check every origin before sharing a content check, even for aliases.
        # A single part must also be the complete file. read_blob verifies its
        # bytes and length, so there is no second file digest to compute.
        parts = core.store.file_parts(info)
        if len(parts)==1:
            identity = (info['hash'],info['size'])
            require(identity==(parts[0]['hash'],parts[0]['size']),
                    'integrity_error','Single part does not match the inherited file')
        else:
            identity = digest(info)
        if identity in checked:
            continue
        for part in parts:
            try:
                mode = (core.store.blobs/part['hash']).lstat().st_mode
            except OSError:
                mode = 0
            require(stat.S_ISREG(mode),'artifact_missing','Inherited evidence is unavailable')
        if len(parts)==1:
            core.store.read_blob(info['hash'],expected_size=info['size'])
        else:
            for _ in core.store.verified_parts(info):
                pass
        checked.add(identity)


def _current(core,s,actor,zone,change,base):
    require(actor.get('service_role')!='service-runner','scope_denied',
            'A Runner must publish through its assigned execution')
    head = core._continuity_state(s,actor,change['head'])
    require(change['id']==base['change_id'] and change['version']==base['version']
            and head['snapshot']==base['revision_id'],'stale_basis','Expected the exact change head')
    parent = bound_artifact(core,s,actor,base['revision_id'],zone)
    require(digest(parent)==base['manifest_sha256'],'stale_basis','Parent manifest changed')
    return parent


def prepare(core,s,actor,zone,base,names):
    change = core._change(s,actor,base)
    parent = _current(core,s,actor,zone,change,base)
    removed = set(base['remove'])
    require(len(removed)==len(base['remove']) and removed <= parent.keys() and not removed & names,
            'invalid_input','Remove each existing path explicitly, with no simultaneous writes')
    require(all(in_scope(name,change['write_scope']) for name in removed | names),
            'scope_denied','Update only files in the declared write scope')
    dirs, paths = set(),set()
    final = (parent.keys() - removed) | names
    require(0 < len(final) <= 10000, 'invalid_input','Invalid inherited file count')
    for path in final:
        _portable(core.store.safe_name(path),dirs,paths)
    return parent


def assemble(core,s,actor,zone,con,base,parent,writes):
    removed = set(base['remove'])
    revision = base['revision_id']
    after = {path:item for path,item in parent.items() if path not in removed}
    touched = set(writes)
    if base.get('link_plain'):
        # Explicitly reproduce the older assembly format. Already chunked files
        # keep their original part list, never create a second indirection.
        for path,info in parent.items():
            if path in after and path not in writes and 'chunks' not in info:
                after[path] = {**info,'chunks':[dict(info,revision_id=revision,path=path)]}
                touched.add(path)
    after.update(writes)
    require(sum(f['size'] for f in after.values())<=1024**3,
            'acquisition_limit','Inherited snapshot exceeds 1 GiB')
    verify_files(core,s,actor,zone,after)
    index_child(con,revision,parent,after,touched,removed=removed)
    content = {p for p in touched if p not in parent or
               (after[p]['hash'],after[p]['size'])!=(parent[p]['hash'],parent[p]['size'])}
    refs = {p for p in touched-content if after[p]!=parent[p]}
    counts = dict(content_edits=len(content),reference_edits=len(refs),removed=len(removed),
                  output_sha256=digest(after),delta_sha256=digest([sorted(v) for v in (content,refs,removed)]))
    return after, {**{k:base[k] for k in ('change_id','version','revision_id','manifest_sha256')},**counts}


def confirm(core,s,actor,change,artifact):
    data = artifact['data']
    base = data['inheritance']
    _current(core,s,actor,artifact['zone'],change,base)
    files = bound_artifact(core,s,actor,artifact['revision_id'],artifact['zone'])
    require(digest(files)==base['output_sha256'],'integrity_error','Child manifest changed')
    verify_files(core,s,actor,artifact['zone'],files)

"""Versioned as-built records. Customer stations supply measurements; no device I/O here."""
from .model import digest, identifier, require, uid
from .production_checks import normalize, observed, project_checks, unit_view, validate_policy
from .production_records import group_key, page, policy_key, safe_payload, unit_key
from .production_cases import ProductionCasesMixin
from .production_feedback import ProductionFeedbackMixin


class ProductionMixin(ProductionCasesMixin, ProductionFeedbackMixin):
    def _factory_activity(self, s, actor, fx, n, policy, kind, ref, **details):
        pid = policy['project_id']
        record = {'id':uid('activity'), 'subject_id':pid, 'project_id':pid, 'policy_id':policy['id'],
                  'actor':actor['id'], 'created_seq':s['seq']+1, 'recorded_at':self.clock(),
                  'kind':kind, 'reference':ref, **details}
        self._dev_save(s, fx, 'production_activity', record)
        n.append({'type':'production_' + kind, 'target':pid, 'zones':[s['product_projects'][pid]['zone']],
                  'reference':ref, 'activity_id':record['id']})

    def _factory_policy(self, s, actor, pid, version=None):
        self._project(s, actor, pid)
        if version is None:
            version = self._dev_get(s, 'production_policy_heads', pid)['version']
        return self._dev_get(s, 'production_policies', policy_key(pid, version))

    def cmd_configure_production(self, s, actor, a, fx, n, con):
        self._membership_owner(actor)
        safe_payload(a)
        pid = a['project_id']
        item = self._integration(s, actor, a['integration_id'])
        require(item['project_id'] == pid, 'scope_denied', 'Connection belongs to another project')
        require(item['provider'] == 'monitoring' and item['enabled'], 'mode_disabled', 'Enable monitoring first')
        head = s.get('production_policy_heads', {}).get(pid, {})
        require(head.get('version',0) == a['expected_version'], 'stale_basis', 'Inspection policy changed')
        validate_policy(a)
        for station in a['stations']:
            principal = self._dev_get(s, 'principals', station['member_id'])
            require((principal['kind']=='human' or principal.get('service_role')=='service-station')
                    and principal.get('enabled', True),
                    'unauthorized', 'Choose a current station principal or operator')
            self.zone_write(principal, s['product_projects'][pid]['zone'])
            self.allowed(principal,'record')
        if 'state_id' in a:
            self._field_project_state(s, actor, pid, a['state_id'])
        version = a['expected_version'] + 1
        policy = {k:v for k,v in a.items() if k not in {'basis','intent','expected_version'}}
        covered = {stage for station in a['stations'] for stage in station['stages']}
        policy.update(id=policy_key(pid, version), version=version, integration_version=item['version'],
                      unconnected_stages=sorted({c['stage'] for c in a['checks']} - covered),
                      threshold=a.get('threshold',3), actor=actor['id'], created_seq=s['seq']+1)
        self._dev_save(s, fx, 'production_policy_heads', {'id':pid, 'version':version})
        self._factory_activity(s, actor, fx, n, policy, 'policy', policy['id'])
        return self._dev_save(s, fx, 'production_policies', policy)

    def cmd_get_production_policy(self, s, actor, a, fx, n, con):
        return self._factory_policy(s, actor, a['project_id'], a.get('version'))

    def _station(self, s, actor, a):
        self.allowed(actor, 'record')
        policy = self._factory_policy(s, actor, a['project_id'])
        station = next((r for r in policy['stations'] if r['id'] == a['station']), None)
        require(station and station['member_id'] == actor['id'] and actor['kind'] in {'human','service'}
                and ('stage' not in a or a['stage'] in station['stages']), 'unauthorized', 'Station not delegated')
        item = self._integration(s, actor, policy['integration_id'])
        require(item['enabled'], 'mode_disabled', 'Monitoring intake is disabled')
        require(item['version'] == policy['integration_version'], 'stale_basis', 'Rebind modified integration')
        return policy, station, item

    def cmd_get_station_work(self, s, actor, a, fx, n, con):
        policy, station, _ = self._station(s, actor, a)
        unit = s.get('production_units', {}).get(unit_key(a['project_id'],a['unit']))
        return {'policy_version':policy['version'], 'expected_head':unit['head'] if unit else None,
                'stages':station['stages'], 'fields':station.get('fields',{}),
                'requests':self._station_requests(s, policy, station, unit)}

    def _factory_failure(self, s, actor, item, event, failures, fx, n, con):
        title = ', '.join(x['id'] + ' / ' + x['code'] for x in failures)
        signal = self._signal(s, actor, item, {
            'source_event_id':'production:' + event['id'], 'kind':'observation', 'source_status':'reported',
            'title':(event['unit']+' · '+event['stage']+' · '+title)[:240], 'body':event.get('note',title)[:2000],
            'observed_configuration':event['configuration'], 'unit':event['unit'], 'occurred_at':event['occurred_at'],
            'production_event_id':event['id'], 'artifact_revisions':event.get('artifact_revisions',[]),
            'capture_missing':['unsubmitted operations', 'independent physical confirmation']}, fx, n, con)
        event.update(signal_id=signal['id'], signal_revision=signal['revision_id'])
        for result in failures:
            group = group_key(event['policy_id'], result['id'], result['code'])
            key = 'fault_' + digest([group,event['unit']])
            prev = s.get('production_faults',{}).get(key,{})
            self._dev_save(s, fx, 'production_faults', {'id':key, 'subject_id':group,
                'project_id':event['project_id'], 'unit':event['unit'], 'check_id':result['id'],
                'code':result['code'], 'created_seq':event['created_seq'], 'latest':event['id'],
                'first':prev.get('first',event['id']), 'attempts':prev.get('attempts',0)+1})

    def cmd_record_production_event(self, s, actor, a, fx, n, con):
        policy, station, item = self._station(s, actor, a)
        safe_payload(a)
        pid, serial = a['project_id'], a['unit']
        key = unit_key(pid, serial)
        oid = 'observation_' + digest([pid,station['id'],identifier(a['source_event_id'])])
        data = {k:v for k,v in a.items() if k not in {'basis','intent'}}
        fingerprint = digest([actor['id'],data])
        duplicate = s.get('production_observations',{}).get(oid)
        if duplicate:
            require(duplicate['fingerprint'] == fingerprint, 'conflict', 'Source event already has different evidence')
            return {'observation_id':oid, 'signal_id':duplicate.get('signal_id'), 'duplicate':True}
        previous = s.get('production_units',{}).get(key,{})
        require(policy['version'] == a['policy_version'] and previous.get('head') == a['expected_head'],
                'stale_basis', 'Reconcile serial head and policy with the station before appending')
        when = self._timestamp(a['occurred_at'])
        require(when * 1000 <= self.clock() + 60_000, 'invalid_input',
                'Station clock is more than a minute ahead of the ledger')
        require(not previous or when >= self._timestamp(previous['occurred_at']),
                'stale_basis', 'Earlier observations cannot replace newer evidence')
        for ref in a.get('artifact_revisions', []):
            self._field_project_artifact(s, actor, s['product_projects'][pid], ref)
        event = {**data, 'id':oid, 'actor':actor['id'], 'subject_id':key, 'created_seq':s['seq']+1,
                 'policy_id':policy['id'], 'fingerprint':fingerprint, 'raw_configuration':a['configuration'],
                 'raw_conditions':a['conditions'], 'raw_process_revision':a['process_revision'],
                 'configuration':normalize(policy,station,a),
                 'conditions':{k:observed(v) for k,v in a['conditions'].items()},
                 'process_revision':observed(a['process_revision'])}
        checks = project_checks(policy, previous, event)
        if 'request_id' in a:
            self._ack_checks(s, fx, policy, station, previous, event)
        failures = [r for r in event['results'] if r['status']=='fail']
        faults = dict(previous.get('faults', {})) if previous.get('policy_id') == policy['id'] else {}
        if failures:
            event['check_basis'] = {k:{'receipt':v['receipt'],'decision':v['decision']} for k,v in checks.items()}
            self._factory_failure(s, actor, item, event, failures, fx, n, con)
            faults.update({r['id']:oid for r in failures})
        record = {k:event[k] for k in ('project_id','unit','policy_id','stage','configuration','conditions',
                                       'process_revision','created_seq','occurred_at')}
        record.update(id=key, subject_id=pid, head=oid, checks=checks, faults=faults)
        self._dev_save(s, fx, 'production_units', record)
        self._dev_save(s, fx, 'production_observations', event)
        self._sample_process(s, fx, policy, event, checks)
        self._factory_activity(s, actor, fx, n, policy, 'failure' if failures else 'observation', oid,
                               unit=serial, stage=event['stage'], signal_id=event.get('signal_id'))
        item.update(status='receiving', last_sync=self.clock())
        self._dev_save(s, fx, 'product_integrations', item)
        return {'observation_id':oid, 'signal_id':event.get('signal_id'), 'duplicate':False}

    def cmd_get_production_unit(self, s, actor, a, fx, n, con):
        policy = self._factory_policy(s, actor, a['project_id'])
        result = unit_view(policy,self._dev_get(s,'production_units',unit_key(a['project_id'],a['unit'])))
        result['latest_failures'] = []
        for check, oid in result['faults'].items():
            event = s['production_observations'][oid]
            result['latest_failures'].append({'failure_id':oid,'signal_id':event['signal_id'],'check_id':check,
                'occurred_at':event['occurred_at'],'outstanding':check in result['rerun'],
                'current_policy':policy['id']==event['policy_id']})
        return result

    def cmd_production_timeline(self, s, actor, a, fx, n, con):
        policy, unit = self._unit_basis(s,actor,a)
        return {**page(con,'production_observations',unit['id'],a),
                'head':unit['head'], 'current_policy_id':policy['id']}

    def cmd_get_production_observation(self, s, actor, a, fx, n, con):
        self._project(s,actor,a['project_id'])
        event = self._dev_get(s,'production_observations',a['observation_id'])
        require(event['project_id']==a['project_id'],'scope_denied','Observation belongs to another project')
        return event

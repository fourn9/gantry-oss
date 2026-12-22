"""Export Gantry's versioned HTTP request schemas offline. No account needed."""
import argparse
from copy import deepcopy
import json

from gantry.contracts import CONTRACTS
from gantry.interfaces import APP, RUNNER, STATION, SURFACES
from gantry.service import Service


def content(schema):
    return {'application/json':{'schema':schema}}


def describe(surface):
    if surface not in SURFACES:
        raise ValueError('Choose engineering or platform')
    paths = {}
    roles = {'service-platform':APP, 'service-station':STATION, 'service-runner':RUNNER}
    for name in sorted(SURFACES[surface]):
        read = name in Service.READS
        operation = {
            'operationId':surface+'_'+name,
            'description':CONTRACTS[name]['description'],
            'x-read-only':read,
            'parameters':[{'name':'Idempotency-Key','in':'header','required':not read,
                           'description':'Reuse a key only for the identical request by the same caller.',
                           'schema':{'type':'string','minLength':1,'maxLength':200}}],
            'requestBody':{'required':True,'content':content(deepcopy(CONTRACTS[name]['schema']))},
            'responses':{'200':{'$ref':'#/components/responses/Success'},
                         'default':{'$ref':'#/components/responses/Failure'}}}
        if surface=='platform':
            operation['x-service-roles'] = [role for role,ops in roles.items() if name in ops]
        paths['/v1/'+surface+'/'+name] = {'post':operation}
    return {
        'openapi':'3.1.0',
        'info':{'title':'Gantry '+surface.title()+' API', 'version':'v1',
                'description':'Set the base URL to your authorized Gantry workspace. Operations are the route ceiling. '
                              'Each request is checked for caller and resource access. Result bodies vary by command.'},
        'servers':[{'url':'https://gantry.invalid','description':'Replace with your workspace base URL.'}],
        'security':[{'bearerAuth':[]}],
        'paths':paths,
        'components':{
            'securitySchemes':{'bearerAuth':{'type':'http','scheme':'bearer'}},
            'responses':{
                'Success':{'description':'Command result.',
                           'content':content({'type':'object','required':['result'],'properties':{'result':{}}})},
                'Failure':{'description':'Command error. Transport errors may be empty.',
                           'content':content({'type':'object','required':['error'],'properties':{
                              'error':{'type':'object','required':['code'],'properties':{
                                  'code':{'type':'string'},'message':{'type':'string'},'details':{}}}}})}}}}


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('surface',choices=sorted(SURFACES))
    print(json.dumps(describe(parser.parse_args().surface),indent=2,sort_keys=True))

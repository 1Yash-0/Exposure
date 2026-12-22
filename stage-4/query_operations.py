from domain import (
    NAME, POLICY, STATE, deployment_view, ecosystem, exposure_view, integer,
    package_key, valid_id, version,
)
from planner import upgrade_plan


class QueryOperationMixin:

    def _operation_part_6(self, path, query, caller, body):
        if path.startswith('/deployments/') and self.command == 'GET':
            did = path.split('/')[2]
            if did not in STATE['deployments']:
                raise KeyError()
            if caller[0] == 'team' and STATE['deployments'][did]['team_id'] != caller[1]:
                raise KeyError()
            view = deployment_view(did)
            return (200, {'deployment': view})
        return None

    def _operation_part_7(self, path, query, caller, body):
        if path.startswith('/advisories/') and self.command == 'GET':
            aid = path.split('/')[2]
            if aid not in STATE['advisories']:
                raise KeyError()
            return (200, {'advisory': STATE['advisories'][aid]})
        return None

    def _operation_part_8(self, path, query, caller, body):
        if path == '/exposures':
            if set(query) - {'deployment_id', 'limit', 'ecosystem', 'after', 'as_of', 'known'} or \
                    any((len(v) != 1 for v in query.values())):
                raise ValueError()
            limit_text = query.get('limit', ['100'])[0]
            if not limit_text.isascii() or not limit_text.isdecimal():
                raise ValueError()
            if len(limit_text) > 1 and limit_text.startswith('0'):
                raise ValueError()
            limit = int(limit_text)
            if not 1 <= limit <= 500:
                raise ValueError()
            did = query.get('deployment_id', [None])[0]
            eco_filter = query.get('ecosystem', [None])[0]
            if eco_filter is not None and eco_filter not in ('plain', 'wren', 'heron', 'crane'):
                raise ValueError()
            if did is not None:
                if did not in STATE['deployments']:
                    raise KeyError()
                if caller[0] == 'team' and STATE['deployments'][did]['team_id'] != caller[1]:
                    raise KeyError()
            after = query.get('after', [''])[0]
            if after and (after.count('/') != 1 or not all((valid_id(x) for x in after.split('/')))):
                raise ValueError()
            values = []
            read_day = STATE['highest']
            for exposure in STATE['exposures'].values():
                if exposure['opened_day'] > read_day:
                    continue
                closed_day = exposure.get('closed_day')
                if closed_day is not None and closed_day <= read_day:
                    continue
                advisory = STATE['advisories'][exposure['advisory_id']]
                withdrawn_day = advisory.get('withdrawn_day')
                if withdrawn_day is not None and withdrawn_day <= STATE['highest']:
                    continue
                exposure_did = exposure['deployment_id']
                if did is not None and exposure_did != did:
                    continue
                if eco_filter is not None and exposure.get('ecosystem', 'plain') != eco_filter:
                    continue
                if caller[0] == 'team' and STATE['deployments'][exposure_did]['team_id'] != caller[1]:
                    continue
                values.append(exposure_view(exposure))
            values.sort(key=lambda x: (x['deployment_id'], x['advisory_id']))
            if after:
                a, b = after.split('/')
                values = [x for x in values if (x['deployment_id'], x['advisory_id']) > (a, b)]
            page = values[:limit]
            return (200, {'exposures': page, 'has_more': len(values) > limit})
        return None

    def _operation_part_9(self, path, query, caller, body):
        if path == '/summary':
            if set(query) - {'as_of', 'known'} or any(len(v) != 1 for v in query.values()):
                raise ValueError()
            read_day = int(query['as_of'][0]) if 'as_of' in query else STATE['highest']
            values = [exposure_view(x) for x in STATE['exposures'].values()
                      if x['opened_day'] <= read_day and
                      (x.get('closed_day') is None or x['closed_day'] > read_day) and
                      not (STATE['advisories'][x['advisory_id']].get('withdrawn_day') is not None
                           and STATE['advisories'][x['advisory_id']]['withdrawn_day'] <= read_day)]
            as_of = int(query['as_of'][0]) if 'as_of' in query else STATE['highest']
            risk = 0
            for x in values:
                adv = STATE['advisories'][x['advisory_id']]
                criticality = STATE['deployments'][x['deployment_id']]['criticality']
                exploited = adv['exploited_day'] is not None and adv['exploited_day'] <= as_of
                if x['accepted_until'] is None:
                    overdue = as_of > x['fix_by']
                    multiplier = (10 if exploited else 1) * (5 if overdue else 1)
                    risk += criticality * adv['severity'] * multiplier
            return (200, {'day': as_of, 'open_exposures': len(values),
                'overdue': sum((x['overdue'] for x in values)),
                    'exploited_open': sum((x['exploited'] for x in values)), 'risk': risk})
        return None

    def _operation_part_10(self, path, query, caller, body):
        if path == '/plans':
            if not isinstance(body, dict) or set(body) != {'day', 'slots'}:
                raise ValueError()
            if not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            if not integer(body['slots'], 0, 1000):
                raise ValueError()
            day, slots = (body['day'], body['slots'])
            if str(day) in STATE['plans']:
                return (409, {'error': {'code': 'already_planned', 'message': 'already planned'}})
            if POLICY not in ('baseline', 'risk', 'coverage'):
                raise ValueError()
            upgrades = upgrade_plan(day, slots, POLICY)
            result = {'day': day, 'slots': slots, 'upgrades': upgrades}
            STATE['plans'][str(day)] = result
            return (201, {'plan': result})
        return None

    def _stage2_feed_operations(self, path, caller, body):
        if path == '/yanks':
            required = {'package', 'version', 'day'}
            if isinstance(body, dict) and 'ecosystem' in body:
                required.add('ecosystem')
            if not isinstance(body, dict) or set(body) != required:
                raise ValueError()
            package = body['package']
            if not isinstance(package, str) or not NAME.fullmatch(package):
                raise ValueError()
            eco = ecosystem(body.get('ecosystem', 'plain'))
            version(body['version'], eco)
            if not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            prefix = package_key(package, eco) + '@'
            matches = [key for key in STATE['releases'] if key.startswith(prefix)
                       and version(key[len(prefix):], eco) == version(body['version'], eco)]
            if not matches:
                return 409, {'error': {'code': 'unknown_release', 'message': 'unknown release'}}
            release_id = matches[0]
            if release_id in STATE.setdefault('yanks', []):
                return 409, {'error': {'code': 'already_yanked', 'message': 'already yanked'}}
            STATE['yanks'].append(release_id)
            canonical = release_id[len(prefix):]
            return 200, {'yank': {'ecosystem': eco, 'package': package,
                                  'version': canonical, 'day': body['day']}}
        if path == '/freezes':
            fields = {'deployment_id', 'from', 'until', 'day'}
            if not isinstance(body, dict) or set(body) != fields:
                raise ValueError()
            did = body['deployment_id']
            if not valid_id(did) or not integer(body['day'], 0, 10 ** 18) or \
                    not integer(body['from'], body['day'], 10 ** 18) or \
                    not integer(body['until'], body['from'], 10 ** 18):
                raise ValueError()
            if did not in STATE['deployments']:
                raise KeyError()
            if caller[0] == 'team' and STATE['deployments'][did]['team_id'] != caller[1]:
                raise KeyError()
            item = {'deployment_id': did, 'from': body['from'], 'until': body['until'],
                    'day': body['day']}
            STATE.setdefault('freezes', {}).setdefault(did, []).append(item)
            return 201, {'freeze': item}
        return None


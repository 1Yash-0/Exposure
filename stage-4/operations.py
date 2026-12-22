from domain import (
    NAME, POLICY, STATE, deployment_view, exposure_view, integer, refresh_exposures,
    valid_id, version, ecosystem, package_key, release_key, has_release, register_release,
)
from copy import deepcopy
from planner import upgrade_plan

class OperationMixin:

    def _operation_part_0(self, path, query, caller, body):
        if path == '/releases':
            base_fields = {'package', 'version', 'day'}
            if not isinstance(body, dict) or not base_fields <= set(body) or \
                    set(body) - (base_fields | {'ecosystem', 'requires'}):
                raise ValueError()
            if not isinstance(body['package'], str) or not NAME.fullmatch(body['package']):
                raise ValueError()
            eco = ecosystem(body.get('ecosystem', 'plain'))
            version(body['version'], eco)
            if not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            key = release_key(body['package'], body['version'], eco)
            requires = body.get('requires', [])
            if not isinstance(requires, list) or len(requires) > 10:
                raise ValueError()
            seen_requirements = set()
            for requirement in requires:
                if not isinstance(requirement, dict) or set(requirement) != {'package', 'range'}:
                    raise ValueError()
                name, bounds = requirement['package'], requirement['range']
                if not isinstance(name, str) or not NAME.fullmatch(name) or name == body['package']:
                    raise ValueError()
                if name in seen_requirements or not isinstance(bounds, dict) or \
                        set(bounds) != {'introduced', 'fixed'}:
                    raise ValueError()
                seen_requirements.add(name)
                for bound in bounds.values():
                    if bound is not None:
                        version(bound, eco)
                if bounds['introduced'] is not None and bounds['fixed'] is not None and \
                        version(bounds['introduced'], eco) >= version(bounds['fixed'], eco):
                    raise ValueError()
            duplicate = has_release(body['package'], body['version'], eco)
            if duplicate:
                return (409, {'error': {'code': 'already_released', 'message': 'already released'}})
            release_record = {'day': body['day'], 'requires': requires}
            STATE['releases'][key] = release_record
            register_release(key, release_record)
            return (201, {'release': {'ecosystem': eco, 'package': body['package'],
                                     'version': body['version'], 'day': body['day'],
                                     'requires': requires}})
        return None

    def _operation_part_1(self, path, query, caller, body):
        if path == '/advisories':
            required = {'advisory_id', 'package', 'ranges', 'severity', 'likelihood', 'day'}
            if not isinstance(body, dict) or set(body) not in (required, required | {'ecosystem'}):
                raise ValueError()
            aid, package = (body['advisory_id'], body['package'])
            eco = ecosystem(body.get('ecosystem', 'plain'))
            if not valid_id(aid) or not isinstance(package, str) or (not NAME.fullmatch(package)):
                raise ValueError()
            rs = body['ranges']
            if not isinstance(rs, list) or not 1 <= len(rs) <= 10:
                raise ValueError()
            for r in rs:
                if not isinstance(r, dict) or set(r) != {'introduced', 'fixed'}:
                    raise ValueError()
                for x in r.values():
                    if x is not None:
                        version(x, eco)
                if r['introduced'] is not None and r['fixed'] is not None:
                    if version(r['introduced'], eco) >= version(r['fixed'], eco):
                        raise ValueError()
            if not integer(body['severity'], 0, 100) or not integer(body['likelihood'], 0,
                1000) or (not integer(body['day'], 0, 10 ** 18)):
                raise ValueError()
            if aid in STATE['advisories']:
                return (409, {'error': {'code': 'already_exists', 'message': 'already exists'}})
            item = {'advisory_id': aid, 'ecosystem': eco, 'package': package, 'ranges': rs,
                'severity': body['severity'], 'likelihood': body['likelihood'],
                    'published_day': body['day'], 'exploited_day': None,
                    'amended_day': None, 'withdrawn_day': None}
            STATE['advisories'][aid] = item
            refresh_exposures(body['day'], advisory_ids=[aid])
            return (201, {'advisory': item})
        return None

    def _operation_part_2(self, path, query, caller, body):
        if path.startswith('/advisories/') and path.endswith('/amendments'):
            aid = path.split('/')[2]
            if aid not in STATE['advisories']:
                raise KeyError()
            required = {'day'}
            allowed = {'day', 'ranges', 'severity'}
            if not isinstance(body, dict) or 'day' not in body or set(body) - allowed or \
                    not ({'ranges', 'severity'} & set(body)) or \
                    not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            item = STATE['advisories'][aid]
            if item.get('withdrawn_day') is not None:
                return 409, {'error': {'code': 'withdrawn', 'message': 'withdrawn'}}
            if 'severity' in body and not integer(body['severity'], 0, 100):
                raise ValueError()
            if 'ranges' in body:
                ranges = body['ranges']
                if not isinstance(ranges, list) or not 1 <= len(ranges) <= 10:
                    raise ValueError()
                for bound in ranges:
                    if not isinstance(bound, dict) or set(bound) != {'introduced', 'fixed'}:
                        raise ValueError()
                    for version_text in bound.values():
                        if version_text is not None:
                            version(version_text, item.get('ecosystem', 'plain'))
                    if bound['introduced'] is not None and bound['fixed'] is not None and \
                            version(bound['introduced'], item.get('ecosystem', 'plain')) >= \
                            version(bound['fixed'], item.get('ecosystem', 'plain')):
                        raise ValueError()
            if 'ranges' in body:
                item['ranges'] = body['ranges']
            if 'severity' in body:
                item['severity'] = body['severity']
            item['amended_day'] = body['day']
            revision = {k: v for k, v in body.items() if k != 'day'}
            revision['day'] = body['day']
            STATE.setdefault('advisory_history', {}).setdefault(aid, []).append(revision)
            refresh_exposures(body['day'], advisory_ids=[aid])
            return 200, {'advisory': item}
        if path.startswith('/advisories/') and path.endswith('/withdrawal'):
            aid = path.split('/')[2]
            if aid not in STATE['advisories']:
                raise KeyError()
            if not isinstance(body, dict) or set(body) != {'day'} or \
                    not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            item = STATE['advisories'][aid]
            if item.get('withdrawn_day') is not None:
                return 409, {'error': {'code': 'withdrawn', 'message': 'withdrawn'}}
            item['withdrawn_day'] = body['day']
            item.setdefault('withdrawals', []).append(body['day'])
            refresh_exposures(body['day'], advisory_ids=[aid])
            return 200, {'advisory': item}
        if path.startswith('/advisories/') and path.endswith('/exploited'):
            aid = path.split('/')[2]
            if aid not in STATE['advisories']:
                raise KeyError()
            if not isinstance(body, dict) or set(body) not in ({'day'}, {'day', 'since'}) or \
                    not integer(body.get('day'), 0, 10 ** 18) or ('since' in body and not integer(body['since'], 0, body['day'])):
                raise ValueError()
            item = STATE['advisories'][aid]
            if item.get('withdrawn_day') is not None:
                return 409, {'error': {'code': 'withdrawn', 'message': 'withdrawn'}}
            if item['exploited_day'] is not None:
                return (409, {'error': {'code': 'already_exploited',
                    'message': 'already exploited'}})
            since = body.get('since', body['day'])
            if since < item['published_day']:
                return 409, {'error': {'code': 'before_publication', 'message': 'before publication'}}
            item['exploited_day'] = since
            return (200, {'advisory': item})
        return None

    def _operation_part_3(self, path, query, caller, body):
        if path.startswith('/deployments/') and path.endswith('/scans'):
            did = path.split('/')[2]
            if did not in STATE['deployments']:
                raise KeyError()
            if not isinstance(body, dict) or set(body) != {'day',
                'packages'} or (not integer(body['day'], 0,
                    10 ** 18)) or (not isinstance(body['packages'], list)):
                raise ValueError()
            packages = {}
            for entry in body['packages']:
                if not isinstance(entry, dict) or set(entry) not in ({'package', 'version'},
                                                                      {'ecosystem', 'package', 'version'}):
                    raise ValueError()
                if not isinstance(entry['package'], str) or not NAME.fullmatch(entry['package']):
                    raise ValueError()
                eco = ecosystem(entry.get('ecosystem', 'plain'))
                version(entry['version'], eco)
                pkey = package_key(entry['package'], eco)
                if pkey in packages:
                    raise ValueError()
                if not has_release(entry['package'], entry['version'], eco):
                    return (409, {'error': {'code': 'unknown_release',
                        'message': 'unknown release'}})
                packages[pkey] = entry['version']
            old_packages = STATE['scans'].get(did, {}).get('packages', {})
            changed_packages = set(old_packages) | set(packages)
            scan_record = {'day': body['day'], 'packages': packages}
            STATE.setdefault('scan_history', {}).setdefault(did, []).append(scan_record)
            current_scan = max(enumerate(STATE['scan_history'][did]),
                               key=lambda pair: (pair[1]['day'], pair[0]))[1]
            STATE['scans'][did] = current_scan
            refresh_exposures(body['day'], deployment_ids=[did], packages=changed_packages)
            return (200, {'deployment': deployment_view(did)})
        return None

    def _operation_part_4(self, path, query, caller, body):
        if path.startswith('/deployments/') and path.endswith('/changes'):
            did = path.split('/')[2]
            if did not in STATE['deployments']:
                raise KeyError()
            if not isinstance(body, dict) or 'day' not in body or (not integer(body['day'], 0,
                10 ** 18)) or set(body) - {'day', 'criticality',
                    'windows'} or (not {'criticality', 'windows'} & set(body)):
                raise ValueError()
            item = STATE['deployments'][did]
            next_criticality = item['criticality']
            next_windows = item['windows']
            if 'criticality' in body:
                if not integer(body['criticality'], 1, 5):
                    raise ValueError()
                next_criticality = body['criticality']
            if 'windows' in body:
                windows = body['windows']
                if not isinstance(windows, list) or not windows or any((not integer(x, 0,
                    6) for x in windows)) or (len(set(windows)) != len(windows)):
                    raise ValueError()
                next_windows = windows
            item['criticality'] = next_criticality
            item['windows'] = next_windows
            STATE['changes'].setdefault(did, []).append(dict(body))
            return (200, {'deployment': deployment_view(did)})
        return None

    def _operation_part_5(self, path, query, caller, body):
        if path == '/tokens':
            if not isinstance(body, dict) or set(body) not in ({'role', 'token', 'day'},
                {'team_id', 'token', 'day'}):
                raise ValueError()
            if not isinstance(body['token'],
                str) or not body['token'] or (not integer(body['day'], 0, 10 ** 18)):
                raise ValueError()
            token = body['token']
            if token in STATE['used_tokens']:
                return (409, {'error': {'code': 'token_taken', 'message': 'token taken'}})
            if 'role' in body:
                role = body['role']
                if role not in ('feed', 'scanner'):
                    raise ValueError()
                old = STATE[role]
                STATE[role] = token
                STATE['tokens'].pop(old, None)
                STATE['tokens'][token] = (role, None)
                result = {'role': role, 'day': body['day']}
            else:
                tid = body['team_id']
                if tid not in STATE['teams']:
                    raise KeyError()
                old = STATE['teams'][tid]
                STATE['teams'][tid] = token
                STATE['tokens'].pop(old, None)
                STATE['tokens'][token] = ('team', tid)
                result = {'team_id': tid, 'day': body['day']}
            STATE['used_tokens'].append(token)
            return (200, {'token': result})
        return None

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
            for exposure in STATE['exposures'].values():
                if exposure.get('closed_day') is not None:
                    continue
                advisory = STATE['advisories'][exposure['advisory_id']]
                if advisory.get('withdrawn_day') is not None and advisory['withdrawn_day'] <= STATE['highest']:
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
            values = [exposure_view(x) for x in STATE['exposures'].values()
                      if x.get('closed_day') is None and
                      not (STATE['advisories'][x['advisory_id']].get('withdrawn_day') is not None
                           and STATE['advisories'][x['advisory_id']]['withdrawn_day'] <= STATE['highest'])]
            as_of = int(query['as_of'][0]) if 'as_of' in query else STATE['highest']
            risk = 0
            for x in values:
                adv = STATE['advisories'][x['advisory_id']]
                criticality = STATE['deployments'][x['deployment_id']]['criticality']
                exploited = adv['exploited_day'] is not None and adv['exploited_day'] <= as_of
                overdue = as_of > x['fix_by']
                multiplier = (10 if exploited else 1) * (5 if overdue and x['accepted_until'] is None else 1)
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

    def operation(self, path, query, caller, body):
        if path == '/acceptances':
            fields = {'deployment_id', 'advisory_id', 'until', 'day'}
            if not isinstance(body, dict) or set(body) != fields or \
                    not valid_id(body['deployment_id']) or not valid_id(body['advisory_id']) or \
                    not integer(body['day'], 0, 10 ** 18) or \
                    not integer(body['until'], body['day'], 10 ** 18):
                raise ValueError()
            did, aid = body['deployment_id'], body['advisory_id']
            if did not in STATE['deployments']:
                raise KeyError()
            if caller[0] == 'team' and STATE['deployments'][did]['team_id'] != caller[1]:
                raise KeyError()
            active = STATE['exposures'].get(did + '/' + aid)
            if aid not in STATE['advisories'] or active is None or active.get('closed_day') is not None:
                return 409, {'error': {'code': 'not_exposed', 'message': 'not exposed'}}
            acceptance = {'deployment_id': did, 'advisory_id': aid,
                          'from': body['day'], 'until': body['until']}
            STATE.setdefault('acceptances', []).append(acceptance)
            return 201, {'acceptance': acceptance}
        result = self._stage2_feed_operations(path, caller, body)
        if result is not None:
            return result
        result = self._operation_part_0(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_1(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_2(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_3(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_4(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_5(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_6(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_7(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_8(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_9(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_10(path, query, caller, body)
        if result is not None:
            return result
        return (404, {'error': {'code': 'not_found', 'message': 'not found'}})

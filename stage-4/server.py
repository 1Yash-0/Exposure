from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import json, os, re
from copy import deepcopy
from domain import (
    IDENT,
    LOCK,
    NAME,
    STATE,
    VERSION,
    exposure_view,
    initial,
    integer,
    json_value_equal,
    load,
    ranges_match,
    refresh_exposures,
    save,
    valid_id,
    validate_export,
    validate_reset,
    version,
)
from operations import OperationMixin
from views import deployment_view

class Handler(OperationMixin, BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def send(self, status, value=None):
        data = b'' if value is None else json.dumps(value, separators=(',', ':')).encode()
        self.send_response(status)
        if data:
            self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def fail(self, status, code):
        self.send(status, {'error': {'code': code, 'message': code.replace('_', ' ')}})

    def send_error(self, code, message=None):
        status = 404 if code == 404 else 405
        error = 'not_found' if status == 404 else 'method_not_allowed'
        self.fail(status, error)

    def serve_static(self, name, content_type):
        path = os.path.join(os.path.dirname(__file__), 'static', name)
        try:
            with open(path, 'rb') as stream:
                content = stream.read()
        except OSError:
            self.fail(404, 'not_found')
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def serve_dashboard(self):
        self.serve_static('dashboard.html', 'text/html; charset=utf-8')

    def body(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            return json.loads(self.rfile.read(size)) if size else None
        except (ValueError, json.JSONDecodeError):
            raise ValueError('json')

    def auth(self, path):
        if path == '/health' or path.startswith('/_test/'):
            return ('test', None)
        header = self.headers.get('Authorization', '')
        token = header[7:] if header.startswith('Bearer ') else None
        if token not in STATE['tokens']:
            raise PermissionError('unauthenticated')
        return STATE['tokens'][token]

    def handle_request(self):
        path = urlsplit(self.path).path
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        if path == '/health' and self.command == 'GET':
            self.send(200, {'status': 'ok'})
            return
        if path == '/dashboard' and self.command == 'GET':
            self.serve_dashboard()
            return
        if path in ('/static/app.css', '/static/app.js') and self.command == 'GET':
            asset = path.rsplit('/', 1)[1]
            content_type = 'text/css; charset=utf-8'
            if asset.endswith('.js'):
                content_type = 'text/javascript; charset=utf-8'
            self.serve_static(asset, content_type)
            return
        if path.startswith('/_test/'):
            with LOCK:
                self.test_route(path)
            return
        caller = self.auth(path)
        route, role = self.resolve_route(self.command, path)
        if route is None:
            if self.known_path(path):
                self.fail(405, 'method_not_allowed')
            else:
                self.fail(404, 'not_found')
            return
        permitted = caller[0] == role
        if role == 'read' and caller[0] in ('team', 'ops'):
            permitted = True
        if not permitted:
            self.fail(403, 'forbidden')
            return
        try:
            with LOCK:
                self.check_path_id(route, path)
                self.execute(path, query, caller)
        except PermissionError as error:
            self.fail(401, str(error))
        except KeyError:
            self.fail(404, 'not_found')
        except ValueError:
            self.fail(422, 'validation_failed')

    def resolve_route(self, method, path):
        direct = {
            ('POST', '/releases'): ('/releases', 'feed'),
            ('POST', '/advisories'): ('/advisories', 'feed'),
            ('POST', '/tokens'): ('/tokens', 'ops'),
            ('POST', '/plans'): ('/plans', 'ops'),
            ('POST', '/yanks'): ('yanks', 'feed'),
            ('POST', '/freezes'): ('freezes', 'read'),
            ('POST', '/acceptances'): ('acceptances', 'read'),
            ('GET', '/summary'): ('summary', 'ops'),
            ('GET', '/exposures'): ('exposures', 'read'),
        }
        if (method, path) in direct:
            return direct[(method, path)]
        if method == 'POST' and re.fullmatch('/advisories/[^/]+/(?:exploited|amendments|withdrawal)', path):
            return 'advisory_exploited', 'feed'
        if method == 'POST' and re.fullmatch('/deployments/[^/]+/scans', path):
            return 'deployment_scan', 'scanner'
        if method == 'POST' and re.fullmatch('/deployments/[^/]+/changes', path):
            return 'deployment_change', 'ops'
        if method == 'GET' and re.fullmatch('/advisories/[^/]+', path):
            return 'advisory_get', 'ops'
        if method == 'GET' and re.fullmatch('/deployments/[^/]+', path):
            return 'deployment_get', 'read'
        return None, None

    def check_path_id(self, route, path):
        if route in ('deployment_scan', 'deployment_change', 'deployment_get'):
            deployment_id = path.split('/')[2]
            if deployment_id not in STATE['deployments']:
                raise KeyError()
        if route in ('advisory_exploited', 'advisory_get'):
            advisory_id = path.split('/')[2]
            if advisory_id not in STATE['advisories']:
                raise KeyError()

    def known_path(self, path):
        fixed = path in ('/releases', '/advisories', '/tokens', '/plans', '/summary',
            '/exposures', '/yanks', '/freezes', '/dashboard', '/static/app.css',
            '/static/app.js', '/acceptances')
        advisory_path = re.fullmatch(
            '/advisories/[^/]+(?:/exploited|/amendments|/withdrawal)?', path)
        deployment_path = re.fullmatch('/deployments/[^/]+(?:/scans|/changes)?', path)
        return fixed or bool(advisory_path) or bool(deployment_path)

    def dispatch(self):
        try:
            self.handle_request()
        except PermissionError as error:
            self.fail(401, str(error))
        except Exception:
            self.fail(422, 'validation_failed')
    do_GET = dispatch
    do_POST = dispatch
    do_DELETE = dispatch
    do_PUT = dispatch
    do_PATCH = dispatch
    do_OPTIONS = dispatch

    def test_route(self, path):
        try:
            if path == '/_test/reset' and self.command == 'POST':
                body = self.body()
                validate_reset(body)
                STATE.clear()
                fresh = initial()
                for team in body['teams']:
                    fresh['teams'][team['team_id']] = team['token']
                    fresh['tokens'][team['token']] = ('team', team['team_id'])
                    fresh['used_tokens'].append(team['token'])
                for dep in body['deployments']:
                    fresh['deployments'][dep['deployment_id']] = {k: dep[k] for k in ('team_id',
                        'criticality', 'windows')}
                fresh['yanks'] = []
                fresh['freezes'] = {}
                fresh['feed'], fresh['scanner'], fresh['ops'] = (body['feed_token'],
                    body['scanner_token'], body['ops_token'])
                for role in ('feed', 'scanner', 'ops'):
                    fresh['tokens'][fresh[role]] = (role, None)
                    fresh['used_tokens'].append(fresh[role])
                STATE.update(fresh)
                save()
                self.send(204)
            elif path == '/_test/export' and self.command == 'GET':
                self.send(200, STATE)
            elif path == '/_test/import' and self.command == 'POST':
                data = normalize_export(self.body())
                validate_export(data)
                STATE.clear()
                STATE.update(data)
                refresh_exposures(STATE.get('highest', 0))
                save()
                self.send(204)
            else:
                self.fail(404, 'not_found')
        except Exception:
            self.fail(422, 'validation_failed')

    def _prepare_historical_read(self, path, query, current_highest):
        historical = query.get('as_of') if path in ('/exposures', '/summary') or \
            (path.startswith('/deployments/') and self.command == 'GET') else None
        if historical is None:
            if 'known' in query:
                self.fail(422, 'validation_failed')
                return False, None
            return True, None
        if len(historical) != 1 or not historical[0].isascii() or \
                not historical[0].isdecimal() or (len(historical[0]) > 1 and
                                                   historical[0].startswith('0')):
            self.fail(422, 'validation_failed')
            return False, None
        as_of = int(historical[0])
        if as_of > current_highest or as_of < STATE.get('as_of_floor', 0):
            self.fail(422, 'validation_failed')
            return False, None
        original_state = {
            'highest': STATE['highest'],
            'known_cutoff': STATE.get('known_cutoff'),
            'view_day': STATE.get('view_day'),
        }
        STATE['highest'] = as_of
        STATE['view_day'] = as_of
        known = query.get('known')
        if known is not None:
            valid = len(known) == 1 and known[0].isascii() and known[0].isdecimal()
            canonical = valid and not (len(known[0]) > 1 and known[0].startswith('0'))
            in_bounds = canonical and int(known[0]) >= as_of and int(known[0]) <= current_highest
            if not in_bounds:
                for field, value in original_state.items():
                    STATE[field] = value
                self.fail(422, 'validation_failed')
                return False, None
            known_day = int(known[0])
            future = [item['sequence'] for item in STATE.get('accepted_requests', [])
                      if item['day'] > known_day]
            STATE['known_cutoff'] = min(future) - 1 if future else STATE.get('sequence', 0)
        else:
            STATE['known_cutoff'] = None
        return True, original_state

    def _prepare_execution(self, path, query, caller):
        mutating = self.command == 'POST'
        body = self.body() if mutating else None
        key = self.headers.get('Idempotency-Key') if path not in ('/_test/reset',
            '_test/import') and mutating else None
        if mutating and (not isinstance(key, str) or not 1 <= len(key) <= 200):
            raise ValueError('key')
        if key is not None:
            slot = caller[0] + (':' + str(caller[1]) if caller[1] else '') + ':' + key
            prior = STATE['retries'].get(slot)
            if prior:
                if prior['path'] != path or not json_value_equal(prior['body'], body):
                    self.fail(409, 'idempotency_key_reuse')
                    return None
                self.send(prior['status'], prior['response'])
                return None
        allowed_late_scan = path.startswith('/deployments/') and path.endswith('/scans')
        body_day = body.get('day') if isinstance(body, dict) else None
        valid_body_day = integer(body_day, 0, 10 ** 18)
        stale_boundary = STATE['highest'] - 14 if allowed_late_scan else STATE['highest']
        too_stale = valid_body_day and body_day < stale_boundary
        if too_stale:
            status, response = (409, {'error': {'code': 'stale_time', 'message': 'stale time'}})
            if key is not None:
                STATE['retries'][slot] = {'path': path, 'body': body, 'status': status,
                    'response': response}
            save()
            self.send(status, response)
            return None
        current_highest = STATE['highest']
        advance_day = body.get('day') if isinstance(body, dict) else None
        previous_snapshot = None
        if integer(advance_day, 0, 10 ** 18) and advance_day > current_highest:
            history_fields = ('deployments', 'scans', 'advisories', 'exposures')
            previous_snapshot = {field: deepcopy(STATE[field]) for field in history_fields}
            previous_snapshot['highest'] = current_highest
        valid_history, original_state = self._prepare_historical_read(
            path, query, current_highest)
        if not valid_history:
            return None
        return body, key, slot if key is not None else None, original_state, \
            current_highest, previous_snapshot

    def execute(self, path, query, caller):
        prepared = self._prepare_execution(path, query, caller)
        if prepared is None:
            return
        body, key, slot, original_state, current_highest, previous_snapshot = prepared
        try:
            status, response = self.operation(path, query, caller, body)
        except KeyError:
            status, response = 404, {'error': {'code': 'not_found', 'message': 'not found'}}
        except ValueError:
            status, response = 422, {'error': {'code': 'validation_failed',
                                                'message': 'validation failed'}}
        finally:
            if original_state is not None:
                for field, value in original_state.items():
                    STATE[field] = value
        if status in (200, 201) and isinstance(body,
            dict) and ('day' in body) and integer(body['day'], 0, 10 ** 18):
            sequence = STATE.get('sequence', 0) + 1
            STATE['sequence'] = sequence
            STATE.setdefault('accepted_requests', []).append({
                'day': body['day'], 'sequence': sequence,
            })
            if previous_snapshot is not None:
                STATE.setdefault('history', []).append({
                    'day': current_highest,
                    'state': previous_snapshot,
                })
            STATE['highest'] = max(STATE['highest'], body['day'])
        if key is not None:
            STATE['retries'][slot] = {'path': path, 'body': body, 'status': status,
                'response': response}
        save()
        self.send(status, response)


class ExposureHTTPServer(ThreadingHTTPServer):
    # The service contract permits fifty requests in flight.
    request_queue_size = 64

def main():
    server = ExposureHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), Handler)
    server.daemon_threads = True
    server.serve_forever()


def normalize_export(source):
    if not isinstance(source, dict):
        return source
    data = deepcopy(source)
    data.setdefault('yanks', [])
    data.setdefault('freezes', {})
    data.setdefault('history', [])
    data.setdefault('acceptances', [])
    data.setdefault('scan_history', {})
    data.setdefault('advisory_history', {})
    data.setdefault('exposure_intervals', {})
    data.setdefault('advisory_exploits', {})
    data.setdefault('accepted_requests', [])
    data.setdefault('sequence', 0)
    data.setdefault('known_cutoff', None)
    # An imported quarter begins at the exporting service's accepted horizon.
    data['as_of_floor'] = data.get('highest', 0)
    releases = data.get('releases')
    if isinstance(releases, dict):
        data['releases'] = {
            (key if '|' in key.split('@', 1)[0] else 'plain|' + key):
                (value if isinstance(value, dict) else {'day': value, 'requires': []})
            for key, value in releases.items()
        }
    for advisory in data.get('advisories', {}).values():
        if isinstance(advisory, dict):
            advisory.setdefault('ecosystem', 'plain')
            advisory.setdefault('amended_day', None)
            advisory.setdefault('withdrawn_day', None)
    # Stage 3 exports contain only the latest snapshot, so seed equivalent initial events.
    for did, scan in data.get('scans', {}).items():
        if did not in data['scan_history'] and isinstance(scan, dict):
            packages = scan.get('packages', {})
            data['scan_history'][did] = [{
                'day': scan.get('day', 0), 'packages': packages, 'sequence': 0,
            }]
    for aid, advisory in data.get('advisories', {}).items():
        if aid not in data['advisory_history'] and isinstance(advisory, dict):
            data['advisory_history'][aid] = [{
                'kind': 'published', 'day': advisory.get('published_day', 0),
                'sequence': 0, 'ranges': advisory.get('ranges', []),
                'severity': advisory.get('severity', 0),
            }]
        exploited = advisory.get('exploited_day') if isinstance(advisory, dict) else None
        if exploited is not None:
            data['advisory_exploits'][aid] = {'day': exploited, 'sequence': 0}
    data['sequence'] = max(data.get('sequence', 0), data.get('highest', 0))
    if not data.get('accepted_requests') and data.get('highest', 0):
        data['accepted_requests'] = [{'day': data['highest'], 'sequence': data['sequence']}]
    for scan in data.get('scans', {}).values():
        if isinstance(scan, dict) and isinstance(scan.get('packages'), dict):
            scan['packages'] = {
                (key if '|' in key else 'plain|' + key): value
                for key, value in scan['packages'].items()
            }
    for exposure in data.get('exposures', {}).values():
        if isinstance(exposure, dict):
            exposure.setdefault('ecosystem', 'plain')
    for plan in data.get('plans', {}).values():
        if isinstance(plan, dict):
            for upgrade in plan.get('upgrades', []):
                if isinstance(upgrade, dict):
                    upgrade.setdefault('ecosystem', 'plain')
    return data
if __name__ == '__main__':
    main()

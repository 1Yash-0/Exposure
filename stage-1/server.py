from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import json, os, re
from domain import (
    IDENT,
    LOCK,
    NAME,
    STATE,
    VERSION,
    deployment_view,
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
        if path.startswith('/_test/'):
            with LOCK:
                self.test_route(path)
            return
        caller = self.auth(path)
        method_path = (self.command, path)
        route = None
        if method_path[0] == 'POST' and path in ('/releases', '/advisories', '/tokens', '/plans'):
            route = path
            role = {'/releases': 'feed', '/advisories': 'feed', '/tokens': 'ops',
                '/plans': 'ops'}[path]
        elif method_path[0] == 'POST' and re.fullmatch('/advisories/[^/]+/exploited', path):
            route = 'advisory_exploited'
            role = 'feed'
        elif method_path[0] == 'POST' and re.fullmatch('/deployments/[^/]+/scans', path):
            route = 'deployment_scan'
            role = 'scanner'
        elif method_path[0] == 'POST' and re.fullmatch('/deployments/[^/]+/changes', path):
            route = 'deployment_change'
            role = 'ops'
        elif self.command == 'GET' and path == '/summary':
            route = 'summary'
            role = 'ops'
        elif self.command == 'GET' and re.fullmatch('/advisories/[^/]+', path):
            route = 'advisory_get'
            role = 'ops'
        elif self.command == 'GET' and (path == '/exposures' or re.fullmatch('/deployments/[^/]+', path)):
            route = 'exposures' if path == '/exposures' else 'deployment_get'
            role = 'read'
        else:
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
        return path in ('/releases', '/advisories', '/tokens', '/plans', '/summary',
            '/exposures') or bool(re.fullmatch('/advisories/[^/]+(?:/exploited)?',
                path)) or bool(re.fullmatch('/deployments/[^/]+(?:/scans|/changes)?', path))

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
                data = self.body()
                validate_export(data)
                STATE.clear()
                STATE.update(data)
                save()
                self.send(204)
            else:
                self.fail(404, 'not_found')
        except Exception:
            self.fail(422, 'validation_failed')

    def execute(self, path, query, caller):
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
                    return
                self.send(prior['status'], prior['response'])
                return
        if isinstance(body, dict) and 'day' in body and integer(body['day'], 0,
            10 ** 18) and (body['day'] < STATE['highest']):
            status, response = (409, {'error': {'code': 'stale_time', 'message': 'stale time'}})
            if key is not None:
                STATE['retries'][slot] = {'path': path, 'body': body, 'status': status,
                    'response': response}
            save()
            self.send(status, response)
            return
        status, response = self.operation(path, query, caller, body)
        if status in (200, 201) and isinstance(body,
            dict) and ('day' in body) and integer(body['day'], 0, 10 ** 18):
            STATE['highest'] = max(STATE['highest'], body['day'])
        if key is not None:
            STATE['retries'][slot] = {'path': path, 'body': body, 'status': status,
                'response': response}
        save()
        self.send(status, response)

def main():
    server = ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), Handler)
    server.daemon_threads = True
    server.serve_forever()
if __name__ == '__main__':
    main()

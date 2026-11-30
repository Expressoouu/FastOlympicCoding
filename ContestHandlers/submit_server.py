import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

# Serves the pending submission to the cph-submit browser extension, which polls
# http://localhost:<port>/getSubmit with the header "cph-submit: true".
# Also receives problems POSTed by the Competitive Companion extension (same port, as in CPH).
_pending = None
_on_problem = None
_server = None


def store(payload):
	global _pending
	_pending = payload


class _Handler(BaseHTTPRequestHandler):
	def _host_ok(self):
		# DNS rebinding: a page on evil.com resolving to 127.0.0.1 sends Host: evil.com:<port>
		return self.headers.get('Host') in ('127.0.0.1:%d' % self.server.server_port, 'localhost:%d' % self.server.server_port)

	def do_GET(self):
		global _pending
		if not self._host_ok() or self.headers.get('cph-submit') != 'true':
			self.send_error(404)
			return
		data, _pending = _pending or {'empty': True}, None  # one-shot: never submit twice
		body = json.dumps(data).encode()
		self.send_response(200)
		self.send_header('Content-Type', 'application/json')
		self.send_header('Content-Length', str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def do_POST(self):
		# A web page can POST to localhost; browsers always send Origin on such requests, and
		# JSON content-type forces a CORS preflight we never answer. Only the extension passes both.
		origin = self.headers.get('Origin', '')
		if not self._host_ok() or not self.headers.get('Content-Type', '').startswith('application/json') or \
				(origin and not origin.startswith(('chrome-extension://', 'moz-extension://'))):
			self.send_error(403)
			return
		try:
			problem = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
			_on_problem(problem)
		except Exception as e:
			print('FastOlympicCoding: bad problem from Competitive Companion:', e)
			self.send_error(400)
			return
		self.send_response(200)
		self.send_header('Content-Length', '0')
		self.end_headers()

	def log_message(self, *args):
		pass


def start(port, on_problem):
	global _server, _on_problem
	_on_problem = on_problem
	if _server:
		return
	try:
		_server = HTTPServer(('127.0.0.1', port), _Handler)
	except OSError as e:  # e.g. VS Code + CPH already owns the port
		print('FastOlympicCoding: submit server failed on port', port, e)
		return
	Thread(target=_server.serve_forever, daemon=True).start()


def stop():
	global _server
	if _server:
		_server.shutdown()
		_server.server_close()
		_server = None

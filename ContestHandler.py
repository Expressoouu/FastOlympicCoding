import sublime, sublime_plugin
import os
import re
import subprocess
from os import path
from urllib.parse import urlparse
from .ContestHandlers import codeforces
from .ContestHandlers import submit_server
from .test_manager import TestManagerCommand
from sublime import Region
from .settings import get_tests_file_path, get_settings

handlers = [codeforces]

# Codeforces programTypeId by extension; override via the "cf_language_ids" setting.
# cph-submit translates these ids for CSES too; AlgoZenith (maang.in) has its own ids.
CF_LANGUAGE_IDS = {'.cpp': 89, '.py': 31, '.java': 87}
ALGOZENITH_LANGUAGE_IDS = {'.cpp': 54, '.py': 71, '.java': 62}


def write_template(file):
	"""Create a new source file, filled from the "template_file" setting when its extension matches."""
	tpl = path.expanduser(get_settings().get('template_file') or '')
	text = open(tpl).read() if path.isfile(tpl) and path.splitext(tpl)[1] == path.splitext(file)[1] else ''
	with open(file, 'w') as f:
		f.write(text)


def on_companion_problem(data):
	"""Competitive Companion posted a problem: create <dir>/<group>/<name>.<ext>, its tests and a url sidecar."""
	def clean(x):
		return re.sub(r'[^\w.-]+', '_', x).strip('_.') or 'problem'
	if not str(data.get('url', '')).startswith('https://'):
		raise ValueError('problem url must be https')
	settings = get_settings()
	base = path.expanduser(settings.get('companion_dir') or '~/contest_base/Companion')
	folder = path.join(base, clean(data.get('group', '')), '')
	os.makedirs(folder, exist_ok=True)
	file = path.join(folder, clean(data['name']) + (settings.get('companion_extension') or '.cpp'))
	if not path.exists(file):
		write_template(file)
	tests = [{'test': t['input'], 'correct_answers': [t['output']]} for t in data.get('tests', [])]
	with open(get_tests_file_path(file), 'w') as f:
		f.write(sublime.encode_value(tests, True))
	with open(file + ':url', 'w') as f:
		f.write(data['url'])
	sublime.set_timeout(lambda: sublime.active_window().open_file(file))


def plugin_loaded():
	# settings.py loads its settings ~200ms after startup; wait for them to read the port
	sublime.set_timeout(lambda: submit_server.start(
		(get_settings() and get_settings().get('cph_submit_port')) or 27121, on_companion_problem), 1000)


def plugin_unloaded():
	submit_server.stop()


class ContestHandlerCommand(sublime_plugin.TextCommand):
	def create_path(self, base, _path):
		for i in range(len(_path)):
			cur = path.join(base, path.join(*_path[:i + 1]))
			if not path.exists(cur):
				os.makedirs(cur)
		return path.join(base, path.join(*_path))

	def next_problem(self, pid):
		if len(pid) == 1: return chr(ord(pid[0]) + 1)
		return pid[0] + chr(ord(pid[1]) + 1)

	def init_problems(self, handler, contest_id, base, pid='A'):
		inputs, outputs = handler.try_load_tests(contest_id, pid)
		if inputs:
			file_name = path.join(base, pid + '.cpp')
			if not path.exists(file_name):
				write_template(file_name)
			tests = [] 
			for i in range(len(inputs)):
				tests.append({
					'test': inputs[i],
					'correct_answers': [outputs[i]]
				})

			with open(get_tests_file_path(file_name), 'w') as f:
				f.write(sublime.encode_value(tests, True))

			def go(self=self, handler=handler, contest_id=contest_id, base=base, pid=self.next_problem(pid)):
				self.init_problems(handler, contest_id, base, pid=pid)

			sublime.set_timeout_async(go)
		else:
			if len(pid) == 1:
				self.init_problems(handler, contest_id, base, pid + '1')
			elif pid[1] == '1':
				sublime.status_message('tests loaded')
				return
			else:
				self.init_problems(handler, contest_id, base, chr(ord(pid[0]) + 1))

	def init_contest(self, handler, contest_id):
		base = self.create_path(path.expanduser(get_settings().get('contests_base') or '~/contest_base'), [handler.get_basename(), handler.get_contest_info(contest_id)['title']])
		sublime.run_command('new_window')
		sublime.active_window().set_project_data({'folders': [{'path': base}]})
		fsettings = path.join(base, '_contest.sublime-settings')
		if not path.exists(fsettings):
			settings = {
				'contestID': contest_id
			}
			open(fsettings, 'w').write(sublime.encode_value(settings, True))

		self.init_problems(handler, contest_id, base)

	def try_init_contest(self, url, on_init):
		for handler in handlers:
			if handler.is_valid_url(url):
				self.init_contest(handler, handler.extract_contest_id(url))
				return

	def run(self, edit, action=None):
		if action == 'setup_contest':
			def on_done(url, self=self):
				self.try_init_contest(url, None)

			def on_change(url):
				pass

			def on_cancel():
				pass

			self.view.window().show_input_panel(
				'URL',
				'https://codeforces.com/contest/1056/problem/C',
				on_done,
				on_change,
				on_cancel
			)
		elif action == 'submit':
			file = self.view.file_name()
			if not file:
				return sublime.status_message('Submit: save the file first')
			contest_file = path.join(path.dirname(file), '_contest.sublime-settings')
			pid = path.splitext(path.basename(file))[0]
			if path.exists(file + ':url'):  # standalone problem saved from Competitive Companion
				url = open(file + ':url').read().strip()
			elif path.exists(contest_file):  # created by Setup Contest
				url = 'https://codeforces.com/contest/{}/problem/{}'.format(sublime.decode_value(open(contest_file).read())['contestID'], pid)
			else:
				return sublime.status_message('Submit: no problem url (use Competitive Companion or Setup Contest)')
			self.view.run_command('save')
			host = urlparse(url).hostname or ''
			if host.endswith('kattis.com'):  # not handled by cph-submit: use Kattis' own submit.py (~/.kattisrc)
				cmd = ['python3', path.expanduser('~/.kattis/submit.py'), '-p', urlparse(url).path.rstrip('/').split('/')[-1], '-f', file]
				def run_kattis():
					r = subprocess.run(cmd, capture_output=True, text=True)
					sublime.status_message('Kattis: ' + (r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else 'done')
				sublime.set_timeout_async(run_kattis)
				return sublime.status_message('Kattis: submitting...')
			ids = ALGOZENITH_LANGUAGE_IDS if host.endswith('maang.in') else {**CF_LANGUAGE_IDS, **(get_settings().get('cf_language_ids') or {})}
			lang_id = ids.get(path.splitext(file)[1])
			if lang_id is None:
				return sublime.status_message('Submit: no language id for ' + path.splitext(file)[1])
			submit_server.store({
				'empty': False,
				'url': url,
				'problemName': pid,
				'sourceCode': self.view.substr(Region(0, self.view.size())),
				'languageId': lang_id
			})
			sublime.status_message('Submit: waiting for the cph-submit browser extension...')

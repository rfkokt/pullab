import contextlib
import datetime
import http.server
import io
import json
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest.mock import patch

from pullab import cli


def commit(sha, name, email, when, title, parents=1, body=''):
    return {'id': sha * 10, 'author_name': name, 'author_email': email, 'authored_date': when, 'title': title,
            'message': title + ('\n\n' + body if body else ''), 'parent_ids': ['x'] * parents}


ME = ('Rifki Okta', 'rifki@corp.id')
PAGES = {
    1: [[commit('a1', *ME, '2026-11-03T09:00:00.000+07:00', 'feat: login', body='detail <x> & y'),
         commit('b2', *ME, '2026-11-03T09:00:00.000+07:00', 'feat: login'),  # rebased copy
         commit('c3', *ME, '2026-11-04T09:00:00.000+07:00', 'Merge branch dev', parents=2)],
        [commit('d4', 'rfkokt', 'old@gmail.com', '2026-11-02T09:00:00Z', 'fix: token'),
         commit('e5', 'Purwa', 'purwa@corp.id', '2026-11-05T09:00:00Z', 'chore: cve')]],
    2: None,  # empty repo
    3: 'boom',
}


class Handler(http.server.BaseHTTPRequestHandler):
    queries = []

    def log_message(self, *args):
        pass

    def reply(self, data, code=200, next_page=''):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header('X-Next-Page', next_page)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if self.headers['PRIVATE-TOKEN'] != 'tok':
            return self.reply({}, 401)
        if url.path.endswith('/user'):
            return self.reply({'id': 7, 'name': 'Rifki Okta', 'username': 'rfkokt', 'email': 'rifki@corp.id'})
        if url.path.endswith('/groups/bpjs/projects'):
            return self.reply([{'id': i, 'path_with_namespace': f'bpjs/fe{i}', 'web_url': f'http://x/bpjs/fe{i}'}
                               for i in self.server.ids])
        repo = PAGES[int(url.path.split('/projects/')[1].split('/')[0])]
        self.queries.append(query)
        if repo is None:
            return self.reply({}, 404)
        if repo == 'boom':
            return self.reply({}, 500)
        page = int(query['page'])
        return self.reply(repo[page - 1], next_page=str(page + 1) if page < len(repo) else '')


class CommitTests(unittest.TestCase):
    def run_cli(self, *extra, ids=(1, 2)):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.ids = ids
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Handler.queries = []
        url = f'http://127.0.0.1:{server.server_port}/bpjs'
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, patch('pullab.cli.sys.stdin.isatty', return_value=True), \
                patch('pullab.cli.token_store.load', return_value='tok'), patch('pullab.cli.saved_urls', return_value=[url]), \
                patch('builtins.input', return_value='1'), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            path = Path(tmp) / 'c.xlsx'
            code = cli.main(['--commits', '-u', url, '--since', '2026-11-01', '--until', '2026-12-15', '-o', str(path), *extra])
            sheet = zipfile.ZipFile(path).read('xl/worksheets/sheet1.xml').decode() if path.exists() else ''
        return code, out.getvalue(), err.getvalue(), sheet

    def test_own_commits(self):
        code, out, err, sheet = self.run_cli()
        self.assertEqual(code, 0)
        # Second page is read, the rebased copy and the merge are dropped, oldest first.
        self.assertEqual(len(out.splitlines()), 2)
        self.assertLess(out.index('fix: token'), out.index('feat: login'))
        self.assertNotIn('Merge', out)
        self.assertNotIn('cve', out)
        self.assertIn('Purwa <purwa@corp.id>', err)
        self.assertIn('detail &lt;x&gt; &amp; y', sheet)
        query = Handler.queries[0]
        self.assertEqual(query['all'], 'true')
        start = datetime.datetime.fromisoformat(query['since'])
        self.assertEqual((start.date(), start.utcoffset() is None), (datetime.date(2026, 11, 1), False))

    def test_author_merges_and_failure(self):
        _, out, _, _ = self.run_cli('--author', 'PURWA')
        self.assertEqual(len(out.splitlines()), 1)
        _, out, _, _ = self.run_cli('--merges')
        self.assertIn('Merge branch dev', out)
        code, out, err, _ = self.run_cli(ids=(1, 3))
        self.assertEqual(code, 1)
        self.assertIn('Gagal dibaca: bpjs/fe3', err)
        self.assertIn('feat: login', out)

    def test_bad_arguments(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(['--commits', '--since', '01-11-2026']), 1)
            self.assertEqual(cli.main(['--author', 'x']), 1)


if __name__ == '__main__':
    unittest.main()

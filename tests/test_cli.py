import unittest
from pullab.cli import extract_versions

BASE = 'https://gitlab.example.com'
HOST = 'gitlab.example.com'

class VersionTests(unittest.TestCase):
    def test_extract(self):
        self.assertEqual(extract_versions('Merge for alpha.0.2.230\nalpha.0.2.230 → alpha.0.2.231'), ['alpha.0.2.230', 'alpha.0.2.231'])
        self.assertEqual(extract_versions('No version here'), [])
        self.assertEqual(extract_versions('“alpha.0.2.230”'), ['alpha.0.2.230'])

    def test_custom_format(self):
        from pullab.cli import build_pattern
        p = build_pattern('alpha.0.2.230')
        self.assertEqual(extract_versions('for alpha.1.2.3 and alpha.1.2.3.4 and alpha.9.9.9.', p), ['alpha.1.2.3', 'alpha.9.9.9'])
        p = build_pattern('v1.0.0, release-2024')
        self.assertEqual(extract_versions('Release v2.10.3 (release-2025)', p), ['v2.10.3', 'release-2025'])
        self.assertEqual(extract_versions('tag rc-42', build_pattern(r're:rc-\d+')), ['rc-42'])
        self.assertEqual(extract_versions('alpha.0.2.230', build_pattern('')), ['alpha.0.2.230'])


class ExcelTests(unittest.TestCase):
    def test_xlsx(self):
        import os
        import tempfile
        import zipfile
        import xml.dom.minidom
        from pullab.cli import write_xlsx
        rows = [{'repo': 'g/r', 'url': 'https://gitlab.example.com/g/r', 'tag': 'alpha.0.2.230', 'sha': 'abc',
                 'tag_url': 'https://gitlab.example.com/g/r/-/tags/x', 'commit_url': 'https://gitlab.example.com/g/r/-/commit/abc',
                 'message': 'Merge <rdev> & "dev"\x01\nbody', 'versions': ['alpha.0.2.230']},
                {'repo': 'g/empty', 'url': 'https://gitlab.example.com/g/empty', 'tag': None}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'out.xlsx')
            write_xlsx(rows, path)
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    xml.dom.minidom.parseString(archive.read(name))
                sheet = archive.read('xl/worksheets/sheet1.xml').decode()
        self.assertIn('Versi dari pesan', sheet)
        self.assertIn('HYPERLINK', sheet)
        self.assertIn('Merge &lt;rdev&gt; &amp;', sheet)


class CliTests(unittest.TestCase):
    def test_table(self):
        import contextlib
        import io
        from pullab.cli import print_table, safe_text
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            print_table([{'repo': 'group/repo', 'url': 'https://gitlab.example.com/group/repo', 'tag': None}])
        self.assertIn('VERSI DARI PESAN', output.getvalue())
        self.assertIn('group/repo', output.getvalue())
        self.assertNotIn('\x1b', safe_text('bad\x1b[31m'))

    def test_api(self):
        from unittest.mock import patch
        from pullab.cli import load_repos
        import json
        import io
        class Response(io.BytesIO):
            headers = {}
        project = {'id': 1, 'path_with_namespace': 'g/r', 'web_url': 'https://gitlab.example.com/g/r'}
        tag = {'name': 'alpha.0.2.230', 'commit': {'id': 'abcdef1234', 'message': 'Release alpha.0.2.230'}}
        import urllib.error
        not_found = urllib.error.HTTPError('u', 404, 'Not Found', {}, None)
        with patch('pullab.cli.urllib.request.urlopen', side_effect=[Response(json.dumps([project]).encode()), Response(json.dumps([tag]).encode()), not_found]) as request:
            rows = load_repos(BASE, 'test-token')
        self.assertEqual(rows[0]['versions'], ['alpha.0.2.230'])
        self.assertEqual(rows[0]['sha'], 'abcdef1234')
        self.assertNotIn('react', rows[0])
        self.assertEqual(request.call_args_list[0].args[0].get_header('Private-token'), 'test-token')
        self.assertTrue(request.call_args_list[0].args[0].full_url.startswith(BASE + '/api/v4/projects?simple=true&membership=true'))
        self.assertIn('/repository/files/package.json/raw?ref=abcdef1234', request.call_args_list[2].args[0].full_url)

        package = {'dependencies': {'next': '^14.1.0', 'react': '^18.2.0'}}
        lock = {'packages': {'node_modules/next': {'version': '14.1.4'}}}
        with patch('pullab.cli.urllib.request.urlopen', side_effect=[Response(json.dumps([project]).encode()), Response(json.dumps([tag]).encode()),
                                                              Response(json.dumps(package).encode()), Response(json.dumps(lock).encode())]):
            rows = load_repos(BASE, 'test-token')
        self.assertEqual((rows[0]['next'], rows[0]['react']), ('14.1.4', '^18.2.0'))

    def test_branch(self):
        from unittest.mock import patch
        from pullab.cli import load_repos, table_cells
        import io
        import json
        import urllib.error
        class Response(io.BytesIO):
            headers = {}
        def missing():
            return urllib.error.HTTPError('u', 404, 'Not Found', {}, None)
        project = {'id': 1, 'path_with_namespace': 'g/r', 'web_url': 'https://gitlab.example.com/g/r'}
        tag = {'name': 'alpha.0.0.1', 'commit': {'id': 'tagsha', 'message': 'old'}}
        branch = {'name': 'prod', 'commit': {'id': 'prodsha123', 'message': 'Deploy alpha.0.2.231'}}
        # "production" is missing, so "prod" is used; then package.json is missing.
        with patch('pullab.cli.urllib.request.urlopen', side_effect=[Response(json.dumps([project]).encode()), Response(json.dumps([tag]).encode()),
                                                              missing(), Response(json.dumps(branch).encode()), missing()]) as request:
            rows = load_repos(BASE, 't', branches=['production', 'prod'])
        row = rows[0]
        self.assertEqual((row['tag'], row['branch'], row['sha'], row['versions']), ('alpha.0.0.1', 'prod', 'prodsha123', ['alpha.0.2.231']))
        self.assertIn('/repository/branches/production', request.call_args_list[2].args[0].full_url)
        self.assertIn('ref=prodsha123', request.call_args_list[4].args[0].full_url)

        with patch('pullab.cli.urllib.request.urlopen', side_effect=[Response(json.dumps([project]).encode()), Response(b'[]'), missing()]):
            row = load_repos(BASE, 't', branches=['production'])[0]
        self.assertNotIn('error', row)
        self.assertIn('Branch tidak ada: production', table_cells(row))

    def test_parse_url(self):
        from pullab.cli import parse_gitlab_url
        self.assertEqual(parse_gitlab_url('gitlab.com'), ('https://gitlab.com', ''))
        self.assertEqual(parse_gitlab_url(' https://gitlab.com/ '), ('https://gitlab.com', ''))
        self.assertEqual(parse_gitlab_url('http://10.0.0.5:8080/grp/sub/'), ('http://10.0.0.5:8080', 'grp/sub'))
        self.assertEqual(parse_gitlab_url('https://gitlab.com/grp/repo/-/tree/main'), ('https://gitlab.com', 'grp/repo'))
        self.assertEqual(parse_gitlab_url('https://gitlab.com/grp/repo.git'), ('https://gitlab.com', 'grp/repo'))
        self.assertEqual(parse_gitlab_url('https://gitlab.com/api/v4'), ('https://gitlab.com', ''))
        for bad in ('', 'ftp://x', 'https://'):
            with self.assertRaises(ValueError):
                parse_gitlab_url(bad)

    def test_scope(self):
        from unittest.mock import patch
        from pullab.cli import load_repos
        import io
        import json
        import urllib.error
        class Response(io.BytesIO):
            headers = {}
        def missing():
            return urllib.error.HTTPError('u', 404, 'Not Found', {}, None)
        project = {'id': 7, 'path_with_namespace': 'grp/repo', 'web_url': BASE + '/grp/repo'}
        # Group URL lists the group's projects including subgroups.
        with patch('pullab.cli.urllib.request.urlopen', side_effect=[Response(json.dumps([project]).encode()), Response(b'[]'), missing()]) as request:
            rows = load_repos(BASE, 't', scope='grp/sub')
        self.assertEqual(rows[0]['repo'], 'grp/repo')
        self.assertIn('/api/v4/groups/grp%2Fsub/projects?simple=true&include_subgroups=true', request.call_args_list[0].args[0].full_url)
        # Not a group, so it is read as a single project.
        with patch('pullab.cli.urllib.request.urlopen', side_effect=[missing(), Response(json.dumps(project).encode()), Response(b'[]'), missing()]) as request:
            rows = load_repos(BASE, 't', scope='grp/repo')
        self.assertEqual(len(rows), 1)
        self.assertTrue(request.call_args_list[1].args[0].full_url.endswith('/api/v4/projects/grp%2Frepo'))
        with patch('pullab.cli.urllib.request.urlopen', side_effect=[missing(), missing()]):
            with self.assertRaises(LookupError):
                load_repos(BASE, 't', scope='nope')

    def test_js_versions(self):
        from pullab.cli import js_versions
        self.assertEqual(js_versions({'devDependencies': {'react': '17.0.2'}}), {'react': '17.0.2'})
        self.assertEqual(js_versions({'dependencies': {'vue': '3'}}), {})
        self.assertEqual(js_versions({'dependencies': {'react': '^18'}}, {'dependencies': {'react': {'version': '18.3.1'}}}), {'react': '18.3.1'})

class TokenTests(unittest.TestCase):
    def test_plain_file_fallback(self):
        import os
        import stat
        import tempfile
        from unittest.mock import patch
        from pullab import token_store
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_CONFIG_HOME': tmp, 'APPDATA': tmp}), \
                patch('pullab.token_store.secure_backend', return_value=None):
            self.assertIsNone(token_store.save(HOST, 'abc'))
            self.assertEqual(token_store.save(HOST, 'abc', allow_plain_file=True), str(token_store._plain_file(HOST)))
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE(os.stat(token_store._plain_file(HOST)).st_mode), 0o600)
            self.assertEqual(token_store.load(HOST), 'abc')
            # Tokens are per host.
            self.assertIsNone(token_store.load('other.example.com'))
            token_store.delete(HOST)
            self.assertIsNone(token_store.load(HOST))
            token_store.save_config(gitlab_url=BASE + '/grp')
            self.assertEqual(token_store.load_config(), {'gitlab_url': BASE + '/grp'})

    def test_expired_saved_token(self):
        import urllib.error
        from unittest.mock import patch
        from pullab import cli
        unauthorized = urllib.error.HTTPError('u', 401, 'Unauthorized', {}, None)
        patch('pullab.cli.token_store.secure_backend', return_value='test').start()
        patch('pullab.cli.token_store.save_config').start()
        patch('pullab.cli.token_store.load_config', return_value={}).start()
        self.addCleanup(patch.stopall)
        with patch('pullab.cli.token_store.load', return_value='old'), patch('pullab.cli.token_store.delete') as delete, \
                patch('pullab.cli.token_store.save', return_value='test'), patch('pullab.cli.sys.stdin.isatty', return_value=True), \
                patch('pullab.cli.getpass.getpass', return_value='new'), patch('builtins.input', side_effect=['', 'y', 'n']), \
                patch('pullab.cli.load_repos', side_effect=[unauthorized, []]) as load, patch('pullab.cli.print_table'):
            self.assertEqual(cli.main(['-u', BASE, '-f', '', '-b', '', '-o', '']), 0)
        delete.assert_called_once_with(HOST)
        self.assertEqual([c.args[1] for c in load.call_args_list], ['old', 'new'])

    def test_token_menu(self):
        from unittest.mock import patch
        from pullab import cli
        common = dict(load=patch('pullab.cli.token_store.load', return_value='old'), tty=patch('pullab.cli.sys.stdin.isatty', return_value=True))
        # Pretend a secure store exists so the test does not depend on this machine.
        patch('pullab.cli.token_store.secure_backend', return_value='test').start()
        patch('pullab.cli.token_store.save_config').start()
        # Last-used URL is offered as the default, so Enter accepts it.
        patch('pullab.cli.token_store.load_config', return_value={'gitlab_url': BASE}).start()
        self.addCleanup(patch.stopall)
        # 3 = logout: token deleted, nothing fetched.
        with common['load'], common['tty'], patch('pullab.cli.token_store.delete') as delete, patch('pullab.cli.load_repos') as load, \
                patch('builtins.input', side_effect=['', 'x', '3']):
            self.assertEqual(cli.main([]), 0)
        delete.assert_called_once_with(HOST)
        load.assert_not_called()
        # 2 = new token: typed token is used and offered for saving.
        with common['load'], common['tty'], patch('pullab.cli.getpass.getpass', return_value='new'), \
                patch('pullab.cli.load_repos', return_value=[]) as load, patch('pullab.cli.print_table'), \
                patch('pullab.cli.token_store.save', return_value='test') as save, patch('builtins.input', side_effect=['2', 'y']):
            self.assertEqual(cli.main(['-u', BASE, '-f', '', '-b', '', '-o', '']), 0)
        self.assertEqual(load.call_args.args[:2], (BASE, 'new'))
        save.assert_called_once_with(HOST, 'new', False)

    def test_url_menu(self):
        import contextlib
        import io
        from unittest.mock import patch
        from pullab import cli
        patch('pullab.cli.sys.stdin.isatty', return_value=True).start()
        patch('pullab.cli.token_store.secure_backend', return_value='test').start()
        patch('pullab.cli.token_store.load', return_value='tok').start()
        patch('pullab.cli.print_table').start()
        self.addCleanup(patch.stopall)
        two = {'gitlab_urls': [BASE + '/grp', BASE + '/other']}
        # k = exit without fetching.
        with patch('pullab.cli.token_store.load_config', return_value=two), \
                patch('pullab.cli.token_store.save_config') as save, patch('pullab.cli.load_repos') as load, \
                patch('builtins.input', side_effect=['k']):
            self.assertEqual(cli.main([]), 0)
        save.assert_not_called()
        load.assert_not_called()
        # h = remove the first URL, then 1 picks the one left.
        with patch('pullab.cli.token_store.load_config', return_value=two), \
                patch('pullab.cli.token_store.save_config') as save, patch('pullab.cli.load_repos', return_value=[]) as load, \
                patch('builtins.input', side_effect=['h', '1', '1', '1']):
            self.assertEqual(cli.main(['-f', '', '-b', '', '-o', '']), 0)
        save.assert_called_once_with(gitlab_urls=[BASE + '/other'], gitlab_url=None)
        self.assertEqual(load.call_args.args[4], 'other')
        # t = add a URL: saved right away and used.
        config = dict(two)
        with patch('pullab.cli.token_store.load_config', side_effect=lambda: dict(config)), \
                patch('pullab.cli.token_store.save_config', side_effect=config.update) as save, \
                patch('pullab.cli.load_repos', return_value=[]) as load, \
                patch('builtins.input', side_effect=['t', 'gitlab.example.com/new', '1']):
            self.assertEqual(cli.main(['-f', '', '-b', '', '-o', '']), 0)
        save.assert_called_once_with(gitlab_urls=[BASE + '/grp', BASE + '/other', BASE + '/new'], gitlab_url=None)
        self.assertEqual(load.call_args.args[4], 'new')
        # 1 = saved URL from the old single-URL config (group scope kept); not offered for saving again.
        with patch('pullab.cli.token_store.load_config', return_value={'gitlab_url': BASE + '/grp'}), \
                patch('pullab.cli.token_store.save_config') as save, patch('pullab.cli.load_repos', return_value=[]) as load, \
                patch('builtins.input', side_effect=['1', '1']):
            self.assertEqual(cli.main(['-f', '', '-b', '', '-o', '']), 0)
        self.assertEqual((load.call_args.args[0], load.call_args.args[4]), (BASE, 'grp'))
        save.assert_not_called()
        # --forget-url -u removes only that URL.
        with patch('pullab.cli.token_store.load_config', return_value=two), \
                patch('pullab.cli.token_store.save_config') as save:
            self.assertEqual(cli.main(['--forget-url', '-u', BASE + '/other']), 0)
        save.assert_called_once_with(gitlab_urls=[BASE + '/grp'], gitlab_url=None)
        # No saved URL: guide is shown, typed URL is offered for saving.
        err = io.StringIO()
        with patch('pullab.cli.token_store.load_config', return_value={}), \
                patch('pullab.cli.token_store.save_config') as save, patch('pullab.cli.load_repos', return_value=[]), \
                patch('builtins.input', side_effect=['', 'gitlab.example.com/grp/repo/-/tree/main', '1', 'y']), \
                contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(['-f', '', '-b', '', '-o', '']), 0)
        self.assertIn('Belum ada URL GitLab tersimpan', err.getvalue())
        self.assertIn('URL kosong. Coba lagi.', err.getvalue())
        save.assert_called_once_with(gitlab_urls=[BASE + '/grp/repo'], gitlab_url=None)


if __name__ == '__main__':
    unittest.main()

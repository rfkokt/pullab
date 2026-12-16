"""pullab: GitLab repo monitor. Python 3.9+, standard library only."""
import argparse
import concurrent.futures
import datetime
import getpass
import json
import re
import shutil
import ssl
import subprocess
import sys
import textwrap
import urllib.error
import urllib.request
import urllib.parse
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import __version__, commits, token_store

def parse_gitlab_url(text):
    """Split user input into (base URL, group/project path).

    Accepts `gitlab.example.com`, `https://gitlab.example.com/group/sub`,
    or a pasted project page such as `.../group/repo/-/tree/main`.
    """
    text = text.strip()
    if not text:
        raise ValueError('URL kosong')
    if '://' not in text:
        text = 'https://' + text
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('URL tidak valid')
    path = parsed.path.split('/-/')[0].strip('/')
    if path.startswith('api/v4'):
        path = ''
    if path.endswith('.git'):
        path = path[:-4]
    return f'{parsed.scheme}://{parsed.netloc}', path


DEFAULT_PATTERN = re.compile(r'\balpha\.\d+(?:\.\d+)+\b')


def build_pattern(spec):
    """Turn user input into a regex.

    `re:<regex>` is used as-is. Otherwise each comma-separated item is an
    example such as `alpha.0.2.230` or `v1.2.3`: digit runs match any number,
    everything else matches literally.
    """
    spec = spec.strip()
    if not spec:
        return DEFAULT_PATTERN
    if spec.startswith('re:'):
        return re.compile(spec[3:])
    parts = []
    for example in filter(None, (e.strip() for e in spec.split(','))):
        body = ''.join(r'\d+' if t.isdigit() else re.escape(t) for t in re.findall(r'\d+|\D', example))
        parts.append(body)
    if not parts:
        return DEFAULT_PATTERN
    return re.compile(r'(?<![\w.])(?:' + '|'.join(parts) + r')(?!\.?\d)(?!\w)')


def extract_versions(message, pattern=DEFAULT_PATTERN):
    return list(dict.fromkeys(m.group(0) for m in pattern.finditer(message)))


JS_PACKAGES = {'react': 'react', 'next': 'next'}


def js_versions(package, lock=None):
    """React/Next versions: exact from package-lock.json when present, else the package.json range."""
    deps = {}
    for key in ('devDependencies', 'peerDependencies', 'dependencies'):
        deps.update(package.get(key) or {})
    result = {}
    for field, name in JS_PACKAGES.items():
        if name not in deps:
            continue
        locked = ((lock or {}).get('packages') or {}).get('node_modules/' + name) or ((lock or {}).get('dependencies') or {}).get(name) or {}
        result[field] = locked.get('version') or str(deps[name])
    return result


# System CA bundles; the standalone binary's bundled OpenSSL looks in build-machine paths.
CA_FILES = ('/etc/ssl/cert.pem', '/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt',
            '/etc/ssl/ca-bundle.pem', '/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem')


def ssl_context():
    context = ssl.create_default_context()
    if getattr(sys, 'frozen', False) and sys.platform != 'win32':
        for path in CA_FILES:
            if Path(path).is_file():
                context.load_verify_locations(path)
                break
    return context


def gitlab_client(base_url, token):
    """Returns (api, paged): one GET, and a GET that follows every page."""
    context = ssl_context()

    def api(path):
        request = urllib.request.Request(base_url + '/api/v4/' + path, headers={'PRIVATE-TOKEN': token})
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            return json.load(response), response.headers

    def paged(path):
        items, page = [], '1'
        while page:
            data, headers = api(f'{path}&per_page=100&page={page}')
            items.extend(data)
            page = headers.get('X-Next-Page')
        return items

    return api, paged


def find_projects(api, paged, scope=''):
    """Repos you are a member of, or only those in group/project `scope`, sorted by path."""
    if not scope:
        # membership=true: on gitlab.com the plain list is every public project.
        projects = paged('projects?simple=true&membership=true')
    else:
        encoded = urllib.parse.quote(scope, safe='')
        try:
            projects = paged(f'groups/{encoded}/projects?simple=true&include_subgroups=true')
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            try:
                projects = [api(f'projects/{encoded}')[0]]
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                raise LookupError(scope) from None
    return sorted(projects, key=lambda p: p['path_with_namespace'].lower())


def load_repos(base_url, token, pattern=DEFAULT_PATTERN, branches=(), scope=''):
    """One row per repo in `scope`.

    With `branches`, read the HEAD of the first matching branch; otherwise the latest tag's commit.
    """
    api, paged = gitlab_client(base_url, token)
    projects = find_projects(api, paged, scope)

    def raw_json(project, path, ref):
        try:
            data, _ = api(f"projects/{project['id']}/repository/files/{urllib.parse.quote(path, safe='')}/raw?ref={urllib.parse.quote(ref, safe='')}")
            return data if isinstance(data, dict) else None
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise

    def read_js(project, row):
        ref = row.get('sha') or project.get('default_branch')
        if not ref:
            return
        try:
            package = raw_json(project, 'package.json', ref)
            if package is None:
                return
            found = js_versions(package)
            if found:
                row.update(js_versions(package, raw_json(project, 'package-lock.json', ref)))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            row['react'] = row['next'] = '?'

    def use_commit(row, commit):
        message = commit.get('message') or commit.get('title', '')
        row.update(sha=commit['id'], commit_url=row['url'] + '/-/commit/' + commit['id'], message=message,
                   versions=extract_versions(message, pattern), date=commit.get('committed_date'))

    def find_branch(project):
        # First branch from the user's list that exists in this repo.
        for name in branches:
            try:
                branch, _ = api(f"projects/{project['id']}/repository/branches/{urllib.parse.quote(name, safe='')}")
                return branch
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
        return None

    def read(project):
        row = {'repo': project['path_with_namespace'], 'url': project['web_url']}
        try:
            tags, _ = api(f"projects/{project['id']}/repository/tags?per_page=1&order_by=updated&sort=desc")
            row['tag'] = tags[0]['name'] if tags else None
            if tags:
                row['tag_url'] = row['url'] + '/-/tags/' + urllib.parse.quote(tags[0]['name'], safe='')
            if branches:
                branch = find_branch(project)
                if branch is None:
                    row['note'] = 'Branch tidak ada: ' + ', '.join(branches)
                    return row
                row['branch'] = branch['name']
                use_commit(row, branch['commit'])
            elif tags:
                use_commit(row, tags[0]['commit'])
            read_js(project, row)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            row['error'] = 'Gagal membaca tag/branch repo. Periksa akses/jaringan.'
        return row

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(read, projects))


def safe_text(value):
    # Strip terminal control characters from remote repository data.
    return ''.join(c if c.isprintable() else ' ' for c in str(value))


def table_cells(row):
    message = row.get('error') or row.get('note') or (row.get('message') or '-').strip().splitlines()[0]
    return [safe_text(v) for v in (
        row['repo'], row.get('tag') or '-', row.get('branch') or '-', row.get('sha', '-')[:8],
        ', '.join(row.get('versions', [])) or '-', row.get('react') or '-', row.get('next') or '-', message,
    )]


def print_tsv(rows):
    columns = ['REPO', 'TAG', 'BRANCH', 'COMMIT', 'VERSI DARI PESAN', 'REACT', 'NEXT.JS', 'PESAN COMMIT', 'URL REPO', 'URL TAG', 'URL COMMIT']
    print('\t'.join(columns))
    for row in rows:
        print('\t'.join(table_cells(row)[:-1] + [safe_text(v) for v in (
            row.get('error') or row.get('note') or row.get('message') or '-',
            row['url'], row.get('tag_url', '-'), row.get('commit_url', '-'),
        )]))


def print_table(rows, width=None):
    width = width or shutil.get_terminal_size((120, 24)).columns
    headers = ['NO', 'REPO', 'TAG', 'BRANCH', 'COMMIT', 'VERSI DARI PESAN', 'REACT', 'NEXT.JS', 'PESAN COMMIT']
    data = [[str(i)] + table_cells(row) for i, row in enumerate(rows, 1)]
    natural = [max([len(h)] + [len(r[i]) for r in data]) for i, h in enumerate(headers)]
    # Fixed columns keep their natural width; repo and message share the rest.
    sizes = natural[:]
    last = len(headers) - 1
    room = width - (3 * len(headers) + 1) - sum(natural) + natural[1] + natural[last]
    sizes[1] = max(12, min(natural[1], room * 2 // 5))
    sizes[last] = max(20, min(natural[last], room - sizes[1]))
    if sizes[1] + sizes[last] < room:
        sizes[1] = min(natural[1], room - sizes[last])

    def line(left, mid, right):
        return left + mid.join('─' * (s + 2) for s in sizes) + right

    def emit(cells):
        wrapped = [textwrap.wrap(c, s, break_long_words=True, break_on_hyphens=False) or [''] for c, s in zip(cells, sizes)]
        # Repo paths have no spaces: break them at '/' instead of mid-name.
        wrapped[1] = [w.replace('/ ', '/') for w in textwrap.wrap(cells[1].replace('/', '/ '), sizes[1] + 1, break_long_words=True)] or ['']
        for n in range(max(map(len, wrapped))):
            print('│' + '│'.join(' ' + (w[n] if n < len(w) else '').ljust(s) + ' ' for w, s in zip(wrapped, sizes)) + '│')

    print(line('┌', '┬', '┐'))
    emit(headers)
    print(line('├', '┼', '┤'))
    for i, cells in enumerate(data):
        if i:
            print(line('├', '┼', '┤'))
        emit(cells)
    print(line('└', '┴', '┘'))

    print('\nURL')
    for i, row in enumerate(rows, 1):
        print(f"{i:>3}. {safe_text(row['repo'])}")
        print(f"     Repo   : {safe_text(row['url'])}")
        if row.get('tag_url'):
            print(f"     Tag    : {safe_text(row['tag_url'])}")
        if row.get('commit_url'):
            print(f"     Commit : {safe_text(row['commit_url'])}")


XLSX_COLUMNS = [('No', 5), ('Repo', 45), ('Tag', 16), ('Branch', 16), ('Commit SHA', 42), ('Versi dari pesan', 20),
                ('React', 12), ('Next.js', 12), ('Pesan commit', 60), ('Tanggal commit', 26), ('URL repo', 50), ('URL tag', 50), ('URL commit', 50)]


def xml_text(value):
    # Excel rejects control characters other than tab/newline/CR.
    return escape(''.join(c for c in str(value) if c in '\t\n\r' or ord(c) >= 32))


def write_xlsx(rows, path):
    values = [[n, row['repo'], row.get('tag') or '', row.get('branch') or '', row.get('sha', ''), ', '.join(row.get('versions', [])),
               row.get('react') or '', row.get('next') or '',
               row.get('error') or row.get('note') or (row.get('message') or '').strip(), row.get('date') or '',
               row['url'], row.get('tag_url', ''), row.get('commit_url', '')] for n, row in enumerate(rows, 1)]
    write_sheet('Repo', XLSX_COLUMNS, values, path, links=(10, 11, 12), wrapped=(8,))


def write_sheet(title, columns, rows, path, links=(), wrapped=()):
    """Write a single-sheet .xlsx with only the standard library."""
    def ref(col, row):
        return chr(ord('A') + col) + str(row)

    def cell(col, row, value, style=0):
        text = xml_text(value)
        if isinstance(value, int):
            return f'<c r="{ref(col, row)}" s="{style}"><v>{value}</v></c>'
        if style == 2 and value.startswith('http') and len(value) < 250:
            link = text.replace('"', '&quot;&quot;')
            return f'<c r="{ref(col, row)}" s="2" t="str"><f>HYPERLINK("{link}")</f><v>{text}</v></c>'
        return f'<c r="{ref(col, row)}" s="{style if style != 2 else 0}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'

    lines = ['<row r="1">' + ''.join(cell(i, 1, name, 1) for i, (name, _) in enumerate(columns)) + '</row>']
    for n, values in enumerate(rows, 2):
        lines.append(f'<row r="{n}">' + ''.join(cell(i, n, v, 2 if i in links else 3 if i in wrapped else 0) for i, v in enumerate(values)) + '</row>')
    last = ref(len(columns) - 1, len(rows) + 1)
    cols = ''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, (_, w) in enumerate(columns, 1))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    files = {
        '[Content_Types].xml': '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        '_rels/.rels': f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        'xl/workbook.xml': f'<?xml version="1.0" encoding="UTF-8"?><workbook {ns} xmlns:r="{rel}"><sheets><sheet name="{title}" sheetId="1" r:id="rId1"/></sheets><definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">{title}!$A$1:${last[0]}${len(rows) + 1}</definedName></definedNames></workbook>',
        'xl/_rels/workbook.xml.rels': f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        # Styles: 0 default, 1 bold header with fill, 2 hyperlink, 3 wrapped text.
        'xl/styles.xml': f'<?xml version="1.0" encoding="UTF-8"?><styleSheet {ns}><fonts count="3"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font><font><u/><sz val="11"/><color rgb="FF0563C1"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="4"><xf applyAlignment="1"><alignment vertical="top"/></xf><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/><xf fontId="2" applyFont="1" applyAlignment="1"><alignment vertical="top"/></xf><xf applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs></styleSheet>',
        'xl/worksheets/sheet1.xml': f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{cols}</cols><sheetData>{"".join(lines)}</sheetData><autoFilter ref="A1:{last}"/></worksheet>',
    }
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


NO_DIALOG = object()


def save_dialog(default_name):
    """Show the OS "Save as" dialog. Returns a path, None if cancelled, or NO_DIALOG."""
    def run(command):
        try:
            result = subprocess.run(command, capture_output=True, text=True)
        except OSError:
            return NO_DIALOG
        # Non-zero exit with no output means the user pressed Cancel.
        return result.stdout.strip() or None

    if sys.platform == 'darwin':
        name = default_name.replace('\\', '').replace('"', '')
        return run(['osascript', '-e', f'POSIX path of (choose file name with prompt "Simpan Excel" default name "{name}")'])
    if sys.platform == 'win32':
        script = ('Add-Type -AssemblyName System.Windows.Forms;'
                  '$d = New-Object System.Windows.Forms.SaveFileDialog;'
                  "$d.Filter = 'Excel (*.xlsx)|*.xlsx'; $d.FileName = $env:PULLAB_DEFAULT_NAME;"
                  "if ($d.ShowDialog() -eq 'OK') { $d.FileName }")
        import os
        try:
            result = subprocess.run(['powershell', '-NoProfile', '-STA', '-Command', script], capture_output=True,
                                    text=True, env=dict(os.environ, PULLAB_DEFAULT_NAME=default_name))
        except OSError:
            return NO_DIALOG
        return result.stdout.strip() or None
    if shutil.which('zenity'):
        return run(['zenity', '--file-selection', '--save', '--confirm-overwrite', '--title=Simpan Excel',
                    '--filename=' + default_name, '--file-filter=Excel | *.xlsx'])
    if shutil.which('kdialog'):
        return run(['kdialog', '--getsavefilename', default_name, 'Excel (*.xlsx)'])
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return NO_DIALOG
    root = tkinter.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    path = filedialog.asksaveasfilename(title='Simpan Excel', initialfile=default_name,
                                        defaultextension='.xlsx', filetypes=[('Excel', '*.xlsx')])
    root.destroy()
    return path or None


def choose_excel_path():
    default_name = datetime.datetime.now().strftime('pullab-%Y%m%d-%H%M%S.xlsx')
    path = save_dialog(default_name)
    if path is NO_DIALOG:
        path = input(f'Simpan ke (Enter = {default_name}): ').strip() or default_name
    return path


def parse_args(argv):
    parser = argparse.ArgumentParser(prog='pullab', description='Cek tag terbaru, commit, dan versi di pesan commit untuk repo GitLab.')
    parser.add_argument('-u', '--url', help='URL GitLab, boleh sampai grup/repo, contoh https://gitlab.com/nama-grup.')
    parser.add_argument('-f', '--format', dest='version_format',
                        help='Format versi, contoh "alpha.0.2.230" atau "alpha.0.0.0,v1.0.0". Pakai "re:<regex>" untuk regex.')
    parser.add_argument('-b', '--branch',
                        help='Branch yang dicek, urutan prioritas, contoh "production,prod,main". Kosong = commit dari tag terbaru.')
    parser.add_argument('-o', '--excel', metavar='FILE.xlsx', help='Langsung simpan hasil ke file Excel ini.')
    parser.add_argument('--version', action='version', version='%(prog)s ' + __version__)
    parser.add_argument('--tsv', action='store_true', help='Cetak sebagai teks dipisahkan tab.')
    parser.add_argument('--commits', action='store_true',
                        help='Mode riwayat commit: semua commit milikmu di semua branch, untuk rentang tanggal tertentu.')
    parser.add_argument('--since', metavar='YYYY-MM-DD', help='Tanggal awal untuk --commits.')
    parser.add_argument('--until', metavar='YYYY-MM-DD', help='Tanggal akhir untuk --commits. Kosong = hari ini.')
    parser.add_argument('--author', help='Author untuk --commits: potongan nama/email, pisahkan koma. Kosong = pemilik token.')
    parser.add_argument('--merges', action='store_true', help='Ikutkan merge commit di --commits.')
    parser.add_argument('--new-url', action='store_true', help='Lewati menu URL tersimpan dan input URL baru.')
    parser.add_argument('--list-urls', action='store_true', help='Tampilkan URL GitLab tersimpan lalu keluar.')
    parser.add_argument('--forget-url', action='store_true',
                        help='Hapus semua URL GitLab tersimpan lalu keluar (dengan -u: hapus URL itu saja).')
    parser.add_argument('--new-token', action='store_true', help='Abaikan token tersimpan dan input token baru.')
    parser.add_argument('--logout', action='store_true', help='Hapus token tersimpan untuk URL GitLab ini lalu keluar.')
    return parser.parse_args(argv)


TOKEN_GUIDE = '''
Belum ada token tersimpan untuk {host}. Cara membuat token GitLab:
  1. Buka {base}/-/user_settings/personal_access_tokens
     (atau: klik avatar kanan atas > Edit profile/Preferences > Access Tokens)
  2. Login kalau diminta.
  3. Klik "Add new token".
  4. Token name: pullab-cli
  5. Expiration date: pilih tanggal kedaluwarsa (disarankan jangan terlalu lama).
  6. Scopes: centang read_api saja.
  7. Klik "Create personal access token".
  8. Salin tokennya (biasanya diawali glpat-). Token hanya tampil sekali;
     kalau hilang, buat token baru.
  9. Tempel di bawah lalu tekan Enter. Karakter tidak tampil saat ditempel, itu normal.
Jangan bagikan token ke orang lain atau ke chat.
'''


def ask_token():
    token = getpass.getpass('GitLab token (read_api): ').strip()
    if not token or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError('token')
    return token


URL_GUIDE = '''
Belum ada URL GitLab tersimpan. Cara menentukan URL:
  1. Buka GitLab yang mau di-pull di browser, lalu login.
  2. Pilih cakupannya, lalu salin URL dari address bar:
     - Semua repo tempat kamu jadi member: cukup alamat servernya,
       contoh https://gitlab.com atau https://gitlab.perusahaan.com
     - Satu grup (termasuk subgrup): buka halaman grupnya,
       contoh https://gitlab.perusahaan.com/nama-grup/sub-grup
     - Satu repo: buka halaman repo-nya,
       contoh https://gitlab.perusahaan.com/nama-grup/nama-repo
  3. Tempel di bawah lalu tekan Enter. https:// boleh tidak ditulis.
'''


def saved_menu(title, use, new, forget):
    print(f'{title}\n  1) {use}\n  2) {new}\n  3) {forget}', file=sys.stderr)
    while True:
        choice = input('Pilih [1]: ').strip() or '1'
        if choice in ('1', '2', '3'):
            return {'1': 'saved', '2': 'new', '3': 'logout'}[choice]
        print('Pilih 1, 2, atau 3.', file=sys.stderr)


def token_menu():
    return saved_menu('Token tersimpan ditemukan:', 'Pakai token tersimpan', 'Input token baru',
                      'Logout (hapus token tersimpan) lalu keluar')


def saved_urls():
    config = token_store.load_config()
    urls = list(config.get('gitlab_urls') or [])
    # Older versions kept a single URL under gitlab_url.
    if config.get('gitlab_url') and config['gitlab_url'] not in urls:
        urls.insert(0, config['gitlab_url'])
    return urls


def store_urls(urls):
    token_store.save_config(gitlab_urls=urls, gitlab_url=None)


def join_url(base_url, scope):
    return base_url + ('/' + scope if scope else '')


def url_menu(urls):
    """Pick a saved URL, add one, or remove some. Returns a URL, '' when none are left, or None to exit."""
    while True:
        lines = [f'  {i}) {u}' for i, u in enumerate(urls, 1)]
        print('URL GitLab tersimpan:\n' + '\n'.join(lines)
              + '\n  t) Tambah URL baru\n  h) Hapus URL tersimpan\n  k) Keluar', file=sys.stderr)
        choice = input('Pilih [1]: ').strip().lower() or '1'
        if choice.isdigit() and 1 <= int(choice) <= len(urls):
            return urls[int(choice) - 1]
        if choice == 't':
            url = join_url(*ask_url())
            if url not in urls:
                urls.append(url)
                store_urls(urls)
                print(f'URL ditambahkan: {url}', file=sys.stderr)
            return url
        if choice == 'h':
            picked = input('Nomor URL yang dihapus (pisahkan koma, a = semua): ').strip().lower()
            gone = list(urls) if picked == 'a' else [urls[int(n) - 1] for n in picked.replace(' ', '').split(',')
                                                     if n.isdigit() and 1 <= int(n) <= len(urls)]
            if not gone:
                print('Tidak ada yang dihapus.', file=sys.stderr)
                continue
            urls[:] = [u for u in urls if u not in gone]
            store_urls(urls)
            print('Dihapus: ' + ', '.join(gone), file=sys.stderr)
            if not urls:
                return ''
            continue
        if choice == 'k':
            return None
        print(f'Pilih 1-{len(urls)}, t, h, atau k.', file=sys.stderr)


def ask_url():
    while True:
        text = input('URL GitLab yang mau di-pull: ').strip()
        try:
            return parse_gitlab_url(text)
        except ValueError as error:
            print(f'{error}. Coba lagi.', file=sys.stderr)


def offer_save_url(url):
    if input('Simpan URL GitLab supaya tidak perlu input lagi? (y/N): ').strip().lower() not in ('y', 'ya', 'yes'):
        return
    store_urls(saved_urls() + [url])
    print(f'URL tersimpan di {token_store.config_dir()}. Kelola lewat menu awal atau --forget-url', file=sys.stderr)


def offer_save_token(host, token):
    if input('Simpan token supaya tidak perlu input lagi? (y/N): ').strip().lower() not in ('y', 'ya', 'yes'):
        return
    allow_plain = False
    if token_store.secure_backend() is None:
        print(f'Penyimpanan aman OS tidak tersedia (Linux butuh secret-tool). Token bisa disimpan sebagai file biasa di {token_store.config_dir()}', file=sys.stderr)
        allow_plain = input('Simpan sebagai file biasa (izin 600)? (y/N): ').strip().lower() in ('y', 'ya', 'yes')
    where = token_store.save(host, token, allow_plain)
    print(f'Token tersimpan di {where}. Hapus dengan: --logout' if where else 'Token tidak tersimpan.', file=sys.stderr)


def ask_date(label, default=None):
    while True:
        text = input(f'{label} (YYYY-MM-DD{"; Enter = " + default.isoformat() if default else ""}): ').strip()
        if not text and default:
            return default
        try:
            return commits.parse_date(text)
        except ValueError:
            print('Tanggal tidak valid. Contoh: 2026-11-01', file=sys.stderr)


def print_commits(rows, tsv):
    values = commits.table_values(rows)
    if tsv:
        print('\t'.join(name for name, _ in commits.COLUMNS))
        for row in values:
            print('\t'.join(safe_text(v) for v in row))
        return
    for n, date, time, repo, author, _, title, _, sha, _ in values:
        print(safe_text(f'{n:>4}. {date} {time}  {sha[:8]}  {repo.rsplit("/", 1)[-1]}  [{author}]  {title}'))


def report_commits(rows, others, failed, own):
    if others and (own or not rows):
        # Local git config often differs from the GitLab profile; show who was skipped.
        print('\nAuthor lain di rentang ini (tidak ikut). Kalau ada yang itu kamu, ulangi dengan --author "nama atau email":', file=sys.stderr)
        for name, count in others.most_common(15):
            print(safe_text(f'  {count:>4}  {name}'), file=sys.stderr)
    if failed:
        print('Gagal dibaca: ' + safe_text(', '.join(failed)), file=sys.stderr)
    print(f'{len(rows)} commit dari {len({r["repo"] for r in rows})} repo; {len(failed)} repo gagal dibaca.', file=sys.stderr)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    tsv = args.tsv
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if not args.commits and (args.since or args.until or args.author or args.merges):
        print('--since, --until, --author, dan --merges hanya untuk mode --commits.', file=sys.stderr)
        return 1
    since = until = None
    try:
        since = commits.parse_date(args.since) if args.since else None
        until = commits.parse_date(args.until) if args.until else None
    except ValueError:
        print('Tanggal tidak valid. Contoh: --since 2026-11-01', file=sys.stderr)
        return 1
    urls = saved_urls()
    if args.list_urls:
        print('\n'.join(urls) if urls else 'Belum ada URL GitLab tersimpan.')
        return 0
    if args.forget_url:
        if args.url:
            try:
                target = join_url(*parse_gitlab_url(args.url))
            except ValueError as error:
                print(f'{error}: {args.url}', file=sys.stderr)
                return 1
            if target not in urls:
                print(f'URL tidak ada di daftar tersimpan: {target}', file=sys.stderr)
                return 1
            store_urls([u for u in urls if u != target])
            print(f'URL dihapus: {target}', file=sys.stderr)
        else:
            store_urls([])
            print('Semua URL GitLab tersimpan sudah dihapus.', file=sys.stderr)
        return 0
    if args.logout:
        try:
            base_url, _ = parse_gitlab_url(args.url or (urls[0] if len(urls) == 1 else ''))
        except ValueError:
            print('Sebutkan URL GitLab: pullab --logout -u <url>', file=sys.stderr)
            return 1
        token_store.delete(urllib.parse.urlparse(base_url).netloc)
        print(f'Token tersimpan untuk {base_url} sudah dihapus.', file=sys.stderr)
        return 0
    try:
        # Do not fall back to echoed input when running outside a real terminal.
        if not sys.stdin.isatty():
            print('Jalankan di terminal interaktif untuk input token tersembunyi.', file=sys.stderr)
            return 1
        if args.url:
            try:
                base_url, scope = parse_gitlab_url(args.url)
            except ValueError as error:
                print(f'{error}: {args.url}', file=sys.stderr)
                return 1
        else:
            chosen = None
            if urls and not args.new_url:
                chosen = url_menu(urls)
                if chosen is None:
                    return 0
            if chosen:
                try:
                    base_url, scope = parse_gitlab_url(chosen)
                except ValueError:
                    chosen = None
            if not chosen:
                if not urls:
                    print(URL_GUIDE, file=sys.stderr)
                base_url, scope = ask_url()
        url = join_url(base_url, scope)
        host = urllib.parse.urlparse(base_url).netloc
        guide = TOKEN_GUIDE.format(host=host, base=base_url)
        saved = None if args.new_token else token_store.load(host)
        if saved:
            choice = token_menu()
            if choice == 'logout':
                token_store.delete(host)
                print(f'Token tersimpan untuk {host} sudah dihapus.', file=sys.stderr)
                return 0
            if choice == 'new':
                saved = None
        try:
            if not saved and not token_store.load(host):
                print(guide, file=sys.stderr)
            token = saved or ask_token()
        except ValueError:
            print('Token tidak valid.', file=sys.stderr)
            return 1
        if args.commits:
            since = since or ask_date('Dari tanggal')
            until = until or (datetime.date.today() if args.since else ask_date('Sampai tanggal', datetime.date.today()))
            if since > until:
                print('Tanggal awal lebih besar dari tanggal akhir.', file=sys.stderr)
                return 1
            authors = [a.strip() for a in (args.author or '').split(',') if a.strip()]

            def fetch(token):
                api, paged = gitlab_client(base_url, token)
                return commits.load_commits(api, paged, find_projects(api, paged, scope), since, until, authors, args.merges)
        else:
            spec = args.version_format
            if spec is None:
                spec = input('Format versi di pesan commit (contoh alpha.0.2.230; pisahkan koma; Enter = alpha.x.x.x): ')
            try:
                pattern = build_pattern(spec)
            except re.error as error:
                print(f'Regex tidak valid: {error}', file=sys.stderr)
                return 1
            branch_spec = args.branch
            if branch_spec is None:
                branch_spec = input('Branch (contoh production,prod; pisahkan koma, dipakai yang pertama ada; Enter = commit dari tag terbaru): ')
            branches = [b.strip() for b in branch_spec.split(',') if b.strip()]

            def fetch(token):
                return load_repos(base_url, token, pattern, branches, scope)
        print(f"Mengambil data dari {base_url}{'/' + scope if scope else ''} ...", file=sys.stderr)
        try:
            rows = fetch(token)
        except urllib.error.HTTPError as error:
            if not saved or error.code != 401:
                raise
            # Saved token expired or was revoked: forget it and ask once more.
            token_store.delete(host)
            saved = None
            print('Token tersimpan sudah tidak berlaku dan sudah dihapus.', file=sys.stderr)
            print(guide.replace(f'Belum ada token tersimpan untuk {host}.', 'Buat token baru.'), file=sys.stderr)
            try:
                token = ask_token()
            except ValueError:
                print('Token tidak valid.', file=sys.stderr)
                return 1
            rows = fetch(token)
        if args.commits:
            rows, others, failed = rows
            print_commits(rows, tsv)
        else:
            (print_tsv if tsv else print_table)(rows)
        excel = args.excel
        if excel is None and input('\nExport ke Excel? (y/N): ').strip().lower() in ('y', 'ya', 'yes'):
            excel = choose_excel_path()
            if not excel:
                print('Export dibatalkan.', file=sys.stderr)
        if excel:
            if not excel.lower().endswith('.xlsx'):
                excel += '.xlsx'
            if args.commits:
                write_sheet('Commit', commits.COLUMNS, commits.table_values(rows), excel, links=(9,), wrapped=(6, 7))
            else:
                write_xlsx(rows, excel)
            print(f'Excel tersimpan: {Path(excel).resolve()}', file=sys.stderr)
        if not saved:
            offer_save_token(host, token)
        if url not in saved_urls():
            offer_save_url(url)
        if args.commits:
            report_commits(rows, others, failed, own=not authors)
            return 1 if failed else 0
        errors = sum('error' in r for r in rows)
        source = f"commit terbaru branch {', '.join(branches)}" if branches else 'commit dari tag terbaru (bukan HEAD branch)'
        print(f'{len(rows)} repo; {errors} gagal dibaca. Sumber: {source}.', file=sys.stderr)
        return 1 if errors else 0
    except urllib.error.HTTPError as error:
        print(f'GitLab HTTP {error.code}. Periksa token dan scope read_api.', file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError, OSError):
        print('GitLab tidak dapat diakses. Periksa jaringan/VPN.', file=sys.stderr)
        return 1
    except LookupError as error:
        print(f'Grup/repo "{error}" tidak ditemukan atau token tidak punya akses.', file=sys.stderr)
        return 1
    except (ValueError, KeyError):
        print('Respons bukan dari GitLab API. Periksa URL GitLab.', file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nDibatalkan.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())

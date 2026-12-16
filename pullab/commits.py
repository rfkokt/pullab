"""Commit history per author and date range, across every branch."""
import collections
import concurrent.futures
import datetime
import urllib.error
import urllib.parse

COLUMNS = [('No', 5), ('Tanggal', 12), ('Jam', 8), ('Repo', 45), ('Author', 22), ('Email', 30), ('Judul commit', 70),
           ('Isi pesan', 60), ('SHA', 12), ('URL commit', 60)]


def parse_date(text):
    return datetime.datetime.strptime(text.strip(), '%Y-%m-%d').date()


def day_bounds(since, until):
    """Local midnight of `since` up to the last second of `until`, as ISO 8601."""
    start = datetime.datetime.combine(since, datetime.time.min).astimezone()
    end = datetime.datetime.combine(until, datetime.time(23, 59, 59)).astimezone()
    return start, end


def make_matcher(authors, user=None):
    """Match a commit by author.

    `authors` are case-insensitive parts of a name or email. Empty means the
    token's owner (`user`), compared exactly so namesakes are not mixed in.
    """
    if authors:
        wanted = [a.lower() for a in authors]
        return lambda c: any(a in f"{c.get('author_name', '')} {c.get('author_email', '')}".lower() for a in wanted)
    own = {str(user.get(k)).strip().lower() for k in ('name', 'username', 'email', 'commit_email', 'public_email') if user.get(k)}
    own_id = f"{user.get('id')}-{user.get('username')}@users.noreply."
    return lambda c: (c.get('author_name', '').strip().lower() in own or c.get('author_email', '').strip().lower() in own
                      or c.get('author_email', '').lower().startswith(own_id.lower()))


def load_commits(api, paged, projects, since, until, authors=(), merges=False):
    """Returns (commits sorted by date, other authors seen, repos that failed)."""
    match = make_matcher(authors, None if authors else api('user')[0])
    start, end = day_bounds(since, until)
    query = urllib.parse.urlencode({'all': 'true', 'since': start.isoformat(), 'until': end.isoformat()})

    def read(project):
        try:
            return project, paged(f"projects/{project['id']}/repository/commits?{query}")
        except urllib.error.HTTPError as error:
            # 404: the repo has no commits yet or the repository feature is off.
            return project, [] if error.code == 404 else None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return project, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(read, projects))

    rows, others, failed, seen = [], collections.Counter(), [], set()
    for project, commits in results:
        if commits is None:
            failed.append(project['path_with_namespace'])
            continue
        for commit in commits:
            if len(commit.get('parent_ids') or []) > 1 and not merges:
                continue
            # Rebase and cherry-pick give the same work a new SHA: count it once.
            key = (project['id'], commit.get('author_email'), commit.get('authored_date'), commit.get('title'))
            if key in seen:
                continue
            seen.add(key)
            if not match(commit):
                others[f"{commit.get('author_name')} <{commit.get('author_email')}>"] += 1
                continue
            when = datetime.datetime.fromisoformat(commit['authored_date'].replace('Z', '+00:00')).astimezone()
            title, _, body = (commit.get('message') or commit.get('title', '')).strip().partition('\n')
            rows.append({'when': when, 'repo': project['path_with_namespace'], 'author': commit.get('author_name', ''),
                         'email': commit.get('author_email', ''), 'title': title, 'body': body.strip(), 'sha': commit['id'],
                         'url': project['web_url'] + '/-/commit/' + commit['id']})
    rows.sort(key=lambda r: (r['when'], r['repo']))
    return rows, others, failed


def table_values(rows):
    return [[n, r['when'].strftime('%Y-%m-%d'), r['when'].strftime('%H:%M'), r['repo'], r['author'], r['email'],
             r['title'], r['body'], r['sha'][:10], r['url']] for n, r in enumerate(rows, 1)]

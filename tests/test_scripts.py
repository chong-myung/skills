#!/usr/bin/env python3
"""wikidocs 플러그인의 도구(wiki.py, dashboard.py, arena.py)를 임시 위키에서 돌려 보는 회귀 테스트.

    python -m unittest discover -s tests -v        (저장소 맨 위에서 실행)

추가 설치 없이 돈다. 테스트마다 임시 폴더에 볼트를 새로 만들고 끝나면 지운다. 실제 볼트는 읽지도 고치지도 않는다.
도구를 고쳤으면 이 테스트를 돌려 보고, 버그를 고쳤으면 그 버그를 다시 만드는 테스트를 여기에 더한다.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True   # 도구를 모듈로 불러올 때 플러그인 폴더에 __pycache__ 를 남기지 않는다

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(os.path.dirname(HERE), 'wikidocs')
WIKI = os.path.join(PLUGIN, 'skills', 'wiki-docs', 'scripts', 'wiki.py')
DASH = os.path.join(PLUGIN, 'skills', 'wiki-docs', 'scripts', 'dashboard.py')
ARENA = os.path.join(PLUGIN, 'skills', 'wiki-mockup-arena', 'scripts', 'arena.py')
MOCKUP = os.path.join(PLUGIN, 'skills', 'wiki-mockup', 'assets', 'mockup.html')

# 요구사항 틀(_templates/REQ.md)의 빈 줄. 테스트에서 내용을 채워 넣을 때 찾는 자리다
EMPTY_CRITERION = '| 1 | <!-- 정상: 이런 조건에서 이렇게 하면 이렇게 된다 --> | ☐ |'
EMPTY_QUESTION = '| 1 | <!-- 정해야 하는데 근거가 없는 것 --> | | | 열림 |'


def run(script, *args, env=None):
    """도구를 실행해 (종료 코드, 출력)을 돌려준다. env 는 더할 환경 변수다."""
    done = subprocess.run([sys.executable, '-B', script] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(os.environ, **env) if env else None)
    return done.returncode, done.stdout.decode('utf-8', errors='replace').replace('\r\n', '\n')


def load_tool():
    """wiki.py 를 모듈로 불러온다. 명령으로는 만들기 어려운 순간(도구가 읽은 뒤 쓰기 전)을 만들 때 쓴다."""
    spec = importlib.util.spec_from_file_location('wiki_under_test', WIKI)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


class WikiCase(unittest.TestCase):
    """임시 볼트에 '시험' 위키를 하나 만들어 두고 시작한다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='wikidocs-test-')
        self.vault = os.path.join(self.tmp, 'vault')
        os.makedirs(os.path.join(self.vault, '.obsidian'))
        code, self.init_out = run(WIKI, '--root', self.vault, 'init', '--project', '시험', '--categories', '회원,주문,공통')
        self.assertEqual(code, 0, self.init_out)
        self.root = os.path.join(self.vault, '시험')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wiki(self, *args):
        return run(WIKI, '--root', self.root, *args)

    def new(self, *args):
        """문서를 만들고 그 파일의 경로를 돌려준다."""
        code, out = self.wiki('new', *args)
        made = re.search(r'만들었습니다: (\S+)', out)
        self.assertTrue(made, out)
        return os.path.join(self.root, made.group(1))

    def edit(self, path, old, new):
        text = read(path)
        self.assertIn(old, text)
        write(path, text.replace(old, new))

    def dashboard(self):
        code, out = run(DASH, '--root', self.root)
        self.assertEqual(code, 0, out)
        return read(os.path.join(self.root, 'DASHBOARD.md'))


class NewTest(WikiCase):
    def test_title_with_yaml_specials_is_quoted_in_front_matter(self):
        path = self.new('REQ', '주문: 결제 #1 [신규]', '--category', '주문')
        text = read(path)
        self.assertIn('\ntitle: "주문: 결제 #1 [신규]"\n', text)     # 머리말은 YAML이 읽을 수 있게 감싼다
        self.assertIn('\n# REQ-001 주문: 결제 #1 [신규]\n', text)   # 본문 제목은 그대로
        code, out = self.wiki('list')
        self.assertIn('\t주문: 결제 #1 [신규]\t', out)              # 다시 읽으면 원래 제목이다

    def test_title_with_quote_and_backslash_round_trips(self):
        title = 'C:\\temp "임시" 폴더'
        text = read(self.new('PLN', title))
        self.assertIn('\ntitle: "C:\\\\temp \\"임시\\" 폴더"\n', text)
        code, out = self.wiki('list')
        self.assertIn('\t' + title + '\t', out)

    def test_plain_title_stays_unquoted(self):
        text = read(self.new('REQ', '이메일 회원가입', '--category', '회원'))
        self.assertIn('\ntitle: 이메일 회원가입\n', text)

    def test_related_document_must_exist_before_anything_is_written(self):
        code, out = self.wiki('new', 'SCR', '주문 화면', '--related', 'REQ-999', '--category', '주문')
        self.assertEqual(code, 1, out)
        self.assertIn('이을 문서가 없습니다: REQ-999', out)
        self.assertEqual(os.listdir(os.path.join(self.root, '04-화면')), [])      # 문서를 만들지 않았다
        self.assertFalse(os.path.exists(os.path.join(self.root, 'counters.json')))  # 번호도 쓰지 않았다

    def test_related_accepts_lower_case_and_rejects_non_ids(self):
        self.new('REQ', '회원가입', '--category', '회원')
        text = read(self.new('SCR', '회원가입 화면', '--related', 'req-001', '--category', '회원'))
        self.assertIn('\nrelated: [REQ-001]\n', text)
        text = read(self.new('POL', '가입 정책', '--related', '[REQ-001, SCR-001]', '--category', '회원'))
        self.assertIn('\nrelated: [REQ-001, SCR-001]\n', text)               # 머리말에 적는 꼴 그대로 줘도 된다
        code, out = self.wiki('new', 'SCR', '다른 화면', '--related', '회원가입')
        self.assertEqual(code, 1, out)
        self.assertIn('읽지 못한 값: 회원가입', out)

    def test_priority_is_validated(self):
        code, out = self.wiki('new', 'REQ', '우선순위 시험', '--priority', '높음', '--category', '회원')
        self.assertEqual(code, 1, out)
        self.assertIn('알 수 없는 우선순위입니다: 높음', out)
        self.assertEqual([n for n in os.listdir(os.path.join(self.root, '02-요구사항')) if n.startswith('REQ-')], [])

    def test_options_the_template_has_no_place_for_are_reported(self):
        self.new('REQ', '회원가입', '--category', '회원')
        code, out = self.wiki('new', 'SCR', '회원가입 화면', '--parent', 'REQ-001', '--priority', '상', '--category', '회원')
        self.assertEqual(code, 0, out)
        self.assertIn('[알림] --parent 값은 넣지 않았습니다', out)
        self.assertIn('[알림] --priority 값은 넣지 않았습니다', out)
        self.assertNotIn('[알림] --category', out)                    # 화면 틀에는 분류 자리가 있다
        code, out = self.wiki('new', 'PLN', '기획', '--category', '회원')
        self.assertIn('[알림] --category 값은 넣지 않았습니다', out)

    def test_new_says_the_document_was_made_when_the_wiki_has_other_errors(self):
        first = self.new('REQ', '첫째', '--category', '회원')
        self.edit(first, EMPTY_QUESTION, '| 1 | POL-777 을 따르는가 | | | 열림 |')   # 없는 문서를 가리키는 오류
        code, out = self.wiki('new', 'REQ', '둘째', '--category', '회원')
        self.assertEqual(code, 1, out)                                # 위키에 오류가 남아 있으므로 1
        self.assertIn('만들었습니다: 02-요구사항/REQ-002_둘째.md', out)
        self.assertIn('REQ-002 문서는 만들어졌습니다. new 를 다시 실행하지 말고', out)
        self.assertTrue(os.path.exists(os.path.join(self.root, '02-요구사항', 'REQ-002_둘째.md')))


class BuildTest(WikiCase):
    def test_file_links_with_parentheses_and_spaces(self):
        plan = self.new('PLN', '기획')
        for name in ('요구사항정의서(최종).xlsx', '제안 보고서.docx', '제안 보고서 (1).docx'):
            write(os.path.join(self.root, '첨부', name), 'x')
        self.edit(plan, '## 배경\n', '## 배경\n\n'
                  '- [괄호](../첨부/요구사항정의서(최종).xlsx)\n'
                  '- [공백](<../첨부/제안 보고서.docx>)\n'
                  '- [공백과 괄호](<../첨부/제안 보고서 (1).docx>)\n'
                  '- [제목이 붙은 링크](<../첨부/제안 보고서 (1).docx> "원본")\n'
                  '- [퍼센트로 적은 것](../첨부/%EC%A0%9C%EC%95%88%20%EB%B3%B4%EA%B3%A0%EC%84%9C%20%281%29.docx)\n')
        code, out = self.wiki('build')
        self.assertEqual(code, 0, out)
        self.assertNotIn('[오류]', out)

    def test_missing_file_is_reported_with_its_whole_name(self):
        plan = self.new('PLN', '기획')
        self.edit(plan, '## 배경\n', '## 배경\n\n- [없는 파일](<../첨부/없는 파일 (2).docx>)\n')
        code, out = self.wiki('build')
        self.assertEqual(code, 1, out)
        self.assertIn("링크 대상 '../첨부/없는 파일 (2).docx' 파일이 없습니다.", out)

    def test_error_line_number_is_the_line_in_the_file(self):
        req = self.new('REQ', '회원가입', '--category', '회원')
        self.assertIn('> [!links]', read(req))                        # 연결 표가 이미 들어 있는 문서다
        self.edit(req, '## 요구 내용\n', '## 요구 내용\n\nPOL-999 를 따른다.\n')
        code, out = self.wiki('check')
        self.assertEqual(code, 1, out)
        reported = re.search(r'REQ-001_회원가입\.md:(\d+): \'POL-999\' 문서가 없습니다', out)
        self.assertTrue(reported, out)
        actual = [i for i, line in enumerate(read(req).split('\n'), 1) if 'POL-999' in line]
        self.assertEqual([int(reported.group(1))], actual)

    def test_build_twice_changes_nothing_the_second_time(self):
        self.new('REQ', '회원가입', '--category', '회원')
        self.new('SCR', '회원가입 화면', '--related', 'REQ-001', '--category', '회원')
        self.wiki('build')
        code, out = self.wiki('build')
        self.assertEqual(code, 0, out)
        self.assertIn('갱신한 파일 0개', out)

    def test_note_without_id_is_left_as_it_is(self):
        note = os.path.join(self.root, '02-요구사항', '메모.md')
        write(note, '# 회의 전 메모\n\nREQ-001 이야기를 했다.\n')
        self.new('REQ', '회원가입', '--category', '회원')
        code, out = self.wiki('build')
        self.assertIn('메모.md: ID가 없습니다', out)
        self.assertEqual(read(note), '# 회의 전 메모\n\nREQ-001 이야기를 했다.\n')

    def test_check_warns_about_priority_and_confirmed_with_open_question(self):
        req = self.new('REQ', '회원가입', '--category', '회원')
        text = re.sub(r'(?m)^priority:.*$', 'priority: 높음', read(req)).replace('status: 초안', 'status: 확정')
        write(req, text.replace(EMPTY_QUESTION, '| 1 | 인증 메일의 유효 시간은? | | | 열림 |'))
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)                                # 경고는 종료 코드를 바꾸지 않는다
        self.assertIn("우선순위(priority) '높음'는 상 / 중 / 하 가운데 하나가 아닙니다", out)
        self.assertIn("상태가 '확정'인데 열린 미결 사항이 1건 있습니다", out)

    def test_assumed_question_blocks_confirmed_and_is_counted_apart_from_open(self):
        req = self.new('REQ', '회원가입', '--category', '회원')
        row = '| 1 | 인증 메일의 유효 시간은? | | 30분으로 보았다 | 가정 |'
        write(req, read(req).replace(EMPTY_QUESTION, row))
        page = self.dashboard()
        self.assertIn('> - **0** 열린 미결\n', page)                  # 가정은 열린 미결로 세지 않는다
        self.assertIn('> - **1** 확인할 가정\n', page)
        self.assertIn('| 0 | 1 | 인증 메일의 유효 시간은? |', page)   # 미결이 많은 문서 표에도 나온다
        code, out = self.wiki('check')
        self.assertNotIn('확인받지 않은 가정', out)                    # 초안에서는 경고하지 않는다
        write(req, read(req).replace('status: 초안', 'status: 확정'))
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertIn("상태가 '확정'인데 확인받지 않은 가정이 1건 있습니다", out)
        self.assertNotIn('열린 미결 사항이', out)
        write(req, read(req).replace('| 가정 |', '| 닫힘 |'))
        code, out = self.wiki('check')
        self.assertNotIn('확인받지 않은 가정', out)

    def test_check_warns_when_the_embedded_mockup_file_is_missing(self):
        scr = self.new('SCR', '회원가입 화면', '--category', '회원')
        self.edit(scr, '## 항목\n', '### 시안\n\n```html-embed\n시험/첨부/시안/SCR-001_회원가입-화면.html\n1200\n```\n\n## 항목\n')
        code, out = self.wiki('check')
        self.assertIn("html-embed 블록의 '시험/첨부/시안/SCR-001_회원가입-화면.html' 파일이 볼트에 없습니다", out)
        write(os.path.join(self.root, '첨부', '시안', 'SCR-001_회원가입-화면.html'), '<html></html>')
        code, out = self.wiki('check')
        self.assertNotIn('html-embed', out)

    def test_documents_shipped_as_templates_pass_check_untouched(self):
        # 틀 그대로 만든 문서에는 오류도 경고도 없어야 한다 (틀과 검사 규칙이 서로 어긋나지 않는지)
        self.new('PLN', '기획')
        self.new('REQ', '요구', '--category', '회원')
        for prefix in ('POL', 'SCR', 'API', 'DAT', 'ARC', 'ADR', 'MTG'):
            self.new(prefix, prefix + ' 문서', '--related', 'REQ-001')
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertIn('문서 9건 · 오류 0 · 경고 0', out)


class DashboardTest(WikiCase):
    def test_build_error_is_shown_instead_of_a_traceback(self):
        req = self.new('REQ', '회원가입', '--category', '회원')
        self.edit(req, EMPTY_QUESTION, '| 1 | POL-777 을 따르는가 | | | 열림 |')
        code, out = run(DASH, '--root', self.root)
        self.assertEqual(code, 1, out)
        self.assertNotIn('Traceback', out)
        self.assertIn("[오류]", out)
        self.assertIn("'POL-777' 문서가 없습니다", out)
        self.assertIn('대시보드를 다시 만들지 않았습니다', out)

    def test_dropped_documents_are_left_out_of_the_counts(self):
        self.new('REQ', '살아 있는 요구', '--category', '회원')
        dropped = self.new('REQ', '버린 요구', '--category', '회원')
        self.new('SCR', '화면', '--related', 'REQ-001', '--category', '회원')
        text = read(dropped).replace('status: 초안', 'status: 폐기')
        write(dropped, text.replace(EMPTY_CRITERION, '| 1 | 버린 기준 | ☐ |').replace(EMPTY_QUESTION, '| 1 | 버린 질문 | | | 열림 |'))
        page = self.dashboard()
        self.assertIn('> - **2** 문서 · 폐기 1건은 뺌\n', page)
        self.assertIn('> - **0** 열린 미결\n', page)
        self.assertIn('> - **0 / 0** 수용 기준 확인', page)
        self.assertIn('> - **1 / 1** 화면이 연결된 요구사항\n', page)
        self.assertIn('| REQ 요구사항 | 1 | 0 | 0 | 1 | 2 |', page)     # 진행 현황에는 폐기도 그대로 나온다

    def test_check_says_when_the_dashboard_is_older_than_the_documents(self):
        self.new('REQ', '회원가입', '--category', '회원')
        page = os.path.join(self.root, 'DASHBOARD.md')
        hour_ago = os.path.getmtime(page) - 3600
        os.utime(page, (hour_ago, hour_ago))                           # 대시보드를 만든 뒤 한 시간 지나 문서를 고친 셈이다
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertIn('DASHBOARD.md 가 문서보다 오래됐습니다', out)
        self.dashboard()
        code, out = self.wiki('check')
        self.assertNotIn('오래됐습니다', out)

    def test_dashboard_without_dropped_documents_has_no_note(self):
        self.new('REQ', '회원가입', '--category', '회원')
        page = self.dashboard()
        self.assertIn('> - **1** 문서\n', page)
        self.assertNotIn('폐기', page.split('## 진행 현황')[0])

    def test_link_to_a_type_with_a_longer_prefix_starts_at_the_wiki_root(self):
        cfg_path = os.path.join(self.root, 'wiki.json')
        cfg = json.loads(read(cfg_path))
        cfg['types'].append({'prefix': 'TEST', 'name': '테스트', 'folder': '10-테스트', 'links': ['REQ'],
                             'sections': ['절차', '미결 사항']})
        write(cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2))
        req = self.new('REQ', '회원가입', '--category', '회원')
        self.new('TEST', '가입 시험', '--related', 'REQ-001')
        self.edit(req, EMPTY_QUESTION, '| 1 | TEST-001 의 절차를 누가 정하는가 | | | 열림 |')
        page = self.dashboard()
        self.assertIn('[TEST-001](10-테스트/TEST-001_가입-시험.md) 의 절차', page)
        self.assertNotIn('(../10-테스트', page)

    def test_question_that_starts_with_a_bracket_keeps_its_text_and_links(self):
        # 문서가 자기 ID를 적은 곳은 build가 링크로 바꾸지 않으므로, 대시보드가 직접 링크를 건다
        first = self.new('REQ', '회원가입', '--category', '회원')
        second = self.new('REQ', '로그인', '--category', '회원')
        self.edit(first, EMPTY_QUESTION, '| 1 | [보류] REQ-001 을 둘로 나눌 것인가 | | | 열림 |')
        self.edit(second, EMPTY_QUESTION, '| 1 | [REQ-002] 자체를 뺄 것인가 | | | 열림 |')
        page = self.dashboard()
        self.assertIn('| [보류] [REQ-001](02-요구사항/REQ-001_회원가입.md) 을 둘로 나눌 것인가 |', page)
        self.assertIn('| [[REQ-002](02-요구사항/REQ-002_로그인.md)] 자체를 뺄 것인가 |', page)

    def test_section_heading_with_trailing_space_is_still_read(self):
        req = self.new('REQ', '회원가입', '--category', '회원')
        text = read(req).replace('## 미결 사항\n', '## 미결 사항 \n')
        write(req, text.replace(EMPTY_QUESTION, '| 1 | 인증 메일의 유효 시간은? | | | 열림 |'))
        self.assertIn('> - **1** 열린 미결\n', self.dashboard())


class InitTest(WikiCase):
    def test_project_name_that_already_has_a_wiki_is_refused(self):
        code, out = run(WIKI, '--root', self.vault, 'init', '--project', '시험', '--categories', '가,나')
        self.assertEqual(code, 1, out)
        self.assertIn('같은 이름의 위키가 이미 있습니다', out)
        self.assertEqual(json.loads(read(os.path.join(self.root, 'wiki.json')))['categories'], ['회원', '주문', '공통'])

    def test_running_init_on_the_wiki_folder_fills_in_missing_files(self):
        template = os.path.join(self.root, '_templates', 'REQ.md')
        os.remove(template)
        code, out = run(WIKI, '--root', self.root, 'init')
        self.assertEqual(code, 0, out)
        self.assertIn('만듦: _templates/REQ.md', out)
        self.assertTrue(os.path.exists(template))

    def test_init_reports_what_the_vault_is_missing(self):
        self.assertIn('볼트 확인:', self.init_out)                     # setUp의 볼트는 .obsidian이 비어 있다
        self.assertIn('Dataview 플러그인이 없거나 꺼져 있습니다', self.init_out)
        self.assertIn('CSS 스니펫 wiki.css 가 없습니다', self.init_out)

    def test_init_says_nothing_when_the_vault_is_ready(self):
        conf = os.path.join(self.vault, '.obsidian')
        write(os.path.join(conf, 'core-plugins.json'), json.dumps({'bases': True}))
        write(os.path.join(conf, 'community-plugins.json'), json.dumps(['dataview']))
        write(os.path.join(conf, 'plugins', 'dataview', 'data.json'), json.dumps({'enableDataviewJs': True}))
        write(os.path.join(conf, 'snippets', 'wiki.css'), '')
        write(os.path.join(conf, 'appearance.json'), json.dumps({'enabledCssSnippets': ['wiki']}))
        code, out = run(WIKI, '--root', self.vault, 'init', '--project', '둘째', '--categories', '가,나')
        self.assertEqual(code, 0, out)
        self.assertNotIn('볼트 확인', out)


def snapshot(folder):
    """폴더 안 모든 파일의 내용. 아무 파일도 바뀌지 않았는지 볼 때 쓴다."""
    found = {}
    for dirpath, dirnames, filenames in os.walk(folder):
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path, 'rb') as f:
                found[os.path.relpath(path, folder)] = f.read()
    return found


class ClashTest(WikiCase):
    """두 사람이 서로의 새 문서를 받기 전에 같은 종류의 문서를 만들어 번호가 겹친 상황."""

    def setUp(self):
        super().setUp()
        self.new('REQ', '기존 요구', '--category', '공통')
        # 다른 사람의 컴퓨터에 있는 같은 위키. 여기까지는 두 쪽의 내용이 같다
        self.their_vault = os.path.join(self.tmp, 'their-vault')
        shutil.copytree(self.vault, self.their_vault)
        self.theirs = os.path.join(self.their_vault, '시험')

    def their(self, *args):
        """다른 사람의 위키에서 도구를 돌린다."""
        code, out = run(WIKI, '--root', self.theirs, *args)
        self.assertEqual(code, 0, out)
        made = re.search(r'만들었습니다: (\S+)', out)
        return os.path.join(self.theirs, made.group(1)) if made else out

    def prepare(self):
        """나는 요구사항과 화면을, 다른 사람은 요구사항과 정책을 만든다. 둘 다 자기 요구사항이 REQ-002다."""
        self.my_req = self.new('REQ', '장바구니 담기', '--category', '주문')
        self.my_screen = self.new('SCR', '장바구니 화면', '--related', 'REQ-002', '--category', '주문')
        self.their('new', 'REQ', '회원 탈퇴', '--category', '회원')
        policy = self.their('new', 'POL', '탈퇴 정책', '--related', 'REQ-002', '--category', '회원')
        write(policy, read(policy) + '\n탈퇴 요청은 REQ-002 의 수용 기준을 따른다. 원본의 번호는 `REQ-002` 다.\n')
        self.their('build')
        self.their_req = os.path.join(self.root, '02-요구사항', 'REQ-002_회원-탈퇴.md')   # 받아 온 뒤의 자리
        self.policy = os.path.join(self.root, '03-정책', 'POL-001_탈퇴-정책.md')

    def receive(self):
        """다른 사람이 만든 파일을 받아 온다. 내 쪽에 이미 있는 파일은 내 것을 그대로 둔다."""
        for dirpath, dirnames, filenames in os.walk(self.theirs):
            for name in filenames:
                src = os.path.join(dirpath, name)
                dest = os.path.join(self.root, os.path.relpath(src, self.theirs))
                if not os.path.exists(dest):
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copyfile(src, dest)

    def clash(self):
        self.prepare()
        self.receive()

    def test_clash_stops_build_new_and_dashboard_without_touching_a_file(self):
        self.clash()
        before = snapshot(self.root)
        code, out = self.wiki('build')
        self.assertEqual(code, 1, out)
        self.assertIn("ID 'REQ-002'가 02-요구사항/REQ-002_장바구니-담기.md 와(과) 중복됩니다.", out)
        self.assertIn('번호가 겹친 문서가 있어 아무 파일도 고치지 않았습니다', out)
        self.assertIn('wiki.py renumber "02-요구사항/REQ-002_회원-탈퇴.md"', out)   # 만든 날이 같으면 파일 이름이 뒤인 쪽
        self.assertIn(os.path.join('playbooks', 'team.md'), out)                   # 절차를 적은 문서의 자리
        code, out = self.wiki('new', 'REQ', '다른 요구', '--category', '회원')
        self.assertEqual(code, 1, out)
        self.assertIn('새 문서를 만들지 않았습니다', out)
        code, out = run(DASH, '--root', self.root)
        self.assertEqual(code, 1, out)
        code, out = self.wiki('list')
        self.assertIn('번호가 겹친 문서가 있어', out)
        # 정책 문서의 링크는 여전히 다른 사람의 요구사항 파일을 가리킨다. 예전에는 build가 내 요구사항으로 돌려놓았다
        self.assertEqual(snapshot(self.root), before)
        self.assertIn('[REQ-002](../02-요구사항/REQ-002_회원-탈퇴.md)', read(self.policy))

    def test_the_document_created_later_is_the_one_suggested(self):
        self.clash()
        today = re.search(r'\ncreated: (\S+)\n', read(self.my_req)).group(1)
        self.edit(self.my_req, 'created: ' + today, 'created: 2099-01-01')
        code, out = self.wiki('check')
        self.assertEqual(code, 1, out)
        self.assertIn('만든 날 2099-01-01', out)
        self.assertIn('wiki.py renumber "02-요구사항/REQ-002_장바구니-담기.md"', out)

    def test_same_title_is_reported_as_a_copy_of_one_document(self):
        path = self.new('REQ', '장바구니 담기', '--category', '주문')
        shutil.copyfile(path, path[:-3] + ' (충돌 사본).md')
        code, out = self.wiki('check')
        self.assertEqual(code, 1, out)
        self.assertIn('제목이 같습니다. 같은 문서가 두 번 들어온 것으로 보입니다', out)

    def test_renumber_moves_only_what_meant_that_document(self):
        self.clash()
        code, out = self.wiki('renumber', '02-요구사항/REQ-002_회원-탈퇴.md')
        self.assertEqual(code, 0, out)
        self.assertIn('REQ-002 → REQ-003', out)
        self.assertNotIn('[확인]', out)
        self.assertFalse(os.path.exists(self.their_req))
        text = read(os.path.join(self.root, '02-요구사항', 'REQ-003_회원-탈퇴.md'))
        self.assertIn('\nid: REQ-003\n', text)
        self.assertIn('\n# REQ-003 회원 탈퇴\n', text)
        policy = read(self.policy)                                   # 다른 사람의 정책은 그 사람의 요구사항을 따라간다
        self.assertIn('\nrelated: [REQ-003]\n', policy)
        self.assertIn('탈퇴 요청은 [REQ-003](../02-요구사항/REQ-003_회원-탈퇴.md) 의', policy)
        self.assertIn('원본의 번호는 `REQ-002` 다.', policy)          # 코드로 감싼 것은 연결이 아니므로 그대로
        screen = read(self.my_screen)                                # 내 화면은 내 요구사항을 그대로 가리킨다
        self.assertIn('\nrelated: [REQ-002]\n', screen)
        self.assertIn('(../02-요구사항/REQ-002_장바구니-담기.md)', screen)
        self.assertNotIn('REQ-003', screen)
        self.assertEqual(json.loads(read(os.path.join(self.root, 'counters.json')))['REQ'], 3)
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertIn('문서 5건 · 오류 0 · 경고 0', out)

    def test_renumber_takes_the_mockup_along_and_handles_several_documents(self):
        self.prepare()
        screen = self.their('new', 'SCR', '탈퇴 화면', '--related', 'REQ-002,POL-001', '--category', '회원')
        mockup = os.path.join('첨부', '시안', 'SCR-001_탈퇴-화면.html')
        write(os.path.join(self.theirs, mockup),
              '<title>SCR-001 탈퇴 화면 · 시안</title>\r\n<p>REQ-002 를 구현한다. 다음 화면은 SCR-009 다.</p>\r\n')
        write(screen, read(screen) + '\n| 시안 | [시안 열기](../첨부/시안/SCR-001_탈퇴-화면.html) |\n'
                                     '\n```html-embed\n시험/첨부/시안/SCR-001_탈퇴-화면.html\n900\n```\n')
        self.their('build')
        self.receive()                                               # 요구사항도 화면도 번호가 겹쳤다
        code, out = self.wiki('renumber', '02-요구사항/REQ-002_회원-탈퇴.md', '04-화면/SCR-001_탈퇴-화면.md')
        self.assertEqual(code, 0, out)
        self.assertIn('첨부: 첨부/시안/SCR-001_탈퇴-화면.html → 첨부/시안/SCR-002_탈퇴-화면.html', out)
        text = read(os.path.join(self.root, '04-화면', 'SCR-002_탈퇴-화면.md'))
        self.assertIn('\nid: SCR-002\n', text)
        self.assertIn('\nrelated: [REQ-003, POL-001]\n', text)
        self.assertIn('[시안 열기](../첨부/시안/SCR-002_탈퇴-화면.html)', text)
        self.assertIn('\n시험/첨부/시안/SCR-002_탈퇴-화면.html\n', text)   # 시안을 끼워 넣는 블록의 경로
        self.assertFalse(os.path.exists(os.path.join(self.root, mockup)))
        with open(os.path.join(self.root, '첨부', '시안', 'SCR-002_탈퇴-화면.html'), 'rb') as f:
            self.assertEqual(f.read().decode('utf-8'),                 # 번호만 바뀌고 줄바꿈 꼴은 그대로
                             '<title>SCR-002 탈퇴 화면 · 시안</title>\r\n<p>REQ-003 를 구현한다. 다음 화면은 SCR-009 다.</p>\r\n')
        self.assertIn('\nrelated: [REQ-002]\n', read(self.my_screen))
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertIn('문서 6건 · 오류 0 · 경고 0', out)

    def test_a_reference_that_cannot_be_told_apart_is_left_and_reported(self):
        self.clash()
        old = os.path.join(self.root, '02-요구사항', 'REQ-001_기존-요구.md')
        self.edit(old, '\nrelated: []\n', '\nrelated: [REQ-002]\n')   # 손으로 적고 build는 하지 못했다. 어느 쪽인지 근거가 없다
        code, out = self.wiki('renumber', '02-요구사항/REQ-002_회원-탈퇴.md')
        self.assertEqual(code, 0, out)
        self.assertIn('[확인]', out)
        self.assertIn('- 02-요구사항/REQ-001_기존-요구.md: 머리말 related', out)
        self.assertIn('\nrelated: [REQ-002]\n', read(old))

    def test_a_two_way_link_is_not_guessed(self):
        self.prepare()
        decision = self.their('new', 'ADR', '탈퇴 처리 결정', '--related', 'REQ-002')
        their_req = os.path.join(self.theirs, '02-요구사항', 'REQ-002_회원-탈퇴.md')
        write(their_req, read(their_req) + '\n처리 방식은 ADR-001 을 따른다.\n')
        self.their('build')
        self.receive()
        code, out = self.wiki('renumber', '02-요구사항/REQ-002_회원-탈퇴.md')
        self.assertEqual(code, 0, out)
        # 의사결정 문서의 연결 표에 요구사항이 나오는 것은 요구사항이 적어서일 수도 있으므로, 머리말의 번호는 고치지 않고 알린다
        self.assertIn('- 08-의사결정/ADR-001_탈퇴-처리-결정.md: 머리말 related', out)
        self.assertIn('\nrelated: [REQ-002]\n', read(os.path.join(self.root, os.path.relpath(decision, self.theirs))))

    def test_related_written_as_a_list_over_several_lines_is_renumbered(self):
        self.prepare()
        policy = os.path.join(self.theirs, '03-정책', 'POL-001_탈퇴-정책.md')
        text = read(policy)
        self.assertIn('\nrelated: [REQ-002]\n', text)
        write(policy, text.replace('\nrelated: [REQ-002]\n', '\nrelated:\n  - REQ-002\n'))   # 옵시디언이 저장하는 꼴
        self.their('build')
        self.receive()
        code, out = self.wiki('renumber', '02-요구사항/REQ-002_회원-탈퇴.md')
        self.assertEqual(code, 0, out)
        self.assertIn('\nrelated:\n  - REQ-003\n', read(self.policy))

    def test_dry_run_shows_the_plan_and_changes_nothing(self):
        self.clash()
        before = snapshot(self.root)
        code, out = self.wiki('renumber', '02-요구사항/REQ-002_회원-탈퇴.md', '--dry-run')
        self.assertEqual(code, 0, out)
        self.assertIn('아직 아무것도 바꾸지 않았습니다', out)
        self.assertIn('REQ-002 → REQ-003', out)
        self.assertIn('새 번호로 고친 곳: 03-정책/POL-001_탈퇴-정책.md', out)
        self.assertEqual(snapshot(self.root), before)

    def test_renumber_needs_a_file_when_two_documents_share_the_id(self):
        self.clash()
        before = snapshot(self.root)
        code, out = self.wiki('renumber', 'REQ-002')
        self.assertEqual(code, 1, out)
        self.assertIn('REQ-002 문서가 2개입니다', out)
        code, out = self.wiki('renumber', '02-요구사항/없는-문서.md')
        self.assertEqual(code, 1, out)
        self.assertIn('문서를 찾지 못했습니다', out)
        self.assertEqual(snapshot(self.root), before)

    def test_a_document_whose_number_is_not_shared_moves_every_reference(self):
        self.new('REQ', '장바구니 담기', '--category', '주문')
        screen = self.new('SCR', '장바구니 화면', '--related', 'REQ-002', '--category', '주문')
        code, out = self.wiki('renumber', 'req-002')                 # 문서가 하나뿐이면 ID로 줘도 된다
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(self.root, '02-요구사항', 'REQ-003_장바구니-담기.md')))
        self.assertIn('\nrelated: [REQ-003]\n', read(screen))
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)

    def test_merge_conflict_inside_the_link_table_is_cleaned_by_build(self):
        self.new('SCR', '기존 화면', '--related', 'REQ-001', '--category', '공통')
        req = os.path.join(self.root, '02-요구사항', 'REQ-001_기존-요구.md')
        text = read(req)
        row = re.search(r'\n(> \| 화면 \|[^\n]*)\n', text).group(1)
        table = re.search(r'\n(> \[!links\][^\n]*(?:\n>[^\n]*)*)\n', text).group(1)
        for old, new in (
                # 두 사람이 이 문서에 서로 다른 문서를 이어, 깃이 표의 한 줄에서 충돌을 냈다
                (row, '<<<<<<< HEAD\n' + row + '\n=======\n> | 화면 | — |\n>>>>>>> 1a2b3c4'),
                # 표의 첫 줄(건수)부터 달라 표 전체가 충돌에 들어갔다
                (table, '<<<<<<< HEAD\n' + table + '\n=======\n' + table.replace('1건', '2건') + '\n>>>>>>> 1a2b3c4')):
            write(req, text.replace(old, new))
            self.assertIn('<<<<<<< HEAD', read(req))
            code, out = self.wiki('build')
            self.assertEqual(code, 0, out)
            self.assertEqual(read(req), text)        # 표는 도구가 다시 만드는 곳이라 흔적 없이 원래대로 돌아온다

    def test_merge_conflict_in_the_writing_is_an_error_for_a_person_to_settle(self):
        req = os.path.join(self.root, '02-요구사항', 'REQ-001_기존-요구.md')
        text = read(req)
        write(req, text + '\n<<<<<<< HEAD\n내가 쓴 줄\n=======\n다른 사람이 쓴 줄\n>>>>>>> 1a2b3c4\n')
        code, out = self.wiki('check')
        self.assertEqual(code, 1, out)
        self.assertIn('02-요구사항/REQ-001_기존-요구.md:%d: 두 사람의 변경을 합치다 만 흔적' % (text.count('\n') + 2), out)
        code, out = self.wiki('build')
        self.assertEqual(code, 1, out)
        self.assertIn('내가 쓴 줄\n=======\n다른 사람이 쓴 줄', read(req))   # 사람이 쓴 글의 충돌은 도구가 고르지 않는다

    def test_counters_left_half_merged_are_still_read_and_get_mended(self):
        counters = os.path.join(self.root, 'counters.json')
        broken = '{\n  "REQ": 1,\n<<<<<<< HEAD\n  "POL": 4\n=======\n  "SCR": 7\n>>>>>>> 1a2b3c\n}\n'
        write(counters, broken)                                      # 두 사람의 파일을 합치다 만 흔적
        code, out = self.wiki('build')
        self.assertEqual(code, 0, out)
        self.assertIn('갱신: counters.json', out)
        self.assertEqual(json.loads(read(counters)), {'REQ': 1, 'POL': 4, 'SCR': 7})
        write(counters, broken)
        self.assertTrue(self.new('POL', '탈퇴 정책', '--category', '회원').endswith('POL-005_탈퇴-정책.md'))
        self.assertEqual(json.loads(read(counters)), {'REQ': 1, 'POL': 5, 'SCR': 7})


class TogetherTest(WikiCase):
    """한 폴더의 위키를 여럿이 같은 순간에 쓰는 상황: 에이전트 여럿, 창 여럿, 도구가 도는 사이에 문서를 고치는 사람."""

    QUICK = {'WIKIDOCS_LOCK_WAIT': '0.4'}   # 다른 실행을 기다리는 시간을 줄여 테스트가 오래 걸리지 않게 한다

    def setUp(self):
        super().setUp()
        self.lock = os.path.join(self.root, '.~wiki-lock.tmp')
        self.new('REQ', '회원 관리', '--category', '회원')

    def test_documents_made_at_the_same_moment_get_different_numbers(self):
        kinds = ['SCR', 'API', 'SCR', 'POL', 'SCR', 'API']
        started = [subprocess.Popen([sys.executable, '-B', WIKI, '--root', self.root, 'new', kind, '문서 %d' % n,
                                     '--related', 'REQ-001', '--category', '회원'],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for n, kind in enumerate(kinds)]
        outs = [p.communicate()[0].decode('utf-8', errors='replace') for p in started]
        for p, out in zip(started, outs):
            self.assertEqual(p.returncode, 0, out)
        made = sorted(re.search(r'만들었습니다: \S+\s+\((\S+)\)', out).group(1) for out in outs)
        self.assertEqual(made, ['API-001', 'API-002', 'POL-001', 'SCR-001', 'SCR-002', 'SCR-003'])
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertIn('문서 7건 · 오류 0 · 경고 0', out)
        self.assertNotIn('build를 실행하면', out)             # 마지막 실행까지 연결 표와 목록이 맞춰졌다
        self.assertEqual(json.loads(read(os.path.join(self.root, 'counters.json'))), {'REQ': 1, 'SCR': 3, 'API': 2, 'POL': 1})
        self.assertFalse(os.path.exists(self.lock))           # 잠금 파일은 도는 동안만 있다

    def test_a_run_that_cannot_get_its_turn_stops_without_changing_anything(self):
        tool = load_tool()
        held = tool.acquire_lock(self.root)                   # 다른 실행이 이 위키를 고치고 있다
        self.assertIsNotNone(held)
        try:
            before = snapshot(self.root)                      # 잠겨 있어도 다른 프로그램은 잠금 파일을 읽을 수 있다
            for script, args in ((WIKI, ['new', 'REQ', '회원 가입', '--category', '회원']), (WIKI, ['build']),
                                 (WIKI, ['renumber', 'REQ-001']), (DASH, [])):
                code, out = run(script, '--root', self.root, *args, env=self.QUICK)
                self.assertEqual(code, 1, out)
                self.assertIn('다른 실행(wiki.py, dashboard.py)이 이 위키를 고치고 있어', out)
                self.assertIn('아무것도 바꾸지 않았습니다', out)
            self.assertEqual(snapshot(self.root), before)
            # 읽기만 하는 명령은 잠깐 기다려 보고, 끝나지 않으면 그냥 읽어 답한다
            for args in (['check'], ['list'], ['renumber', 'REQ-001', '--dry-run']):
                code, out = run(WIKI, '--root', self.root, *args, env=self.QUICK)
                self.assertEqual(code, 0, out)
            # 다른 프로젝트의 위키는 기다리지 않는다
            code, out = run(WIKI, '--root', self.vault, 'init', '--project', '둘째', '--categories', '가,나', env=self.QUICK)
            self.assertEqual(code, 0, out)
            code, out = run(WIKI, '--root', os.path.join(self.vault, '둘째'), 'new', 'REQ', '다른 위키의 문서', '--category', '가',
                            env=self.QUICK)
            self.assertEqual(code, 0, out)
        finally:
            tool.release_lock(held)
        self.assertFalse(os.path.exists(self.lock))
        self.assertTrue(self.new('REQ', '회원 가입', '--category', '회원').endswith('REQ-002_회원-가입.md'))   # 풀리면 된다

    def test_a_lock_file_left_behind_does_not_block_the_next_run(self):
        # 실행이 죽으면 운영체제가 잠금을 풀지만 파일은 남을 수 있다. 남은 파일은 다음 실행을 막지 않고, 그 실행이 지운다
        for args in (['check'], ['new', 'SCR', '가입 화면', '--related', 'REQ-001', '--category', '회원']):
            write(self.lock, '')
            code, out = run(WIKI, '--root', self.root, *args, env=self.QUICK)
            self.assertEqual(code, 0, out)
            self.assertFalse(os.path.exists(self.lock))
        write(self.lock, '')
        self.dashboard()
        self.assertFalse(os.path.exists(self.lock))

    def test_dashboard_and_init_do_not_wait_for_the_runs_they_start(self):
        # dashboard.py 는 build 를, init 은 dashboard.py 를 부른다. 부른 쪽이 잠근 것을 불린 쪽이 다시 기다리면 끝나지 않는다
        code, out = run(DASH, '--root', self.root, env=self.QUICK)
        self.assertEqual(code, 0, out)
        self.assertIn('갱신: DASHBOARD.md (문서 1건)', out)
        os.remove(os.path.join(self.root, '_templates', 'REQ.md'))
        code, out = run(WIKI, '--root', self.root, 'init', env=self.QUICK)
        self.assertEqual(code, 0, out)
        self.assertIn('만듦: _templates/REQ.md', out)
        self.assertIn('갱신: DASHBOARD.md', out)

    def edited_meanwhile(self, every_time):
        """build 가 문서를 읽은 뒤, 쓰기 전에 다른 곳에서 두 문서를 고치게 해 놓고 build 를 돌린다. (종료 코드, 출력, 다시 읽은 횟수)"""
        tool = load_tool()
        tool.set_root(self.root)
        self.req = os.path.join(self.root, '02-요구사항', 'REQ-001_회원-관리.md')
        self.scr = self.new('SCR', '가입 화면', '--category', '회원')
        # build 가 고칠 것을 만든다. 화면 문서에 요구사항 번호를 적으면 그 줄이 링크가 되고 두 문서의 연결 표가 바뀐다
        write(self.scr, read(self.scr) + '\nREQ-001 을 구현한다.\n')
        real, reads = tool.analyze, []

        def analyze(cfg, types):
            result = real(cfg, types)
            reads.append(1)
            if every_time or len(reads) == 1:
                write(self.req, read(self.req) + '\n%d번째로 다른 에이전트가 요구사항에 쓴 줄.\n' % len(reads))
                write(self.scr, read(self.scr) + '\n%d번째로 사람이 화면에 쓴 줄.\n' % len(reads))
            return result

        tool.analyze = analyze
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            code = tool.run(write=True)
        return code, shown.getvalue(), len(reads)

    def test_build_keeps_what_was_written_while_it_was_running(self):
        code, out, reads = self.edited_meanwhile(every_time=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(reads, 2)                                    # 바뀐 것을 알아채고 처음부터 다시 읽었다
        self.assertIn('1번째로 다른 에이전트가 요구사항에 쓴 줄.', read(self.req))
        self.assertIn('1번째로 사람이 화면에 쓴 줄.', read(self.scr))
        self.assertIn('[REQ-001](../02-요구사항/REQ-001_회원-관리.md) 을 구현한다.', read(self.scr))   # build 가 할 일도 했다
        self.assertIn('[SCR-001 가입 화면](../04-화면/SCR-001_가입-화면.md)', read(self.req))
        self.assertNotIn('그대로 두었습니다', out)
        code, out = self.wiki('check')
        self.assertEqual(code, 0, out)
        self.assertNotIn('build를 실행하면', out)

    def test_build_gives_up_on_a_file_that_keeps_changing_and_says_so(self):
        code, out, reads = self.edited_meanwhile(every_time=True)
        self.assertEqual(code, 1, out)
        self.assertEqual(reads, 3)
        self.assertIn('다른 곳에서 고친 파일이 있어 그 파일은 그대로 두었습니다: ', out)
        self.assertIn('04-화면/SCR-001_가입-화면.md', out)
        for n in (1, 2, 3):                                           # 끼어든 글은 하나도 사라지지 않았다
            self.assertIn('%d번째로 다른 에이전트가 요구사항에 쓴 줄.' % n, read(self.req))
            self.assertIn('%d번째로 사람이 화면에 쓴 줄.' % n, read(self.scr))
        code, out = self.wiki('build')                                # 고치는 일이 끝난 뒤 다시 실행하면 마무리된다
        self.assertEqual(code, 0, out)
        self.assertIn('[REQ-001](../02-요구사항/REQ-001_회원-관리.md) 을 구현한다.', read(self.scr))

    def test_renumber_does_not_start_when_a_file_changed_after_it_planned(self):
        tool = load_tool()
        tool.set_root(self.root)
        scr = self.new('SCR', '가입 화면', '--related', 'REQ-001', '--category', '회원')
        cfg, types = tool.load_config()
        docs = tool.scan(types)
        plan, why = tool.plan_renumber(docs, next(d for d in docs if d.id == 'REQ-001'), 'REQ-002')
        self.assertEqual(why, '')
        write(scr, read(scr) + '\n무엇을 고칠지 계산한 뒤에 누가 쓴 줄.\n')
        before = snapshot(self.root)
        why = tool.apply_renumber(plan)
        self.assertIn('다른 곳에서 바뀐 파일이 있어 아무것도 바꾸지 않았습니다: 04-화면/SCR-001_가입-화면.md', why)
        self.assertEqual(snapshot(self.root), before)

    def test_a_file_that_is_not_utf8_is_reported_instead_of_crashing(self):
        odd = os.path.join(self.root, '02-요구사항', 'REQ-005_옛-편집기로-쓴-문서.md')
        with open(odd, 'wb') as f:
            f.write('---\nid: REQ-005\ntitle: 옛 편집기로 쓴 문서\n---\n\n본문\n'.encode('cp949'))
        before = snapshot(self.root)[os.path.join('02-요구사항', 'REQ-005_옛-편집기로-쓴-문서.md')]
        for command in ('check', 'build', 'list'):
            code, out = self.wiki(command)
            self.assertNotIn('Traceback', out)
            if command != 'list':
                self.assertEqual(code, 1, out)
                self.assertIn('[오류] 02-요구사항/REQ-005_옛-편집기로-쓴-문서.md: UTF-8로 읽을 수 없는 파일입니다', out)
        with open(odd, 'rb') as f:
            self.assertEqual(f.read(), before)                        # 읽지 못한 파일은 건드리지 않는다
        # 읽지 못했어도 그 파일 이름의 번호는 쓴 것으로 친다. 나중에 읽히게 됐을 때 번호가 겹치지 않게
        self.assertTrue(self.new('REQ', '회원 탈퇴', '--category', '회원').endswith('REQ-006_회원-탈퇴.md'))


class KeepWhatWasWrittenTest(WikiCase):
    """build 와 renumber 가 사람이 쓴 것을 바꾸지 않는지."""

    def test_links_that_do_not_go_to_a_document_are_left_alone(self):
        req = self.new('REQ', '회원 가입', '--category', '회원')
        scr = self.new('SCR', '가입 화면', '--related', 'REQ-001', '--category', '회원')
        write(os.path.join(self.root, '첨부', 'flow.png'), 'x')
        lines = ['![REQ-001 흐름도](../첨부/flow.png)',
                 '[REQ-001 이슈](https://example.com/issue/1)',
                 '[REQ-001 흐름 파일](../첨부/flow.png)']
        write(scr, read(scr) + '\n' + '\n\n'.join(lines) + '\n\n[REQ-001 수용 기준](../02-요구사항/옛-이름.md#수용-기준)\n')
        code, out = self.wiki('build')
        self.assertEqual(code, 0, out)
        text = read(scr)
        for line in lines:
            self.assertIn(line, text)
        # 문서로 가는 링크는 지금의 경로로 고치되, 문서 안의 위치는 남긴다
        self.assertIn('[REQ-001 수용 기준](../02-요구사항/%s#수용-기준)' % os.path.basename(req), text)
        code, out = self.wiki('build')
        self.assertIn('갱신한 파일 0개', out)

    def test_code_blocks_are_not_rewritten(self):
        self.new('REQ', '회원 가입', '--category', '회원')
        scr = self.new('SCR', '가입 화면', '--related', 'REQ-001', '--category', '회원')
        block = '\n'.join(['````md', '```', 'REQ-001 은 예시다', '```', '> [!links] 연결된 문서', '> | 종류 | 문서 |', '````'])
        write(scr, read(scr) + '\n' + block + '\n')
        code, out = self.wiki('build')
        self.assertEqual(code, 0, out)
        self.assertIn(block, read(scr))
        self.assertEqual(read(scr).count('> [!links]'), 2)   # 도구가 만든 표 하나와 코드 블록 안의 예시 하나

    def test_build_keeps_crlf_and_bom(self):
        self.new('REQ', '회원 가입', '--category', '회원')
        scr = self.new('SCR', '가입 화면', '--category', '회원')
        text = read(scr) + '\nREQ-001 을 따른다.\n'
        with open(scr, 'wb') as f:
            f.write(b'\xef\xbb\xbf' + text.replace('\n', '\r\n').encode('utf-8'))
        code, out = self.wiki('build')
        self.assertEqual(code, 0, out)
        with open(scr, 'rb') as f:
            raw = f.read()
        self.assertIn('[REQ-001]('.encode('utf-8'), raw)
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(raw.count(b'\n'), raw.count(b'\r\n'))

    def test_renumber_leaves_the_other_document_with_the_same_file_name(self):
        first = self.new('REQ', '주문 취소', '--category', '주문')
        other = os.path.join(os.path.dirname(first), '팀B', os.path.basename(first))
        write(other, read(first))
        code, out = self.wiki('renumber', os.path.relpath(other, self.root).replace(os.sep, '/'))
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(first), out)
        self.assertIn('id: REQ-001', read(first))
        self.assertFalse(os.path.exists(other))
        moved = os.path.join(os.path.dirname(other), os.path.basename(first).replace('REQ-001', 'REQ-002'))
        self.assertIn('id: REQ-002', read(moved))


class BrokenInputTest(WikiCase):
    def test_half_merged_wiki_json_is_explained_instead_of_a_traceback(self):
        path = os.path.join(self.root, 'wiki.json')
        write(path, '<<<<<<< HEAD\n' + read(path) + '=======\n{}\n>>>>>>> theirs\n')
        for code, out in (self.wiki('check'), self.wiki('build'), run(DASH, '--root', self.root)):
            self.assertEqual(code, 1, out)
            self.assertNotIn('Traceback', out)
            self.assertIn('wiki.json 을 읽을 수 없습니다', out)
            self.assertIn('합치다 만 흔적', out)

    def test_init_does_not_make_a_wiki_inside_a_wiki(self):
        code, out = run(WIKI, '--root', self.root, 'init', '--project', '다른것', '--categories', '회원')
        self.assertEqual(code, 1, out)
        self.assertIn('이미 있는 위키 폴더', out)
        self.assertFalse(os.path.exists(os.path.join(self.root, '다른것')))

    def test_output_cut_off_by_the_reader_is_not_a_traceback(self):
        self.new('REQ', '회원 가입', '--category', '회원')
        done = subprocess.Popen([sys.executable, '-B', WIKI, '--root', self.root, 'list'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        done.stdout.close()   # 받는 쪽이 먼저 닫는다 (| head 로 자른 것과 같다)
        err = done.stderr.read().decode('utf-8', errors='replace')
        done.stderr.close()
        self.assertEqual(done.wait(), 0, err)
        self.assertNotIn('Traceback', err)


class ArenaTest(unittest.TestCase):
    """시안 검사기. 틀(mockup.html)의 예시만 바꾼 시안은 통과해야 한다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='wikidocs-test-')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def mockup(self):
        """틀에서 예시 내용만 바꾼 시안. 틀의 안내 주석은 그대로 남아 있다."""
        text = read(MOCKUP)
        for old, new in (('<a href="SCR-000_다른-화면.html">SCR-000 다른 화면</a>', 'SCR-002 다른 화면'),
                         ('SCR-000 화면 이름', 'SCR-001 주문 화면'), ('화면 이름', '주문 화면'), ('2000-01-01', '2026-12-21'),
                         ('메시지 표의 문구를 그대로 적는다.', '수량을 확인해 주세요.'), ('영역 이름', '주문 정보'),
                         ('필수 입력 항목', '수량'), ('메시지 표의 도움말 문구.', '1개 이상'), ('오류가 나는 경우 보기', '오류 보기'),
                         ('처음 연 모습을 한 줄로.', '주문 화면을 연 모습.'), ('무엇을 해서 무엇이 달라졌는지 한 줄로.', '수량을 비우고 눌렀다.'),
                         ('끝난 뒤의 모습을 한 줄로.', '주문이 끝났다.'), ('이 항목이 어떻게 움직이는지 적는다.', '한 번에 하나만 고른다.')):
            self.assertIn(old, text)
            text = text.replace(old, new)
        return text

    def test_guide_comments_left_from_the_template_are_not_problems(self):
        for n, label in ((1, '한 단'), (2, '두 단')):
            write(os.path.join(self.tmp, 'candidate-%d' % n, '시안.html'), self.mockup())
            write(os.path.join(self.tmp, 'candidate-%d' % n, '설명.md'), label + '\n이유\n')
        code, out = run(ARENA, 'check', self.tmp)
        self.assertEqual(code, 0, out)
        self.assertIn('후보 2개 · 문제 있는 후보 0개', out)

    def test_single_file_check(self):
        path = os.path.join(self.tmp, 'SCR-001_주문-화면.html')
        write(path, self.mockup())
        code, out = run(ARENA, 'check', path)
        self.assertEqual(code, 0, out)
        self.assertIn('SCR-001_주문-화면.html · 통과', out)
        self.assertIn('상태: 기본 / 입력 오류 / 완료', out)
        write(path, self.mockup().replace('data-go="완료"', 'data-go="끝"'))
        code, out = run(ARENA, 'check', path)
        self.assertEqual(code, 1, out)
        self.assertIn("data-go 의 '끝' 는 상태 버튼에 없는 이름이다", out)

    def test_untouched_template_fails(self):
        path = os.path.join(self.tmp, '시안.html')
        write(path, read(MOCKUP))
        code, out = run(ARENA, 'check', path)
        self.assertEqual(code, 1, out)
        self.assertIn("틀의 예시 내용이 남아 있다: 'SCR-000'", out)


if __name__ == '__main__':
    unittest.main()

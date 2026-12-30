#!/usr/bin/env python3
"""화면 시안 후보를 검사하고, 그림을 찍고, 비교 페이지를 만든다.

    python arena.py check   <작업 폴더>                    # 후보마다 규칙을 지켰는지 검사
    python arena.py check   <시안 파일.html>               # 시안 파일 하나만 검사 (wiki-mockup으로 하나 만들었을 때)
    python arena.py shots   <작업 폴더> [--size 520,900]    # 후보의 상태마다 그림 두 장을 찍는다 (Chrome이나 Edge가 있어야 한다)
    python arena.py compare <작업 폴더> [--title "SCR-002 장바구니 화면"]   # 비교.html 을 만든다

작업 폴더는 위키 밖의 임시 폴더이고 모양은 이렇다.

    <작업 폴더>/
      candidate-1/시안.html   후보 에이전트가 만든 시안
      candidate-1/설명.md     첫 줄은 방향의 이름, 그 아래는 왜 이렇게 그렸는지
      candidate-1/그림/       shots 가 만든다. 상태마다 PNG 둘: 화면 첫 장(1_기본.png)과 페이지 전체(1_기본_전체.png)
      candidate-2/...
      비교.html               compare 가 만든다

check 는 문제가 있는 후보가 하나라도 있으면 1로 끝난다. 이 도구는 위키 폴더를 읽거나 고치지 않는다.
"""
import os, re, sys, json, html, shutil, subprocess, tempfile

sys.dont_write_bytecode = True
MOCKUP = '시안.html'
NOTE = '설명.md'
SHOTS = '그림'
FULL = '_전체'        # 페이지 전체를 찍은 그림의 이름 뒤에 붙는다
MAX_HEIGHT = 8000    # 페이지 전체 그림의 높이 상한(px)
COMPARE = '비교.html'
# wiki-mockup 틀(assets/mockup.html)의 예시 내용. 시안에 남아 있으면 안 된다.
LEFTOVER = ['SCR-000', '화면 이름', '필수 입력 항목', '영역 이름', '2000-01-01', '메시지 표의 문구를 그대로 적는다',
            '메시지 표의 도움말 문구', '오류가 나는 경우 보기', '처음 연 모습을 한 줄로', '달라졌는지 한 줄로', '끝난 뒤의 모습을 한 줄로',
            '이 항목이 어떻게 움직이는지 적는다']
# 틀에서 그대로 있어야 하는 줄. 없으면 공통 모양이나 상태 바꾸는 코드를 고친 것이다.
KEEP = ['시안 공통 모양. 모든 화면 시안이 같아 보이도록 이 부분은 고치지 않는다.', '상태 바꾸기. 이 부분은 고치지 않는다.']
EXTERNAL = re.compile(r'''(?:src|href)\s*=\s*["']\s*(?:https?:)?//|@import|<link\b''', re.I)
BROWSERS = ['chrome', 'google-chrome', 'chromium', 'msedge',
            r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
            r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
            r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
            '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def candidates(work):
    names = [n for n in os.listdir(work) if re.fullmatch(r'candidate-\d+', n) and os.path.isdir(os.path.join(work, n))]
    return sorted(names, key=lambda n: int(n.split('-')[1]))


def attr(text, name):
    return re.findall(r'\b%s\s*=\s*"([^"]*)"' % re.escape(name), text)


def markup(text):
    """주석과 <style>, <script>를 뺀 글. 틀의 안내 주석이나 CSS 선택자에 적힌 이름을 화면의 요소로 세지 않으려고 쓴다."""
    return re.sub(r'<style\b.*?</style>|<script\b.*?</script>|<!--.*?-->', '', text, flags=re.S | re.I)


def states_of(text):
    """상태 버튼의 이름. 태그 안의 것만 센다(CSS의 body[data-state="…"] 같은 선택자는 상태 버튼이 아니다)."""
    return re.findall(r'<[a-zA-Z][^<>]*\bdata-state\s*=\s*"([^"]*)"', text)


def label_of(work, name):
    """설명.md의 첫 줄(방향의 이름)과 나머지."""
    path = os.path.join(work, name, NOTE)
    if not os.path.exists(path):
        return '', ''
    lines = read(path).strip().splitlines()
    first = lines[0].lstrip('# ').strip() if lines else ''
    return first, '\n'.join(lines[1:]).strip()


def check_text(text):
    """시안 한 장의 문제 목록과 상태 이름. 상태 이름과 data-show, data-go는 주석을 뺀 화면에서만 센다."""
    problems = []
    body = markup(text)
    for s in LEFTOVER:
        if s in body:
            problems.append("틀의 예시 내용이 남아 있다: '%s'" % s)
    for s in KEEP:
        if s not in text:
            problems.append("틀의 공통 부분이 바뀌었다: '%s' 줄이 없다" % s)
    if EXTERNAL.search(re.sub(r'<!--.*?-->', '', text, flags=re.S)):
        problems.append('바깥 파일(CSS, 글꼴, 스크립트, 이미지)을 불러온다')
    states = states_of(body)
    if not states:
        problems.append('상태 버튼(data-state)이 없다')
    if len(set(states)) != len(states):
        problems.append('같은 이름의 상태 버튼이 둘 이상 있다')
    shown = [s.strip() for v in attr(body, 'data-show') for s in v.split(',')]
    for s in sorted(set(shown) - set(states)):
        problems.append("data-show 의 '%s' 는 상태 버튼에 없는 이름이다" % s)
    for s in sorted(set(attr(body, 'data-go')) - set(states)):
        problems.append("data-go 의 '%s' 는 상태 버튼에 없는 이름이다" % s)
    for s in states:
        if s not in shown:
            problems.append("상태 '%s' 에서만 보이는 요소(data-show)가 없다" % s)
    return problems, states


def check_one(work, name):
    path = os.path.join(work, name, MOCKUP)
    if not os.path.exists(path):
        return ['%s 이 없다' % MOCKUP], []
    problems, states = check_text(read(path))
    if not label_of(work, name)[0]:
        problems.append('%s 이 없거나 비어 있다' % NOTE)
    return problems, states


def cmd_check_file(path):
    """시안 파일 하나만 검사한다. 후보 폴더가 아니므로 설명.md와 후보끼리의 비교는 보지 않는다."""
    problems, states = check_text(read(path))
    print('%s · %s' % (os.path.basename(path), '통과' if not problems else '문제 %d건' % len(problems)))
    for p in problems:
        print('  - ' + p)
    if states:
        print('상태: ' + ' / '.join(states))
    return 1 if problems else 0


def cmd_check(work):
    names = candidates(work)
    if not names:
        print('후보 폴더(candidate-<번호>)가 없습니다: ' + work)
        return 1
    bad = 0
    seen = {}
    for name in names:
        problems, states = check_one(work, name)
        seen[name] = states
        print('%s · %s · %s' % (name, label_of(work, name)[0] or '(이름 없음)', '통과' if not problems else '문제 %d건' % len(problems)))
        for p in problems:
            print('  - ' + p)
        bad += bool(problems)
    # 상태는 화면 문서의 동작 표에서 나오므로 후보끼리 같아야 한다
    sets = {n: tuple(sorted(s)) for n, s in seen.items() if s}
    if len(set(sets.values())) > 1:
        print('후보마다 상태가 다릅니다. 상태는 화면 문서에서 나오므로 같아야 합니다.')
        for n, s in sets.items():
            print('  - %s: %s' % (n, ', '.join(s)))
    print('후보 %d개 · 문제 있는 후보 %d개' % (len(names), bad))
    return 1 if bad or len(set(sets.values())) > 1 else 0


def find_browser():
    for b in BROWSERS:
        found = b if os.path.isabs(b) and os.path.exists(b) else shutil.which(b)
        if found:
            return found
    return None


def run_browser(browser, args, timeout=60):
    """브라우저를 한 번 띄워 실행하고 표준 출력을 돌려준다. 실패하면 빈 문자열."""
    profile = tempfile.mkdtemp(prefix='arena-shot-')
    try:
        done = subprocess.run([browser, '--headless', '--disable-gpu', '--hide-scrollbars', '--user-data-dir=' + profile] + args,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
        return done.stdout.decode('utf-8', errors='replace')
    except (OSError, subprocess.TimeoutExpired):
        return ''
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def cmd_shots(work, size):
    """후보의 상태마다 그림 두 장을 찍는다. 화면 첫 장(--size 그대로)과 페이지 전체(높이를 재서 늘린 것)."""
    browser = find_browser()
    if not browser:
        print('Chrome이나 Edge를 찾지 못해 그림을 찍지 못했습니다.')
        return 1
    width, height = [int(v) for v in size.split(',')]
    done = 0
    for name in candidates(work):
        src = os.path.join(work, name, MOCKUP)
        if not os.path.exists(src):
            continue
        text = read(src)
        out_dir = os.path.join(work, name, SHOTS)
        os.makedirs(out_dir, exist_ok=True)
        for i, state in enumerate(states_of(markup(text)) or [''], 1):
            # 그 상태로 열리고, 페이지 높이를 <html data-arena-h>에 적어 두는 사본을 잠깐 만들어 찍는다
            go = 'setState(%s);' % json.dumps(state, ensure_ascii=False) if state else ''
            page = text.replace('</body>', '<script>%sdocument.documentElement.setAttribute("data-arena-h", '
                                           'document.documentElement.scrollHeight);</script></body>' % go)
            tmp = os.path.join(work, name, '_shot.html')
            with open(tmp, 'w', encoding='utf-8') as f:
                f.write(page)
            url = 'file:///' + os.path.abspath(tmp).replace(os.sep, '/')
            base = os.path.join(out_dir, '%d_%s' % (i, re.sub(r'[\\/:*?"<>|\s]+', '-', state) or '처음'))
            try:
                run_browser(browser, ['--screenshot=' + base + '.png', '--window-size=%d,%d' % (width, height), url])
                m = re.search(r'data-arena-h="(\d+)"', run_browser(browser, ['--window-size=%d,%d' % (width, height), '--dump-dom', url]))
                full = min(max(int(m.group(1)), height), MAX_HEIGHT) if m else 0
                if full > height:      # 한 장에 다 들어오면 전체 그림은 따로 찍지 않는다
                    run_browser(browser, ['--screenshot=' + base + FULL + '.png', '--window-size=%d,%d' % (width, full), url])
            finally:
                os.remove(tmp)
            if os.path.exists(base + '.png'):
                done += 1
                whole = '전체 그림 있음' if os.path.exists(base + FULL + '.png') else '첫 장에 다 들어옴' if m and full <= height else '전체 그림은 찍지 못함'
                print('찍음: %s.png (%s)' % (base, whole))
            else:
                print('찍지 못함: %s · %s' % (name, state or '처음'))
    return 0 if done else 1


PAGE = '''<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>@@TITLE@@ · 시안 비교</title>
<style>
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin: 0; display: flex; flex-direction: column; font: 14px/1.5 system-ui, "Malgun Gothic", "Apple SD Gothic Neo", sans-serif; color: #222; background: #ddd; }
  header { background: #222; color: #fff; padding: 8px 16px; display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
  header b { margin-right: 10px; }
  header button { font: inherit; padding: 3px 12px; border: 1px solid #888; background: #222; color: #fff; border-radius: 999px; cursor: pointer; }
  header button.on { background: #fff; color: #222; border-color: #fff; }
  header span { opacity: .7; font-size: 12px; margin-left: auto; }
  #stage { flex: 1; min-height: 0; display: flex; gap: 12px; padding: 12px; overflow: auto; }
  .cand { flex: 1 0 0; min-width: 0; display: flex; flex-direction: column; background: #fff; border: 1px solid #999; }
  body.all .cand { flex: 0 0 @@WIDTH@@px; }
  .cand[hidden] { display: none; }
  .cand h2 { margin: 0; padding: 6px 12px; font-size: 14px; background: #f0f0f0; border-bottom: 1px solid #999; }
  .cand h2 a { font-weight: normal; font-size: 12px; margin-left: 8px; }
  .cand pre { margin: 0; padding: 8px 12px; max-height: 9.5em; overflow: auto; white-space: pre-wrap; font: inherit; font-size: 13px; color: #444; border-bottom: 1px solid #ccc; }
  .cand iframe { flex: 1; min-height: 480px; width: 100%; border: 0; }
</style>
</head>
<body>
<header>
  <b>@@TITLE@@ · 시안 비교</b>
  @@BUTTONS@@
  <button data-pick="all">나란히</button>
  <span>후보마다 위의 상태 버튼을 눌러 경우를 하나씩 본다. 채택한 시안만 위키에 남는다.</span>
</header>
<div id="stage">
@@CANDS@@
</div>
<script>
  function pick(key) {
    document.body.classList.toggle("all", key === "all");
    document.querySelectorAll(".cand").forEach(function (c) { c.hidden = key !== "all" && c.dataset.key !== key; });
    document.querySelectorAll("header button").forEach(function (b) { b.classList.toggle("on", b.dataset.pick === key); });
  }
  document.querySelectorAll("header button").forEach(function (b) { b.addEventListener("click", function () { pick(b.dataset.pick); }); });
  pick(document.querySelector("header button").dataset.pick);
</script>
</body>
</html>
'''


def cmd_compare(work, title, size):
    names = [n for n in candidates(work) if os.path.exists(os.path.join(work, n, MOCKUP))]
    if not names:
        print('시안이 있는 후보가 없습니다: ' + work)
        return 1
    buttons, cands = [], []
    for name in names:
        n = name.split('-')[1]
        label, why = label_of(work, name)
        head = '후보 %s%s' % (n, ' · ' + label if label else '')
        src = '%s/%s' % (name, MOCKUP)
        buttons.append('<button data-pick="%s">%s</button>' % (n, html.escape(head)))
        cands.append('<section class="cand" data-key="%s"><h2>%s<a href="%s" target="_blank">따로 열기</a></h2>%s'
                     '<iframe src="%s" title="%s"></iframe></section>'
                     % (n, html.escape(head), src, '<pre>%s</pre>' % html.escape(why) if why else '', src, html.escape(head)))
    width = int(size.split(',')[0]) + 40
    page = (PAGE.replace('@@TITLE@@', html.escape(title)).replace('@@WIDTH@@', str(width))
            .replace('@@BUTTONS@@', '\n  '.join(buttons)).replace('@@CANDS@@', '\n'.join(cands)))
    out = os.path.join(work, COMPARE)
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(page)
    print('만듦: %s (후보 %d개)' % (out, len(names)))
    return 0


def option(args, name, default):
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + '='):
            return a.split('=', 1)[1]
    return default


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == 'check' and os.path.isfile(args[1]):
        return cmd_check_file(os.path.abspath(args[1]))
    if len(args) < 2 or args[0] not in ('check', 'shots', 'compare') or not os.path.isdir(args[1]):
        print(__doc__)
        return 2
    work = os.path.abspath(args[1])
    size = option(args, '--size', '520,900')
    if not re.fullmatch(r'\d+,\d+', size):
        print('--size 는 "폭,높이"로 적습니다. 예: 520,900')
        return 2
    if args[0] == 'check':
        return cmd_check(work)
    if args[0] == 'shots':
        return cmd_shots(work, size)
    return cmd_compare(work, option(args, '--title', '화면'), size)


if __name__ == '__main__':
    sys.exit(main())

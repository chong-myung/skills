#!/usr/bin/env python3
"""여러 에이전트가 같은 위키에서 같은 순간에 문서를 만들 때 번호가 겹치는지 눈으로 확인하는 시연.

    python tests/try_together.py              (저장소 맨 위에서 실행. 20초쯤 걸린다)
    python tests/try_together.py -n 12        한 번에 만들 문서 수 (기본 8)
    python tests/try_together.py --rounds 5   되풀이할 횟수 (기본 3)
    python tests/try_together.py --keep       임시 위키를 지우지 않고 경로를 알려 준다. 폴더를 열어 파일을 직접 볼 수 있다

임시 폴더에 볼트를 새로 만들어 같은 일을 두 가지로 해 본다. 실제 볼트는 읽지도 고치지도 않는다.

  1. 잠금을 끈 채로: 도구가 차례를 세우지 않으면 어떻게 되는지. new 여러 개가 같은 순간에 돈다
  2. 잠금을 켠 채로: 지금의 도구. 뒤에 온 new 가 앞의 것이 끝나기를 기다렸다가 다음 번호를 받는다

new 는 화면(SCR) 문서와 API 문서를 번갈아 만든다. 프로세스를 모두 띄워 도구를 읽게 해 놓고, 정한 시각에 한꺼번에
출발시킨다. 경쟁은 그때그때 달라서 1에서도 어쩌다 번호가 겹치지 않는 회차가 있다. 그래서 여러 번 되풀이한다.
2에서 번호가 겹치거나, 문서가 덜 만들어지거나, 명령이 오류로 끝나면 이 시연은 1로 끝난다.

잠금은 도구를 고치지 않고 끈다. 도구는 자기를 부른 실행이 이미 위키를 잠갔다는 표시(환경 변수)를 보면 다시 잠그지
않는데, 그 표시를 달아 실행하는 것이다. 번호가 겹친 것을 알아채면 멈추는 기능은 1에서도 켜져 있다. 그래서 1에서는
번호가 겹친 뒤에 온 new 가 문서를 만들지 않고 오류로 끝난다.
"""
import argparse
import atexit
import collections
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True   # 도구를 모듈로 불러올 때 플러그인 폴더에 __pycache__ 를 남기지 않는다

HERE = os.path.dirname(os.path.abspath(__file__))
WIKI = os.path.join(os.path.dirname(HERE), 'wikidocs', 'skills', 'wiki-docs', 'scripts', 'wiki.py')
KINDS = [('SCR', '화면'), ('API', '연동')]   # 화면 문서와 API 문서를 번갈아 만든다

# 도구를 읽어 놓고, 정한 시각까지 기다렸다가 실행하는 프로그램. 인수는 [출발 시각, wiki.py 경로, 도구에 줄 인수 …].
# 파이썬이 뜨고 도구를 읽는 데 걸리는 시간이 프로세스마다 달라도 new 는 같은 순간에 시작한다
STARTER = '''
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location('wiki_tool', sys.argv[2])
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
time.sleep(max(0.0, float(sys.argv[1]) - time.time()))
sys.argv = sys.argv[2:]
code = tool.main(sys.argv)
sys.stdout.flush()
sys.exit(code)
'''

# 오류로 끝난 new 의 출력에 있는 말과, 그것을 짧게 풀어 쓴 까닭
REASONS = (
    ('번호가 겹친 문서가 있어', '겹친 번호가 이미 있어 만들지 않음'),
    ('중복됩니다', '만들고 보니 같은 번호의 문서가 또 있음'),
    ('이을 문서가 없습니다', '다른 실행이 쓰고 있던 문서를 읽지 못함'),
    ('UTF-8로 읽을 수 없는', '다른 실행이 쓰고 있던 문서를 읽지 못함'),
    ('그대로 두었습니다', '다른 실행이 고친 파일을 덮어쓰지 않으려고 멈춤'),
    ('기다리다 멈췄습니다', '차례를 기다리다 멈춤'),
)

LEFT = []   # 끝날 때 지울 임시 폴더


def cleanup():
    for tmp in LEFT:
        shutil.rmtree(tmp, ignore_errors=True)


def load_tool():
    spec = importlib.util.spec_from_file_location('wiki_tool', WIKI)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def run(*args):
    done = subprocess.run([sys.executable, '-B', WIKI] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return done.returncode, done.stdout.decode('utf-8', errors='replace').replace('\r\n', '\n')


def why(out):
    """오류로 끝난 new 하나가 왜 그랬는지."""
    for mark, reason in REASONS:
        if mark in out:
            return reason
    first = next((line.strip() for line in out.split('\n') if line.strip()), '(출력 없음)')
    return '그 밖: ' + first[:80]


def one_round(tool, count, locked):
    """임시 볼트에 위키를 만들고 new 를 count 개 같은 순간에 실행한다. 폴더에 실제로 생긴 것을 읽어 돌려준다."""
    tmp = tempfile.mkdtemp(prefix='wikidocs-try-')
    LEFT.append(tmp)
    vault = os.path.join(tmp, 'vault')
    os.makedirs(os.path.join(vault, '.obsidian'))
    root = os.path.join(vault, '시험')
    code, out = run('--root', vault, 'init', '--project', '시험', '--categories', '회원')
    if code:
        raise SystemExit('임시 위키를 만들지 못했습니다:\n' + out)
    run('--root', root, 'new', 'REQ', '회원 관리', '--category', '회원')

    env = dict(os.environ)
    if not locked:
        env[tool.LOCK_ENV] = tool.path_key(root)   # "부른 쪽이 이미 잠갔다"는 표시. 이것을 본 도구는 잠그지 않고 돈다
    go_at = time.time() + 1.0 + 0.1 * count
    started = []
    for n in range(count):
        prefix, word = KINDS[n % len(KINDS)]
        started.append(subprocess.Popen(
            [sys.executable, '-B', '-c', STARTER, repr(go_at), WIKI, '--root', root, 'new', prefix, '%s %d' % (word, n + 1),
             '--related', 'REQ-001', '--category', '회원'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env))
    reasons = collections.Counter()
    for p in started:
        out = p.communicate()[0].decode('utf-8', errors='replace')
        if p.returncode != 0:
            reasons[why(out)] += 1

    # 도구가 한 말이 아니라, 폴더에 실제로 있는 파일의 머리말에서 번호를 읽는다
    tool.set_root(root)
    cfg, types = tool.load_config()
    made = []   # (번호, 위키 폴더부터의 파일 경로)
    for prefix, word in KINDS:
        folder = os.path.join(root, types[prefix]['folder'])
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.lower().endswith('.md') and not name.startswith('_'):
                with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as f:
                    found = re.search(r'^id:[ \t]*(\S+)', f.read(), re.M)
                made.append((found.group(1) if found else '(번호 없음)', types[prefix]['folder'] + '/' + name))
    counts = collections.Counter(doc_id for doc_id, path in made)
    check_code, out = run('--root', root, 'check')
    summary = next((line for line in out.split('\n') if line.startswith('문서 ')), out.strip().split('\n')[-1])
    clashed = sorted(doc_id for doc_id, n in counts.items() if n > 1)
    return {'tmp': tmp, 'root': root, 'made': made, 'reasons': reasons, 'failed': sum(reasons.values()),
            'check': summary, 'clashed': clashed,
            'wrong': bool(clashed) or len(made) != count or bool(reasons) or check_code != 0}


def show(result, count):
    """한 회차에 생긴 문서를 번호 순서로 보여 준다."""
    clashed = set(result['clashed'])
    for doc_id, path in sorted(result['made']):
        print('      %-8s %s%s' % (doc_id, path, '   <-- 번호가 겹침' if doc_id in clashed else ''))
    if len(result['made']) < count:
        print('      (만들려던 %d개 가운데 %d개는 생기지 않았습니다)' % (count, count - len(result['made'])))
    print('      check: ' + result['check'])


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description='같은 순간에 만든 문서의 번호가 겹치는지 임시 위키에서 확인한다')
    parser.add_argument('-n', type=int, default=8, help='한 번에 만들 문서 수 (기본 8)')
    parser.add_argument('--rounds', type=int, default=3, help='되풀이할 횟수 (기본 3)')
    parser.add_argument('--keep', action='store_true', help='임시 위키를 지우지 않고 경로를 알려 준다')
    args = parser.parse_args()
    tool = load_tool()
    atexit.register(cleanup)
    count, rounds = max(2, args.n), max(1, args.rounds)

    print('임시 폴더에 위키를 만들어, 화면·API 문서 %d개를 만드는 명령(new)을 같은 순간에 실행합니다. %d번씩 되풀이합니다.'
          % (count, rounds), flush=True)
    kept, clash_rounds, wrong_rounds = [], {}, {}
    for locked, title in ((False, '잠금을 끈 채로 (도구가 차례를 세우지 않으면)'),
                          (True, '잠금을 켠 채로 (지금의 도구)')):
        print()
        print('== ' + title, flush=True)
        picked = None   # 자세히 보여 줄 회차: 번호가 겹친 첫 회차. 없으면 어긋난 첫 회차, 그것도 없으면 첫 회차
        reasons = collections.Counter()
        clash_rounds[locked] = wrong_rounds[locked] = 0
        for r in range(rounds):
            result = one_round(tool, count, locked)
            result['round'] = r + 1
            reasons.update(result['reasons'])
            clash_rounds[locked] += bool(result['clashed'])
            wrong_rounds[locked] += result['wrong']
            print('  %d회차: 만들어진 문서 %d/%d · 겹친 번호 %s · 오류로 끝난 명령 %d개' % (
                r + 1, len(result['made']), count, ', '.join(result['clashed']) or '없음', result['failed']), flush=True)
            rank = (bool(result['clashed']), result['wrong'])
            if picked is None or rank > (bool(picked['clashed']), picked['wrong']):
                picked = result
        if reasons:
            print('    명령이 오류로 끝난 까닭 (%d번 합쳐서): %s' % (
                rounds, ' · '.join('%s %d개' % pair for pair in reasons.most_common())))
        print('    %d회차에 폴더에 생긴 문서:' % picked['round'])
        show(picked, count)
        if args.keep:
            LEFT.remove(picked['tmp'])
            kept.append((title, picked['root']))

    print()
    if clash_rounds[False]:
        print('잠금을 끈 채로는 %d번 가운데 %d번 같은 번호가 두 문서에 붙었습니다.' % (rounds, clash_rounds[False]))
    else:
        print('이번에는 잠금을 끈 채로도 번호가 겹치지 않았습니다. 경쟁은 그때그때 다릅니다. --rounds 를 늘려 다시 해 보세요.')
    if wrong_rounds[True]:
        print('잠금을 켠 채로도 %d번 가운데 %d번 어긋났습니다(번호가 겹쳤거나, 문서가 덜 만들어졌거나, 명령이 오류로 끝났습니다). '
              '도구에 문제가 있는 것입니다.' % (rounds, wrong_rounds[True]))
    else:
        print('잠금을 켠 채로는 %d번 모두 문서 %d개가 서로 다른 번호로 만들어졌습니다.' % (rounds, count))
    for title, root in kept:
        print()
        print('남겨 둔 임시 위키 - ' + title)
        print('  ' + root)
        print('  확인: python "%s" --root "%s" check' % (WIKI, root))
    if kept:
        print()
        print('다 보셨으면 위 폴더의 두 단계 위(wikidocs-try-… 폴더)를 지우면 됩니다.')
    return 1 if wrong_rounds[True] else 0


if __name__ == '__main__':
    sys.exit(main())

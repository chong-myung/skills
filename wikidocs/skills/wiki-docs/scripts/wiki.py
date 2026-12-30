#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wikidocs 위키 관리 도구 (Python 3.8 이상, 추가 설치 없음)

  wiki.py init  --root <볼트> --project <프로젝트 이름> --categories <분류,분류,...>
                                              볼트 아래에 프로젝트 폴더를 만들고 위키 뼈대와 대시보드를 만든다.
                                              프로젝트 이름과 분류는 꼭 줘야 한다 (있는 파일은 건드리지 않음)
  wiki.py new REQ "이메일 회원가입"            새 문서 만들기 (번호 자동 부여) 후 build
        [--related SCR-001,API-001] [--status 초안] [--parent REQ-003]
        [--category 대출,통계] [--type 비기능] [--priority 상]
  wiki.py build                               ID 자동 링크, 문서 위쪽의 연결 표, INDEX/TRACE 갱신
  wiki.py check                               검사만 하고 파일은 바꾸지 않음
  wiki.py list [검색어 ...]                    문서 목록 (ID, 상태, 제목, 경로, 참조)
  wiki.py renumber <문서 파일> [...] [--dry-run]
                                              문서에 새 번호를 준다. 파일 이름, 같은 이름의 첨부, 그 문서를 가리키던
                                              곳까지 함께 고친 뒤 build. 두 사람이 같은 번호로 문서를 만들었을 때 쓴다

위키 위치는 --root 로 지정한다. 생략하면 현재 폴더에서 위로 올라가며 wiki.json 이 있는 폴더를 찾는다.

여러 사람이 각자 컴퓨터에서 문서를 만들면 같은 번호가 두 문서에 붙을 수 있다. 번호가 겹친 문서가 있으면
build 와 new 는 아무것도 고치지 않고 겹친 문서와 푸는 법을 알려 준다. 겹친 채로 링크를 다시 쓰면 그 번호를
적은 문서가 어느 쪽을 뜻했는지 알 길이 없어지기 때문이다. 푸는 일은 renumber 가 한다.

한 폴더의 위키를 고치는 실행은 한 번에 하나만 돈다. 여러 에이전트나 여러 창에서 new 를 같은 순간에 실행해도
뒤의 것이 앞의 것이 끝나기를 기다렸다가 다음 번호를 받는다. 도는 동안 위키 폴더에 .~wiki-lock.tmp 라는 빈 파일이
있고 끝나면 없어진다. 기다리는 시간은 60초까지이고 환경 변수 WIKIDOCS_LOCK_WAIT(초)로 바꾼다. 다른 컴퓨터에 있는
사본에서 만든 문서와 번호가 겹치는 것은 이것으로 막지 못한다. 그것은 위 문단의 일이다.

옵시디언 볼트 하나에 프로젝트 폴더가 여럿 있을 수 있고, 프로젝트 폴더 하나가 위키 하나다
(wiki.json 과 문서 폴더가 그 안에 있다). 문서 ID는 프로젝트마다 따로 매긴다.

도구는 wikidocs 플러그인의 skills/wiki-docs/scripts/ 에만 있다. 위키 폴더에 복사하지 않으며, 위키에 tools/ 폴더가
남아 있어도 그 안의 도구는 쓰지 않는다. 같은 폴더의 dashboard.py 가 이 파일을 import 해서
set_root, find_root, load_config, analyze 와 문서 객체(Doc)를 쓰므로, 이 함수들의 모양을 바꿀 때는
dashboard.py 도 함께 고친다.
"""
import argparse
import contextlib
import datetime
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from urllib.parse import quote, unquote

try:
    import msvcrt            # 윈도우의 파일 잠금
except ImportError:
    msvcrt = None
try:
    import fcntl             # 맥·리눅스의 파일 잠금
except ImportError:
    fcntl = None

SCRIPT_PATH = os.path.abspath(__file__)
SCRIPT_DIR = os.path.dirname(SCRIPT_PATH)

ROOT = CONFIG_PATH = COUNTER_PATH = OLD_COUNTER_PATH = TEMPLATE_DIR = INDEX_PATH = TRACE_PATH = None

# 연결 표: "> [!links]"로 시작하는 콜아웃 한 덩어리. build 때마다 새로 만든다.
# 두 사람의 변경을 깃으로 합치다 이 표 안에서 충돌이 나면 충돌 표시(<<<<<<<, =======, >>>>>>>)가 표에 끼어든다.
# 양쪽 내용이 모두 표의 줄(>로 시작)뿐인 충돌은 표의 일부로 보고 함께 걷어 낸다. 어차피 다시 만드는 곳이다.
# 표 밖의 글이 섞인 충돌은 건드리지 않는다. 그것은 analyze 가 오류로 알려 사람이 정리하게 한다.
LINKS_TITLE = "> [!links]"
_ROWS = r"(?:\n>[^\n]*)*"
_CLASH = r"%s(?:\n\|{7}[^\n]*%s)?\n=======%s\n>>>>>>>[^\n]*" % (_ROWS, _ROWS, _ROWS)   # 충돌 표시의 첫 줄 다음부터 끝 줄까지
LINKS_RE = re.compile(r"\n*^(?:<<<<<<<[^\n]*\n> \[!links\][^\n]*%s|> \[!links\][^\n]*)(?:\n(?:<<<<<<<[^\n]*%s|>[^\n]*))*[ \t]*\n*"
                      % (_CLASH, _CLASH), re.M)
MERGE_MARK = re.compile(r"^(?:<<<<<<<|>>>>>>>)(?: |$)")   # 합치다 만 흔적이 남은 줄
# 예전 형식(문서 맨 아래의 "연결된 문서" 목록). 남아 있으면 지운다.
AUTO_RE = re.compile(r"\n*<!-- AUTO-LINKS:START.*?<!-- AUTO-LINKS:END -->[ \t]*\n*", re.S)
FM_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*\n?", re.S)
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
CODE_SPAN_RE = re.compile(r"(`[^`\n]*`)")
# 링크의 대상: <…>로 감싼 것(공백·괄호가 들어도 된다)이거나, 짝이 맞는 괄호 한 겹까지 든 경로다.
LINK_TARGET = r"(?:<[^<>\n]*>(?:[ \t]+\"[^\"\n]*\")?|(?:[^()\n]|\([^()\n]*\))*)"
LINK = r"\[([^\]\n]*)\]\((" + LINK_TARGET + r")\)"
HTML_COMMENT_LINE = re.compile(r"^\s*<!--.*-->\s*$")
EMBED_BLOCK = "html-embed"   # 화면 문서에 시안을 끼워 넣는 코드 블록. 첫 줄이 볼트 맨 위부터의 파일 경로다
LINK_FOLD = 12   # 연결된 문서가 이보다 많으면 연결 표를 접어 둔다
STATUS_CLASS = {"초안": "draft", "검토중": "review", "확정": "done", "폐기": "dropped"}
# 아래 네 값은 dashboard.py도 가져다 쓴다
PRIORITIES = ["상", "중", "하"]   # 요구사항의 우선순위
CONFIRMED = "확정"               # 이 상태의 문서에 열린 미결 사항이나 확인받지 않은 가정이 남아 있으면 check가 경고한다
DROPPED = "폐기"                 # 더 쓰지 않는 문서의 상태. 대시보드 집계에서 뺀다
OPEN = "열림"                    # 미결 사항 표의 상태 칸에서 아직 답이 없다는 값
ASSUMED = "가정"                 # 같은 칸에서, 추정한 답으로 문서를 썼고 아직 확인받지 않았다는 값
DASHBOARD_FILE = "DASHBOARD.md"  # dashboard.py가 만드는 파일
STALE_AFTER = 60                 # 초. 대시보드를 만들고 이보다 더 지나서 고친 문서가 있으면 대시보드가 낡았다고 본다
GENERATED = ("INDEX.md", "TRACE.md", DASHBOARD_FILE, "WBS.md")   # 도구가 통째로 다시 만드는 파일 (위키 폴더 바로 아래)
# 아래 둘은 renumber 가 쓴다
REF_KEYS = ("related", "parent")                                  # 머리말에서 다른 문서의 ID를 적는 항목
TEXT_FILES = (".md", ".html", ".htm", ".txt", ".svg", ".canvas")  # 옛 번호와 옛 파일 이름을 찾아 고치는 파일
GENERATED_NOTE = "> 자동 생성 파일입니다. wikidocs 플러그인의 `wiki.py build`를 실행하면 갱신됩니다. 직접 고치지 마세요."
# 아래는 한 위키를 한 번에 한 실행만 고치게 하는 잠금에 쓴다 (dashboard.py도 같은 잠금을 잡는다)
LOCK_FILE = ".~wiki-lock.tmp"          # 위키 폴더에 두는 빈 파일. 도는 동안만 있다. 동기화 도구가 임시 파일로 보고 넘기는 이름이다
LOCK_AT = 1 << 30                      # 윈도우에서 잠그는 자리. 빈 파일의 0번째 바이트를 잠그면 그 파일을 읽어 보는 다른 프로그램(동기화 도구, 백신)이 거부당한다
LOCK_ENV = "WIKIDOCS_LOCK"             # 이 실행이 부른 실행(dashboard.py가 부른 build)에게 "이미 잠갔다"고 알리는 환경 변수
LOCK_WAIT_ENV = "WIKIDOCS_LOCK_WAIT"   # 기다릴 시간(초)을 바꾸는 환경 변수
LOCK_WAIT = 60                         # 초. 다른 실행이 끝나기를 이만큼 기다린다
READ_WAIT = 10                         # 초. 읽기만 하는 명령은 이만큼만 기다리고 그냥 읽는다
BUILD_TRIES = 3                        # build가 쓰려는 파일이 그사이 다른 곳에서 바뀌었을 때 다시 계산해 보는 횟수


# ---------------------------------------------------------------- 공통

def set_root(root):
    global ROOT, CONFIG_PATH, COUNTER_PATH, OLD_COUNTER_PATH, TEMPLATE_DIR, INDEX_PATH, TRACE_PATH
    ROOT = os.path.abspath(root)
    CONFIG_PATH = os.path.join(ROOT, "wiki.json")
    COUNTER_PATH = os.path.join(ROOT, "counters.json")
    # 예전에는 위키의 tools/ 안에 두었다. 남아 있으면 번호가 겹치지 않게 읽기만 한다.
    OLD_COUNTER_PATH = os.path.join(ROOT, "tools", "counters.json")
    TEMPLATE_DIR = os.path.join(ROOT, "_templates")
    INDEX_PATH = os.path.join(ROOT, "INDEX.md")
    TRACE_PATH = os.path.join(ROOT, "TRACE.md")


def find_root(explicit):
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    cur = os.getcwd()
    while True:
        if os.path.exists(os.path.join(cur, "wiki.json")):
            return cur
        nxt = os.path.dirname(cur)
        if nxt == cur:
            return None
        cur = nxt


def read_text(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_like(path, text):
    """이미 있는 파일은 원래의 BOM과 줄바꿈(\\r\\n) 꼴 그대로 쓴다. 겉모양이 바뀌면 깃이 파일 전체를 바뀐 것으로 본다."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    bom, crlf = raw.startswith(b"\xef\xbb\xbf"), b"\r\n" in raw
    if not (bom or crlf):
        return write_text(path, text)
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + text.replace("\n", "\r\n" if crlf else "\n").encode("utf-8"))


UNREAD = object()   # 읽을 수 없는 파일의 "글". 어떤 글과도 같지 않다


def text_now(path):
    """파일에 지금 든 글. 파일이 없으면 None, 읽을 수 없으면 UNREAD."""
    try:
        return read_text(path)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return UNREAD


# ---------------------------------------------------------------- 한 번에 하나씩
#
# 한 폴더의 위키를 고치는 실행이 겹치면 두 실행이 같은 번호를 받고, 한쪽이 쓰고 있는 파일을 다른 쪽이 읽는다.
# 에이전트 여럿이 함께 돌거나 창을 둘 열어 쓸 때 생기는 일이다. 그래서 위키를 고치는 명령은 위키 폴더의 잠금 파일을
# 잡고 돌고, 뒤에 온 실행은 앞의 것이 끝나기를 기다린다. 잠금은 운영체제가 쥐고 있어서 실행이 죽으면 저절로 풀린다.
# 남은 잠금 파일이 다음 실행을 막는 일은 없다. 읽기만 하는 명령은 잠금 파일이 있을 때만(누가 고치고 있을 때만)
# 기다린다. 잠금 파일을 만들 수 없거나 잠금을 받지 않는 곳에서는 잠그지 않고 그대로 돈다.

class Busy(Exception):
    """다른 실행이 끝나기를 기다리다 그만뒀다."""

    def __str__(self):
        return ("다른 실행(wiki.py, dashboard.py)이 이 위키를 고치고 있어 %g초를 기다리다 멈췄습니다. 아무것도 바꾸지 않았습니다. "
                "그 실행이 끝난 뒤 다시 실행하세요." % self.args[0])


def lock_wait():
    try:
        return max(0.0, float(os.environ.get(LOCK_WAIT_ENV, "")))
    except ValueError:
        return float(LOCK_WAIT)


def _try_lock(fd):
    """연 파일을 잠근다. 잠갔으면 True, 다른 실행이 잠그고 있으면 False. 잠금을 받지 않는 곳이면 OSError 가 그대로 난다."""
    try:
        if msvcrt:
            os.lseek(fd, LOCK_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK):
            return False
        raise
    return True


def _still_there(fd, path):
    """잠근 파일이 지금도 그 이름으로 있는가. 앞 실행이 끝나며 지운 파일을 잡았으면 아니다 (윈도우 밖에서만 생기는 일)."""
    try:
        mine, named = os.fstat(fd), os.stat(path)
    except OSError:
        return False
    return (mine.st_dev, mine.st_ino) == (named.st_dev, named.st_ino)


def acquire_lock(root, write=True, wait=None):
    """위키 폴더를 잠그고, 풀 때 release_lock 에 넘길 값을 돌려준다. 잠그지 않았으면 None 을 돌려준다.

    write 가 참이면 위키를 고치는 실행이다. 잠금 파일을 만들어 잡고, wait 초를 기다려도 못 잡으면 Busy 를 낸다.
    거짓이면 읽기만 하는 실행이다. 잠금 파일이 없으면(고치는 실행이 없으면) 잡지 않고, 기다리다 못 잡으면 그냥 읽는다.
    """
    if not (msvcrt or fcntl):
        return None
    if wait is None:
        wait = lock_wait()
    if not write:
        wait = min(wait, READ_WAIT)
    path = os.path.join(root, LOCK_FILE)
    flags = os.O_RDWR | os.O_CREAT if write else os.O_RDONLY
    deadline = time.monotonic() + wait
    odd = 0   # 잠그지도, 다른 실행에 막히지도 않은 채 헛돈 횟수
    while True:
        waiting = False
        try:
            fd = os.open(path, flags, 0o666)
        except FileNotFoundError:
            return None          # 읽는 실행: 고치고 있는 실행이 없다. 쓰는 실행: 위키 폴더가 없다
        except PermissionError:
            fd = None            # 윈도우에서 앞 실행이 이 파일을 지우는 순간이거나, 쓸 수 없는 폴더다
        except OSError:
            return None
        if fd is not None:
            try:
                got = _try_lock(fd)
            except OSError:
                os.close(fd)
                return None      # 잠금을 받지 않는 파일 시스템
            if got and (msvcrt or _still_there(fd, path)):
                return fd, path
            os.close(fd)
            waiting = not got
        odd = 0 if waiting else odd + 1
        if odd > 40:
            return None          # 이 폴더에서는 잠금 파일을 쓸 수 없다고 본다
        if time.monotonic() >= deadline:
            if write:
                raise Busy(wait)
            return None
        time.sleep(0.05)


def release_lock(held):
    if held is None:
        return
    fd, path = held
    if msvcrt:
        try:
            os.lseek(fd, LOCK_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        os.close(fd)
        try:
            # 윈도우는 열려 있는 파일을 지우지 못한다. 기다리던 실행이 열어 두었으면 파일이 남고, 그 실행이 끝나며 지운다
            os.unlink(path)
        except OSError:
            pass
    else:
        try:
            # 잡은 채로 지운다. 이 파일을 열고 기다리던 실행은 잠근 뒤 이름이 사라진 것을 보고 새 파일로 다시 잡는다
            os.unlink(path)
        except OSError:
            pass
        os.close(fd)


@contextlib.contextmanager
def locked(root, write=True):
    """위키 폴더를 잠근 채로 일을 한다. 못 잠그면 Busy 가 난다.

    이 실행을 부른 실행이 이미 잠갔으면(dashboard.py 가 부른 build, init 이 부른 dashboard.py) 다시 잠그지 않는다.
    """
    key = path_key(root)
    if os.environ.get(LOCK_ENV) == key:
        yield
        return
    held = acquire_lock(root, write)
    if held is not None:
        os.environ[LOCK_ENV] = key
    try:
        yield
    finally:
        if held is not None:
            os.environ.pop(LOCK_ENV, None)
        release_lock(held)


def load_config():
    """wiki.json 을 읽는다. 읽을 수 없으면 까닭을 알리고 끝낸다. 어느 명령도 이 파일 없이는 돌 수 없다."""
    try:
        text = read_text(CONFIG_PATH)
        cfg = json.loads(text)
        types = {}
        for t in cfg["types"]:
            types[t["prefix"]] = t
            t["folder"]
        return cfg, types
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("[오류] wiki.json 을 읽을 수 없습니다: " + CONFIG_PATH)
        try:
            marked = [n for n, line in enumerate(text.split("\n"), 1) if MERGE_MARK.match(line)]
        except NameError:
            marked = []
        if marked:
            print("  %d번째 줄에 두 사람의 변경을 합치다 만 흔적(<<<<<<<, >>>>>>>)이 남아 있습니다. 양쪽 내용을 정리하고 그 줄들을 지우세요." % marked[0])
        elif isinstance(e, (KeyError, TypeError)):
            print("  types 의 종류마다 prefix 와 folder 가 있어야 합니다.")
        else:
            print("  " + str(e))
        print("  아무것도 바꾸지 않았습니다. 이 파일을 고친 뒤 다시 실행하세요.")
        sys.exit(1)


def unquote_value(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        if value[0] == '"':
            value = re.sub(r'\\(["\\])', r"\1", value[1:-1])   # \" 와 \\ 를 되돌린다 (yaml_text 가 쓰는 꼴)
        else:
            value = value[1:-1].replace('\\"', '"')
    return value


def yaml_text(value):
    """사람이 쓴 글(제목 등)을 머리말 값으로 적을 꼴로 바꾼다.

    그대로 적으면 YAML이 다르게 읽는 글은 큰따옴표로 감싼다. 예를 들어 `주문: 결제`는 값 안의
    ': ' 때문에 머리말 전체를 못 읽게 만들고, `결제 #1`은 '#' 뒤가 주석으로 잘린다.
    """
    if value == "":
        return ""
    plain = (value == value.strip()
             and not re.search(r'[:#"\[\]{}]', value)
             and not re.match(r"[-?!&*|>'%@`,]", value)
             and value.lower() not in ("true", "false", "null", "yes", "no", "on", "off", "~")
             and not re.fullmatch(r"[-+.\d][\d.,_:eE+\-]*", value))
    return value if plain else '"%s"' % value.replace("\\", "\\\\").replace('"', '\\"')


def fence_next(line, fence):
    """코드 블록을 여닫는 줄인지 본다. (여닫는 줄인가, 이 줄 다음의 상태)를 돌려준다.

    상태는 블록 밖이면 None, 안이면 (연 글자, 연 길이)다. 블록은 연 것과 같은 글자로, 같거나 더 길게 적은 줄만 닫는다.
    백틱 네 개로 연 블록 안의 ``` 줄은 그 블록의 내용이다.
    """
    m = FENCE_RE.match(line)
    if not m:
        return False, fence
    mark, rest = m.group(1), m.group(2)
    if fence is None:
        if mark[0] == "`" and "`" in rest:    # ```코드``` 처럼 한 줄에 적은 것은 블록을 열지 않는다
            return False, None
        return True, (mark[0], len(mark))
    if mark[0] == fence[0] and len(mark) >= fence[1] and not rest.strip():
        return True, None
    return False, fence


def fence_spans(text):
    """글에서 코드 블록이 차지하는 (시작, 끝) 자리의 목록."""
    spans, fence, pos, start = [], None, 0, 0
    for line in text.split("\n"):
        hit, after = fence_next(line, fence)
        if hit and fence is None:
            start = pos
        elif hit:
            spans.append((start, pos + len(line)))
        fence = after
        pos += len(line) + 1
    if fence is not None:
        spans.append((start, len(text)))
    return spans


def tool_blocks(regex, text):
    """regex에 걸린 덩어리 가운데 코드 블록 밖의 것. 코드 블록 안에 예시로 적은 연결 표는 사람이 쓴 글이다."""
    spans = fence_spans(text)
    for m in regex.finditer(text):
        at = m.start() + len(m.group(0)) - len(m.group(0).lstrip("\n"))
        if not any(a <= at < b for a, b in spans):
            yield m


def cut_blocks(regex, text):
    """regex에 걸린 덩어리를 빈 줄 하나로 바꾼다.

    바꾼 글과 함께 (바꾼 글에서 그 덩어리 다음 줄의 번호, 그 줄부터 당겨진 줄 수) 목록을 돌려준다.
    오류를 알릴 때 원래 파일의 줄 번호로 되돌리는 데 쓴다.
    """
    parts, marks, pos, line = [], [], 0, 0
    for m in tool_blocks(regex, text):
        head = text[pos:m.start()]
        line += head.count("\n") + 2
        marks.append((line, m.group(0).count("\n") - 2))
        parts += [head, "\n\n"]
        pos = m.end()
    parts.append(text[pos:])
    return "".join(parts), marks


def parse_meta(block):
    """머리말을 읽는다. 값은 문자열이고, 목록은 "[a, b]" 꼴로 맞춘다.

    옵시디언은 목록 속성을 여러 줄로 저장하므로 두 형식을 모두 읽는다.
        related: [SCR-001, API-002]
        related:
          - SCR-001
          - API-002
    """
    meta = {}
    key = None
    items = None
    for line in block.splitlines():
        item = re.match(r"^\s*-(?:\s+(.*))?$", line)
        if item and items is not None:
            value = unquote_value(item.group(1) or "")
            if value:
                items.append(value)
            meta[key] = "[%s]" % ", ".join(items)
            continue
        if not line or line[0] in " \t#-" or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = unquote_value(value)
        meta[key] = value
        items = [] if value == "" else None
    return meta


def meta_list(value):
    """"[a, b]" 나 "a, b" 꼴 값을 목록으로 바꾼다."""
    value = (value or "").strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    return [v for v in (unquote_value(part) for part in value.split(",")) if v]


def prefix_of(doc_id):
    return doc_id.rsplit("-", 1)[0]


def number_of(doc_id):
    try:
        return int(doc_id.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return 0


def url_path(path):
    return path.replace(os.sep, "/").replace(" ", "%20")


def esc_label(text):
    return text.replace("[", "\\[").replace("]", "\\]")


def esc_cell(text):
    return text.replace("|", "\\|")


def id_core(types):
    return r"(?:%s)-\d{3,}" % "|".join(re.escape(p) for p in types)


def id_token(doc_id):
    """글에서 그 ID 하나만 찾는 식. 경로나 주소 안에 든 것은 잡지 않는다 (build가 ID를 찾는 기준과 같다)."""
    return re.compile(r"(?<![A-Za-z0-9_\-/#=])%s(?![A-Za-z0-9_])" % re.escape(doc_id))


def nfc(text):
    """한글 자모를 조합한 꼴로 맞춘다. 맥에서 온 파일 이름은 자모가 풀려 있어 눈에는 같아도 글자가 다르다."""
    return unicodedata.normalize("NFC", text)


def path_key(path):
    """두 경로가 같은 파일인지 견줄 때 쓰는 꼴 (대소문자, 구분자, 한글 자모 조합의 차이를 없앤다)."""
    return nfc(os.path.normcase(os.path.abspath(path)))


def link_path(target):
    """링크의 대상에서 파일 경로만 꺼낸다. 주소이거나 같은 문서 안의 위치(#…)면 빈 값이다."""
    t = target.strip().split(' "')[0].strip().strip("<>")
    if not t or t.startswith("#") or re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:", t):
        return ""
    return unquote(t.split("#")[0])


def link_fragment(target):
    """링크의 대상에 붙은 문서 안의 위치(#…). 없으면 빈 값이다."""
    t = target.strip().split(' "')[0].strip().strip("<>")
    return "#" + t.split("#", 1)[1] if "#" in t else ""


def goes_to_doc(m):
    """ID로 시작하는 글을 단 링크가 문서로 가는 것인지 본다.

    그림(![…])이거나 주소, 문서 안의 위치, 문서가 아닌 파일(시안, 첨부)로 가는 링크는 사람이 쓴 그대로 둔다.
    """
    if m.start() and m.string[m.start() - 1] == "!":
        return False
    return link_path(m.group(2)).lower().endswith(".md")


class Doc:
    def __init__(self, path):
        self.path = path
        self.rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        self.unreadable = False   # UTF-8로 읽을 수 없는 파일. 문서로 세지 않고 고치지도 않는다
        try:
            self.text = read_text(path)
        except UnicodeDecodeError:
            time.sleep(0.2)       # 다른 프로그램이 쓰고 있는 순간에 읽었을 수 있다. 한 번 더 읽어 본다
            try:
                self.text = read_text(path)
            except UnicodeDecodeError:
                self.text, self.unreadable = "", True
        m = FM_RE.match(self.text)
        self.front = m.group(0) if m else ""
        self.meta = parse_meta(m.group(1)) if m else {}
        # 본문은 도구가 만든 덩어리(예전 형식의 목록, 연결 표)를 뺀 것이다. 뺀 만큼 줄 번호가 당겨지므로 적어 둔다
        rest, old_marks = cut_blocks(AUTO_RE, self.text[len(self.front):])
        self.body, marks = cut_blocks(LINKS_RE, rest)
        self.marks = (marks, old_marks)
        self.id = self.meta.get("id", "").strip()
        self.title = self.meta.get("title", "").strip() or self._fallback_title()
        self.status = self.meta.get("status", "").strip()
        self.owner = self.meta.get("owner", "").strip()
        self.source = self.meta.get("source", "").strip()
        self.kind = self.meta.get("type", "").strip()                 # 요구사항의 기능 / 비기능
        self.categories = meta_list(self.meta.get("category", ""))    # 업무 분류 (여러 개)
        self.parent = ""   # 상위 문서 ID (analyze에서 채움)
        self.kids = set()  # 하위 문서 ID
        self.near = set()  # 상위·하위를 뺀, 방향 구분 없이 연결된 문서 ID
        self.out = set()   # 이 문서가 참조하는 ID
        self.inc = set()   # 이 문서를 참조하는 ID
        self.new_body = ""
        self.new_text = self.text

    def _fallback_title(self):
        m = re.search(r"^#\s+(.+)$", self.body, re.M)
        if m:
            return m.group(1).strip()
        return os.path.splitext(os.path.basename(self.path))[0]

    @property
    def label(self):
        return ("%s %s" % (self.id, self.title)).strip() if self.id else self.title

    def line_of(self, i):
        """본문의 i번째 줄(0부터)이 파일에서 몇 번째 줄인지(1부터) 돌려준다."""
        for marks in self.marks:
            i += sum(shift for start, shift in marks if i >= start)
        return self.front.count("\n") + i + 1


def scan(types):
    docs = []
    for t in types.values():
        folder = os.path.join(ROOT, t["folder"])
        if not os.path.isdir(folder):
            continue
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames.sort()
            for name in sorted(filenames):
                # 이름이 _로 시작하는 파일은 모아보기 같은 보조 페이지라 문서로 세지 않는다
                if name.lower().endswith(".md") and not name.startswith("_"):
                    try:
                        docs.append(Doc(os.path.join(dirpath, name)))
                    except FileNotFoundError:
                        pass   # 폴더를 훑는 사이에 없어진 파일
    return docs


# ---------------------------------------------------------------- 번호

def load_counters():
    """종류별 마지막 번호(counters.json). 파일이 없으면 빈 값이다.

    JSON으로 읽지 않고 "종류": 숫자 꼴만 찾아 종류마다 가장 큰 수를 쓴다. 두 사람의 파일을 합치다 만 흔적이
    남았거나 같은 종류가 두 줄이 된 파일에서도 번호를 잃지 않으려는 것이다.
    """
    counters = {}
    for path in (COUNTER_PATH, OLD_COUNTER_PATH):
        if not os.path.exists(path):
            continue
        for key, value in re.findall(r'"([^"\n]+)"[ \t]*:[ \t]*(\d+)', read_text(path)):
            counters[key] = max(counters.get(key, 0), int(value))
    return counters


def counters_text(counters):
    return json.dumps(counters, ensure_ascii=False, indent=2) + "\n"


def broken_counters():
    """counters.json 을 JSON으로 읽을 수 없으면 건진 번호로 다시 쓴 글을 돌려준다. 멀쩡하거나 없으면 None."""
    if not os.path.exists(COUNTER_PATH):
        return None
    try:
        if isinstance(json.loads(read_text(COUNTER_PATH)), dict):
            return None
    except ValueError:
        pass
    return counters_text(load_counters())


def next_number(prefix, docs, counters):
    """그 종류의 다음 번호. 지금 있는 문서의 ID와 파일 이름, counters.json 가운데 가장 큰 수에 1을 더한다.

    counters.json 만 믿지 않는 것은 그 파일이 다른 사람의 것과 늦게 맞춰지거나 아예 공유되지 않을 수 있어서다.
    """
    used = [int(counters.get(prefix, 0))]
    name_re = re.compile(r"^%s-(\d+)" % re.escape(prefix))
    for d in docs:
        if d.id and prefix_of(d.id) == prefix:
            used.append(number_of(d.id))
        m = name_re.match(os.path.basename(d.path))
        if m:
            used.append(int(m.group(1)))
    return max(used) + 1


def created_of(doc):
    return unquote_value(doc.meta.get("created", ""))[:10]


def clashes_of(docs, types):
    """같은 ID가 붙은 문서 묶음. [(ID, [문서, …]), …] 꼴이고 종류·번호 순서다.

    여러 사람이 각자 컴퓨터에서 문서를 만들면, 서로의 새 문서를 받기 전에 만든 것끼리 번호가 겹친다.
    묶음 안에서는 먼저 만든 문서가 앞에 온다(만든 날이 같거나 적혀 있지 않으면 파일 이름 순서). 맨 앞 문서가
    번호를 갖고 나머지가 번호를 바꾸는 것이 기본이다. 누구의 컴퓨터에서 계산해도 같은 순서가 나와야 두 사람이
    서로 다른 쪽을 바꾸는 일이 없다.
    """
    full = re.compile(r"^" + id_core(types) + r"$")
    groups = {}
    for d in docs:
        if d.id and full.match(d.id):
            groups.setdefault(d.id, []).append(d)
    order = list(types)
    found = []
    for doc_id in sorted(groups, key=lambda i: (order.index(prefix_of(i)), number_of(i))):
        if len(groups[doc_id]) > 1:
            found.append((doc_id, sorted(groups[doc_id],
                                         key=lambda d: (created_of(d) or "9999", nfc(os.path.basename(d.path))))))
    return found


def clash_lines(clashes, doing):
    """번호가 겹친 문서와 푸는 법을 알려 주는 줄들. doing 은 이 글을 내는 명령(check, build, new)이다."""
    lines = [{
        "build": "번호가 겹친 문서가 있어 아무 파일도 고치지 않았습니다. 겹친 채로 고치면 그 번호를 적은 문서의 링크가 엉뚱한 쪽으로 바뀝니다.",
        "new": "번호가 겹친 문서가 있어 새 문서를 만들지 않았습니다. 겹친 번호부터 풉니다.",
    }.get(doing, "번호가 겹친 문서가 있습니다. 풀기 전에는 build 와 new 가 아무것도 고치지 않습니다.")]
    for doc_id, group in clashes:
        lines.append("  " + doc_id)
        for d in group:
            line = "    %s · %s · 만든 날 %s" % (d.rel, d.title, created_of(d) or "모름")
            lines.append(line + (" · 담당 %s" % d.owner if d.owner else ""))
        if len({d.title for d in group}) == 1:
            lines.append("    제목이 같습니다. 같은 문서가 두 번 들어온 것으로 보입니다(동기화가 만든 충돌 사본이거나, 같은 내용을 두 사람이 등록). "
                         "내용을 한 파일로 합치고 남는 파일을 지웁니다. 서로 다른 문서가 맞으면 한쪽의 번호를 바꿉니다:")
        else:
            lines.append("    서로 다른 문서입니다. 한쪽의 번호를 바꿉니다. 나중에 만든 쪽(만든 날이 같으면 파일 이름이 뒤인 쪽)을 바꾸는 것이 기본입니다:")
        lines.append("      wiki.py renumber %s" % " ".join('"%s"' % d.rel for d in group[1:]))
    lines.append("번호는 한 사람만 바꿉니다. 팀의 변경을 모두 받은 다음에 바꾸고, 바뀐 번호를 팀에 알립니다. "
                 "renumber 에 --dry-run 을 붙이면 무엇이 바뀔지 먼저 볼 수 있습니다.")
    guide = os.path.join(os.path.dirname(SCRIPT_DIR), "playbooks", "team.md")
    if os.path.exists(guide):
        lines.append("절차: " + guide)
    return lines


def link_from(doc, target):
    rel = os.path.relpath(target.path, os.path.dirname(doc.path))
    return url_path(rel)


def split_header(body):
    """본문을 머리 부분과 나머지로 나눈다.

    머리 부분은 제목(#) → 한 줄 요약(> 인용) → 요약표(| 표) 순서로 붙어 있는 곳까지다.
    연결 표는 이 바로 아래에 둔다. 제목이 없으면 맨 위에 둔다.
    """
    lines = body.split("\n")
    n = len(lines)

    def skip(i):
        while i < n and (not lines[i].strip() or HTML_COMMENT_LINE.match(lines[i])):
            i += 1
        return i

    i = skip(0)
    if i >= n or not lines[i].startswith("# "):
        return "", body.strip("\n")
    end = i + 1
    j = skip(end)
    if j < n and lines[j].startswith(">"):
        while j < n and lines[j].startswith(">"):
            j += 1
        end = j
        j = skip(end)
    if j < n and lines[j].lstrip().startswith("|"):
        while j < n and lines[j].lstrip().startswith("|"):
            j += 1
        end = j
    return "\n".join(lines[:end]).strip("\n"), "\n".join(lines[end:]).strip("\n")


def reach(index, doc, prefix, live=False):
    """doc에 연결된 prefix 종류의 문서 ID. API는 화면을, 데이터는 API를 거친 것도 포함한다.

    live=True면 폐기한 문서는 세지 않고, 거쳐 가지도 않는다(대시보드 집계용).
    """
    def ok(ref):
        return not live or index[ref].status != DROPPED

    found = {r for r in doc.near if prefix_of(r) == prefix and ok(r)}
    if prefix == "API":
        for s in doc.near:
            if prefix_of(s) == "SCR" and ok(s):
                found |= {r for r in index[s].near if prefix_of(r) == "API" and ok(r)}
    elif prefix == "DAT":
        for a in reach(index, doc, "API", live):
            found |= {r for r in index[a].near if prefix_of(r) == "DAT" and ok(r)}
    return found


# ---------------------------------------------------------------- 본문의 표 읽기

def section(body, name):
    """본문에서 "## name" 절의 내용. 제목 줄 끝에 공백이 붙어 있어도 찾는다."""
    m = re.search(r"^##[ \t]+%s[ \t]*\n(.*?)(?=^##[ \t]|\Z)" % re.escape(name), body, re.S | re.M)
    return m.group(1) if m else ""


def table_rows(text):
    """마크다운 표의 줄을 칸 목록으로 바꾼다. 머리 줄과 구분 줄은 뺀다."""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or re.match(r"^\|[\s:|-]+\|$", line):
            continue
        rows.append([c.strip() for c in re.split(r"(?<!\\)\|", line.strip("|"))])
    return rows[1:]


def filled(cell):
    """틀의 안내 주석만 있는 빈 칸은 내용이 없는 것으로 본다."""
    return bool(re.sub(r"<!--.*?-->", "", cell).strip())


def open_questions(body):
    """"미결 사항" 표에서 질문이 적혀 있고 마지막 칸(상태)이 '열림'인 줄."""
    return [r for r in table_rows(section(body, "미결 사항")) if len(r) > 1 and r[-1] == OPEN and filled(r[1])]


def assumed_questions(body):
    """"미결 사항" 표에서 질문이 적혀 있고 마지막 칸(상태)이 '가정'인 줄. 추정한 답으로 썼고 확인받지 않은 것이다."""
    return [r for r in table_rows(section(body, "미결 사항")) if len(r) > 1 and r[-1] == ASSUMED and filled(r[1])]


# ---------------------------------------------------------------- 분석

class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.clashes = []   # 번호가 겹친 문서 묶음 (clashes_of 의 꼴). 있으면 build 와 new 가 멈춘다

    def error(self, where, msg):
        self.errors.append("%s: %s" % (where, msg))

    def warn(self, where, msg):
        self.warnings.append("%s: %s" % (where, msg))


def analyze(cfg, types):
    """모든 문서를 읽어 링크를 계산한다. 파일은 쓰지 않는다."""
    report = Report()
    docs = scan(types)
    core = id_core(types)
    id_re = re.compile(r"(?<![A-Za-z0-9_\-/#=])(" + core + r")(?![A-Za-z0-9_])")
    lead_re = re.compile(r"^(" + core + r")(?:\s.*)?$", re.S)
    full_re = re.compile(r"^" + core + r"$")
    token_re = re.compile(LINK + "|" + id_re.pattern)
    statuses = cfg.get("statuses", [])
    vault = find_vault(ROOT)   # 시안을 끼워 넣는 블록의 경로는 볼트 맨 위부터 적으므로, 볼트를 알아야 확인할 수 있다

    index = {}
    report.clashes = clashes_of(docs, types)
    first = {doc_id: group[0] for doc_id, group in report.clashes}   # 번호가 겹친 묶음에서 번호를 갖는 문서
    for d in docs:
        if d.unreadable:
            report.error(d.rel, "UTF-8로 읽을 수 없는 파일입니다. 문서로 세지 않았습니다. 편집기에서 인코딩을 UTF-8로 바꿔 다시 저장하세요.")
            continue
        if not d.id:
            report.warn(d.rel, "ID가 없습니다. 맨 위 frontmatter에 id를 적어 주세요.")
            continue
        if not full_re.match(d.id):
            report.error(d.rel, "ID '%s'가 규칙(접두어-번호)에 맞지 않거나 wiki.json에 없는 접두어입니다." % d.id)
            d.id = ""
            continue
        if d.id in first and first[d.id] is not d:
            report.error(d.rel, "ID '%s'가 %s 와(과) 중복됩니다." % (d.id, first[d.id].rel))
            d.id = ""
            continue
        index[d.id] = d
        folder = types[prefix_of(d.id)]["folder"]
        if not d.rel.startswith(folder + "/"):
            report.warn(d.rel, "%s 문서는 '%s' 폴더에 두는 것이 규칙입니다." % (prefix_of(d.id), folder))
        if not os.path.basename(d.path).startswith(d.id):
            report.warn(d.rel, "파일명이 ID(%s)로 시작하지 않습니다." % d.id)
        if statuses and d.status and d.status not in statuses:
            report.warn(d.rel, "상태 '%s'는 wiki.json의 statuses에 없습니다." % d.status)
        allowed = cfg.get("categories")
        for c in d.categories:
            if allowed and c not in allowed:
                report.warn(d.rel, "분류(category) '%s'는 wiki.json의 categories에 없습니다." % c)
        kinds = cfg.get("req_types")
        if kinds and d.kind and prefix_of(d.id) == "REQ" and d.kind not in kinds:
            report.warn(d.rel, "구분(type) '%s'는 wiki.json의 req_types에 없습니다." % d.kind)
        prio = d.meta.get("priority", "").strip()
        if prio and prefix_of(d.id) == "REQ" and prio not in PRIORITIES:
            report.warn(d.rel, "우선순위(priority) '%s'는 %s 가운데 하나가 아닙니다. 대시보드가 '미정'으로 셉니다."
                        % (prio, " / ".join(PRIORITIES)))
        if d.status == CONFIRMED:
            still_open = len(open_questions(d.body))
            if still_open:
                report.warn(d.rel, "상태가 '%s'인데 열린 미결 사항이 %d건 있습니다. 답을 반영해 닫거나 상태를 되돌립니다."
                            % (CONFIRMED, still_open))
            assumed = len(assumed_questions(d.body))
            if assumed:
                report.warn(d.rel, "상태가 '%s'인데 확인받지 않은 가정이 %d건 있습니다(미결 사항 표의 상태 '%s'). "
                                   "확인받아 닫거나 상태를 되돌립니다." % (CONFIRMED, assumed, ASSUMED))
        # 일정: start와 end는 YYYY-MM-DD로 둘 다 적고, end가 start보다 앞서면 안 된다
        span = {}
        for key in ("start", "end"):
            raw = unquote_value(d.meta.get(key, ""))
            if not raw:
                continue
            try:
                span[key] = datetime.date.fromisoformat(raw[:10])
            except ValueError:
                report.warn(d.rel, "일정(%s) '%s'는 YYYY-MM-DD 형식이 아닙니다." % (key, raw))
                span[key] = None
        if len(span) == 1:
            report.warn(d.rel, "일정은 start와 end를 둘 다 적습니다. 하나만 있으면 일정으로 보지 않습니다.")
        elif len(span) == 2 and span["start"] and span["end"] and span["end"] < span["start"]:
            report.warn(d.rel, "일정의 end(%s)가 start(%s)보다 앞섭니다." % (span["end"], span["start"]))

    for d in docs:
        # 두 사람의 변경을 합치다 만 흔적. 연결 표 안의 것은 Doc 이 이미 걷어 냈으므로, 남은 것은 사람이 쓴 글에서 난 충돌이다
        marked = [n for n, line in enumerate(d.front.split("\n"), 1) if MERGE_MARK.match(line)]
        marked += [d.line_of(i) for i, line in enumerate(d.body.split("\n")) if MERGE_MARK.match(line)]
        if marked:
            report.error("%s:%d" % (d.rel, marked[0]),
                         "두 사람의 변경을 합치다 만 흔적(<<<<<<<, >>>>>>>)이 남아 있습니다. 양쪽 내용을 정리하고 그 줄들을 지우세요.")
        mentions = []   # (id, 줄번호)
        links = []      # (대상, 줄번호)
        embeds = []     # (시안을 끼워 넣는 블록에 적힌 파일 경로, 줄번호)
        out_lines = []
        fence = None
        in_embed = False
        for i, line in enumerate(d.body.split("\n")):
            lineno = d.line_of(i)
            hit, fence = fence_next(line, fence)
            if hit:
                in_embed = fence is not None and line.strip().strip("`~").strip() == EMBED_BLOCK
                out_lines.append(line)
                continue
            if fence is not None:
                if in_embed and line.strip():   # 블록의 첫 줄이 파일 경로다
                    embeds.append((line.strip(), lineno))
                    in_embed = False
                out_lines.append(line)
                continue
            is_heading = line.lstrip().startswith("#")

            def repl(m, lineno=lineno, is_heading=is_heading):
                bare = m.group(3)
                if bare:
                    mentions.append((bare, lineno))
                    if bare in index and bare != d.id and not is_heading:
                        return "[%s](%s)" % (bare, link_from(d, index[bare]))
                    return bare
                text, target = m.group(1), m.group(2)
                lead = lead_re.match(text.strip())
                if lead and goes_to_doc(m):
                    ref = lead.group(1)
                    mentions.append((ref, lineno))
                    if ref in index:
                        return "[%s](%s%s)" % (text, link_from(d, index[ref]), link_fragment(target))
                    return m.group(0)
                links.append((target, lineno))
                return m.group(0)

            parts = CODE_SPAN_RE.split(line)
            for j in range(0, len(parts), 2):
                parts[j] = token_re.sub(repl, parts[j])
            out_lines.append("".join(parts))

        for ref in id_re.findall(d.meta.get("related", "")):
            mentions.append((ref, 0))
        parents = id_re.findall(d.meta.get("parent", ""))
        if parents and parents[0] != d.id:
            d.parent = parents[0]
            mentions.append((d.parent, -1))
        if len(parents) > 1:
            report.warn(d.rel, "parent에는 ID를 하나만 적습니다. 첫 번째(%s)만 씁니다." % parents[0])

        seen_missing = set()
        for ref, lineno in mentions:
            if ref == d.id:
                continue
            if ref in index:
                d.out.add(ref)
            elif ref not in seen_missing:
                seen_missing.add(ref)
                if lineno > 0:
                    where = "%s:%d" % (d.rel, lineno)
                else:
                    where = "%s (%s)" % (d.rel, "parent" if lineno < 0 else "related")
                report.error(where, "'%s' 문서가 없습니다." % ref)
        if d.parent not in index:
            d.parent = ""

        for target, lineno in links:
            t = link_path(target)
            if t and not os.path.exists(os.path.join(os.path.dirname(d.path), t)):
                report.error("%s:%d" % (d.rel, lineno), "링크 대상 '%s' 파일이 없습니다." % t)

        for target, lineno in embeds:
            t = target.replace("\\", "/").lstrip("/")
            if "://" in t:
                continue   # 볼트 안의 파일이 아니라 주소를 적은 것은 확인하지 않는다
            if vault and not os.path.exists(os.path.join(vault, t)):
                report.warn("%s:%d" % (d.rel, lineno),
                            "%s 블록의 '%s' 파일이 볼트에 없습니다. 경로는 볼트 맨 위부터 적습니다." % (EMBED_BLOCK, target))

        d.new_body = "\n".join(out_lines).strip("\n")

    for d in docs:
        if d.id:
            for ref in d.out:
                index[ref].inc.add(d.id)

    def sort_key(doc_id):
        order = list(types).index(prefix_of(doc_id))
        return (order, number_of(doc_id))

    def cell(d, ids):
        parts = []
        for ref in sorted(ids, key=sort_key):
            t = index[ref]
            text = "[%s](%s)" % (esc_label(esc_cell(t.label)), link_from(d, t))
            if t.status:
                cls = STATUS_CLASS.get(t.status)
                text += ' <span class="pill%s">%s</span>' % (" pill-" + cls if cls else "", esc_cell(t.status))
            parts.append(text)
        return "<br>".join(parts) if parts else "—"

    children = {}
    for d in docs:
        if d.id and d.parent:
            children.setdefault(d.parent, set()).add(d.id)
            if index[d.parent].parent:
                report.warn(d.rel, "상위(%s)가 다시 다른 문서의 하위입니다. 깊이는 두 단계까지만 씁니다." % d.parent)

    # 연결 표: 방향 구분 없이 합쳐 종류별로 한 번만 보여 준다.
    # 그 종류가 흐름상 만나는 종류(wiki.json의 links)는 연결이 없어도 줄을 둔다.
    for d in docs:
        d.kids = children.get(d.id, set()) if d.id else set()
        d.near = (d.out | d.inc) - d.kids - ({d.parent} if d.parent else set())
    for d in docs:
        if not d.id:
            continue   # ID가 없는 파일(메모 등)은 문서로 잇지 않으므로 연결 표도 써 넣지 않는다. 파일은 그대로 둔다
        rows = []
        if d.parent:
            rows.append(("상위", cell(d, [d.parent])))
        if d.kids:
            rows.append(("하위", cell(d, d.kids)))
        expected = types[prefix_of(d.id)].get("links", []) if d.id else []
        for p, t in types.items():
            ids = [r for r in d.near if prefix_of(r) == p]
            if ids or p in expected:
                rows.append((t["name"], cell(d, ids)))
        total = len(d.near) + len(d.kids) + (1 if d.parent else 0)
        block = ["%s%s 연결된 문서 · %d건 · 자동 생성" % (LINKS_TITLE, "-" if total > LINK_FOLD else "+", total)]
        if rows:
            block += ["> | 종류 | 문서 |", "> |---|---|"]
            block += ["> | %s | %s |" % row for row in rows]
        else:
            block.append("> 아직 연결된 문서가 없습니다.")
        head, rest = split_header(d.new_body)
        front = d.front + "\n" if d.front else ""
        d.new_text = front + "\n\n".join(part for part in (head, "\n".join(block), rest) if part) + "\n"

    ordered = sorted([d for d in docs if d.id], key=lambda d: sort_key(d.id))
    return docs, index, ordered, report


# ---------------------------------------------------------------- 목록 / 추적표

def type_heading(t):
    if t["name"] == t["prefix"]:
        return t["prefix"]
    return "%s (%s)" % (t["name"], t["prefix"])


def render_index(types, ordered):
    lines = ["# 전체 문서 목록", "", GENERATED_NOTE, "",
             "총 %d건 · [대시보드](DASHBOARD.md) · [WBS](WBS.md) · [추적표](TRACE.md)" % len(ordered), ""]
    for prefix, t in types.items():
        group = [d for d in ordered if prefix_of(d.id) == prefix]
        lines += ["## %s · %d건" % (type_heading(t), len(group)), ""]
        if not group:
            lines += ["아직 문서가 없습니다.", ""]
            continue
        by_id = {d.id: d for d in ordered}
        has_parent = any(d.parent for d in group)
        has_kind = any(d.kind for d in group)
        has_cat = any(d.categories for d in group)
        head = ["ID", "제목", "상태"]
        head += ["상위"] if has_parent else []
        head += ["구분"] if has_kind else []
        head += ["분류"] if has_cat else []
        head += ["연결"]
        lines += ["| %s |" % " | ".join(head), "|%s" % ("---|" * len(head))]
        for d in group:
            row = ["[%s](%s)" % (d.id, url_path(d.rel)), esc_cell(d.title), esc_cell(d.status or "-")]
            if has_parent:
                row.append("[%s](%s)" % (d.parent, url_path(by_id[d.parent].rel)) if d.parent else "-")
            if has_kind:
                row.append(esc_cell(d.kind or "-"))
            if has_cat:
                row.append(esc_cell(", ".join(d.categories) or "-"))
            row.append(str(len(d.near) + len(d.kids) + (1 if d.parent else 0)))
            lines.append("| %s |" % " | ".join(row))
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def render_trace(cfg, types, ordered, index):
    base = cfg.get("trace_from", "REQ")
    base_type = types.get(base)
    lines = ["# 추적표", "", GENERATED_NOTE, ""]
    rows = [d for d in ordered if prefix_of(d.id) == base]
    cols = [p for p in types if p != base and any(prefix_of(d.id) == p for d in ordered)]
    if base_type and rows:
        lines += ["%s 문서를 기준으로, 연결된 문서를 종류별로 보여줍니다. "
                  "API와 데이터는 화면을 거쳐 이어진 것도 포함합니다. "
                  "빈 칸(-)은 아직 연결된 문서가 없다는 뜻입니다." % type_heading(base_type), ""]
        lines.append("| %s | 상태 | %s |" % (base_type["name"], " | ".join(type_heading(types[p]) for p in cols)))
        lines.append("|---|---|%s" % ("---|" * len(cols)))
        for d in rows:
            cells = []
            for p in cols:
                refs = sorted(reach(index, d, p), key=number_of)
                cells.append(", ".join("[%s](%s)" % (r, url_path(index[r].rel)) for r in refs) or "-")
            lines.append("| [%s](%s) | %s | %s |" % (
                esc_label(esc_cell(d.label)), url_path(d.rel), esc_cell(d.status or "-"), " | ".join(cells)))
        lines.append("")
    else:
        lines += ["아직 %s 문서가 없습니다." % base, ""]
    lines += ["## 연결이 없는 문서", ""]
    orphans = [d for d in ordered if not d.out and not d.inc]
    if orphans:
        lines += ["- [%s](%s)" % (esc_label(d.label), url_path(d.rel)) for d in orphans]
    else:
        lines.append("없습니다.")
    return "\n".join(lines).rstrip("\n") + "\n"


# ---------------------------------------------------------------- 명령

def run(write):
    cfg, types = load_config()
    if write:
        for t in types.values():
            os.makedirs(os.path.join(ROOT, t["folder"]), exist_ok=True)
    written, skipped = [], []
    for attempt in range(BUILD_TRIES if write else 1):
        docs, index, ordered, report = analyze(cfg, types)
        # 번호가 겹친 문서가 있으면 아무것도 고치지 않는다. 링크와 연결 표에는 대상 파일의 경로가 들어 있어서, 그 번호를
        # 적은 문서가 둘 가운데 어느 쪽을 뜻했는지는 지금의 경로로만 알 수 있다. 여기서 다시 쓰면 전부 한쪽으로 바뀐다.
        pending = []   # (파일, 읽었을 때의 글, 새로 쓸 글)
        if not report.clashes:
            pending = [(d.path, d.text, d.new_text) for d in docs if d.new_text != d.text]
            for path, text in ((INDEX_PATH, render_index(types, ordered)),
                               (TRACE_PATH, render_trace(cfg, types, ordered, index))):
                old = text_now(path)
                if old != text:
                    pending.append((path, old, text))
            mended = broken_counters()   # 합치다 만 흔적이 남은 counters.json 은 건진 번호로 다시 쓴다
            if mended is not None:
                pending.append((COUNTER_PATH, text_now(COUNTER_PATH), mended))
        if not write:
            break
        # 읽은 뒤에 다른 곳(편집기, 다른 에이전트, 동기화)에서 고친 파일은 덮어쓰지 않는다. 덮어쓰면 그 변경이 말없이 사라진다.
        # 그런 파일이 있으면 처음부터 다시 읽어 계산한다. 그 변경으로 다른 문서의 연결 표도 달라질 수 있기 때문이다.
        skipped = []
        for path, old, text in pending:
            if text_now(path) != old:
                skipped.append(path)
                continue
            write_like(path, text)
            if path not in written:
                written.append(path)
        if not skipped:
            break

    for msg in report.errors:
        print("[오류] " + msg)
    for msg in report.warnings:
        print("[경고] " + msg)
    if write:
        print("문서 %d건 · 갱신한 파일 %d개 · 오류 %d · 경고 %d" % (
            len(docs), len(written), len(report.errors), len(report.warnings)))
        for path in written:
            print("  갱신: " + os.path.relpath(path, ROOT).replace(os.sep, "/"))
        if skipped:
            print("build 가 도는 사이에 다른 곳에서 고친 파일이 있어 그 파일은 그대로 두었습니다: %s"
                  % ", ".join(os.path.relpath(path, ROOT).replace(os.sep, "/") for path in skipped))
            print("그 파일을 고치는 일이 끝난 뒤 build 를 다시 실행하세요.")
    else:
        print("문서 %d건 · 오류 %d · 경고 %d" % (len(docs), len(report.errors), len(report.warnings)))
        if pending:
            print("build를 실행하면 파일 %d개가 갱신됩니다." % len(pending))
        if dashboard_is_stale(docs):
            print("%s 가 문서보다 오래됐습니다. dashboard.py 를 실행하면 갱신됩니다." % DASHBOARD_FILE)
    for line in clash_lines(report.clashes, "build" if write else "check") if report.clashes else []:
        print(line)
    return 1 if report.errors or skipped else 0


def dashboard_is_stale(docs):
    """대시보드를 만든 뒤에 고친 문서가 있는지 본다. 있으면 대시보드의 숫자가 옛 상태다.

    파일의 수정 시각으로 어림한다. 동기화나 내려받기로 시각이 몇 초씩 어긋나는 것은 낡은 것으로 보지 않는다.
    """
    path = os.path.join(ROOT, DASHBOARD_FILE)
    if not os.path.exists(path):
        return False
    made = os.path.getmtime(path)
    return any(os.path.getmtime(d.path) - made > STALE_AFTER for d in docs)


BAD_NAME = set('\\/:*?"<>|#^[]\'%')      # 폴더 이름과 옵시디언 링크에 쓸 수 없는 글자
BAD_CATEGORY = set('[],"\':#')            # 머리말의 목록 값으로 쓸 수 없는 글자
TEXT_ASSETS = (".md", ".json", ".base")


def ask(label):
    """터미널에서 사람이 직접 실행했을 때만 물어본다. 그 밖에는 빈 값을 돌려준다."""
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            return input(label + ": ").strip()
    except (EOFError, OSError):
        pass
    return ""


def find_vault(path):
    """path 에서 위로 올라가며 .obsidian 폴더가 있는 곳(옵시디언 볼트)을 찾는다."""
    cur = os.path.abspath(path)
    while True:
        if os.path.isdir(os.path.join(cur, ".obsidian")):
            return cur
        nxt = os.path.dirname(cur)
        if nxt == cur:
            return None
        cur = nxt


def render_asset(rel, text, values):
    """뼈대 파일의 {{project}}, {{categories}} 같은 자리를 이 프로젝트의 값으로 바꾼다."""
    if rel.endswith(".base") and not values["project_path"]:
        text = "".join(line for line in text.splitlines(True) if "{{project_path}}" not in line)
    for key, value in values.items():
        text = text.replace("{{%s}}" % key, value)
    return text


def cmd_init(base, project="", categories=""):
    # 뼈대는 옆 스킬 wiki-init 에 있다 (<플러그인>/skills/wiki-init/assets/wiki)
    src = os.path.join(os.path.dirname(os.path.dirname(SCRIPT_DIR)), "wiki-init", "assets", "wiki")
    if not os.path.isdir(src):
        print("위키 뼈대를 찾지 못했습니다: " + src)
        print("wiki-docs 와 wiki-init 스킬은 같은 폴더에 나란히 있어야 합니다.")
        return 1
    project = " ".join((project or "").split())
    if project and os.path.exists(os.path.join(base, "wiki.json")):
        print("--root 가 이미 있는 위키 폴더입니다: " + os.path.abspath(base))
        print("새 위키는 볼트 아래에 만듭니다. --root 에 볼트(.obsidian 폴더가 있는 곳)를 주세요. "
              "이 위키의 빠진 뼈대 파일을 채우려면 --project 를 뺍니다.")
        return 1
    if not project and os.path.exists(os.path.join(base, "wiki.json")):
        target = base            # --root 가 이미 있는 위키를 가리킨다: 빠진 파일만 채운다
    else:
        project = project or ask("프로젝트 이름 (볼트 아래에 이 이름으로 폴더를 만듭니다)")
        if not project:
            print("프로젝트 이름이 필요합니다. --project <이름> 으로 주세요. 볼트 아래에 그 이름의 폴더를 만듭니다.")
            return 1
        if set(project) & BAD_NAME or project[0] in ". " or project[-1] in ". ":
            print("프로젝트 이름에 쓸 수 없는 글자가 있습니다: %s  ( \\ / : * ? \" < > | # ^ [ ] ' %% 와 앞뒤의 점은 쓸 수 없습니다 )" % project)
            return 1
        target = os.path.join(base, project)
        if os.path.exists(os.path.join(target, "wiki.json")):
            print("같은 이름의 위키가 이미 있습니다: " + os.path.abspath(target))
            print("새 프로젝트라면 다른 이름을 주세요. 이 위키의 빠진 뼈대 파일을 채우려면 --root 에 이 폴더를 주고 --project 는 뺍니다.")
            return 1
    set_root(target)
    existing = os.path.exists(CONFIG_PATH)

    cats = []
    if existing:
        old_cfg = load_config()[0]
        cats = [str(c) for c in old_cfg.get("categories") or []]
        project = project or str(old_cfg.get("project") or "") or os.path.basename(ROOT)
    else:
        raw = categories or ask("분류 (쉼표로 구분. 예: 회원,주문,정산,공통)")
        for c in meta_list(raw):
            if c not in cats:
                cats.append(c)
        if not cats:
            print("분류(categories)가 필요합니다. --categories 회원,주문,공통 처럼 쉼표로 구분해 주세요.")
            print("분류는 이 프로젝트의 업무 구분이고, 요구사항·정책·화면·API·데이터 문서의 category 값이 됩니다.")
            return 1
        bad = [c for c in cats if set(c) & BAD_CATEGORY]
        if bad:
            print("분류 이름에 쓸 수 없는 글자가 있습니다: %s  ( [ ] , \" ' : # 는 쓸 수 없습니다 )" % ", ".join(bad))
            return 1

    print("위키 위치: " + ROOT)
    if existing and categories:
        print("이미 있는 위키입니다. 분류는 wiki.json 에 있는 것을 그대로 둡니다: " + ", ".join(cats))

    # 옵시디언은 볼트 기준 경로로 파일을 찾는다. 볼트에서 본 프로젝트 폴더의 경로를 구해 둔다.
    vault = find_vault(ROOT)
    if vault:
        project_path = os.path.relpath(ROOT, vault).replace(os.sep, "/")
        project_path = "" if project_path == "." else project_path
    else:
        project_path = "" if target == base else os.path.basename(ROOT)
    values = {
        "project": project,
        "project_path": project_path,
        "pp": project_path + "/" if project_path else "",
        "categories": ", ".join(cats),
        "cat1": cats[0] if cats else "",
        "cat2": cats[1] if len(cats) > 1 else (cats[0] if cats else ""),
    }
    os.makedirs(ROOT, exist_ok=True)
    try:
        with locked(ROOT):
            return fill_wiki(src, project, project_path, cats, existing, values, vault)
    except Busy as e:
        print(e)
        return 1


def fill_wiki(src, project, project_path, cats, existing, values, vault):
    """init 의 뒷부분: 뼈대 파일 가운데 없는 것을 만들고 build 와 대시보드까지 실행한다. 위키를 잠근 채로 부른다."""
    created = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames.sort()
        for name in sorted(filenames):
            s = os.path.join(dirpath, name)
            rel = os.path.relpath(s, src).replace(os.sep, "/")
            dest = os.path.join(ROOT, rel)
            if os.path.exists(dest):
                continue
            if rel == "wiki.json":
                cfg = json.loads(read_text(s))
                cfg.update({"project": project, "vault_path": project_path, "categories": cats})
                write_text(dest, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
            elif name.lower().endswith(TEXT_ASSETS):
                write_text(dest, render_asset(rel, read_text(s), values))
            else:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(s, dest)
            created.append(rel)
    if not existing:
        print("프로젝트: %s · 분류: %s" % (project, ", ".join(cats)))
    for rel in created:
        print("  만듦: " + rel)
    code = run(write=True)
    # 대시보드: 문서에서 숫자를 뽑아 DASHBOARD.md 를 만든다 (build 는 방금 했다)
    dash = os.path.join(SCRIPT_DIR, "dashboard.py")
    if code == 0 and os.path.exists(dash):
        sys.stdout.flush()
        done = subprocess.run([sys.executable, dash, "--root", ROOT, "--no-build"])
        code = done.returncode
    # 대시보드·WBS·목록 보기는 볼트 설정에 기댄다. 갖춰지지 않은 것을 알려 주기만 하고 고치지는 않는다
    if vault:
        notes = vault_notes(vault)
        head = "볼트 확인: 아래가 갖춰지지 않아 일부 보기가 제대로 나오지 않습니다. 이 도구는 .obsidian 을 고치지 않으니 옵시디언에서 맞춰 주세요."
    else:
        notes = ["위쪽 폴더에서 .obsidian 을 찾지 못했습니다. 옵시디언에서 볼트로 연 뒤 Bases, Dataview(JavaScript 쿼리), CSS 스니펫 wiki.css 가 있는지 확인하세요."]
        head = "볼트 확인:"
    if notes:
        print(head)
        for note in notes:
            print("  - " + note)
    return code


def vault_notes(vault):
    """볼트(.obsidian)에 위키 보기가 기대는 것이 갖춰졌는지 본다. 읽기만 하고 고치지 않는다.

    갖춰지지 않은 것마다 한 줄씩 돌려준다. 설정 파일을 읽지 못해 알 수 없는 항목은 건너뛴다.
    """
    conf = os.path.join(vault, ".obsidian")

    def load(*names):
        try:
            return json.loads(read_text(os.path.join(conf, *names)))
        except (OSError, ValueError):
            return None

    notes = []
    core = load("core-plugins.json")   # 옵시디언 버전에 따라 {이름: 켬/끔} 이거나 켠 것의 목록이다
    if (isinstance(core, dict) and not core.get("bases")) or (isinstance(core, list) and "bases" not in core):
        notes.append("코어 플러그인 Bases 가 꺼져 있습니다. 문서목록.base 와 대시보드의 목록·보드가 보이지 않습니다.")
    plugins = load("community-plugins.json")
    if not isinstance(plugins, list) or "dataview" not in plugins:
        notes.append("Dataview 플러그인이 없거나 꺼져 있습니다. WBS 의 간트차트와 요구사항 모아보기가 보이지 않습니다.")
    else:
        data = load("plugins", "dataview", "data.json")
        if not (isinstance(data, dict) and data.get("enableDataviewJs")):
            notes.append("Dataview 설정의 'JavaScript 쿼리'가 꺼져 있습니다. WBS 의 간트차트와 요구사항 모아보기가 보이지 않습니다.")
    if not os.path.exists(os.path.join(conf, "snippets", "wiki.css")):
        notes.append("CSS 스니펫 wiki.css 가 없습니다(.obsidian/snippets). 대시보드의 숫자 카드·상태 표시·막대와 연결 표가 꾸밈 없이 보입니다.")
    else:
        look = load("appearance.json")
        if isinstance(look, dict) and "wiki" not in (look.get("enabledCssSnippets") or []):
            notes.append("CSS 스니펫 wiki 가 꺼져 있습니다. 설정 → 모양 → CSS 스니펫에서 켭니다.")
    return notes


def slugify(title):
    s = re.sub(r'[\\/:*?"<>|#\[\]()%&\'`]+', " ", title).strip()
    return re.sub(r"\s+", "-", s)[:60].strip("-")


def cmd_new(prefix, title, related="", owner="", status="", parent="", source="",
            category="", kind="", priority=""):
    cfg, types = load_config()
    prefix = prefix.upper()
    if prefix not in types:
        print("알 수 없는 접두어입니다: %s (사용 가능: %s)" % (prefix, ", ".join(types)))
        return 1
    t = types[prefix]
    statuses = cfg.get("statuses") or ["초안"]
    status = status or statuses[0]
    if status not in statuses:
        print("알 수 없는 상태입니다: %s (사용 가능: %s)" % (status, ", ".join(statuses)))
        return 1
    existing = scan(types)
    clashes = clashes_of(existing, types)
    if clashes:   # 겹친 번호를 풀기 전에 문서를 더 만들면, 그 번호에 잇는 문서가 어느 쪽을 뜻하는지 더 알 수 없게 된다
        for line in clash_lines(clashes, "new"):
            print(line)
        return 1
    known = {d.id for d in existing}
    # 이을 문서와 상위 문서는 만들기 전에 확인한다. 만든 뒤에 알면 번호만 쓰고 위키에 오류가 남는다
    related_ids, unread = [], []
    for token in re.split(r"[\s,;\[\]]+", related or ""):   # 머리말처럼 [REQ-001, POL-002] 꼴로 줘도 읽는다
        ref = token.upper()
        if not token:
            continue
        if not re.fullmatch(id_core(types), ref):
            unread.append(token)
        elif ref not in related_ids:
            related_ids.append(ref)
    if unread:
        print("--related 에는 문서 ID를 쉼표로 나눠 적습니다 (예: REQ-001,POL-002). 읽지 못한 값: %s" % ", ".join(unread))
        return 1
    missing = [ref for ref in related_ids if ref not in known]
    if missing:
        print("이을 문서가 없습니다: %s. 그 문서를 먼저 만들거나 --related 에서 빼세요." % ", ".join(missing))
        return 1
    parent = (parent or "").strip().upper()
    if parent and parent not in known:
        print("상위 문서 '%s'가 없습니다. 상위 문서를 먼저 만드세요." % parent)
        return 1
    source = " ".join((source or "").split())
    categories = meta_list(category)
    allowed = cfg.get("categories")
    for c in categories:
        if allowed and c not in allowed:
            print("알 수 없는 분류입니다: %s (사용 가능: %s)" % (c, ", ".join(allowed)))
            return 1
    kinds = cfg.get("req_types") or []
    asked_kind = kind   # 사용자가 --type 으로 준 값. 아래에서 기본값을 채우기 전의 것
    if prefix == "REQ":
        kind = kind or (kinds[0] if kinds else "")
        if kinds and kind not in kinds:
            print("알 수 없는 구분입니다: %s (사용 가능: %s)" % (kind, ", ".join(kinds)))
            return 1
    priority = (priority or "").strip()
    if priority and priority not in PRIORITIES:
        print("알 수 없는 우선순위입니다: %s (사용 가능: %s)" % (priority, ", ".join(PRIORITIES)))
        return 1

    counters = load_counters()
    number = next_number(prefix, existing, counters)
    counters[prefix] = number
    doc_id = "%s-%0*d" % (prefix, int(cfg.get("digits", 3)), number)

    today = datetime.date.today().isoformat()
    related_text = "[%s]" % ", ".join(related_ids)
    category_text = "[%s]" % ", ".join(categories)
    values = {"id": doc_id, "date": today, "status": status, "related": related_text, "parent": parent,
              "category": category_text, "type": kind, "priority": priority}
    words = {"title": title, "owner": owner, "source": source}   # 사람이 쓴 글
    template = os.path.join(TEMPLATE_DIR, prefix + ".md")
    if os.path.exists(template):
        text = read_text(template)
        for key, value in values.items():
            text = text.replace("{{%s}}" % key, value)
        # 사람이 쓴 글은 본문에는 그대로, 머리말에는 YAML이 깨지지 않는 꼴로 넣는다 (틀이 이미 따옴표로 감쌌으면 그 안에 맞춘다)
        m = FM_RE.match(text)
        front, body = (m.group(0), text[m.end():]) if m else ("", text)
        for key, value in words.items():
            mark = "{{%s}}" % key
            front = front.replace('"%s"' % mark, '"%s"' % value.replace("\\", "\\\\").replace('"', '\\"'))
            front = front.replace("'%s'" % mark, "'%s'" % value.replace("'", "''"))
            front = front.replace(mark, yaml_text(value))
            body = body.replace(mark, value)
        # 머리말에서 값이 빈 선택 항목은 줄째로 지운다 (속성 칸에 빈 줄이 생기지 않게)
        front = re.sub(r"(?m)^(parent|owner|source):[ \t]*\n", "", front)
        text = front + body
    else:
        lines = ["---", "id: " + doc_id, "title: " + yaml_text(title), "status: " + status]
        if prefix == "REQ":
            lines += [("priority: " + priority).rstrip(), ("type: " + kind).rstrip()]
        if t.get("category"):
            lines.append("category: " + category_text)
        lines += ["created: " + today, "related: " + related_text]
        if parent:
            lines.append("parent: " + parent)
        lines += ["---", "", "# %s %s" % (doc_id, title), ""]
        for section in t.get("sections", ["내용"]):
            lines += ["## " + section, "", ""]
        text = "\n".join(lines).rstrip("\n") + "\n"

    folder = os.path.join(ROOT, t["folder"])
    slug = slugify(title)
    path = os.path.join(folder, "%s_%s.md" % (doc_id, slug) if slug else doc_id + ".md")
    os.makedirs(folder, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as f:   # 같은 이름의 파일이 있으면 덮어쓰지 않고 멈춘다
            f.write(text)
    except FileExistsError:
        print("이미 있는 파일입니다: " + os.path.relpath(path, ROOT))
        return 1
    write_text(COUNTER_PATH, counters_text(counters))
    print("만들었습니다: %s  (%s)" % (os.path.relpath(path, ROOT).replace(os.sep, "/"), doc_id))
    # 준 값인데 틀의 머리말에 자리가 없어 들어가지 않은 것은 알려 준다 (말없이 사라지지 않게)
    head = FM_RE.match(text)
    head = head.group(0) if head else ""
    asked = (("--parent", "parent", parent), ("--category", "category", categories), ("--type", "type", asked_kind),
             ("--priority", "priority", priority), ("--owner", "owner", owner), ("--source", "source", source))
    for option, key, value in asked:
        if value and not re.search(r"(?m)^%s:" % key, head):
            print("[알림] %s 값은 넣지 않았습니다. %s 문서의 틀에는 %s 자리가 없습니다." % (option, t["name"], key))
    code = run(write=True)
    if code:
        print("%s 문서는 만들어졌습니다. new 를 다시 실행하지 말고 위 오류만 고치세요." % doc_id)
    return code


# ---------------------------------------------------------------- 번호 바꾸기 (renumber)
#
# 번호를 바꿀 문서를 R, 같은 번호를 그대로 갖는 문서를 K라고 하자. 옛 번호를 적은 글이 R을 뜻했는지 K를 뜻했는지는
# 번호만 봐서는 알 수 없다. 그런데 build가 만든 링크와 연결 표에는 대상 파일의 경로가 들어 있고, 경로는 한 문서만
# 가리킨다. 그래서 경로로 가릴 수 있는 곳만 새 번호로 고치고, 가릴 수 없는 곳은 그대로 둔 채 알려 준다.

def wiki_files():
    """위키 폴더 안의 파일을 모두 돌려준다. 도구가 통째로 다시 만드는 파일, 문서 틀, 점으로 시작하는 폴더는 뺀다."""
    made = {path_key(os.path.join(ROOT, name)) for name in GENERATED}
    templates = path_key(TEMPLATE_DIR)
    found = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(n for n in dirnames
                             if not n.startswith(".") and path_key(os.path.join(dirpath, n)) != templates)
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if not name.startswith(".") and path_key(path) not in made:   # 점으로 시작하는 파일(잠금 파일 등)은 위키의 것이 아니다
                found.append(path)
    return found


def read_exact(path):
    """파일의 글을 줄바꿈을 \\n 으로 맞춰 읽는다. 원래 BOM이 있었는지, \\r\\n 을 썼는지도 함께 돌려준다."""
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3 if bom else 0:].decode("utf-8")
    return text.replace("\r\n", "\n"), bom, "\r\n" in text


def write_exact(path, text, bom, crlf):
    """read_exact 로 읽은 글을 원래의 BOM과 줄바꿈 꼴로 쓴다. 문서가 아닌 파일(시안 등)의 겉모양을 바꾸지 않으려는 것이다."""
    if crlf:
        text = text.replace("\n", "\r\n")
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


def split_md(text):
    """문서의 글을 (머리말, 도구가 만든 덩어리를 뺀 본문, 연결 표)로 나눈다."""
    m = FM_RE.match(text)
    front = m.group(0) if m else ""
    rest = text[len(front):]
    callouts = "\n".join(c.group(0) for c in tool_blocks(LINKS_RE, rest))
    return front, cut_blocks(LINKS_RE, cut_blocks(AUTO_RE, rest)[0])[0], callouts


def front_keys(front):
    """머리말의 줄마다 (그 줄이 속한 항목의 이름, 줄)을 돌려준다. 여러 줄로 적은 목록의 줄은 그 목록의 항목에 속한다."""
    key = None
    for line in front.split("\n"):
        if line and line[0] not in " \t#-" and ":" in line:
            key = line.split(":", 1)[0].strip()
        yield key, line


def refs_in_front(front, tok):
    """머리말에서 다른 문서의 ID를 적는 항목 가운데 그 ID가 적힌 것의 이름."""
    found = []
    for key, line in front_keys(front):
        if key in REF_KEYS and key not in found and tok.search(line):
            found.append(key)
    return found


def swap_front(front, tok, new_id, keys):
    """머리말의 keys 항목에 적힌 ID를 new_id로 바꾼다. 제목이나 원본 위치 같은 다른 항목의 글은 건드리지 않는다."""
    return "\n".join(tok.sub(new_id, line) if key in keys else line for key, line in front_keys(front))


def map_body(body, pattern, repl):
    """본문에서 코드(``` 블록과 ` ` 안)를 뺀 곳에만 pattern 을 repl 로 바꾼다. build가 ID를 찾는 범위와 같다."""
    out, fence = [], None
    for line in body.split("\n"):
        hit, fence = fence_next(line, fence)
        if not hit and fence is None:
            parts = CODE_SPAN_RE.split(line)
            for j in range(0, len(parts), 2):
                parts[j] = pattern.sub(repl, parts[j])
            line = "".join(parts)
        out.append(line)
    return "\n".join(out)


def walk_refs(body, old_id, new_id, folder, r_key, k_keys, change):
    """본문에서 old_id 를 적은 곳을 종류별로 세고, change 에 든 종류는 new_id 로 바꾼다. (바꾼 본문, 종류별 개수)

    종류: bare 맨 ID · r 번호를 바꿀 문서로 가는 링크 · k 번호가 남는 문서로 가는 링크 · x 그 밖의 곳으로 가는 링크.
    링크는 글자가 그 ID로 시작하는 것만 본다(build가 문서 링크로 다루는 것).
    """
    lead = re.compile(r"^(\s*)%s(?![A-Za-z0-9_])" % re.escape(old_id))
    seen = {"bare": 0, "r": 0, "k": 0, "x": 0}

    def repl(m):
        if m.group(1) is None:
            kind = "bare"
        elif not lead.match(m.group(1)):
            return m.group(0)
        else:
            t = link_path(m.group(2))
            key = path_key(os.path.join(folder, t)) if t else None
            kind = "r" if key == r_key else "k" if key in k_keys else "x"
        seen[kind] += 1
        if kind not in change:
            return m.group(0)
        if kind == "bare":
            return new_id
        return "[%s](%s)" % (lead.sub(lambda g: g.group(1) + new_id, m.group(1)), m.group(2))

    return map_body(body, re.compile(LINK + "|" + id_token(old_id).pattern), repl), seen


def link_keys(text, folder):
    """글 안의 링크들이 가리키는 파일 (path_key 꼴)."""
    keys = set()
    for m in re.finditer(LINK, text):
        t = link_path(m.group(2))
        if t:
            keys.add(path_key(os.path.join(folder, t)))
    return keys


def name_pairs(old_name, new_name):
    """파일 이름이 글에 적히는 꼴마다 (옛 이름, 새 이름): 그대로, 공백만 %20 으로, 전부 % 로 바꾼 것."""
    pairs = []
    for old in (old_name, nfc(old_name)):
        for form in (str, lambda s: s.replace(" ", "%20"), quote):
            if (form(old), form(new_name)) not in pairs:
                pairs.append((form(old), form(new_name)))
    return pairs


def swap_names(text, pairs, stems):
    """글에 적힌 옛 파일 이름을 새 이름으로 바꾼다 (링크의 경로, 시안을 끼워 넣는 블록, 시안끼리의 링크)."""
    for old, new in pairs:
        text = re.sub(r"(?<![\w\-])%s(?![\w\-])" % re.escape(old), lambda m, new=new: new, text)
    for old, new in stems:   # [[파일 이름]] 꼴. 도구는 쓰지 않지만 사람이 적어 두었을 수 있다
        text = re.sub(r"(\[\[(?:[^\]\[|#\n]*/)?)%s(?=[\]|#])" % re.escape(old), lambda m, new=new: m.group(1) + new, text)
    return text


def rel_path(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def plan_renumber(docs, target, new_id):
    """target 문서의 번호를 new_id 로 바꾸려면 무엇을 고쳐야 하는지 계산한다. 파일은 건드리지 않는다.

    (계획, "")이나 (None, 바꿀 수 없는 까닭)을 돌려준다.
    """
    old_id = target.id
    tok = id_token(old_id)
    keepers = [d for d in docs if d.id == old_id and d is not target]
    r_key = path_key(target.path)
    k_keys = {path_key(d.path) for d in keepers}
    by_key = {path_key(d.path): d for d in docs}
    by_stem = {nfc(os.path.splitext(os.path.basename(d.path))[0]): d for d in docs}
    files = wiki_files()

    # 1. 이름을 바꿀 파일: 문서와, 문서와 이름이 같고 확장자만 다른 파일(시안 같은 첨부)
    moves, pairs, stems = [], [], []
    old_stem = nfc(os.path.splitext(os.path.basename(target.path))[0])
    if old_stem.startswith(old_id):
        new_stem = new_id + old_stem[len(old_id):]
        stems = [(old_stem, new_stem)]
        for path in files:
            name = os.path.basename(path)
            stem, ext = os.path.splitext(name)
            # 번호가 남는 문서가 다른 폴더에 같은 이름으로 있을 수 있다. 그것은 첨부가 아니므로 옮기지 않는다
            if nfc(stem) == old_stem and (path_key(path) == r_key or path_key(path) not in by_key):
                moves.append((path, os.path.join(os.path.dirname(path), new_stem + ext)))
                pairs += [p for p in name_pairs(name, new_stem + ext) if p not in pairs]
        moves.sort(key=lambda move: path_key(move[0]) != r_key)   # 문서가 맨 앞에 오게
        taken = [rel_path(dest) for src, dest in moves if os.path.exists(dest)]
        if taken:
            return None, "새 이름의 파일이 이미 있어 번호를 바꾸지 않았습니다: " + ", ".join(taken)
    moving = {path_key(src) for src, dest in moves} | {r_key}   # 번호를 바꿀 문서와 그 첨부

    # 2. 글을 고칠 파일
    plan = {"old": old_id, "new": new_id, "title": target.title, "moves": moves, "keepers": keepers,
            "edits": [],     # (경로, 새 글, BOM, 줄바꿈 꼴, 읽었을 때의 글)
            "moved": [],     # 옛 번호를 새 번호로 고친 파일
            "paths": [],     # 파일 경로만 고친 파일
            "unsure": []}    # (파일, 어느 쪽을 뜻했는지 알 수 없어 그대로 둔 곳)
    sides = {}   # 마크다운 파일마다 옛 번호로 뜻한 쪽: r 번호를 바꿀 문서 · k 번호가 남는 문서 · ? 가릴 수 없음 · "" 적지 않음
    texts = [p for p in files if p.lower().endswith(TEXT_FILES)]
    for path in sorted(texts, key=lambda p: not p.lower().endswith(".md")):   # 문서부터. 첨부는 주인 문서를 따른다
        try:
            text, bom, crlf = read_exact(path)
        except (OSError, UnicodeDecodeError):
            continue   # 글로 읽을 수 없는 파일은 건드리지 않는다
        key = path_key(path)
        folder = os.path.dirname(path)
        swapped = text
        if path.lower().endswith(".md"):
            front, body, callouts = split_md(text)
            rest = text[len(front):]
            if key == r_key:
                side = "r"
            elif key in k_keys:
                side = ""
            else:
                in_front = refs_in_front(front, tok)
                seen = walk_refs(body, old_id, new_id, folder, r_key, k_keys, ())[1]
                if not in_front and not sum(seen.values()):
                    side = ""        # 그 번호를 적지 않은 글
                elif not keepers:
                    side = "r"       # 번호가 겹치지 않았으면 그 번호의 문서는 하나뿐이다
                else:
                    doc = by_key.get(key)
                    me = id_token(doc.id) if doc is not None and doc.id else None
                    in_body, in_table = link_keys(body, folder), link_keys(callouts, folder)

                    def meant(member):
                        """이 글이 옛 번호로 member 문서를 뜻했다는 근거가 있는가."""
                        member_key = path_key(member.path)
                        if member_key in in_body:
                            return True
                        # 연결 표는 양쪽 방향의 연결을 함께 보여 준다. member 가 이 문서를 적어서 표에 나온 것일 수 있으면
                        # 이 글이 member 를 뜻했다는 근거가 되지 못한다
                        return member_key in in_table and not (me and me.search(member.front + member.body))

                    to_r, to_k = meant(target), any(meant(k) for k in keepers)
                    side = "r" if to_r and not to_k else "k" if to_k and not to_r else "?"
                    loose = seen["bare"] + seen["x"]
                    if side == "?" and (in_front or loose):
                        plan["unsure"].append((rel_path(path), ["머리말 " + k for k in in_front]
                                               + (["본문 %d곳" % loose] if loose else [])))
            sides[key] = side
            if side == "r":
                keys = REF_KEYS + ("id",) if key == r_key else REF_KEYS
                swapped = (swap_front(front, tok, new_id, keys)
                           + walk_refs(rest, old_id, new_id, folder, r_key, k_keys, ("bare", "r", "x"))[0])
            elif side == "?":   # 경로가 번호를 바꿀 문서를 가리키는 링크만 고친다
                swapped = front + walk_refs(rest, old_id, new_id, folder, r_key, k_keys, ("r",))[0]
        elif tok.search(text):
            owner = by_stem.get(nfc(os.path.splitext(os.path.basename(path))[0]))   # 이름이 같은 문서가 이 첨부의 주인이다
            owner_key = path_key(owner.path) if owner is not None else None
            if owner_key == r_key or not keepers:
                side = "r"
            elif owner_key in k_keys:
                side = "k"
            else:
                side = sides.get(owner_key) or "?"   # 주인이 없거나 주인 문서가 그 번호를 적지 않았으면 가릴 수 없다
            if side == "r":
                swapped = tok.sub(new_id, text)
            elif side == "?":
                plan["unsure"].append((rel_path(path), ["%d곳" % len(tok.findall(text))]))
        final = swap_names(swapped, pairs, stems)
        if final != text:
            plan["edits"].append((path, final, bom, crlf, text))
            # 무엇을 고쳤는지는 사람이 쓴 곳만 견줘 알린다. 연결 표만 달라진 문서는 build가 어차피 다시 만드므로 알리지 않는다
            own = (lambda t: split_md(t)[:2]) if path.lower().endswith(".md") else (lambda t: t)
            if key not in moving and own(swapped) != own(text):
                plan["moved"].append(rel_path(path))
            elif key not in moving and own(final) != own(text):
                plan["paths"].append(rel_path(path))
    return plan, ""


def apply_renumber(plan):
    """계획대로 파일 이름을 바꾸고 글을 고친다. 못 했으면 까닭을 돌려준다."""
    fixed = [rel_path(edit[0]) for edit in plan["edits"] if not os.access(edit[0], os.W_OK)]
    if fixed:
        return "쓸 수 없는 파일이 있어 아무것도 바꾸지 않았습니다: " + ", ".join(fixed)

    def same(path, was):
        try:
            return read_exact(path)[0] == was
        except (OSError, UnicodeDecodeError):
            return False

    # 계획을 세운 뒤에 다른 곳에서 고친 파일이 있으면 그 변경을 덮어쓰게 되므로 시작하지 않는다
    moved = [rel_path(edit[0]) for edit in plan["edits"] if not same(edit[0], edit[4])]
    if moved:
        return "무엇을 고칠지 계산한 뒤에 다른 곳에서 바뀐 파일이 있어 아무것도 바꾸지 않았습니다: %s. 다시 실행하세요." % ", ".join(moved)
    done = []
    try:
        for src, dest in plan["moves"]:
            os.rename(src, dest)
            done.append((src, dest))
    except OSError as e:
        for src, dest in reversed(done):
            os.rename(dest, src)
        return "파일 이름을 바꾸지 못해 아무것도 바꾸지 않았습니다 (%s). 다른 프로그램이 그 파일을 열고 있지 않은지 확인하세요." % e
    now = {path_key(src): dest for src, dest in done}
    for path, text, bom, crlf, was in plan["edits"]:
        write_exact(now.get(path_key(path), path), text, bom, crlf)
    return ""


def print_plan(plan):
    print("%s → %s  %s" % (plan["old"], plan["new"], plan["title"]))
    for i, (src, dest) in enumerate(plan["moves"]):
        print("  %s: %s → %s" % ("첨부" if i else "파일", rel_path(src), rel_path(dest)))
    if not plan["moves"]:
        print("  파일 이름이 옛 번호로 시작하지 않아 이름은 그대로 둡니다.")
    if plan["moved"]:
        print("  새 번호로 고친 곳: " + ", ".join(plan["moved"]))
    if plan["paths"]:
        print("  파일 경로만 고친 곳: " + ", ".join(plan["paths"]))
    if plan["unsure"]:
        print("  [확인] 아래는 %s 를 적었지만 어느 문서를 뜻했는지 가릴 수 없어 그대로 두었습니다. 지금은 번호가 남은 문서(%s)를 가리킵니다. "
              "번호를 바꾼 문서를 뜻한 곳이면 직접 %s 로 고치고 build 를 실행하세요."
              % (plan["old"], ", ".join(d.rel for d in plan["keepers"]), plan["new"]))
        for where, places in plan["unsure"]:
            print("    - %s: %s" % (where, ", ".join(places)))


def find_doc(docs, word):
    """renumber 에 준 말로 문서를 찾는다. 파일 경로(위키 폴더부터 적은 것이나 전체 경로), 파일 이름, 하나뿐인 ID를 받는다."""
    by_key = {path_key(d.path): d for d in docs}
    for base in (ROOT, os.getcwd()):
        doc = by_key.get(path_key(os.path.join(base, word)))
        if doc is not None:
            return doc, ""
    name = nfc(os.path.basename(word.replace("\\", "/")))
    same = [d for d in docs if nfc(os.path.basename(d.path)) in (name, name + ".md")]
    if len(same) != 1:
        same = [d for d in docs if d.id and d.id == word.strip().upper()]
    if len(same) == 1:
        return same[0], ""
    if same:
        return None, "%s 문서가 %d개입니다. 번호를 바꿀 쪽을 파일 경로로 주세요: %s" % (
            word.strip().upper(), len(same), ", ".join('"%s"' % d.rel for d in same))
    return None, "문서를 찾지 못했습니다: %s (위키 폴더부터의 파일 경로로 주세요. 예: 02-요구사항/REQ-002_제목.md)" % word


def cmd_renumber(words, dry_run=False):
    cfg, types = load_config()
    full = re.compile(r"^" + id_core(types) + r"$")
    docs = scan(types)
    targets = []
    for word in words:   # 하나라도 찾지 못하면 아무것도 바꾸지 않는다
        doc, why = find_doc(docs, word)
        if doc is None:
            print(why)
            return 1
        if not full.match(doc.id):
            print("%s: ID가 없거나 규칙에 맞지 않는 문서는 번호를 바꿀 수 없습니다. 머리말의 id 부터 바로잡으세요." % doc.rel)
            return 1
        if path_key(doc.path) not in targets:
            targets.append(path_key(doc.path))

    counters = load_counters()
    if dry_run:
        print("아직 아무것도 바꾸지 않았습니다. --dry-run 을 빼고 실행하면 아래처럼 바뀝니다.")
    code = 0
    for key in targets:
        docs = scan(types)   # 앞 문서의 번호를 바꾸며 글과 파일 이름이 달라졌으므로 다시 읽는다
        target = next(d for d in docs if path_key(d.path) == key)
        prefix = prefix_of(target.id)
        number = next_number(prefix, docs, counters)
        counters[prefix] = number
        plan, why = plan_renumber(docs, target, "%s-%0*d" % (prefix, int(cfg.get("digits", 3)), number))
        if plan is not None and not dry_run:
            why = apply_renumber(plan)
        if why:
            print("%s: %s" % (target.rel, why))
            code = 1
            break
        if not dry_run:
            write_text(COUNTER_PATH, counters_text(counters))
        print_plan(plan)
    if dry_run:
        return code
    built = run(write=True)
    if not built and os.path.exists(os.path.join(ROOT, DASHBOARD_FILE)):
        print("%s 와 WBS.md 에는 옛 번호가 남아 있습니다. dashboard.py 를 실행하면 새 번호로 바뀝니다." % DASHBOARD_FILE)
    return code or built


def cmd_list(words):
    cfg, types = load_config()
    docs, index, ordered, report = analyze(cfg, types)
    words = [w.lower() for w in words]
    shown = 0
    for d in ordered:
        hay = " ".join([d.id, d.title, types[prefix_of(d.id)]["name"], d.status, d.kind,
                        d.parent] + d.categories).lower()
        if all(w in hay for w in words):
            refs = ", ".join(sorted(d.out | d.inc)) or "-"
            line = "%s\t%s\t%s\t%s\t연결: %s" % (d.id, d.status or "-", d.title, d.rel, refs)
            if d.parent:
                line += "\t상위: " + d.parent
            if d.categories:
                line += "\t분류: " + ", ".join(d.categories)
            print(line)
            shown += 1
    print("%d건" % shown)
    if report.clashes:
        print("번호가 겹친 문서가 있어 겹친 번호는 한 건씩만 나옵니다: %s. check 로 확인하세요."
              % ", ".join(doc_id for doc_id, group in report.clashes))
    return 0


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS, help="위키 폴더")
    parser = argparse.ArgumentParser(prog="wiki.py", description="wikidocs 위키 관리 도구")
    parser.add_argument("--root", default=None, help="위키 폴더")
    sub = parser.add_subparsers(dest="cmd")
    p_init = sub.add_parser("init", parents=[common], help="위키 뼈대 만들기")
    p_init.add_argument("--project", default="", help="프로젝트 이름. 볼트 아래에 이 이름의 폴더를 만든다 (필수)")
    p_init.add_argument("--categories", default="", help="업무 분류. 쉼표로 구분 (새 위키에는 필수)")
    p_new = sub.add_parser("new", parents=[common], help="새 문서 만들기")
    p_new.add_argument("prefix")
    p_new.add_argument("title", nargs="+")
    p_new.add_argument("--related", default="")
    p_new.add_argument("--owner", default="")
    p_new.add_argument("--status", default="")
    p_new.add_argument("--parent", default="", help="상위 문서 ID")
    p_new.add_argument("--source", default="", help="원본 위치 (틀에 source 줄이 있을 때만 쓰인다)")
    p_new.add_argument("--category", default="", help="업무 분류. 여러 개는 쉼표로 (예: 대출,통계)")
    p_new.add_argument("--type", dest="kind", default="", help="요구사항 구분 (기능 / 비기능)")
    p_new.add_argument("--priority", default="", help="요구사항 우선순위 (상 / 중 / 하)")
    sub.add_parser("build", parents=[common], help="링크와 목록 갱신")
    sub.add_parser("check", parents=[common], help="검사만")
    p_list = sub.add_parser("list", parents=[common], help="문서 목록")
    p_list.add_argument("words", nargs="*")
    p_ren = sub.add_parser("renumber", parents=[common], help="문서에 새 번호 주기 (두 문서의 번호가 겹쳤을 때)")
    p_ren.add_argument("files", nargs="+", help="번호를 바꿀 문서. 위키 폴더부터의 파일 경로 (파일 이름이나 하나뿐인 ID도 받는다)")
    p_ren.add_argument("--dry-run", action="store_true", help="바꾸지 않고 무엇이 바뀔지만 보여 준다")
    args = parser.parse_args(argv[1:])
    if not args.cmd:
        print(__doc__)
        return 0

    if args.cmd == "init":
        base = os.path.abspath(os.path.expanduser(args.root)) if args.root else os.getcwd()
        return cmd_init(base, args.project, args.categories)
    root = find_root(args.root)
    if not root or not os.path.exists(os.path.join(root, "wiki.json")):
        print("wiki.json 이 있는 위키 폴더를 찾지 못했습니다. --root 로 지정하거나 먼저 init 을 실행하세요.")
        return 1
    set_root(root)
    # 위키를 고치는 명령은 한 번에 하나만 돈다. 읽기만 하는 명령은 고치는 실행이 있을 때만 그것이 끝나기를 기다린다
    writes = args.cmd in ("new", "build") or (args.cmd == "renumber" and not args.dry_run)
    try:
        with locked(ROOT, write=writes):
            if args.cmd == "new":
                return cmd_new(args.prefix, " ".join(args.title).strip(), args.related, args.owner,
                               args.status, args.parent, args.source, args.category, args.kind, args.priority)
            if args.cmd == "build":
                return run(write=True)
            if args.cmd == "check":
                return run(write=False)
            if args.cmd == "list":
                return cmd_list(args.words)
            if args.cmd == "renumber":
                return cmd_renumber(args.files, args.dry_run)
    except Busy as e:
        print(e)
    return 1


if __name__ == "__main__":
    try:
        code = main(sys.argv)
        sys.stdout.flush()
    except OSError as e:
        # 출력을 head 등으로 잘라 받은 경우. 파일 작업은 이미 끝났다. 윈도우에서는 BrokenPipeError 가 아니라
        # 다른 OSError 로 오므로, 출력이 정말 막혔는지 한 번 더 써 보고 가린다. 막힌 것이 아니면 다른 오류다.
        if not isinstance(e, BrokenPipeError):
            try:
                sys.stdout.flush()
            except OSError:
                pass
            else:
                raise
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 0
    sys.exit(code)

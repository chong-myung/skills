# wikidocs

옵시디언 볼트 안의 프로젝트 위키에 기획·설계 문서를 ID(`REQ-001`, `SCR-002` …)가 붙은 마크다운으로 쌓고, 기획 → 요구사항 → 화면 → API → 데이터 흐름에 맞춰 문서끼리 잇는 Claude Code 플러그인이다.

## 들어 있는 것

| 위치 | 내용 |
|---|---|
| `.claude-plugin/marketplace.json` | 이 폴더를 플러그인 마켓플레이스로 쓰게 하는 목록 |
| `wikidocs/` | 플러그인. 허브 스킬 `wiki-docs`, 하위 스킬 여섯 개, 쓰는 법을 묻는 질문에 답하는 스킬 `wiki-help`, 에이전트 `wiki-agents` |
| `wikidocs/skills/wiki-docs/scripts/` | 도구 `wiki.py`(init, new, build, check, list, renumber)와 `dashboard.py` |
| `wikidocs/skills/wiki-mockup-arena/scripts/arena.py` | 화면 시안 검사, 그림 찍기, 비교 페이지 |
| `wikidocs/skills/wiki-init/assets/wiki/` | 새 위키의 뼈대(`wiki.json`, 문서 틀, 목록 보기) |
| `tests/` | 도구의 회귀 테스트(`test_scripts.py`)와, 같은 순간에 만든 문서의 번호를 눈으로 보는 시연(`try_together.py`) |

## 설치

```
claude plugin marketplace add <이 폴더의 경로>
claude plugin install wikidocs@wikidocs-marketplace
```

Claude Code 안에서는 `/plugin marketplace add <경로>`, `/plugin install wikidocs@wikidocs-marketplace`로 한다.

폴더 경로로 더한 마켓플레이스는 그 폴더를 그대로 읽는다. 그래서 이 폴더의 파일을 고치면 따로 설치하지 않아도 반영된다. 다만 스킬과 에이전트의 정의는 세션을 시작할 때 읽으므로, 고친 뒤에는 새 세션을 열거나 `/reload-plugins`를 실행한다. 깃 저장소로 나눠 쓰는 경우에는 `wikidocs/.claude-plugin/plugin.json`의 `version`을 올려야 받는 쪽이 새 판으로 바뀐다.

## 갖춰야 하는 것

도구는 Python 3.8 이상만 있으면 돌고, 따로 설치할 패키지는 없다.

위키는 옵시디언 볼트 안에 만든다. 문서와 링크, `INDEX.md`, `TRACE.md`는 볼트에 아무 설정이 없어도 쓸 수 있다. 아래는 보기에만 필요하다.

| 볼트에 있어야 하는 것 | 없으면 |
|---|---|
| 코어 플러그인 Bases | `문서목록.base`와 대시보드 안의 목록·보드가 보이지 않는다 |
| Dataview 플러그인, 설정의 "JavaScript 쿼리" 켬 | WBS의 간트차트와 요구사항 모아보기가 보이지 않는다 |
| CSS 스니펫 `wiki.css` (`.obsidian/snippets/`) | 대시보드의 숫자 카드, 상태 표시, 막대와 문서의 연결 표가 꾸밈 없이 보인다 |
| `local-html-embed` 플러그인 (선택) | 화면 시안이 문서 안에 그려지지 않는다. 브라우저로 열어 본다 |

`wiki.css`는 이 플러그인에 들어 있지 않다. 플러그인은 `.obsidian/`을 고치지 않으므로, 스니펫과 플러그인 설정은 팀이 공유하는 볼트 설정에 들어 있어야 한다. `wiki.py init`은 끝에 "볼트 확인"으로 위 가운데 갖춰지지 않은 것을 알려 준다.

시안 여러 개를 비교할 때 그림을 찍으려면(`arena.py shots`) Chrome이나 Edge가 있어야 한다. 없으면 그림 없이 진행한다.

## 쓰는 법

Claude Code에서 말로 시킨다. "쇼핑몰 위키 만들어 줘", "이 요구사항정의서 위키로 옮겨 줘", "REQ-003에 이어진 화면이 뭐야", "SCR-002 시안 만들어 줘" 같은 말에 `wiki-docs` 스킬이 쓰인다. 쓰는 법이 궁금하면 "wikidocs 어떻게 써?", "시안은 어떻게 만들어?"처럼 묻거나 `/wikidocs:wiki-help`를 실행한다. `wiki-help` 스킬이 플러그인의 파일을 읽고 답하며, 위키는 고치지 않는다.

설계가 여러 갈래로 갈리는 결정(화면의 배치, API를 나누는 방식, 데이터 구조, 요구사항을 나누는 방식 등)은 "여러 안으로"라고 말하지 않아도 후보를 3~5개 동시에 만들어 비교한다. 후보는 Opus(추론 강도 xhigh)가 위키 밖의 임시 폴더에 만들고, Fable(추론 강도 high)이 검토해 하나를 정해 제시하며, 사용자가 확인한 것만 위키에 쓴다. 한 번에 에이전트가 넷에서 여섯 개 돌므로, 하나만 만들고 싶으면 "하나만" 또는 "아레나 없이"라고 말한다. 화면 시안은 `wiki-mockup-arena`, 그 밖의 결정은 `wiki-arena` 스킬이 맡는다. 대상 위키는 작업 폴더 `CLAUDE.md`의 두 줄로 정한다.

```
프로젝트 위키: 쇼핑몰
볼트 경로: C:\vault
```

도구를 직접 돌릴 수도 있다.

```
python wikidocs/skills/wiki-docs/scripts/wiki.py --root <위키 폴더> check
python wikidocs/skills/wiki-docs/scripts/wiki.py --root <위키 폴더> list 회원
python wikidocs/skills/wiki-docs/scripts/dashboard.py --root <위키 폴더>
python wikidocs/skills/wiki-mockup-arena/scripts/arena.py check <시안 파일.html>
```

`check`와 `list`는 파일을 바꾸지 않는다. `build`, `new`, `renumber`, `dashboard.py`는 위키의 파일을 고친다.

## 여러 사람이 함께 쓸 때

문서 번호는 그 폴더에 "지금 있는 마지막 번호 + 1"로 매긴다. 여럿이 함께 쓰는 길은 둘이고, 번호가 겹치는 것을 막는 방식이 다르다.

**한 폴더를 같은 순간에 함께 쓸 때**(에이전트 여럿, 창 여럿, 공유 폴더)는 도구가 차례를 세운다. 위키를 고치는 명령(`new`, `build`, `renumber`, `dashboard.py`, `init`)은 한 위키에서 한 번에 하나만 돌고, 뒤에 온 실행은 앞의 것이 끝나기를 기다렸다가 다음 번호를 받는다.

- 도는 동안 위키 폴더에 `.~wiki-lock.tmp`라는 빈 파일이 있다가 끝나면 없어진다. 잠금은 운영체제가 쥐고 있어서 실행이 죽으면 저절로 풀리고, 남은 파일은 다음 실행이 지운다. 깃으로 공유하면 이 이름을 `.gitignore`에 넣는다.
- 60초를 기다려도 차례가 오지 않으면 아무것도 바꾸지 않고 멈춘다. 시간은 환경 변수 `WIKIDOCS_LOCK_WAIT`(초)로 바꾼다.
- `build`는 문서를 읽은 뒤 쓰기 직전에 그 파일이 그사이 바뀌었는지 다시 본다. 다른 에이전트나 편집기가 고친 문서는 덮어쓰지 않고 다시 읽어 계산한다.
- 잠금 파일을 만들 수 없거나 파일 잠금을 받지 않는 저장소에서는 잠그지 않고 돈다. 그때 겹친 번호는 아래의 방법으로 푼다.

차례를 세우는 것이 실제로 듣는지는 직접 볼 수 있다. 아래 명령은 임시 폴더에 위키를 만들어 화면·API 문서 8개를 같은 순간에 만들어 보고, 잠금을 껐을 때와 켰을 때 폴더에 생긴 문서의 번호를 나란히 보여 준다. 20초쯤 걸리고, 실제 볼트는 건드리지 않는다.

```
python tests/try_together.py
```

**각자 컴퓨터의 사본을 쓰고 나중에 합칠 때**(동기화 도구, 깃)는 사본끼리 서로 기다릴 수 없다. 두 사람이 서로의 새 문서를 받기 전에 같은 종류의 문서를 만들면 같은 번호가 두 문서에 붙는다. 번호를 내주는 서버가 없으므로 이것을 미리 막지는 못하고, 대신 두 문서가 한 폴더에 모이면 도구가 알아채고 멈춘다.

- `check`가 겹친 문서와 번호를 바꿀 쪽의 제안을 보여 준다. 풀 때까지 `build`, `new`, `dashboard.py`는 아무 파일도 고치지 않는다. 겹친 채로 링크를 다시 쓰면 그 번호를 적은 문서가 어느 쪽을 뜻했는지 알 수 없게 되기 때문이다.
- `renumber`가 한쪽 문서에 새 번호를 주고, 파일 이름과 이름이 같은 첨부(시안), 그 문서를 가리키던 다른 문서까지 함께 고친다. 같은 번호의 다른 문서를 가리키던 곳은 그대로 둔다. 가릴 수 없던 곳은 고치지 않고 `[확인]`으로 알려 준다.

```
python wikidocs/skills/wiki-docs/scripts/wiki.py --root <위키 폴더> renumber "02-요구사항/REQ-016_회원-탈퇴.md" --dry-run
python wikidocs/skills/wiki-docs/scripts/wiki.py --root <위키 폴더> renumber "02-요구사항/REQ-016_회원-탈퇴.md"
```

번호는 한 사람만 바꾸고, 바꾸기 전에 팀의 변경을 모두 받는다. 어느 쪽을 바꿀지의 기준과 순서는 `wikidocs/skills/wiki-docs/playbooks/team.md`에 있다. 문서를 만들기 전에 팀의 변경을 먼저 받고, 만든 문서를 바로 공유하면 겹칠 일이 줄어든다.

팀원 모두가 같은 판의 플러그인을 써야 한다. 이 기능이 없는 예전 판의 `build`는 번호가 겹쳐도 링크를 한쪽 문서로 돌려 쓴다.

## 고칠 때

```
python -m unittest discover -s tests -v
claude plugin validate .
```

테스트는 임시 폴더에 볼트를 만들어 도구를 돌려 보고 지운다. 실제 볼트는 건드리지 않는다. 도구를 고쳤으면 테스트를 돌리고, 버그를 고쳤으면 그 버그를 다시 만드는 테스트를 `tests/test_scripts.py`에 더한다.

`dashboard.py`는 `wiki.py`를 가져다 쓴다(문서 읽기, 연결 계산, 상태와 우선순위의 이름, 미결 사항 표 읽기). 한쪽에서 이름이나 모양을 바꾸면 다른 쪽도 함께 본다.

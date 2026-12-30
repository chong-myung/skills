#!/usr/bin/env python3
"""위키 문서를 읽어 DASHBOARD.md(대시보드)와 WBS.md(요구사항 일정)를 만든다.

    python dashboard.py --root <위키>          # build를 먼저 실행한 뒤 대시보드 갱신
    python dashboard.py --root <위키> --no-build

wikidocs 플러그인의 skills/wiki-docs/scripts/ 에서 실행한다(같은 폴더의 wiki.py를 쓴다). 위키 폴더에 복사하지 않는다.
--root 를 생략하면 현재 폴더에서 위로 올라가며 wiki.json 이 있는 폴더를 찾는다.

읽는 것
  - 머리말: id, title, status, priority, type(기능/비기능), category(여러 개), parent
  - 본문: "미결 사항" 표(상태가 '열림'인 줄과 '가정'인 줄), "수용 기준" 표(☐ 미확인, ☑ 확인),
    의사결정 문서의 "> **결정:**" 줄
  - 문서 사이의 연결: wiki.py가 계산한 것을 그대로 쓴다
  - 요구사항 일정(start, end)은 읽지 않는다. WBS.md 안의 Dataview 블록이 옵시디언에서 바로 읽어 그린다

세는 것
  - 폐기한 문서는 집계(문서 수, 확정 비율, 열린 미결, 수용 기준, 요구사항 범위, 설계 흐름)에서 뺀다.
    '진행 현황'의 상태별 건수, '의사결정' 표, '최근 수정한 문서'에는 그대로 나온다.
  - build에 오류가 있으면 대시보드를 다시 만들지 않고, 그 오류를 보여 준 뒤 1로 끝난다.
  - wiki.py와 같은 잠금을 잡고 돈다. 같은 위키를 고치는 다른 실행이 있으면 그것이 끝나기를 기다린다.

위키가 옵시디언 볼트의 하위 폴더(프로젝트 폴더)에 있어도 된다. 옵시디언이 볼트 기준 경로로 찾는 것
(간트차트가 읽는 폴더, 문서목록.base를 끼워 넣는 줄)에는 볼트에서 본 프로젝트 경로를 붙인다.
경로는 위로 올라가며 .obsidian 폴더를 찾아 정하고, 없으면 wiki.json의 vault_path를 쓴다.

옵시디언에서 보기 좋게 하려고 네 가지를 쓴다. 색과 배치는 `.obsidian/snippets/wiki.css`가 입힌다.
다른 도구에서는 평범한 글자로 보인다.
  - 머리말 `cssclasses: dashboard`: 대시보드와 WBS만 넓게 보여 준다.
  - `> [!kpi]` 콜아웃: 숫자 카드.
  - `<span class="pill ...">`: 상태·우선순위 표시.
  - `<span class="wk-track">`, `<div class="wk-seg">`: 표 안의 막대와 상태 띠. 숫자는 옆에 글자로도 적는다.
"""
import os, re, sys, json, subprocess, datetime
from collections import Counter

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = None   # main()에서 정한다
sys.path.insert(0, HERE)
import wiki  # noqa: E402  (같은 폴더의 wiki.py)

OUT = None
WBS_FILE = 'WBS.md'         # 요구사항 일정(간트차트와 날짜 입력 표)을 따로 담는 페이지
BASE_FILE = '문서목록.base'
BOARD_VIEW = '상태 보드'   # 문서목록.base 안의 칸반 보기 이름
GANTT_VIEW = '일정'        # 문서목록.base 안의 날짜 입력용 보기 이름
PRIOS = wiki.PRIORITIES     # 상 / 중 / 하
NO_PRIO = '미정'
CONFIRMED = wiki.CONFIRMED  # 확정
DROPPED = wiki.DROPPED      # 폐기. 이 상태의 문서는 집계에서 뺀다
ID_CORE = r'[A-Z]+-\d{3,}'  # 문서 ID의 꼴. main()에서 wiki.json의 접두어로 좁힌다
LINK_RE = r'\[[^\]\n]*\]\(' + wiki.LINK_TARGET + r'\)'   # 마크다운 링크 하나 (wiki.py와 같은 규칙)
# 표시할 값 -> wiki.css의 pill-* 이름
PILL = {'초안': 'draft', '검토중': 'review', '확정': 'done', '폐기': 'dropped',
        '상': 'high', '중': 'mid', '하': 'low', '비기능': 'review'}
# 문서 상태 -> wiki.css의 wk-seg-* 이름 (상태 띠의 색). wiki.json에 상태를 더하면 여기와 wiki.css에도 더한다.
SEG = {'초안': 'draft', '검토중': 'review', '확정': 'done', '폐기': 'dropped'}
# 의사결정 문서는 상태를 이렇게 읽는다
DECISION = {'초안': '미정', '검토중': '제안', '확정': '결정', '폐기': '기각·대체'}


# WBS 페이지의 간트차트. Dataview가 실행하는 JavaScript다(Dataview 설정의 'JavaScript 쿼리'가 켜져 있어야 한다).
# @@FOLDER@@, @@CATS@@, @@PRIOS@@ 자리는 wiki.json의 값으로 바뀐다.
GANTT_JS = r'''// 요구사항 간트차트. 머리말의 start(시작일), end(종료일)를 읽는다.
// wikidocs 플러그인의 dashboard.py가 만든 블록이라 dashboard.py를 다시 실행하면 덮어쓴다. 고치려면 그 파일의 GANTT_JS를 고친다.
const FOLDER = @@FOLDER@@;
const CATS = @@CATS@@;                 // 분류 순서 (wiki.json의 categories)
const PRIOS = @@PRIOS@@;
const MODES = [["cat", "분류 › 상위 요구사항"], ["parent", "상위 요구사항별"], ["prio", "우선순위별"]];
const DEFAULT_MODE = "cat";            // 처음 보여 줄 묶음
const TITLE_MAX = 22;                  // 막대 이름에 쓰는 제목 글자 수
const KEY = "wiki-gantt-mode";

const DateTime = dv.luxon.DateTime;
const has = v => v !== null && v !== undefined && v !== "";
const day = v => {
  if (!has(v)) return null;
  if (DateTime.isDateTime(v)) return v.isValid ? v.startOf("day") : null;
  const d = DateTime.fromISO(String(v).trim().slice(0, 10));
  return d.isValid ? d.startOf("day") : null;
};
const list = v => (!has(v) ? [] : Array.isArray(v) ? v : typeof v.array === "function" ? v.array() : [v]).map(String).filter(s => s);
const clean = s => String(s ?? "").replace(/[:;#]/g, " ").replace(/\s+/g, " ").trim();
const cut = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);
const iso = d => d.toFormat("yyyy-MM-dd");
const byStart = (a, b) => a.s.toMillis() - b.s.toMillis() || a.id.localeCompare(b.id);

// 1. 문서 읽기
const notes = [];
const items = dv.pages('"' + FOLDER + '"')
  .where(p => has(p.id) && String(p.id).startsWith("REQ-") && String(p.status ?? "") !== "폐기")
  .array()
  .map(p => {
    const i = { id: String(p.id), title: clean(p.title ?? p.file.name), prio: String(p.priority ?? ""), cats: list(p.category),
                parent: has(p.parent) ? String(p.parent) : "", path: p.file.path, s: day(p.start), e: day(p.end), kids: [], sum: false };
    if ((has(p.start) && !i.s) || (has(p.end) && !i.e)) { notes.push(i.id + ": 날짜를 YYYY-MM-DD로 적어야 합니다"); i.s = i.e = null; }
    else if (!!i.s !== !!i.e) { notes.push(i.id + ": 시작일과 종료일 가운데 하나만 있습니다"); i.s = i.e = null; }
    else if (i.s && i.e < i.s) { notes.push(i.id + ": 종료일이 시작일보다 앞섭니다"); i.s = i.e = null; }
    return i;
  })
  .sort((a, b) => a.id.localeCompare(b.id));

// 2. 상위와 하위. 상위에 날짜가 없으면 하위의 기간을 합친다
const byId = new Map(items.map(i => [i.id, i]));
const rootOf = i => { let r = i; for (let n = 0; n < 5 && r.parent && byId.has(r.parent) && byId.get(r.parent) !== r; n++) r = byId.get(r.parent); return r; };
const tops = [];
for (const i of items) { const r = rootOf(i); if (r === i) tops.push(i); else r.kids.push(i); }
for (const t of tops) {
  const ks = t.kids.filter(k => k.s);
  if (!t.s && ks.length) { t.s = DateTime.min(...ks.map(k => k.s)); t.e = DateTime.max(...ks.map(k => k.e)); t.sum = true; }
}
const dated = items.filter(i => i.s && !i.sum);

// 분류별 막대 색. 색은 분류 순서(wiki.json의 categories)에 묶여 있어 묶음을 바꿔도 그대로다.
// 번호는 wiki.css의 --wk-cat-1 ~ 8에 대응한다. 분류가 없거나 아홉 번째부터는 0(회색)이다.
const CAT_COLORS = 8;
const catOf = i => i.cats.find(c => CATS.includes(c)) || rootOf(i).cats.find(c => CATS.includes(c)) || "";
const slotOf = i => { const n = CATS.indexOf(catOf(i)); return n >= 0 && n < CAT_COLORS ? n + 1 : 0; };
const shown = tops.filter(t => t.s).sort(byStart);

// 3. 그리기
let mode = DEFAULT_MODE;
try { mode = window.localStorage.getItem(KEY) || DEFAULT_MODE; } catch (e) {}
if (!MODES.some(m => m[0] === mode)) mode = DEFAULT_MODE;

const taskLine = (i, child) => "    " + (child ? "└ " : "") + i.id + " " + cut(i.title, TITLE_MAX) + (i.sum ? " (하위 합계)" : "")
  + " :" + (i.sum ? "done, " : child ? "active, " : "") + iso(i.s) + ", " + iso(i.e.plus({ days: 1 }));
const groupOf = t => {
  if (mode === "parent") return t.id + " " + cut(t.title, 12);
  if (mode === "prio") return PRIOS.includes(t.prio) ? "우선순위 " + t.prio : "우선순위 미정";
  return CATS.includes(t.cats[0]) ? t.cats[0] : "분류 없음";
};
const groupOrder = () => {
  if (mode === "parent") return shown.map(groupOf);
  if (mode === "prio") return [...PRIOS.map(p => "우선순위 " + p), "우선순위 미정"];
  return [...CATS, "분류 없음"];
};

const head = dv.el("div", "", { cls: "wiki-gantt-head" });
const buttons = MODES.map(([key, label]) => {
  const b = head.createEl("button", { text: label });
  b.addEventListener("click", () => { mode = key; try { window.localStorage.setItem(KEY, key); } catch (e) {} draw(); });
  return [key, b];
});
let parts = [];
const add = md => { const el = dv.el("div", md, { cls: "wiki-gantt" }); parts.push(el); return el; };

// 막대나 이름을 누르면 그 요구사항 문서를 연다. Ctrl(맥은 ⌘)을 누른 채 누르거나 가운데 버튼으로 누르면 새 탭에 연다.
// 차트가 다시 그려져도 듣고 있도록, 막대가 아니라 차트를 담은 칸에 걸어 둔다.
const idAtStart = s => { const m = /^[\s└]*([A-Z]+-\d+)/.exec(s || ""); return m ? m[1] : ""; };   // 이름 맨 앞의 문서 번호 (하위 표시 └ 는 건너뛴다)
function labelAt(evt) {
  let t = evt.target;
  const doc = t && t.ownerDocument;
  if (doc && doc.elementFromPoint) t = doc.elementFromPoint(evt.clientX, evt.clientY) || t;   // 차트가 마우스를 붙잡고 있어도 실제로 누른 곳을 찾는다
  if (!t || !t.closest) return "";
  const hit = t.closest(".pele-task, .pele-section-label");                                   // 옵시디언이 그리는 차트
  if (hit) return hit.textContent;
  if (t.matches("rect.task")) {                                                               // 예전 Mermaid 차트: 막대와 이름이 따로 있다
    const label = t.ownerSVGElement.querySelector("#" + CSS.escape(t.id + "-text"));
    return label ? label.textContent : "";
  }
  const text = t.closest("text");
  return text ? text.textContent : "";
}
function openPicked(evt) {
  if (evt.type === "auxclick" && evt.button !== 1) return;
  const item = byId.get(idAtStart(labelAt(evt)));
  if (!item) return;
  evt.preventDefault();
  evt.stopPropagation();
  (dv.app || window.app).workspace.openLinkText(item.path, "", evt.type === "auxclick" || evt.ctrlKey || evt.metaKey);
}

// 차트는 조금 뒤에 그려지므로, 막대가 생길 때마다 그 요구사항의 분류 번호를 막대에 적어 둔다. 색은 wiki.css가 입힌다.
function paint(chart) {
  const mark = (el, label) => {
    const item = byId.get(idAtStart(label));
    if (item && el.getAttribute("data-wk-cat") !== String(slotOf(item))) el.setAttribute("data-wk-cat", String(slotOf(item)));
  };
  chart.querySelectorAll(".pele-task").forEach(el => mark(el, el.textContent));
  chart.querySelectorAll("rect.task").forEach(el => {                                            // 예전 Mermaid 차트
    const label = el.ownerSVGElement.querySelector("#" + CSS.escape(el.id + "-text"));
    if (label) mark(el, label.textContent);
  });
}

function draw() {
  parts.forEach(el => el.remove());
  parts = [];
  buttons.forEach(([key, b]) => b.classList.toggle("is-active", key === mode));
  head.style.display = shown.length ? "" : "none";
  if (!shown.length) {
    add("> [!info] 아직 일정이 없습니다\n> 아래 표의 시작일·종료일 칸에 날짜를 넣으면 여기에 막대가 생깁니다.");
  } else {
    const min = DateTime.min(...shown.map(t => t.s)), max = DateTime.max(...shown.map(t => t.e));
    const days = Math.round(max.diff(min, "days").days) + 1;
    const today = DateTime.now().startOf("day");
    const axis = days <= 21 ? ["%m/%d", "1day"] : days <= 120 ? ["%m/%d", "1week"] : ["%y.%m", "1month"];
    const body = [];
    let longest = 4;
    for (const g of groupOrder()) {
      const lines = [];
      for (const t of shown.filter(t => groupOf(t) === g)) {
        lines.push(taskLine(t, false));
        for (const k of t.kids.filter(k => k.s).sort(byStart)) lines.push(taskLine(k, true));
      }
      if (lines.length) { body.push("    section " + g, ...lines); longest = Math.max(longest, g.length); }
    }
    const width = Math.max(640, Math.floor(dv.container.clientWidth || head.clientWidth || 960));   // 차트를 본문 폭에 맞춘다
    const conf = { gantt: { useWidth: width, barHeight: 22, barGap: 6, topPadding: 44, leftPadding: Math.min(240, 14 * longest + 28), rightPadding: 60,
                            gridLineStartPadding: 36, fontSize: 12, sectionFontSize: 13, numberSectionStyles: 2,
                            topAxis: body.length > 16 } };   // 줄이 많으면 날짜 눈금을 위에도 둔다
    const src = ["%%{init: " + JSON.stringify(conf) + "}%%", "gantt", "    dateFormat YYYY-MM-DD", "    axisFormat " + axis[0],
                 "    tickInterval " + axis[1], ...(axis[1] === "1week" ? ["    weekday monday"] : []),
                 ...(today < min || today > max ? ["    todayMarker off"] : []), ...body].join("\n");
    const fence = "`".repeat(3);
    add("일정이 있는 요구사항 **" + dated.length + "건** (전체 " + items.length + "건) · " + iso(min) + " ~ " + iso(max)
        + ' <span class="wk-key wk-key-parent"></span>상위 요구사항 <span class="wk-key wk-key-child"></span>하위'
        + ' <span class="wk-key wk-key-sum"></span>하위의 기간을 합친 것');   // 막대 색은 wiki.css의 12번
    const used = [...new Set(items.filter(i => i.s).map(slotOf))].sort((a, b) => (a || 99) - (b || 99));
    add("막대 색은 분류: " + used.map(n => '<span class="wk-key wk-key-cat" data-wk-cat="' + n + '"></span>'
        + (n ? CATS[n - 1] : "분류 없음")).join(" "));
    const chart = add(fence + "mermaid\n" + src + "\n" + fence);
    paint(chart);
    new MutationObserver(() => paint(chart)).observe(chart, { childList: true, subtree: true });
    chart.addEventListener("click", openPicked, true);
    chart.addEventListener("auxclick", openPicked, true);
    chart.addEventListener("mousedown", evt => {            // 가운데 버튼으로 눌렀을 때 화면이 자동으로 굴러가지 않게
      if (evt.button === 1 && byId.has(idAtStart(labelAt(evt)))) evt.preventDefault();
    }, true);
  }
  if (notes.length) add("> [!warning] 차트에서 뺀 문서 " + notes.length + "건\n" + notes.map(n => "> - " + n).join("\n"));
}
draw();

// 4. 차트를 담은 칸의 폭이 바뀌면 다시 그린다
//    (창 크기를 바꿀 때, 사이드바를 여닫을 때, 다른 문서에 갔다가 돌아와서 폭이 뒤늦게 정해질 때)
const box = dv.container;
if (box && typeof ResizeObserver !== "undefined") {
  if (box.wikiGanttWatch) box.wikiGanttWatch.disconnect();   // 이 블록이 다시 실행되면 앞에 걸어 둔 것은 끈다
  let seen = box.clientWidth, timer = null;
  const watch = new ResizeObserver(() => {
    if (!head.isConnected) { watch.disconnect(); return; }
    const w = box.clientWidth;
    if (!w || Math.abs(w - seen) < 8) return;                // 숨겨졌거나(0) 거의 그대로면 그대로 둔다
    seen = w;
    clearTimeout(timer);
    timer = setTimeout(() => { if (head.isConnected) draw(); }, 150);
  });
  watch.observe(box);
  box.wikiGanttWatch = watch;
}
'''


def vault_path(cfg):
    """볼트에서 본 이 위키(프로젝트 폴더)의 경로. 위키가 볼트 맨 위에 있으면 빈 문자열."""
    cur = ROOT
    while True:
        if os.path.isdir(os.path.join(cur, '.obsidian')):
            rel = os.path.relpath(ROOT, cur).replace(os.sep, '/')
            return '' if rel == '.' else rel
        nxt = os.path.dirname(cur)
        if nxt == cur:
            return str(cfg.get('vault_path') or '').strip('/')
        cur = nxt


def in_vault(cfg, path):
    base = vault_path(cfg)
    return base + '/' + path if base else path


def gantt_block(cfg, types):
    js = GANTT_JS.strip('\n')
    for key, value in (('@@FOLDER@@', in_vault(cfg, types['REQ']['folder'])), ('@@CATS@@', cfg.get('categories', [])), ('@@PRIOS@@', PRIOS)):
        js = js.replace(key, json.dumps(value, ensure_ascii=False))
    return ['```dataviewjs'] + js.split('\n') + ['```']


# 본문의 절과 표는 wiki.py의 것으로 읽는다. check의 경고와 대시보드의 숫자가 같은 줄을 세게 하기 위해서다
section, table_rows, filled = wiki.section, wiki.table_rows, wiki.filled


def esc(s):
    return s.replace('|', '\\|').replace('\n', ' ')


def pill(text):
    """상태·우선순위 값을 색 표시로 감싼다. 모르는 값은 그대로 둔다."""
    kind = PILL.get(text.strip())
    return '<span class="pill pill-%s">%s</span>' % (kind, esc(text)) if kind else esc(text)


def pct(a, b):
    return '%d%%' % round(100 * a / b) if b else '-'


def bar(n, top):
    """표 안의 막대. 가장 큰 값(top)을 꽉 찬 길이로 잡는다. 숫자는 막대 앞에 그대로 적는다."""
    fill = '<span class="wk-fill" style="width:%d%%"></span>' % max(1, round(100 * n / top)) if n and top else ''
    return '<span class="wk-num">%d</span><span class="wk-track">%s</span>' % (n, fill)


def status_strip(counts):
    """전체 문서가 상태별로 얼마나 되는지 한 줄 띠와 범례로 그린다. counts는 (상태, 건수) 목록."""
    if not sum(n for _, n in counts):
        return []
    kind = lambda s: SEG.get(s, 'draft')
    segs = ''.join('<span class="wk-seg-%s" style="flex-grow:%d" title="%s %d건"></span>' % (kind(s), n, s, n)
                   for s, n in counts if n)
    legend = ''.join('<span class="wk-dot wk-seg-%s"></span>%s<b>%d</b>' % (kind(s), s, n) for s, n in counts)
    return ['<div class="wk-seg">%s</div>' % segs, '', '<div class="wk-legend">%s</div>' % legend, '']


def prepare(docs):
    """wiki.py의 문서 객체에 대시보드가 쓰는 값을 붙인다."""
    for d in docs:
        d.prefix = wiki.prefix_of(d.id)
        d.status = d.status or '(없음)'
        d.priority = d.meta.get('priority', '').strip()
        d.mtime = os.path.getmtime(d.path)
        # 열린 미결 사항: 질문이 적혀 있고 마지막 열이 '열림'인 줄
        d.open_q = wiki.open_questions(d.body)
        # 확인할 가정: 같은 표에서 마지막 열이 '가정'인 줄 (추정한 답으로 썼고 확인받지 않은 것)
        d.assumed_q = wiki.assumed_questions(d.body)
        # 수용 기준: 기준이 적혀 있는 줄만 센다 (☐ 미확인, ☑ 확인)
        ac = [r for r in table_rows(section(d.body, '수용 기준')) if len(r) > 1 and filled(r[1])]
        d.ac_total = sum(1 for r in ac if '☐' in r[-1] or '☑' in r[-1])
        d.ac_done = sum(1 for r in ac if '☑' in r[-1])
        m = re.search(r'^> \*\*결정:\*\*\s*(.*)$', d.body, re.M)
        d.decision = m.group(1).strip() if m else ''


def linkify(text, by_id):
    """표 칸 안의 ID를 링크로 (코드는 그대로 두고, 문서로 가는 링크는 대시보드 기준 경로로 다시 건다)."""
    def rep(m):
        d = by_id.get(m.group(0))
        return link(d) if d else m.group(0)

    def relink(p):
        if p.startswith('`'):
            return p
        # build가 문서 폴더 기준으로 만든 링크는 대시보드(루트) 기준으로 다시 건다.
        # 링크 글자가 "REQ-001"이든 "REQ-001 회원가입"이든 맨 앞의 ID로 문서를 찾는다
        m = re.match(r'\[((%s)(?:\s[^\]]*)?)\]' % ID_CORE, p)
        return link(by_id[m.group(2)], m.group(1)) if m and m.group(2) in by_id else p

    # 나눈 결과는 [글, 코드나 링크, 글, 코드나 링크, ...] 순서다. 글 안의 ID만 링크로 바꾼다
    parts = re.split(r'(`[^`]*`|%s)' % LINK_RE, text)
    for i, p in enumerate(parts):
        parts[i] = relink(p) if i % 2 else re.sub(r'(?<![A-Za-z0-9_\-/#=])(?:%s)(?![A-Za-z0-9_])' % ID_CORE, rep, p)
    return ''.join(parts)


def link(d, text=None):
    return '[%s](%s)' % (text or d.id, d.rel.replace(' ', '%20'))


def named(d):
    return link(d, '%s %s' % (d.id, esc(d.title)))


def build_dashboard(cfg, types, docs, index):
    statuses = cfg.get('statuses', [])
    categories = cfg.get('categories', [])
    by_id = {d.id: d for d in docs}
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    # 폐기한 문서는 집계에서 뺀다. 지우지 않고 폐기로 두는 것이 원칙이라, 세면 비율이 끝내 100%에 닿지 못한다.
    # 상태별 건수를 보는 '진행 현황', 기각·대체를 보여 주는 '의사결정', '최근 수정'에는 그대로 나온다.
    live = [d for d in docs if d.status != DROPPED]
    dropped = len(docs) - len(live)

    def kids_of(d):
        return [by_id[k] for k in sorted(d.kids) if by_id[k].status != DROPPED]

    def reach(d, prefix):
        return wiki.reach(index, d, prefix, live=True)

    open_total = sum(len(d.open_q) for d in live)
    assumed_total = sum(len(d.assumed_q) for d in live)
    ac_total = sum(d.ac_total for d in live)
    ac_done = sum(d.ac_done for d in live)
    confirmed = sum(1 for d in live if d.status == CONFIRMED)
    pln = [d for d in live if d.prefix == 'PLN']
    reqs = [d for d in live if d.prefix == 'REQ']
    # 상위가 폐기됐으면 그 하위를 맨 위 요구사항으로 본다 (살아 있는 요구사항이 목록에서 빠지지 않게)
    tops = [d for d in reqs if not d.parent or by_id[d.parent].status == DROPPED]
    split = [d for d in tops if kids_of(d)]
    # 실제로 화면까지 내려가야 하는 단위: 하위가 없는 기능 요구사항
    leaves = [d for d in reqs if not kids_of(d) and d.kind != '비기능']
    with_screen = sum(1 for d in leaves if reach(d, 'SCR'))

    project = str(cfg.get('project') or '').strip()
    has_base = os.path.exists(os.path.join(ROOT, BASE_FILE))   # 보기 파일이 없으면 끼워 넣는 줄을 뺀다
    base_ref = in_vault(cfg, BASE_FILE)                         # 옵시디언은 볼트 기준 경로로 찾는다
    out = ['---', 'cssclasses:', '  - dashboard', '---', '', '# %s' % (project + ' 대시보드' if project else '대시보드'), '',
           '> 갱신 %s · wikidocs 플러그인의 `dashboard.py`로 다시 만든다. 이 파일은 고치지 않는다(다시 만들 때 덮어쓴다).' % now, '']
    quick = ['[전체 목록](INDEX.md)', '[추적표](TRACE.md)']
    quick = (['[WBS (요구사항 일정)](%s)' % WBS_FILE] if 'REQ' in types else []) + quick
    quick += ['[문서 목록 (Bases)](%s)' % BASE_FILE.replace(' ', '%20')] if has_base else []
    quick = [named(d) for d in pln] + quick
    out += ['바로가기: ' + ' · '.join(quick), '']

    # 1. 한눈에
    out += ['## 한눈에', '',
            '> [!kpi] 한눈에',
            '> - **%d** 문서' % len(live) + (' · 폐기 %d건은 뺌' % dropped if dropped else ''),
            '> - **%d** 확정 · %s' % (confirmed, pct(confirmed, len(live))),
            '> - **%d** 열린 미결' % open_total,
            '> - **%d** 확인할 가정' % assumed_total,
            '> - **%d / %d** 수용 기준 확인 · %s' % (ac_done, ac_total, pct(ac_done, ac_total)),
            '> - **%d / %d** 하위로 나눈 요구사항' % (len(split), len(tops)),
            '> - **%d / %d** 화면이 연결된 요구사항' % (with_screen, len(leaves)), '']
    if dropped:
        out += ['폐기한 문서 %d건은 위 숫자와 아래의 요구사항·설계 집계에서 뺐다. '
                '진행 현황, 의사결정, 최근 수정 목록에는 그대로 나온다.' % dropped, '']

    # 2. 설계 흐름: 요구사항이 정책·화면·API·데이터까지 얼마나 내려갔나
    out += ['## 설계 흐름', '',
            '하위가 없는 기능 요구사항 %d건이 각 단계의 문서와 이어졌는지 센다. API와 데이터는 화면을 거쳐 이어진 것도 포함한다.' % len(leaves), '',
            '| 단계 | 문서 | 이어진 요구사항 |', '|---|---|---|']
    for p in ['POL', 'SCR', 'API', 'DAT', 'ARC', 'ADR']:
        if p not in types:
            continue
        n_docs = sum(1 for d in live if d.prefix == p)
        n_req = sum(1 for d in leaves if reach(d, p))
        out.append('| %s | %d건 | %d / %d (%s) |' % (wiki.type_heading(types[p]), n_docs, n_req, len(leaves), pct(n_req, len(leaves))))
    out.append('')

    # 3. 범위 확정 전 확인할 것 (기획 문서의 열린 미결)
    pq = [(d, r) for d in pln for r in d.open_q]
    if pq:
        out += ['## 범위 확정 전 확인할 것', '',
                '기획 문서의 미결 사항 중 열려 있는 것. 답이 나오면 해당 문서 표의 상태를 `닫힘`으로 바꾼다.', '',
                '| 질문 | 출처 |', '|---|---|']
        out += ['| %s | %s |' % (linkify(r[1], by_id), link(d)) for d, r in pq]
        out.append('')

    # 4. 의사결정
    adrs = [d for d in docs if d.prefix == 'ADR']
    if adrs:
        out += ['## 의사결정', '',
                '상태 읽는 법: ' + ', '.join('%s = %s' % (s, DECISION[s]) for s in statuses if s in DECISION) + '.', '',
                '| 문서 | 상태 | 결정 | 열린&nbsp;미결 |', '|---|---|---|---|']
        order = {s: i for i, s in enumerate(statuses)}
        for d in sorted(adrs, key=lambda d: (order.get(d.status, 99), d.id)):
            out.append('| %s | %s | %s | %d |' % (named(d), pill(d.status),
                                               linkify(esc(d.decision), by_id) or '-', len(d.open_q)))
        out.append('')

    # 5. 요구사항 범위: 분류 × 우선순위
    if reqs:
        out += ['## 요구사항 범위', '',
                '요구사항 %d건을 분류와 우선순위로 나눈 것. 분류가 여러 개인 요구사항은 각 분류에 한 번씩 센다. '
                '합계 옆 막대는 가장 많은 분류를 기준으로 한 길이다.' % len(reqs), '',
                '| 분류 | ' + ' | '.join(pill(p) for p in PRIOS) + ' | %s | 합계 | 비기능 |' % NO_PRIO,
                '|---|' + '---|' * (len(PRIOS) + 3)]
        cat_names = list(categories) + sorted({c for d in reqs for c in d.categories if c not in categories})
        if any(not d.categories for d in reqs):
            cat_names.append('(분류 없음)')
        groups = [(c, [d for d in reqs if (c in d.categories) or (c == '(분류 없음)' and not d.categories)]) for c in cat_names]
        groups = [(c, g) for c, g in groups if g or c in categories]
        top = max([len(g) for _, g in groups] or [0])
        for c, group in groups:
            cnt = Counter(d.priority if d.priority in PRIOS else NO_PRIO for d in group)
            out.append('| %s | ' % c + ' | '.join(str(cnt.get(p, 0)) for p in PRIOS)
                       + ' | %d | %s | %d |' % (cnt.get(NO_PRIO, 0), bar(len(group), top), sum(1 for d in group if d.kind == '비기능')))
        out.append('')
        for p in PRIOS + [NO_PRIO]:
            group = [d for d in tops if (d.priority == p) or (p == NO_PRIO and d.priority not in PRIOS)]
            if not group:
                continue
            out += ['### 우선순위 %s' % p, '',
                    '| 요구사항 | 구분 | 분류 | 하위 | 수용 기준 확인 | 열린&nbsp;미결 | 상태 |',
                    '|---|---|---|---|---|---|---|']
            for d in group:
                kids = kids_of(d)
                at = d.ac_total + sum(k.ac_total for k in kids)
                ad = d.ac_done + sum(k.ac_done for k in kids)
                oq = len(d.open_q) + sum(len(k.open_q) for k in kids)
                out.append('| %s | %s | %s | %s | %s | %d | %s |' % (
                    named(d), pill(d.kind) if d.kind else '-', esc(', '.join(d.categories)) or '-',
                    '%d개' % len(kids) if kids else '-', '%d / %d' % (ad, at) if at else '-', oq, pill(d.status)))
            out.append('')

    # 6. 공통 구조별 연결
    arcs = [d for d in live if d.prefix == 'ARC']
    if arcs:
        out += ['## 공통 구조별 연결', '', '구조 하나가 몇 개의 요구사항을 푸는지. 많을수록 먼저 설계할 가치가 크다.', '',
                '| 구조 | 연결된 요구사항 | 열린&nbsp;미결 | 상태 |', '|---|---|---|---|']
        rows = [(sum(1 for r in a.near if wiki.prefix_of(r) == 'REQ' and by_id[r].status != DROPPED), a) for a in arcs]
        for n, a in sorted(rows, key=lambda x: (-x[0], x[1].id)):
            out.append('| %s | %d | %d | %s |' % (named(a), n, len(a.open_q), pill(a.status)))
        out.append('')

    # 7. 진행 현황
    out += ['## 진행 현황', '', '| 종류 | ' + ' | '.join(statuses) + ' | 합계 |', '|---|' + '---|' * (len(statuses) + 1)]
    for prefix, t in types.items():
        group = [d for d in docs if d.prefix == prefix]
        if not group:
            continue
        c = Counter(d.status for d in group)
        out.append('| %s %s | ' % (prefix, t['name']) + ' | '.join(str(c.get(s, 0)) for s in statuses) + ' | %d |' % len(group))
    out += [''] + status_strip([(s, sum(1 for d in docs if d.status == s)) for s in statuses])
    if has_base:
        out += ['### %s' % BOARD_VIEW, '',
                '옵시디언에서는 아래에 상태별 칸이 보인다. 카드를 다른 칸으로 끌면 그 문서의 `status`가 바뀐다. 하위 요구사항은 뺐다.', '',
                '![[%s#%s]]' % (base_ref, BOARD_VIEW), '']

    # 8. 미결이 많은 문서
    top = sorted([d for d in live if d.open_q or d.assumed_q],
                 key=lambda d: (-len(d.open_q), -len(d.assumed_q), d.id))[:10]
    if top:
        out += ['## 미결이 많은 문서', '',
                '열린 미결은 답이 없는 질문, 확인할 가정은 추정한 답으로 문서를 쓰고 아직 확인받지 않은 질문이다(미결 사항 표의 상태 `가정`).', '',
                '| 문서 | 열린&nbsp;미결 | 확인할&nbsp;가정 | 첫 질문 |', '|---|---|---|---|']
        out += ['| %s | %d | %d | %s |' % (named(d), len(d.open_q), len(d.assumed_q),
                                          linkify((d.open_q or d.assumed_q)[0][1], by_id)) for d in top]
        out.append('')

    # 9. 최근 수정
    recent = sorted(docs, key=lambda d: -d.mtime)[:10]
    out += ['## 최근 수정한 문서', '', '| 문서 | 수정 | 상태 |', '|---|---|---|']
    out += ['| %s | %s | %s |' % (named(d), datetime.datetime.fromtimestamp(d.mtime).strftime('%m-%d %H:%M'), pill(d.status))
            for d in recent]
    out.append('')

    # 10. Bases
    if has_base:
        out += ['## 문서 목록', '', '옵시디언에서는 아래에 필터·정렬되는 목록이 보인다. 보기 구성은 `%s`에서 바꾼다.' % BASE_FILE, '',
                '![[%s]]' % base_ref, '']
    return '\n'.join(out)


def build_wbs(cfg, types):
    """요구사항 일정 페이지: 실시간 간트차트와 날짜 입력 표."""
    project = str(cfg.get('project') or '').strip()
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    has_base = os.path.exists(os.path.join(ROOT, BASE_FILE))   # 보기 파일이 없으면 끼워 넣는 줄을 뺀다
    out = ['---', 'cssclasses:', '  - dashboard', '---', '', '# %s' % (project + ' WBS' if project else 'WBS'), '',
           '> 갱신 %s · wikidocs 플러그인의 `dashboard.py`로 다시 만든다. 이 파일은 고치지 않는다(다시 만들 때 덮어쓴다).' % now, '',
           '바로가기: [대시보드](DASHBOARD.md) · [전체 목록](INDEX.md) · [추적표](TRACE.md)', '',
           '요구사항 머리말의 `start`(시작일)와 `end`(종료일)로 그린다. 아래 표에서 날짜를 고치면 차트가 바로 바뀐다. '
           '막대나 이름을 누르면 그 요구사항 문서가 열린다(Ctrl을 누른 채 누르면 새 탭). '
           'Dataview 플러그인의 "JavaScript 쿼리"가 켜져 있어야 보인다.', '']
    out += gantt_block(cfg, types)
    out.append('')
    if has_base:
        out += ['## 날짜 넣기', '',
                '시작일·종료일 칸을 눌러 날짜를 넣는다. 상위 요구사항을 비워 두면 하위 요구사항의 기간을 합쳐서 그린다.', '',
                '![[%s#%s]]' % (in_vault(cfg, BASE_FILE), GANTT_VIEW), '']
    return '\n'.join(out)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    global ROOT, OUT, ID_CORE
    args = sys.argv[1:]
    explicit = None
    for i, arg in enumerate(args):
        if arg == '--root' and i + 1 < len(args):
            explicit = args[i + 1]
        elif arg.startswith('--root='):
            explicit = arg.split('=', 1)[1]
    ROOT = wiki.find_root(explicit)
    if not ROOT or not os.path.exists(os.path.join(ROOT, 'wiki.json')):
        print('wiki.json 이 있는 위키 폴더를 찾지 못했습니다. --root 로 지정하세요.')
        return 1
    OUT = os.path.join(ROOT, wiki.DASHBOARD_FILE)
    try:
        # build부터 대시보드를 다 쓸 때까지 위키를 잠근다. 같은 위키를 고치는 다른 실행(다른 에이전트의 new 등)은 기다린다.
        # 여기서 부르는 build는 이 실행이 이미 잠갔다는 것을 알고 다시 잠그지 않는다.
        with wiki.locked(ROOT):
            return make()
    except wiki.Busy as e:
        print(e)
        return 1


def make():
    """build를 실행하고 DASHBOARD.md와 WBS.md를 다시 만든다. 위키를 잠근 채로 부른다."""
    global ID_CORE
    if '--no-build' not in sys.argv:
        done = subprocess.run([sys.executable, os.path.join(HERE, 'wiki.py'), '--root', ROOT, 'build'],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if done.returncode:
            # build가 알린 오류를 그대로 보여 준다. 오류가 남은 채로 낸 숫자는 믿을 수 없으므로 대시보드는 건드리지 않는다
            print(done.stdout.decode('utf-8', errors='replace').replace('\r\n', '\n').rstrip())
            print('build에 오류가 있어 대시보드를 다시 만들지 않았습니다. 위 오류를 고친 뒤 다시 실행하세요.')
            return 1
    wiki.set_root(ROOT)
    cfg, types = wiki.load_config()
    ID_CORE = wiki.id_core(types)
    all_docs, index, docs, report = wiki.analyze(cfg, types)   # docs: ID가 있는 문서, 종류·번호 순
    prepare(docs)
    text = build_dashboard(cfg, types, docs, index)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text + '\n')
    print('갱신: %s (문서 %d건)' % (wiki.DASHBOARD_FILE, len(docs)))
    wbs = os.path.join(ROOT, WBS_FILE)
    if 'REQ' in types:
        with open(wbs, 'w', encoding='utf-8', newline='\n') as f:
            f.write(build_wbs(cfg, types) + '\n')
        print('갱신: %s' % WBS_FILE)
    return 0


if __name__ == '__main__':
    sys.exit(main())

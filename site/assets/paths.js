/* /paths/ page: route map, animated flow diagrams, phase timelines, progress and pace.
   Phase and lesson data come from data.js (generated from curriculum.json), so lists stay current. */
(function () {
  var A = window.AAFS;
  if (!A) return;
  var esc = A.esc, pad = A.pad, PHASES = A.PHASES;
  var SVGNS = 'http://www.w3.org/2000/svg';
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function svgEl(tag, attrs, parent) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }
  function store(fn, fallback) { try { return fn(); } catch (e) { return fallback; } }
  function hours(min) { return min < 90 ? min + ' min' : '~' + Math.round(min / 60) + ' h'; }
  function phaseNum(p) { return parseInt(p.id, 10); }
  function byNum(n) { for (var i = 0; i < PHASES.length; i++) if (phaseNum(PHASES[i]) === n) return PHASES[i]; return null; }

  /* ================================================================ phase timelines + stats */
  var PATH_NAMES = { start: 'Station 00', p1: 'Path 01', p2: 'Path 02', p3: 'Path 03', p4: 'Path 04', finish: 'Capstone' };
  var paceSel = document.getElementById('paceSelect');
  var savedPace = store(function () { return localStorage.getItem('aafs-pace'); }, null);
  if (paceSel && savedPace && paceSel.querySelector('option[value="' + savedPace + '"]')) paceSel.value = savedPace;

  var sections = [].slice.call(document.querySelectorAll('.pt-path[data-phases]'));
  sections.forEach(function (sec) {
    var phases = sec.getAttribute('data-phases').split(',').map(function (n) { return byNum(+n); }).filter(Boolean);
    sec._phases = phases;
    var list = sec.querySelector('[data-phase-list]');
    list.innerHTML = phases.map(function (p) {
      var min = p.lessons.reduce(function (s, l) { return s + l.minutes; }, 0);
      var done = A.doneCount(p), n = p.lessons.length;
      return '<li class="pt-phase' + (done === n && n ? ' is-done' : '') + '" id="phase-' + pad(phaseNum(p)) + '">' +
        '<div class="pt-phase-head"><span class="pt-phase-num">Phase ' + pad(phaseNum(p)) + '</span>' +
        '<h3 class="pt-phase-name">' + esc(p.name) + '</h3>' +
        '<span class="pt-phase-meta">' + n + ' lessons · ' + hours(min) + (done ? ' · ' + done + '/' + n + ' done' : '') + '</span></div>' +
        '<p class="pt-phase-desc">' + esc(p.desc) + '</p>' +
        '<details><summary>Show the ' + n + ' lessons</summary><ol class="pt-lessons">' +
        p.lessons.map(function (l) {
          var d = A.isDone(l);
          var href = l.published ? A.lessonHref(l) : '/?phase=' + p.index + '&lesson=' + l.index + '#contents';
          return '<li><a href="' + href + '"><span class="pt-l-mark' + (d ? ' is-done' : '') + '" aria-label="' + (d ? 'done' : (l.published ? 'not done' : 'planned')) + '">' + (d ? '✓' : (l.published ? '■' : '□')) + '</span>' +
            '<span class="pt-l-num">' + esc(l.num) + '</span><span class="pt-l-title">' + esc(l.title) + '</span>' +
            '<span class="pt-l-min">' + l.minutes + ' min</span></a></li>';
        }).join('') + '</ol></details></li>';
    }).join('');
  });

  function renderStats() {
    var pace = paceSel ? +paceSel.value : 5;
    sections.forEach(function (sec) {
      var lessons = [];
      sec._phases.forEach(function (p) { lessons = lessons.concat(p.lessons); });
      var live = lessons.filter(function (l) { return l.published; });
      var min = lessons.reduce(function (s, l) { return s + l.minutes; }, 0);
      var done = live.filter(A.isDone).length;
      var weeks = Math.max(1, Math.round(min / 60 / pace));
      var pct = live.length ? Math.round(100 * done / live.length) : 0;
      var stats = sec.querySelector('[data-path-stats]');
      if (stats) stats.innerHTML =
        '<span><strong>' + sec._phases.length + '</strong> phase' + (sec._phases.length > 1 ? 's' : '') + '</span>' +
        '<span><strong>' + lessons.length + '</strong> lessons</span>' +
        '<span><strong>' + hours(min) + '</strong></span>' +
        '<span>≈ <strong>' + weeks + '</strong> week' + (weeks > 1 ? 's' : '') + ' at ' + pace + ' h/week</span>' +
        '<span><span class="pt-progress" aria-hidden="true"><i style="width:' + pct + '%"></i></span> ' + done + ' of ' + live.length + ' done</span>';

      /* continue button: first live lesson not done yet */
      var next = live.filter(function (l) { return !A.isDone(l); })[0];
      sec.querySelectorAll('[data-path-continue]').forEach(function (btn) {
        var name = PATH_NAMES[sec.getAttribute('data-path')] || '';
        if (!live.length) { btn.hidden = true; return; }
        if (!next) { btn.href = A.lessonHref(live[0]); btn.textContent = 'Review ' + name + ' ✓'; return; }
        btn.href = A.lessonHref(next);
        if (done) btn.textContent = 'Continue ' + name + ' · ' + next.num;
      });
    });
  }
  renderStats();
  if (paceSel) paceSel.addEventListener('change', function () {
    store(function () { localStorage.setItem('aafs-pace', paceSel.value); });
    renderStats();
  });

  /* ================================================================ animation clock */
  var players = [];
  var playing = !reduceMotion;
  var last = 0;
  function frame(now) {
    var dt = last ? Math.min(now - last, 100) : 0;
    last = now;
    if (playing && !document.hidden) players.forEach(function (p) { if (p.visible) p.advance(dt); });
    requestAnimationFrame(frame);
  }
  function watch(player, el) {
    player.visible = true;
    if ('IntersectionObserver' in window) {
      player.visible = false;
      new IntersectionObserver(function (es) { es.forEach(function (e) { player.visible = e.isIntersecting; }); }, { threshold: 0.15 }).observe(el);
    }
    players.push(player);
  }

  /* ================================================================ route map */
  var MAP = document.querySelector('[data-route-map]');
  var mapFig = document.getElementById('routeMap');
  var mapCap = document.querySelector('[data-map-caption]');
  var BRANCH = {
    p2: 'M435 170 C490 170 490 60 545 60 L790 60 C860 60 860 170 915 170 L940 170',
    p3: 'M435 170 L940 170',
    p4: 'M435 170 C490 170 490 280 545 280 L820 280 C880 280 880 170 925 170 L940 170'
  };
  /* [phase, x, y, short label, line] */
  var STATIONS = [
    [0, 40, 170, 'Setup', 'start'], [1, 110, 170, 'LLMs', 'p1'], [2, 175, 170, 'Tools', 'p1'], [3, 240, 170, 'Loop', 'p1'],
    [4, 305, 170, 'Memory', 'p1'], [5, 370, 170, 'RAG', 'p1'], [6, 435, 170, 'Planning', 'p1'],
    [7, 580, 60, 'MCP', 'p2'], [10, 720, 60, 'Coding agents', 'p2'],
    [8, 620, 170, 'Multi-agent', 'p3'], [9, 760, 170, 'Frameworks', 'p3'],
    [11, 580, 280, 'Evals', 'p4'], [12, 650, 280, 'Safety', 'p4'], [13, 720, 280, 'Production', 'p4'], [14, 790, 280, 'UX', 'p4'],
    [15, 940, 170, 'Capstone', 'finish']
  ];

  if (MAP) {
    var gLines = svgEl('g', {}, MAP);
    svgEl('path', { 'class': 'map-line start', d: 'M40 170 L110 170' }, gLines);
    [['p3', BRANCH.p3, 0.5], ['p2', BRANCH.p2, 0.65], ['p4', BRANCH.p4, 0.8]].forEach(function (b) {
      var line = svgEl('path', { 'class': 'map-line draw ' + b[0], d: b[1], pathLength: 1 }, gLines);
      line.style.animationDelay = b[2] + 's';
    });
    svgEl('path', { 'class': 'map-line draw p1', d: 'M110 170 L435 170', pathLength: 1 }, gLines);
    var fork = svgEl('text', { 'class': 'map-fork', x: 482, y: 112, 'text-anchor': 'end' }, MAP); fork.textContent = 'pick a branch →';
    var stEls = {};
    STATIONS.forEach(function (s) {
      var p = byNum(s[0]);
      var big = s[4] === 'finish' ? 13 : s[4] === 'start' ? 9 : 7;
      var a = svgEl('a', { 'class': 'map-st ' + s[4], href: '#phase-' + pad(s[0]) }, MAP);
      svgEl('title', {}, a).textContent = 'Phase ' + pad(s[0]) + ' · ' + (p ? p.name : s[3]);
      svgEl('circle', { 'class': 'map-dot', cx: s[1], cy: s[2], r: big }, a);
      svgEl('text', { 'class': 'map-num', x: s[1], y: s[2] - big - 8 }, a).textContent = pad(s[0]);
      svgEl('text', { 'class': 'map-name', x: s[1], y: s[2] + big + 16 }, a).textContent = s[3];
      if (p && p.lessons.length && A.doneCount(p) === p.lessons.length) a.classList.add('is-done');
      stEls[s[0]] = { el: a, s: s, phase: p };
    });

    /* full routes for the moving token: setup + trunk + one branch */
    var routes = ['p2', 'p3', 'p4'].map(function (b) {
      var d = 'M40 170 L435 170 ' + BRANCH[b].replace(/^M435 170 /, '');
      var path = svgEl('path', { d: d, fill: 'none', stroke: 'none' }, MAP);
      var len = path.getTotalLength();
      /* where along the route each station sits */
      var stops = [];
      STATIONS.forEach(function (s) {
        if (s[4] !== 'start' && s[4] !== 'p1' && s[4] !== 'finish' && s[4] !== b) return;
        var best = 0, bestD = Infinity;
        for (var L = 0; L <= len; L += 2) {
          var pt = path.getPointAtLength(L), dd = (pt.x - s[1]) * (pt.x - s[1]) + (pt.y - s[2]) * (pt.y - s[2]);
          if (dd < bestD) { bestD = dd; best = L; }
        }
        stops.push({ at: best, st: stEls[s[0]] });
      });
      stops.sort(function (x, y) { return x.at - y.at; });
      return { branch: b, path: path, len: len, stops: stops };
    });
    var token = svgEl('circle', { 'class': 'map-token', r: 7, cx: 40, cy: 170 }, MAP);

    var SPEED = 0.17, HOLD = 1400;   /* px per ms, pause at the capstone */
    var map = { r: 0, t: 0, next: 0 };
    var lineName = function (st, branch) {
      var k = st.s[4] === 'p1' ? 'p1' : st.s[4] === 'start' ? 'start' : st.s[4] === 'finish' ? 'finish' : branch;
      return { key: k, label: k === 'start' ? 'Before any path' : k === 'finish' ? 'Every branch ends here' : PATH_NAMES[k] };
    };
    var showStop = function (stop, branch) {
      var el = stop.st.el;
      el.classList.remove('is-lit'); void el.getBBox(); el.classList.add('is-lit');
      var ln = lineName(stop.st, branch);
      if (mapCap) {
        mapCap.setAttribute('data-path', ln.key);
        mapCap.innerHTML = '<b>' + esc(ln.label) + '</b> · Phase ' + pad(stop.st.s[0]) + ' · ' + esc(stop.st.phase ? stop.st.phase.name : stop.st.s[3]);
      }
    };
    var mapPlayer = {
      advance: function (dt) {
        var R = routes[map.r];
        map.t += dt;
        var L = Math.min(map.t * SPEED, R.len);
        var pt = R.path.getPointAtLength(L);
        token.setAttribute('cx', pt.x); token.setAttribute('cy', pt.y);
        /* setup segment is 70px, the trunk ends at 395px, then the branch */
        token.style.fill = 'var(--' + (L < 70 ? 'ink-mute' : L < 395 ? 'p1' : R.branch) + ')';
        while (map.next < R.stops.length && R.stops[map.next].at <= L + 0.5) { showStop(R.stops[map.next], R.branch); map.next++; }
        if (map.t * SPEED >= R.len + HOLD * SPEED) { map.r = (map.r + 1) % routes.length; map.t = 0; map.next = 0; }
      }
    };
    watch(mapPlayer, mapFig);

    /* legend: highlight one path */
    var chips = [].slice.call(document.querySelectorAll('[data-focus-path]'));
    var setFocus = function (k) {
      if (k) mapFig.setAttribute('data-focus', k); else mapFig.removeAttribute('data-focus');
      chips.forEach(function (c) { var on = c.getAttribute('data-focus-path') === k; c.classList.toggle('is-active', on); c.setAttribute('aria-pressed', String(on)); });
    };
    var pinned = null;
    chips.forEach(function (c) {
      var k = c.getAttribute('data-focus-path');
      c.setAttribute('aria-pressed', 'false');
      c.addEventListener('mouseenter', function () { setFocus(k); });
      c.addEventListener('mouseleave', function () { setFocus(pinned); });
      c.addEventListener('click', function () { pinned = pinned === k ? null : k; setFocus(pinned); });
    });
    document.querySelectorAll('.pt-goal[data-path]').forEach(function (g) {
      g.addEventListener('mouseenter', function () { setFocus(g.getAttribute('data-path')); });
      g.addEventListener('mouseleave', function () { setFocus(pinned); });
    });
  }

  /* ================================================================ flow diagrams */
  var MOVE = 1100, HOLD_STEP = 1700, HOLD_END = 1400;
  var FLOWS = {
    p1: [
      { e: ['task>model'], say: 'A task arrives. The model reads the system prompt, the tool schemas and the history so far.' },
      { e: ['model>tool'], say: 'It replies with a tool call, not text: search_orders(order_id="991").' },
      { e: ['tool>observe'], say: 'Your code runs the tool. If it fails, the error goes back as an observation, not a crash.' },
      { e: ['observe>model'], say: 'The result is appended to the history. Step 1 of max_steps, and the budget is checked.' },
      { e: ['model>tool'], say: 'Another call: read the refund policy.' },
      { e: ['tool>observe'], say: 'Tool results are trimmed to fit the context.' },
      { e: ['observe>model'], say: 'Step 2. The model now has what it needs.' },
      { e: ['model>answer'], say: 'No tool call this time, so the loop stops and returns the answer. That is the whole agent.' }
    ],
    p2: [
      { e: ['client>files', 'client>web'], say: 'On start, the client sends initialize, then tools/list, to every server.' },
      { e: ['files>client', 'web>client'], say: 'Each server answers with its tools: names, descriptions and JSON schemas.' },
      { e: ['client>model'], say: 'The host merges them into one tool list. To the model they look like local tools.' },
      { e: ['model>client'], say: 'The model calls read_file. The host knows which server owns that tool.' },
      { e: ['client>files'], say: 'A JSON-RPC tools/call request goes to the files server over stdio.' },
      { e: ['files>client'], say: 'The server runs it and returns content blocks.' },
      { e: ['client>model'], say: 'The result joins the history as an observation, and the loop goes on.' },
      { e: ['model>client'], say: 'Next it calls fetch_page, a tool from the remote server.' },
      { e: ['client>web'], say: 'Same protocol, different transport: streamable HTTP, with auth.' },
      { e: ['web>client', 'client>model'], seq: true, say: 'One client, many servers, one tool list.' }
    ],
    p3: [
      { e: ['task>orch'], say: 'A research task arrives at the orchestrator.' },
      { e: ['orch>w1', 'orch>w2', 'orch>w3'], say: 'Fan-out: it splits the task and starts three workers in parallel, each with a small, focused context.' },
      { e: ['w1>merge', 'w2>merge', 'w3>merge'], say: 'Fan-in: each worker returns a short summary, not its whole transcript.' },
      { e: ['merge>answer'], say: 'The results are merged and checked before anyone sees an answer. Every extra agent adds tokens and coordination.' }
    ],
    p4: [
      { e: ['change>evals'], say: 'A prompt, tool or model change becomes a candidate release with its own version id.' },
      { e: ['evals>guard'], say: 'Gate: golden tasks must not regress, and recorded production tool calls must still validate.' },
      { e: ['guard>deploy'], say: 'Least-privilege tools, sandboxes and approvals bound what it can do, even when it is fooled.' },
      { e: ['deploy>traces'], say: 'Live: durable runs, fallbacks and rate limits. Every model and tool call is traced.' },
      { e: ['traces>evals'], say: 'Failures and user feedback become new eval cases. The next change is tested against them.' }
    ]
  };

  document.querySelectorAll('svg[data-flow]').forEach(function (svg) {
    var steps = FLOWS[svg.getAttribute('data-flow')];
    if (!steps) return;
    var fig = svg.closest('figure');
    var cap = fig.querySelector('[data-flow-caption]');
    var counter = svg.querySelector('[data-flow-counter]');
    var edges = {}, nodes = {};
    svg.querySelectorAll('[data-edge]').forEach(function (e) { edges[e.getAttribute('data-edge')] = { el: e, len: e.getTotalLength() }; });
    svg.querySelectorAll('[data-node]').forEach(function (n) { nodes[n.getAttribute('data-node')] = n; });
    var tokens = [0, 1, 2].map(function () { var c = svgEl('circle', { 'class': 'fl-token', r: 5.5 }, svg); c.style.display = 'none'; return c; });
    var st = { i: -1, t: 0 };

    /* a step moves along its edges in parallel, or one after another when seq */
    function legs(step) { return step.seq ? step.e.map(function (e) { return [e]; }) : [step.e]; }
    function stepDur(step) { return legs(step).length * MOVE + HOLD_STEP + (st.i === steps.length - 1 ? HOLD_END : 0); }
    function clear() {
      svg.querySelectorAll('.is-active,.is-src').forEach(function (x) { x.classList.remove('is-active', 'is-src'); });
      tokens.forEach(function (t) { t.style.display = 'none'; });
    }
    function begin(i) {
      st.i = i; st.t = 0;
      clear();
      cap.textContent = steps[i].say;
      if (counter) counter.textContent = pad(i + 1) + ' / ' + pad(steps.length);
    }
    function render() {
      var step = steps[st.i], ls = legs(step), leg = Math.min(Math.floor(st.t / MOVE), ls.length);
      svg.querySelectorAll('.is-active,.is-src').forEach(function (x) { x.classList.remove('is-active', 'is-src'); });
      tokens.forEach(function (t) { t.style.display = 'none'; });
      if (leg < ls.length) {
        var k = (st.t - leg * MOVE) / MOVE, ease = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
        ls[leg].forEach(function (key, j) {
          var E = edges[key]; if (!E) return;
          var pt = E.el.getPointAtLength(ease * E.len);
          tokens[j].setAttribute('cx', pt.x); tokens[j].setAttribute('cy', pt.y); tokens[j].style.display = '';
          E.el.classList.add('is-active');
          nodes[key.split('>')[0]].classList.add('is-src');
        });
      } else {
        ls[ls.length - 1].forEach(function (key) { nodes[key.split('>')[1]].classList.add('is-active'); });
      }
    }
    var player = {
      advance: function (dt) {
        if (st.i < 0) begin(0);
        st.t += dt;
        if (st.t >= stepDur(steps[st.i])) begin((st.i + 1) % steps.length);
        render();
      }
    };
    watch(player, fig);
    /* still frame for reduced motion / paused-before-start: show the first step's destination */
    if (!playing) { begin(0); st.t = legs(steps[0]).length * MOVE; render(); }
  });

  /* ================================================================ play / pause */
  var toggle = document.getElementById('motionToggle');
  function syncToggle() {
    if (!toggle) return;
    toggle.textContent = playing ? '❚❚ Pause animation' : '▶ Play animation';
    toggle.setAttribute('aria-pressed', String(!playing));
    document.body.classList.toggle('pt-paused', !playing);
  }
  if (toggle) toggle.addEventListener('click', function () { playing = !playing; syncToggle(); });
  syncToggle();
  requestAnimationFrame(frame);
})();

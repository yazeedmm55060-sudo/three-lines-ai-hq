// THREE LINES AI HQ report — interactions and animations. No libraries.
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let lang = "ar";
  try { if (localStorage.getItem("aihq.report.lang") === "en") lang = "en"; } catch { /* storage blocked */ }
  const T = (ar, en) => (lang === "ar" ? ar : en);

  // ------------------------------------------------------------------ language switch
  // Arabic lives in the markup; English sits in data-en. The original Arabic is kept in data-ar.
  function applyLang() {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
    $$("[data-en]").forEach((el) => {
      if (!el.dataset.ar) el.dataset.ar = el.innerHTML;
      el.innerHTML = lang === "ar" ? el.dataset.ar : el.dataset.en;
    });
    $("#langBtn").textContent = lang === "ar" ? "English" : "العربية";
    $$(".copy").forEach((b) => (b.textContent = T("نسخ", "Copy")));
    document.title = T("THREE LINES AI HQ — تقرير المشروع", "THREE LINES AI HQ — Project report");
    renderStep(current, false);
    renderTour(false);
    buildOrbit();
    restartTyping();
  }
  $("#langBtn").addEventListener("click", () => {
    lang = lang === "ar" ? "en" : "ar";
    try { localStorage.setItem("aihq.report.lang", lang); } catch { /* ignore */ }
    applyLang();
  });

  // ------------------------------------------------------------------ typing effect
  const phrases = {
    ar: ["يخططون ويوزّعون المهام…", "يقرؤون فواتير Odoo…", "يستشهدون بالعقود والسياسات…", "يفصلون الحقيقة عن الافتراض…", "ويتركون القرار لك."],
    en: ["plan and hand out the work…", "read the Odoo invoices…", "cite contracts and policies…", "separate facts from assumptions…", "and leave the decision to you."],
  };
  let typeTimer;
  function restartTyping() {
    clearTimeout(typeTimer);
    const el = $("#typed");
    const list = phrases[lang];
    if (reduced) { el.textContent = list[list.length - 1]; return; }
    let i = 0, j = 0, deleting = false;
    const tick = () => {
      const word = list[i];
      j += deleting ? -1 : 1;
      el.textContent = word.slice(0, j);
      let wait = deleting ? 28 : 55;
      if (!deleting && j === word.length) { wait = 1600; deleting = true; }
      else if (deleting && j === 0) { deleting = false; i = (i + 1) % list.length; wait = 350; }
      typeTimer = setTimeout(tick, wait);
    };
    tick();
  }

  // ------------------------------------------------------------------ particles (hero)
  (function particles() {
    const canvas = $("#particles");
    const ctx = canvas.getContext("2d");
    let w, h, dots = [], mouse = { x: -999, y: -999 }, raf;
    const colors = ["124,140,255", "56,214,238", "167,139,250"];
    function size() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = canvas.clientWidth; h = canvas.clientHeight;
      canvas.width = w * dpr; canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const n = Math.min(90, Math.floor((w * h) / 16000));
      dots = Array.from({ length: n }, () => ({
        x: Math.random() * w, y: Math.random() * h,
        vx: (Math.random() - 0.5) * 0.35, vy: (Math.random() - 0.5) * 0.35,
        r: Math.random() * 1.8 + 0.8, c: colors[Math.floor(Math.random() * colors.length)],
      }));
    }
    function frame() {
      ctx.clearRect(0, 0, w, h);
      for (const d of dots) {
        d.x += d.vx; d.y += d.vy;
        if (d.x < 0 || d.x > w) d.vx *= -1;
        if (d.y < 0 || d.y > h) d.vy *= -1;
        const dx = d.x - mouse.x, dy = d.y - mouse.y, dist = Math.hypot(dx, dy);
        if (dist < 120) { d.x += dx / dist; d.y += dy / dist; }
      }
      for (let a = 0; a < dots.length; a++) {
        for (let b = a + 1; b < dots.length; b++) {
          const p = dots[a], q = dots[b], dd = Math.hypot(p.x - q.x, p.y - q.y);
          if (dd < 130) {
            ctx.strokeStyle = `rgba(${p.c},${(1 - dd / 130) * 0.28})`;
            ctx.lineWidth = 1;
            ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
          }
        }
      }
      for (const d of dots) {
        ctx.fillStyle = `rgba(${d.c},0.85)`;
        ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2); ctx.fill();
      }
      raf = requestAnimationFrame(frame);
    }
    size();
    window.addEventListener("resize", size);
    canvas.parentElement.addEventListener("mousemove", (e) => {
      const r = canvas.getBoundingClientRect();
      mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
    });
    canvas.parentElement.addEventListener("mouseleave", () => (mouse = { x: -999, y: -999 }));
    if (reduced) { frame(); cancelAnimationFrame(raf); return; }
    // Only animate while the hero is on screen.
    new IntersectionObserver(([e]) => { cancelAnimationFrame(raf); if (e.isIntersecting) frame(); }).observe(canvas);
  })();

  // ------------------------------------------------------------------ reveal + counters + bars + gauges
  function countUp(el) {
    const target = Number(el.dataset.count);
    if (reduced) { el.textContent = target.toLocaleString("en-US"); return; }
    const start = performance.now(), dur = 1600;
    const step = (now) => {
      const p = Math.min(1, (now - start) / dur);
      el.textContent = Math.round(target * (1 - Math.pow(1 - p, 3))).toLocaleString("en-US");
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      const el = e.target;
      el.classList.add("in");
      $$("[data-count]", el).forEach(countUp);
      if (el.matches("[data-count]")) countUp(el);
      $$(".fill", el).forEach((f) => (f.style.width = f.dataset.w + "%"));
      if (el.classList.contains("gauge")) {
        const c = $(".val", el), len = 2 * Math.PI * 42;
        c.style.strokeDasharray = len;
        c.style.strokeDashoffset = len;
        requestAnimationFrame(() => (c.style.strokeDashoffset = len * (1 - Math.min(1, el.dataset.v / el.dataset.max))));
      }
      io.unobserve(el);
    }
  }, { threshold: 0.15 });
  $$(".reveal, .gauge").forEach((el) => io.observe(el));
  // the bars live in a card that is itself revealed
  io.observe($("#bars").closest(".card"));

  // ------------------------------------------------------------------ scroll progress + active nav
  const links = $$("#nav a");
  const sections = links.map((a) => $(a.getAttribute("href")));
  function onScroll() {
    const max = document.documentElement.scrollHeight - innerHeight;
    $("#progress").style.width = (max > 0 ? (scrollY / max) * 100 : 0) + "%";
    let active = -1;
    sections.forEach((s, i) => { if (s && s.getBoundingClientRect().top < innerHeight * 0.35) active = i; });
    links.forEach((a, i) => a.classList.toggle("active", i === active));
  }
  addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  // ------------------------------------------------------------------ workflow stepper
  const STEPS = [
    { ar: ["التخطيط — plan", "الوكيل التنفيذي يقرأ الطلب وسجل المحادثة، ويقرر: هل يجيب مباشرة أم يقسّم الطلب إلى مهام فرعية؟ الخطة تُتحقق بالكود: وكلاء موجودون ومفعّلون، ومفاتيح فريدة، وبدون اعتماديات دائرية. أي خطأ يرجع للنموذج ليصلحه."],
      en: ["Plan", "The CEO agent reads the request and the conversation so far and decides: answer directly, or split it into subtasks? The plan is checked in code — existing, enabled agents, unique keys, no dependency cycles. Any problem goes back to the model to fix."],
      chips: ["submit_plan", "≤ 6 subtasks", "Kahn cycle check"] },
    { ar: ["التوزيع — dispatch", "المهام الجاهزة تُشغَّل بالتوازي، والمهمة التي تعتمد على أخرى تنتظر نتيجتها. كل وكيل يستدعي أدواته (Odoo، البحث في المستندات…) ويستطيع استشارة وكيل آخر عبر ask_agent بدون حلقات A ← B ← A."],
      en: ["Dispatch", "Ready tasks run in parallel; a task that depends on another waits for its result. Each agent calls its tools (Odoo, document search…) and may consult another agent through ask_agent — never in an A → B → A loop."],
      chips: ["asyncio.gather", "semaphore", "ask_agent", "retries on 429 / 5xx"] },
    { ar: ["التحقق — validate", "قبل أن يصل أي شيء للمستخدم، يُفحص كل تقرير: الاستشهادات تُطابق المقاطع المسترجعة فعلاً، والبيانات النظامية تحتاج استدعاء أداة. ما لا دليل عليه يُخفَّض إلى افتراض. والجواب النصي غير المنظّم يحصل على فرصة إعادة واحدة."],
      en: ["Validate", "Before anything reaches the user, every report is checked: citations must match passages that were really retrieved, system data needs a tool call. Anything unsupported is downgraded to an assumption. A plain-text answer gets one bounded redo."],
      chips: ["verified_document", "system_data", "assumption", "1 redo"] },
    { ar: ["الدمج — consolidate", "الوكيل التنفيذي يكتب جواباً واحداً من تقارير المختصين، يفصل الموثّق عن الافتراض، ويذكر الاقتراحات التي تنتظر موافقة بشرية. الجواب يُحفظ كتقرير، والمسار الكامل يبقى في مراقب سير العمل."],
      en: ["Consolidate", "The CEO agent writes one answer from the specialists' reports, separates verified facts from assumptions, and lists proposals waiting for a human decision. The answer is saved as a report; the full trace stays in the workflow monitor."],
      chips: ["final answer", "report saved", "pending approvals", "execution trace"] },
  ];
  let current = 0, stepTimer, stepAuto = !reduced;
  function renderStep(i, animate = true) {
    current = i;
    $$(".step").forEach((s, k) => { s.classList.toggle("active", k === i); s.classList.toggle("done", k < i); });
    $("#barFill").style.width = (i / 3) * 76 + "%";
    const s = STEPS[i], [title, body] = s[lang];
    const box = $("#stepDetail");
    box.innerHTML = `<h4>${title}</h4><p>${body}</p><div class="chips">${s.chips.map((c) => `<span class="chip mono">${c}</span>`).join("")}</div>`;
    if (animate) { box.classList.remove("swap"); void box.offsetWidth; box.classList.add("swap"); }
  }
  function autoStep() {
    clearInterval(stepTimer);
    if (stepAuto) stepTimer = setInterval(() => renderStep((current + 1) % STEPS.length), 4200);
  }
  $$(".step").forEach((b) => b.addEventListener("click", () => { stepAuto = false; clearInterval(stepTimer); renderStep(Number(b.dataset.i)); }));
  renderStep(0, false);
  new IntersectionObserver(([e]) => (e.isIntersecting ? autoStep() : clearInterval(stepTimer))).observe($("#stepper"));

  // ------------------------------------------------------------------ agents orbit
  const AGENTS = [
    { icon: "💰", ar: "المالية", en: "Finance" },
    { icon: "👥", ar: "الموارد البشرية", en: "HR" },
    { icon: "⚖️", ar: "القانوني", en: "Legal" },
    { icon: "📚", ar: "المستندات", en: "Documents" },
    { icon: "⚙️", ar: "العمليات", en: "Operations" },
  ];
  function buildOrbit() {
    const wrap = $("#orbit");
    $$(".agent-node", wrap).forEach((n) => n.remove());
    const spokes = $("#spokes");
    spokes.innerHTML = "";
    const add = (cls, icon, label, x, y) => {
      const n = document.createElement("div");
      n.className = "agent-node " + cls;
      n.style.left = x + "%"; n.style.top = y + "%";
      n.innerHTML = `<div class="av">${icon}</div><span>${label}</span>`;
      wrap.appendChild(n);
    };
    add("ceo", "👑", T("الوكيل التنفيذي", "CEO agent"), 50, 50);
    AGENTS.forEach((a, i) => {
      const ang = (-90 + i * 72) * (Math.PI / 180);
      const x = 50 + 37.5 * Math.cos(ang), y = 50 + 37.5 * Math.sin(ang);
      add("", a.icon, a[lang], x, y);
      const sx = 200 + 150 * Math.cos(ang), sy = 200 + 150 * Math.sin(ang);
      spokes.insertAdjacentHTML("beforeend",
        `<line x1="200" y1="200" x2="${sx}" y2="${sy}" stroke="rgba(124,140,255,.35)" stroke-width="1.5" class="flow" style="animation-delay:${-i * 0.3}s"/>
         <circle r="3.5" fill="#38d6ee"><animateMotion dur="${2.2 + i * 0.25}s" repeatCount="indefinite" path="M200 200 L${sx} ${sy}"/></circle>`);
    });
    // a consultation between two specialists (Finance asks Legal)
    const f = (-90) * Math.PI / 180, l = (-90 + 144) * Math.PI / 180;
    const fx = 200 + 150 * Math.cos(f), fy = 200 + 150 * Math.sin(f), lx = 200 + 150 * Math.cos(l), ly = 200 + 150 * Math.sin(l);
    spokes.insertAdjacentHTML("beforeend",
      `<path d="M${fx} ${fy} Q 330 150 ${lx} ${ly}" fill="none" stroke="rgba(244,114,182,.5)" stroke-width="1.5" class="flow slow"/>
       <circle r="3.5" fill="#f472b6"><animateMotion dur="3.4s" repeatCount="indefinite" path="M${fx} ${fy} Q 330 150 ${lx} ${ly}"/></circle>`);
  }

  // ------------------------------------------------------------------ evidence demo loop
  (function evidence() {
    const box = $("#fakeFinding"), tag = $("#fakeTag");
    if (reduced) { box.classList.add("downgraded"); tag.className = "tag a"; tag.textContent = "assumption"; return; }
    let timers = [];
    const cycle = () => {
      timers.forEach(clearTimeout);
      box.classList.remove("downgrading", "downgraded");
      tag.className = "tag v"; tag.textContent = "verified_document";
      timers = [
        setTimeout(() => box.classList.add("downgrading"), 1600),
        setTimeout(() => { tag.className = "tag a"; tag.textContent = "assumption"; box.classList.add("downgraded"); }, 3000),
        setTimeout(() => box.classList.remove("downgrading"), 4200),
      ];
    };
    let loop;
    new IntersectionObserver(([e]) => {
      clearInterval(loop);
      if (e.isIntersecting) { cycle(); loop = setInterval(cycle, 7000); }
    }, { threshold: 0.4 }).observe($("#evidenceDemo"));
  })();

  // ------------------------------------------------------------------ interface tour
  const SLIDES = [
    { img: "dashboard", url: "/", cat: "lead", ar: ["لوحة التحكم التنفيذية", "حالة الوكلاء وبيانات الأعمال مباشرة، وكل رقم مقروء من الخادم."], en: ["Executive dashboard", "Live state of the agents and the business data; every number comes from the backend."] },
    { img: "command", url: "/command", cat: "lead", ar: ["مركز الأوامر", "المحادثة مع الوكيل التنفيذي، والتفويض المباشر وشبكة الوكلاء أثناء العمل."], en: ["Command center", "The conversation with the CEO agent, with live delegation and the agent graph."] },
    { img: "agents", url: "/agents", cat: "agents", ar: ["مقر الوكلاء", "الوكلاء الستة: ماذا يفعل كل واحد، والنموذج، والتوكنز، ونسبة النجاح."], en: ["Agent headquarters", "The six agents: what each is doing, its model, tokens and success rate."] },
    { img: "agent-panel", url: "/agents", cat: "agents", ar: ["لوحة الوكيل", "الأدوات، والصلاحيات، والنموذج، والسجل، والتعليمات للقراءة فقط."], en: ["Agent panel", "Tools, permissions, model, history, and the read-only prompts."] },
    { img: "network", url: "/network", cat: "agents", ar: ["شبكة التواصل", "من كلّف من، وأي الوكلاء استشار بعضهم، مبنية من المهام المخزّنة."], en: ["Communication network", "Who assigned work to whom and who consulted whom, built from stored tasks."] },
    { img: "tasks", url: "/tasks", cat: "agents", ar: ["مدير المهام", "كل مهمة بتكليفها وتقريرها وأخطائها، مع فلاتر الحالة والوكيل."], en: ["Task manager", "Every task with its brief, report and errors, filterable by status and agent."] },
    { img: "trace", url: "/workflows", cat: "agents", ar: ["مسار التنفيذ", "كل خطوة في LangGraph بمدتها وتوكنزها."], en: ["Execution trace", "Every LangGraph step with its duration and tokens."] },
    { img: "documents", url: "/documents", cat: "work", ar: ["مركز المستندات", "بحث بالمعنى بالعربي في مستندات وهمية، مع اسم المستند ودرجة التشابه."], en: ["Document center", "Semantic search in Arabic over fictional documents, with source and score."] },
    { img: "finance", url: "/finance", cat: "work", ar: ["الذكاء المالي", "الذمم والهوامش والمصاريف من بيانات Odoo التجريبية."], en: ["Financial intelligence", "Receivables, margins and expenses from the Odoo demo data."] },
    { img: "hr", url: "/hr", cat: "work", ar: ["الموارد البشرية", "عدد الموظفين حسب القسم، ومدة الخدمة، والمطالبات المفتوحة."], en: ["HR workspace", "Headcount by department, tenure and open claims."] },
    { img: "legal", url: "/legal", cat: "work", ar: ["الشؤون القانونية", "العقود والإشعارات، والبحث في البنود، ومراجعات الوكيل القانوني."], en: ["Legal workspace", "Contracts and notices, clause search, and the legal agent's reviews."] },
    { img: "odoo", url: "/odoo", cat: "system", ar: ["تكامل Odoo", "الوضع التجريبي، وحماية الكتابة، ومتصفح السجلات."], en: ["Odoo integration", "Demo mode, write protection and the record browser."] },
    { img: "approvals", url: "/approvals", cat: "system", ar: ["مركز الموافقات", "كل تغيير يقترحه وكيل ينتظر قرار المدير."], en: ["Approval center", "Every change an agent proposes waits for an administrator."] },
    { img: "settings", url: "/settings", cat: "system", ar: ["إعدادات النظام", "المزوّدون، وحدود الحماية، والمستخدمون، وسجل التدقيق."], en: ["System settings", "Providers, guard rails, users and the audit log."] },
    { img: "login", url: "/login", cat: "system", ar: ["تسجيل الدخول", "بالعربي افتراضياً، مع زر التبديل للإنجليزي."], en: ["Sign in", "Arabic by default, with the English switch."] },
  ];
  const CATS = [
    { id: "all", ar: "الكل", en: "All" }, { id: "lead", ar: "القيادة", en: "Command" },
    { id: "agents", ar: "الوكلاء", en: "Agents" }, { id: "work", ar: "مساحات العمل", en: "Workspaces" }, { id: "system", ar: "النظام", en: "System" },
  ];
  let cat = "all", idx = 0, playing = !reduced, tourTimer;
  const stage = $("#tourStage"), thumbs = $("#tourThumbs");
  SLIDES.forEach((s) => {
    const img = document.createElement("img");
    img.src = `assets/img/${s.img}.webp`; img.alt = s.ar[0]; img.loading = "lazy"; img.dataset.zoom = "";
    stage.appendChild(img);
    const b = document.createElement("button");
    b.type = "button"; b.innerHTML = `<img src="assets/img/${s.img}.webp" alt="" loading="lazy">`;
    thumbs.appendChild(b);
  });
  const visible = () => SLIDES.map((s, i) => i).filter((i) => cat === "all" || SLIDES[i].cat === cat);
  function renderTour(restart = true) {
    const tabs = $("#tourTabs");
    tabs.innerHTML = CATS.map((c) => `<button type="button" data-c="${c.id}" class="${c.id === cat ? "on" : ""}">${c[lang]}</button>`).join("");
    $$("button", tabs).forEach((b) => b.addEventListener("click", () => { cat = b.dataset.c; idx = visible()[0]; renderTour(); }));
    const vis = visible();
    if (!vis.includes(idx)) idx = vis[0];
    $$("img", stage).forEach((im, i) => im.classList.toggle("on", i === idx));
    $$("button", thumbs).forEach((b, i) => {
      b.style.display = vis.includes(i) ? "" : "none";
      b.classList.toggle("on", i === idx);
      b.onclick = () => { idx = i; renderTour(); };
    });
    const s = SLIDES[idx];
    $("#tourTitle").textContent = s[lang][0];
    $("#tourDesc").textContent = s[lang][1];
    $("#tourUrl").textContent = "localhost:3000" + s.url;
    $("#tourPlay").textContent = playing ? "❚❚" : "▶";
    if (restart) schedule();
  }
  function move(d) {
    const vis = visible(), p = vis.indexOf(idx);
    idx = vis[(p + d + vis.length) % vis.length];
    renderTour();
  }
  function schedule() {
    clearTimeout(tourTimer);
    const t = $("#tourTimer");
    t.classList.remove("run"); void t.offsetWidth;
    if (!playing) return;
    t.classList.add("run");
    tourTimer = setTimeout(() => move(1), 6000);
  }
  $("#tourPrev").addEventListener("click", () => move(lang === "ar" ? 1 : -1));
  $("#tourNext").addEventListener("click", () => move(lang === "ar" ? -1 : 1));
  $("#tourPlay").addEventListener("click", () => { playing = !playing; renderTour(); });
  renderTour();

  // ------------------------------------------------------------------ language demo flip
  (function flip() {
    const box = $("#langFlip"), pill = $("#langPill");
    let en = false, loop;
    const swap = () => {
      en = !en;
      box.classList.toggle("show-en", en);
      pill.textContent = en ? "English · LTR" : "العربية · RTL";
    };
    if (reduced) return;
    new IntersectionObserver(([e]) => { clearInterval(loop); if (e.isIntersecting) loop = setInterval(swap, 3200); }, { threshold: 0.3 }).observe(box);
  })();

  // ------------------------------------------------------------------ pipeline highlight
  (function pipeline() {
    const pipes = $$("#pipeline .pipe");
    let k = 0, loop;
    if (reduced) return;
    new IntersectionObserver(([e]) => {
      clearInterval(loop);
      if (e.isIntersecting) loop = setInterval(() => { pipes.forEach((p, i) => p.classList.toggle("hot", i === k)); k = (k + 1) % pipes.length; }, 900);
    }).observe($("#pipeline"));
  })();

  // ------------------------------------------------------------------ stack marquee
  const STACK1 = [["Next.js", "16.4"], ["React", "19.3"], ["TypeScript", "strict"], ["Tailwind CSS", "4.3"], ["Framer Motion", "14"], ["React Flow", "12.12"], ["Recharts", "3.10"], ["Vitest", "5.1"]];
  const STACK2 = [["FastAPI", "async"], ["LangGraph", "graph"], ["SQLAlchemy", "2 async"], ["PostgreSQL", "17"], ["pgvector", "0.8 · HNSW"], ["Alembic", "migrations"], ["fastembed", "ONNX"], ["Groq · Claude · OpenAI", "providers"], ["Docker", "compose"], ["argon2 · JWT", "auth"]];
  const pills = (list) => list.map(([n, v]) => `<span class="pill">${n} <i>${v}</i></span>`).join("");
  $("#stack1").innerHTML = pills(STACK1) + pills(STACK1);
  $("#stack2").innerHTML = pills(STACK2) + pills(STACK2);

  // ------------------------------------------------------------------ copy buttons
  $$(".copy").forEach((b) => b.addEventListener("click", async () => {
    const code = b.closest(".code").querySelector("pre").innerText;
    try { await navigator.clipboard.writeText(code); b.textContent = T("تم النسخ", "Copied"); b.classList.add("ok"); }
    catch { b.textContent = T("انسخ يدوياً", "Copy manually"); }
    setTimeout(() => { b.textContent = T("نسخ", "Copy"); b.classList.remove("ok"); }, 1600);
  }));

  // ------------------------------------------------------------------ lightbox
  const lb = $("#lightbox");
  document.addEventListener("click", (e) => {
    const img = e.target.closest("img[data-zoom], #liveImg");
    if (img) { $("img", lb).src = img.currentSrc || img.src; lb.classList.add("open"); }
  });
  lb.addEventListener("click", () => lb.classList.remove("open"));
  addEventListener("keydown", (e) => { if (e.key === "Escape") lb.classList.remove("open"); });

  // ------------------------------------------------------------------ start
  if (lang === "en") applyLang();
  else { buildOrbit(); restartTyping(); }
})();

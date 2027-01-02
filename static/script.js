// ══════════════════════════════════════════════════════════════════
//  COOKEDGPT · script.js
// ══════════════════════════════════════════════════════════════════

// ── MOOD DATA ──────────────────────────────────────────────────────
const MOODS = {
  diva:            { emoji:'👑', name:'DIVA',           tagline:'MAIN CHARACTER DISORDER',   traits:['DRAMATIC','ICONIC','RUTHLESS'],       desc:'Main-character energy.',                        quote:'"Honey, the audacity. And yet — still not enough."',             danger:3 },
  savage:          { emoji:'🔥', name:'SAVAGE',         tagline:'ZERO MERCY PROTOCOL',       traits:['BRUTAL','UNFILTERED','DIRECT'],        desc:'No filter, no mercy.',                                            quote:'"No sugarcoating. Just the truth you\'ve been avoiding."',        danger:5 },
  sigma:           { emoji:'😶', name:'SIGMA',          tagline:'LONE WOLF SUPREMACY',       traits:['COLD','DETACHED','SUPERIOR'],          desc:'Cold & unbothered.',                      quote:'"I didn\'t say it was your fault. I said it was you."',           danger:4 },
  'indian-parents':{ emoji:'🪔', name:'INDIAN PARENTS', tagline:'SHARMA JI KA BETA ENERGY', traits:['GUILT','COMPARISON','LOVE+DESTROY'],   desc:'Log kya kahenge, beta.', quote:'"Log kya kahenge? Have you even thought about that?"',             danger:4 },
  pookie:          { emoji:'🩷', name:'POOKIE',         tagline:'SWEET BUT STABBY',          traits:['CUTE','PASSIVE-AGGRESSIVE','LETHAL'],  desc:'Soft voice, sharp knife.',                          quote:'"Aww pookie... you really thought that was going to work? Cute."', danger:3 },
  iced:            { emoji:'🧊', name:'ICED',           tagline:'ABSOLUTE ZERO EMOTION',     traits:['FROZEN','SURGICAL','FINAL'],           desc:'One calm sentence. Done.',                                        quote:'"I have nothing to say. That\'s the point."',                     danger:4 },
};

const INTENSITY_LABELS = {1:'MILD',2:'MILD',3:'WARM',4:'WARM',5:'MEDIUM',6:'SPICY',7:'WELL DONE',8:'EXTRA HOT',9:'NUCLEAR',10:'OBLITERATED'};

// ── SAMPLE ROASTS (pre-written, no AI call, no account needed) ─────
// Three samples per mood per intensity band: low 1-3, mid 4-7, high 8-10.
// Samples follow the selected mood + intensity, cycle with "another sample",
// and can be personalised with a first name used client-side only.
const SAMPLE_ROASTS = {
  diva: {
    low: [
      "Darling, your outfit is almost a moment. Almost. The moment is still buffering.",
      "Sweetie, you entered like a headline and stayed like a footnote. Still cute though.",
      "Your confidence walked in first. Your preparation is apparently parking the car."
    ],
    mid: [
      "You walk in like the main character and exit like a deleted scene. Iconic range, honestly.",
      "Honey, your life has main-character lighting and background-extra planning.",
      "You serve looks, darling. Unfortunately the schedule, budget and follow-through did not RSVP."
    ],
    high: [
      "Honey, the audacity is designer but the execution is clearance rack. Even your spotlight asked for a transfer.",
      "Darling, you are not being overlooked. The room looked, assessed, and chose peace.",
      "Your era was announced six months ago. We are still waiting for the first episode."
    ]
  },
  savage: {
    low: [
      "Your plans have plans, and all of them are 'later'. Bold strategy.",
      "You call it taking your time. Your time is calling it avoidance.",
      "Small effort, big announcement. The ratio is doing all the work."
    ],
    mid: [
      "You are not lazy, you are just committed to doing nothing with full confidence. Consistency is a skill.",
      "Your potential is impressive. Your follow-through is in witness protection.",
      "You have main-character dreams and side-quest discipline."
    ],
    high: [
      "Your potential called. It said stop using it as an excuse and actually show up once.",
      "Even your excuses need a day off from covering for you.",
      "You are not behind because life is hard. You are behind because 'tomorrow' is your whole system."
    ]
  },
  sigma: {
    low: [
      "You talk less. Good. Now make the silence worth something.",
      "Calm noted. Results pending.",
      "Mystery is useful. So is finishing something."
    ],
    mid: [
      "Aura noted. Discipline missing. The grind does not respect potential.",
      "You observe the room. The room has started observing your unfinished plans.",
      "Cold face. Warm excuses. Pick one."
    ],
    high: [
      "Lone wolf energy, house cat habits. Interesting combination.",
      "You call it independence. It looks like nobody can rely on the schedule.",
      "Silence is power. Yours is just buffering."
    ]
  },
  'indian-parents': {
    low: [
      "Beta, we are not angry. We are just wondering when the good news is coming. Any good news. Exam, job, anything.",
      "Beta, rest is good. But rest after what work, exactly? Just asking for general knowledge.",
      "We saw you smiling at the phone. Studies also deserve that much attention, no?"
    ],
    mid: [
      "Phone in hand all day, but one phone call to relatives is too much? Sharma ji's son calls his parents daily. Daily, beta.",
      "Beta, 'I will do it tomorrow' — tomorrow has been hearing this since childhood.",
      "Your cousin is not better than you. Your cousin simply submits things before the deadline. Learn this one trick."
    ],
    high: [
      "We gave you everything and you gave us... this hairstyle and a screen time report. Log kya kahenge, have you thought?",
      "Beta, talent is there, discipline is on leave. Even the neighbour's dog has a routine.",
      "At your age we were handling responsibilities. You are handling notifications. Very advanced, very modern."
    ]
  },
  pookie: {
    low: [
      "Aww pookie, you tried your best today and it was so cute. The best was just... small.",
      "Babe, your little plan is adorable. It has no steps, but adorable.",
      "Pookie, you rested so well today. Tomorrow the goals would like a turn."
    ],
    mid: [
      "Babe, I love you, but your life choices need a group intervention and I already made the group chat.",
      "Aww, you said 'new me' again. The old you is still holding the remote.",
      "Pookie, your red flags are wearing pink and calling it a personality."
    ],
    high: [
      "Pookie, you are the reason the group chat has a separate group chat. Still love you. Unfortunately for you.",
      "Babe, even your excuses texted 'we need to talk'.",
      "You are cute, chaotic, and somehow always the plot twist nobody asked for."
    ]
  },
  iced: {
    low: [
      "Noted. Impressive was not the word, but noted.",
      "Adequate. Barely. Moving on.",
      "You showed up. That was the highlight."
    ],
    mid: [
      "You bring nothing to the table and still ask what's for dinner. Cold.",
      "Your effort has a loading screen. It never finishes.",
      "Interesting. Confidence without evidence."
    ],
    high: [
      "Even your excuses are tired of you. That is all.",
      "You are not mysterious. You are just consistently underwhelming.",
      "No drama needed. The results already said enough."
    ]
  }
};

function sampleBand(intensity) {
  const value = Math.min(10, Math.max(1, parseInt(intensity, 10) || 7));
  return value <= 3 ? 'low' : value <= 7 ? 'mid' : 'high';
}

function sampleRoast(mood, intensity, index) {
  const variants = (SAMPLE_ROASTS[mood] || SAMPLE_ROASTS.savage)[sampleBand(intensity)];
  const raw = parseInt(index, 10) || 0;
  const safeIndex = ((raw % variants.length) + variants.length) % variants.length;
  return variants[safeIndex];
}

function sanitizeSampleName(rawName) {
  // Client-side only: keep a short first name, strip anything else.
  return String(rawName || '')
    .replace(/[^\p{L}\p{M}'\u2019 -]/gu, '')
    .trim()
    .split(/\s+/)[0]
    .slice(0, 24);
}

function personalizeSample(text, rawName) {
  const name = sanitizeSampleName(rawName);
  if (!name) return text;
  const firstWord = (text.split(/\s+/)[0] || '').replace(/[^A-Za-z]/g, '');
  if (firstWord.toLowerCase() === name.toLowerCase()) return text;
  return name + ', ' + text.charAt(0).toLowerCase() + text.slice(1);
}

// ── TOAST ──────────────────────────────────────────────────────────
function showToast(msg) {
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 3000);
}

// ── SOUNDS ─────────────────────────────────────────────────────────
const AudioCtx = window.AudioContext || window.webkitAudioContext;
let audioCtx;
function getAudioCtx() { if (!audioCtx) audioCtx = new AudioCtx(); return audioCtx; }
function playTone(freq, type, duration, vol=0.15) {
  try {
    const ctx = getAudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain); gain.connect(ctx.destination);
    osc.type = type; osc.frequency.setValueAtTime(freq, ctx.currentTime);
    gain.gain.setValueAtTime(vol, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + duration);
    osc.start(ctx.currentTime); osc.stop(ctx.currentTime + duration);
  } catch(e){}
}
function playSend()    { playTone(600,'sine',.12,.12); setTimeout(()=>playTone(800,'sine',.1,.08),80); }
function playReceive() { playTone(300,'triangle',.08,.1); setTimeout(()=>playTone(400,'triangle',.08,.1),100); setTimeout(()=>playTone(550,'triangle',.12,.12),200); }
function playSelect()  { playTone(500,'sine',.15,.1); setTimeout(()=>playTone(700,'sine',.1,.08),100); }

// ── PARTICLES ──────────────────────────────────────────────────────
function spawnParticles(x, y) {
  const emojis = ['🔥','✨','💥','⚡','🌟'];
  for (let i = 0; i < 5; i++) {
    const p = document.createElement('div');
    p.className = 'particle';
    p.textContent = emojis[Math.floor(Math.random()*emojis.length)];
    p.style.cssText = `left:${x+(Math.random()-.5)*60}px;top:${y+(Math.random()-.5)*60}px;animation-delay:${Math.random()*.2}s;font-size:${.8+Math.random()*.8}rem;`;
    document.body.appendChild(p);
    setTimeout(()=>p.remove(), 900);
  }
}

// ══════════════════════════════════════════════════════════════════
//  MOODS PAGE
// ══════════════════════════════════════════════════════════════════
function initMoods() {
  const cards = document.querySelectorAll('.mood-card');
  const slider = document.getElementById('roast-slider');
  const valDisplay = document.getElementById('intensity-val');
  const levelDisplay = document.getElementById('intensity-level');
  const beginBtn = document.getElementById('begin-btn');

  // Restore a mood/intensity chosen before login, if any
  const urlParams = new URLSearchParams(window.location.search);
  let selectedMood = urlParams.get('mood') || sessionStorage.getItem('cooked_pending_mood') || 'savage';
  if (!MOODS[selectedMood]) selectedMood = 'savage';
  let intensity = parseInt(urlParams.get('intensity') || sessionStorage.getItem('cooked_pending_intensity'), 10);
  if (isNaN(intensity)) intensity = 7;
  intensity = Math.min(10, Math.max(1, intensity));

  let refreshSample = null;

  function savePending() {
    sessionStorage.setItem('cooked_pending_mood', selectedMood);
    sessionStorage.setItem('cooked_pending_intensity', String(intensity));
  }

  function buildDangerBars(moodKey, containerId) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const count = MOODS[moodKey]?.danger || 3;
    const heights = [10,14,18,22,26];
    el.innerHTML = '';
    for (let i=0;i<5;i++) {
      const b = document.createElement('div');
      b.className = 'd-bar' + (i>=count?' off':'');
      b.style.height = heights[i]+'px';
      el.appendChild(b);
    }
  }

  function updatePanel(key) {
    const m = MOODS[key]; if(!m) return;
    const avatarEl = document.getElementById('panel-emoji');
    if (avatarEl) { avatarEl.textContent = m.emoji; avatarEl.style.animation='none'; setTimeout(()=>avatarEl.style.animation='',50); }
    const nameEl = document.getElementById('panel-name'); if (nameEl) nameEl.textContent = m.name;
    const traitsEl = document.getElementById('panel-traits'); if (traitsEl) traitsEl.innerHTML = m.traits.map(t=>`<span class="trait-badge">${t}</span>`).join(' ');
    const descEl = document.getElementById('panel-desc'); if (descEl) descEl.textContent = m.desc;
    const quoteEl = document.getElementById('panel-quote'); if (quoteEl) quoteEl.textContent = m.quote;
    const panel = document.getElementById('personality-panel');
    if (panel) { panel.style.animation='none'; setTimeout(()=>{ panel.style.animation='fadeUp .4s ease'; },10); }
  }

  function updateSlider(val) {
    const pct = ((val-1)/9)*100;
    if (slider) slider.style.background = `linear-gradient(to right,#C26D7A 0%,#9E4A58 ${pct}%,#EFDDD8 ${pct}%,#EFDDD8 100%)`;
    if (valDisplay) valDisplay.childNodes[0].textContent = val;
    if (levelDisplay) levelDisplay.textContent = INTENSITY_LABELS[val] || 'MAX';
  }

  function selectMood(key, fromClick, event) {
    selectedMood = key;
    cards.forEach(c => {
      const isSelected = c.dataset.mood === key;
      c.classList.toggle('selected', isSelected);
      c.setAttribute('aria-pressed', isSelected ? 'true' : 'false');
      const ch = c.querySelector('.check-badge');
      if (ch) ch.style.display = isSelected ? 'flex' : 'none';
    });
    updatePanel(key);
    savePending();
    if (refreshSample) refreshSample(true);
    Object.keys(MOODS).forEach(k => buildDangerBars(k, `danger-${k}`));
    if (fromClick) { playSelect(); if (event) spawnParticles(event.clientX, event.clientY); }
  }

  cards.forEach(card => {
    card.addEventListener('click', (e) => selectMood(card.dataset.mood, true, e));
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectMood(card.dataset.mood, true, e); }
    });
  });

  if (slider) slider.addEventListener('input', () => {
    intensity = parseInt(slider.value);
    slider.setAttribute('aria-valuenow', String(intensity));
    slider.setAttribute('aria-valuetext', `${intensity} of 10, ${INTENSITY_LABELS[intensity] || ''}`);
    updateSlider(intensity);
    savePending();
    if (refreshSample) refreshSample(true);
  });

  // ── Sample roast (pre-written, no account, no AI call) ──────────
  // Follows the selected mood + intensity, cycles variants, and can be
  // personalised with a first name that never leaves the browser.
  const sampleBtn = document.getElementById('sample-btn');
  const sampleAnotherBtn = document.getElementById('sample-another-btn');
  const sampleNameInput = document.getElementById('sample-roast-nickname');
  let sampleIndex = 0;
  let sampleShown = false;

  function renderSample() {
    const out = document.getElementById('sample-output');
    const text = document.getElementById('sample-text');
    const meta = document.getElementById('sample-meta');
    const raw = sampleRoast(selectedMood, intensity, sampleIndex);
    if (text) text.textContent = personalizeSample(raw, sampleNameInput ? sampleNameInput.value : '');
    if (meta) meta.textContent = `${MOODS[selectedMood].name} · INTENSITY ${intensity}/10 · PRE-WRITTEN SAMPLE`;
    if (out) out.classList.remove('hidden');
    if (sampleAnotherBtn) sampleAnotherBtn.classList.remove('hidden');
    sampleShown = true;
  }

  // Called when mood/intensity changes; only updates a sample already shown.
  refreshSample = function (resetIndex) {
    if (!sampleShown) return;
    if (resetIndex) sampleIndex = 0;
    renderSample();
  };

  if (sampleBtn) {
    sampleBtn.addEventListener('click', (e) => {
      renderSample();
      playSelect();
      spawnParticles(e.clientX, e.clientY);
    });
  }
  if (sampleAnotherBtn) {
    sampleAnotherBtn.addEventListener('click', (e) => {
      sampleIndex += 1;
      renderSample();
      playSelect();
      spawnParticles(e.clientX, e.clientY);
    });
  }
  if (sampleNameInput) {
    // Browsers sometimes ignore autocomplete="off" and autofill a saved
    // email into name-like fields. The input starts readonly (autofill
    // skips readonly fields) and becomes editable on focus; any
    // email-like value that still lands there is cleared. The nickname
    // is only ever read client-side for the sample text.
    const clearAutofilledEmail = () => {
      if (sampleNameInput.value.includes('@')) sampleNameInput.value = '';
    };
    clearAutofilledEmail();
    setTimeout(clearAutofilledEmail, 400);
    sampleNameInput.addEventListener('focus', () => {
      sampleNameInput.removeAttribute('readonly');
    });
    sampleNameInput.addEventListener('input', () => {
      if (sampleShown) renderSample();
    });
  }

  if (beginBtn) {
    beginBtn.addEventListener('click', async (e) => {
      savePending();
      const originalText = beginBtn.textContent;
      beginBtn.disabled = true;
      beginBtn.textContent = 'CHECKING THE KITCHEN…';
      // Check login status from server
      try {
        const res = await fetch('/auth/status');
        const data = await res.json();
        if (!data.logged_in) {
          // No surprise wall: the button already says sign-up is needed,
          // and the modal opens here with mood/intensity preserved.
          beginBtn.disabled = false;
          beginBtn.textContent = originalText;
          if (typeof openAuth === 'function') {
            openAuth('signup');
            showToast('One quick sign-up, then we cook 🔥');
          } else {
            window.location.href = `/?auth=required&mood=${selectedMood}&intensity=${intensity}`;
          }
          return;
        }
      } catch(err) {
        beginBtn.disabled = false;
        beginBtn.textContent = originalText;
        window.location.href = `/?auth=required&mood=${selectedMood}&intensity=${intensity}`;
        return;
      }
      spawnParticles(e.clientX, e.clientY);
      playSelect();
      setTimeout(() => { window.location.href = `/chat?mood=${selectedMood}&intensity=${intensity}`; }, 300);
    });
  }

  selectMood(selectedMood, false);
  updateSlider(intensity);
  if (slider) { slider.value = intensity; slider.setAttribute('aria-valuenow', String(intensity)); }
}

// ══════════════════════════════════════════════════════════════════
//  CHAT PAGE
// ══════════════════════════════════════════════════════════════════
function initChat() {
  const moodKey   = window.COOKED_MOOD || 'savage';
  const intensity = window.COOKED_INTENSITY || 7;
  const mood      = MOODS[moodKey] || MOODS['savage'];
  let   currentSessionId = window.COOKED_SESSION_ID || null;

  // ── Set mood UI ────────────────────────────────────────────────
  const setEl = (id, val) => { const el=document.getElementById(id); if(el) el.textContent=val; };
  setEl('active-emoji', mood.emoji);
  setEl('active-name', mood.name);
  setEl('active-heat', `🔥 ${intensity}/10`);
  setEl('active-sub', mood.tagline.toLowerCase());
  setEl('session-emoji', mood.emoji);
  setEl('session-name', mood.name);
  setEl('session-heat', `${intensity}/10`);
  document.title = `CookedGPT — ${mood.name}`;

  const introMsgs = {
    diva: "Connection established. DIVA loaded. Darling, let's see what mess you've made of your life.",
    savage: "Connection established. SAVAGE loaded. No mercy mode activated. Talk.",
    sigma: "...",
    'indian-parents': "Beta, we are here. And we have some questions about your life choices.",
    pookie: "Hiiii pookie! 🩷 Ready to have a little chat? This is going to be so fun for me.",
    iced: "."
  };
  setEl('intro-avatar', mood.emoji);
  setEl('intro-msg', introMsgs[moodKey] || "Ready when you are.");

  const inputEl    = document.getElementById('chat-input');
  const sendBtn    = document.getElementById('send-btn');
  const messagesEl = document.getElementById('chat-messages');

  // ── Phone keyboard: fit chat to the visible viewport ──────────
  // iOS Safari overlays the keyboard without resizing 100dvh, so the
  // input bar ended up hidden behind it. Track visualViewport and
  // shrink the app height to what is actually visible.
  (function fitToVisibleViewport() {
    const vv = window.visualViewport;
    if (!vv || !document.body.classList.contains('chat-page')) return;
    let raf = null;
    function apply() {
      raf = null;
      document.documentElement.style.setProperty('--app-height', vv.height + 'px');
      const keyboardOpen = window.innerHeight - vv.height > 120;
      document.body.classList.toggle('keyboard-open', keyboardOpen);
      if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
    }
    function schedule() { if (!raf) raf = requestAnimationFrame(apply); }
    vv.addEventListener('resize', schedule);
    vv.addEventListener('scroll', schedule);
    window.addEventListener('orientationchange', schedule);
    if (inputEl) inputEl.addEventListener('focus', () => setTimeout(schedule, 60));
    apply();
  })();
  if (inputEl) inputEl.placeholder = `Say something to ${mood.name.charAt(0)+mood.name.slice(1).toLowerCase()}...`;

  // ── Sidebar toggle ─────────────────────────────────────────────
  const sidebar   = document.getElementById('sidebar');
  const toggleBtn = document.getElementById('sidebar-toggle');
  const closeBtn  = document.getElementById('sidebarClose');

  if (window.innerWidth <= 768 && sidebar) sidebar.classList.add('collapsed');

  if (toggleBtn) toggleBtn.addEventListener('click', () => { if (!sidebar) return; const c = sidebar.classList.toggle('collapsed'); toggleBtn.setAttribute('aria-expanded', c ? 'false' : 'true'); });
  if (closeBtn)  closeBtn.addEventListener('click',  () => sidebar && sidebar.classList.add('collapsed'));

  // ── Quick prompts ──────────────────────────────────────────────
  document.querySelectorAll('.quick-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      if (inputEl) { inputEl.value = btn.textContent; inputEl.focus(); playSelect(); }
    });
  });

  // ── Add message to DOM ─────────────────────────────────────────
  function addMessage(text, isUser=false, timeStr=null) {
    const wrap = document.createElement('div');
    wrap.className = 'message-wrap' + (isUser?' user-wrap':'');
    const bubble = document.createElement('div');
    bubble.className = 'msg-bubble' + (isUser?' user-bubble':'');
    const txt = document.createElement('p');
    txt.className = 'msg-text';
    txt.textContent = text;
    const time = document.createElement('p');
    time.className = 'msg-time';
    if (timeStr) {
      const d = new Date(timeStr);
      time.textContent = d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
    } else {
      time.textContent = new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
    }
    bubble.appendChild(txt);
    bubble.appendChild(time);
    if (!isUser) {
      const av = document.createElement('div');
      av.className = 'msg-avatar';
      av.textContent = mood.emoji;
      wrap.appendChild(av);
    }
    wrap.appendChild(bubble);
    if (messagesEl) { messagesEl.appendChild(wrap); messagesEl.scrollTop = messagesEl.scrollHeight; }
    return wrap;
  }

  function showTyping() {
    const wrap = document.createElement('div');
    wrap.id = 'typing-indicator';
    wrap.className = 'message-wrap';
    const av = document.createElement('div'); av.className = 'msg-avatar'; av.textContent = mood.emoji;
    const bubble = document.createElement('div'); bubble.className = 'msg-bubble';
    bubble.innerHTML = '<div class="typing-dots"><span></span><span></span><span></span></div>';
    wrap.appendChild(av); wrap.appendChild(bubble);
    if (messagesEl) { messagesEl.appendChild(wrap); messagesEl.scrollTop = messagesEl.scrollHeight; }
    return wrap;
  }

  // ── Send message ───────────────────────────────────────────────
  async function sendMessage() {
    const text = inputEl ? inputEl.value.trim() : '';
    if (!text) {
      if (inputEl) { inputEl.style.animation='shake .3s ease'; setTimeout(()=>inputEl.style.animation='',300); }
      return;
    }
    if (inputEl) inputEl.value = '';
    addMessage(text, true);
    playSend();
    const typingEl = showTyping();
    if (sendBtn) sendBtn.disabled = true;

    // After 4 s with no reply, show a friendly cold-start message so the
    // user knows the server is waking up (Render free tier spins down).
    const wakeTimer = setTimeout(() => {
      const bubble = typingEl ? typingEl.querySelector('.msg-bubble') : null;
      if (bubble) {
        bubble.innerHTML = '<p class="msg-text waking">☕ Waking up the server… first reply can take ~15 s</p>';
      }
    }, 4000);

    try {
      const res = await fetch('/chat_message', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message:text, mood:moodKey, intensity, session_id:currentSessionId })
      });

      clearTimeout(wakeTimer);

      if (res.status === 401) {
        typingEl.remove();
        showToast('Session expired. Please login again.');
        setTimeout(() => window.location.href = '/?auth=required', 1500);
        return;
      }

      const data = await res.json();
      typingEl.remove();
      if (data.session_id && !currentSessionId) {
        currentSessionId = data.session_id;
        loadChatHistory(); // refresh sidebar
      }
      const replyText = data.reply || '...';
      addMessage(replyText);
      playReceive();
      if (window.COOKED_SPEAK_AI_REPLY) {
        window.COOKED_SPEAK_AI_REPLY(replyText);
      }
    } catch(e) {
      clearTimeout(wakeTimer);
      typingEl.remove();
      addMessage("Connection dropped. Even the server couldn't handle you.");
      playReceive();
      if (window.COOKED_RESET_VOICE) {
        window.COOKED_RESET_VOICE();
      }
    } finally {
      if (sendBtn) sendBtn.disabled = false;
      if (inputEl) inputEl.focus();
    }
  }

  if (sendBtn) sendBtn.addEventListener('click', sendMessage);
  if (inputEl) inputEl.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
  });

  // ── New Cook ───────────────────────────────────────────────────
  const newChatBtn = document.getElementById('newChat');
  if (newChatBtn) {
    newChatBtn.addEventListener('click', () => {
      currentSessionId = null;
      // Clear messages, keep header
      if (messagesEl) {
        const header = messagesEl.querySelector('.session-header');
        messagesEl.innerHTML = '';
        if (header) messagesEl.appendChild(header);
        // Add fresh intro
        const wrap = document.createElement('div');
        wrap.className = 'message-wrap';
        const av = document.createElement('div'); av.className = 'msg-avatar'; av.textContent = mood.emoji;
        const bubble = document.createElement('div'); bubble.className = 'msg-bubble';
        bubble.innerHTML = `<p class="msg-text">${introMsgs[moodKey] || 'Ready when you are.'}</p><p class="msg-time">JUST NOW</p>`;
        wrap.appendChild(av); wrap.appendChild(bubble);
        messagesEl.appendChild(wrap);
      }
      if (inputEl) inputEl.focus();
      showToast('New cook started 🔥');
      // On mobile, close sidebar
      if (window.innerWidth <= 768 && sidebar) sidebar.classList.add('collapsed');
    });
  }

  // ── Chat history sidebar ───────────────────────────────────────
  async function loadChatHistory() {
    const listEl = document.getElementById('chatHistory');
    if (!listEl) return;

    try {
      const res = await fetch('/chat/history');
      if (res.status === 401) return;
      const sessions = await res.json();

      if (!sessions.length) {
        listEl.innerHTML = '<div class="history-empty">No chats yet.<br>Start cooking! 🔥</div>';
        return;
      }

      // Group by date
      const today = new Date(); today.setHours(0,0,0,0);
      const yesterday = new Date(today); yesterday.setDate(yesterday.getDate()-1);
      const groups = { Today:[], Yesterday:[], Earlier:[] };

      sessions.forEach(s => {
        const d = new Date(s.updated_at); d.setHours(0,0,0,0);
        if (d >= today) groups.Today.push(s);
        else if (d >= yesterday) groups.Yesterday.push(s);
        else groups.Earlier.push(s);
      });

      listEl.innerHTML = '';
      Object.entries(groups).forEach(([label, items]) => {
        if (!items.length) return;
        const grp = document.createElement('div');
        grp.className = 'history-group';
        grp.innerHTML = `<div class="history-date">${label}</div>`;
        items.forEach(s => {
          const item = document.createElement('div');
          item.className = 'history-item' + (s.id === currentSessionId ? ' active' : '');
          item.dataset.id = s.id;
          const moodData = MOODS[s.mood] || MOODS['savage'];
          item.innerHTML = `
            <span class="history-emoji">${moodData.emoji}</span>
            <span class="history-title">${escHtml(s.title || 'Untitled Cook')}</span>
            <button class="history-delete" data-id="${s.id}" title="Delete">✕</button>
          `;
          item.addEventListener('click', (e) => {
            if (e.target.classList.contains('history-delete')) return;
            loadSession(s.id);
          });
          item.querySelector('.history-delete').addEventListener('click', (e) => {
            e.stopPropagation();
            deleteSession(s.id, item);
          });
          grp.appendChild(item);
        });
        listEl.appendChild(grp);
      });
    } catch(e) {
      console.warn('History load error:', e);
    }
  }

  async function loadSession(sessionId) {
    try {
      const res = await fetch(`/chat/session/${sessionId}`);
      if (!res.ok) return;
      const data = await res.json();
      currentSessionId = data.session_id;

      // Clear and rebuild messages
      if (messagesEl) {
        const header = messagesEl.querySelector('.session-header');
        messagesEl.innerHTML = '';
        if (header) messagesEl.appendChild(header);
        data.messages.forEach(m => addMessage(m.content, m.role === 'user', m.time));
        messagesEl.scrollTop = messagesEl.scrollHeight;
      }

      // Update active in sidebar
      document.querySelectorAll('.history-item').forEach(el => {
        el.classList.toggle('active', parseInt(el.dataset.id) === sessionId);
      });

      if (window.innerWidth <= 768 && sidebar) sidebar.classList.add('collapsed');
    } catch(e) {
      console.warn('Load session error:', e);
    }
  }

  async function deleteSession(sessionId, itemEl) {
    try {
      await fetch(`/chat/session/${sessionId}/delete`, { method: 'POST' });
      itemEl.style.opacity = '0';
      setTimeout(() => { itemEl.remove(); }, 300);
      if (currentSessionId === sessionId) {
        currentSessionId = null;
        showToast('Chat deleted');
      }
    } catch(e) {}
  }

  // Search filter
  const searchEl = document.getElementById('searchHistory');
  if (searchEl) {
    searchEl.addEventListener('input', () => {
      const q = searchEl.value.toLowerCase();
      document.querySelectorAll('.history-item').forEach(el => {
        const title = el.querySelector('.history-title')?.textContent.toLowerCase() || '';
        el.style.display = title.includes(q) ? '' : 'none';
      });
    });
  }

  function escHtml(str) {
    return str.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }

  // ── Delete account ─────────────────────────────────────────────
  const deleteBtn = document.getElementById('deleteAccountBtn');
  const deletePanel = document.getElementById('deleteAccountPanel');
  const deletePassword = document.getElementById('deleteAccountPassword');
  const deleteError = document.getElementById('deleteAccountError');
  const deleteCancel = document.getElementById('deleteAccountCancel');
  const deleteConfirm = document.getElementById('deleteAccountConfirm');
  if (deleteBtn && deletePanel) {
    deleteBtn.addEventListener('click', () => {
      deletePanel.classList.toggle('hidden');
      if (!deletePanel.classList.contains('hidden') && deletePassword) deletePassword.focus();
    });
  }
  if (deleteCancel && deletePanel) {
    deleteCancel.addEventListener('click', () => {
      deletePanel.classList.add('hidden');
      if (deletePassword) deletePassword.value = '';
      if (deleteError) deleteError.textContent = '';
    });
  }
  if (deleteConfirm) {
    deleteConfirm.addEventListener('click', async () => {
      const password = deletePassword ? deletePassword.value : '';
      const deleteMode = deletePassword ? deletePassword.dataset.deleteMode : 'password';
      if (!password) {
        if (deleteError) deleteError.textContent = deleteMode === 'confirm' ? 'Type DELETE to confirm deletion.' : 'Enter your password to confirm deletion.';
        return;
      }
      deleteConfirm.disabled = true;
      deleteConfirm.textContent = 'Deleting…';
      try {
        const res = await fetch('/account/delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(deleteMode === 'confirm' ? { confirm: password } : { password })
        });
        const data = await res.json();
        if (res.ok && data.success) {
          showToast('Account deleted. Take care 👋');
          setTimeout(() => { window.location.href = '/'; }, 900);
          return;
        }
        if (deleteError) deleteError.textContent = data.message || 'Could not delete your account.';
      } catch (e) {
        if (deleteError) deleteError.textContent = 'Server error. Your account has not been deleted.';
      }
      deleteConfirm.disabled = false;
      deleteConfirm.textContent = 'Delete forever';
    });
  }

  // Load history on init
  loadChatHistory();

  // If session_id passed in URL, load it
  if (window.COOKED_SESSION_ID) {
    loadSession(window.COOKED_SESSION_ID);
  }
}

// ── MIC / SPEECH-TO-TEXT ───────────────────────────────────────────
function initMic() {
  const micBtn   = document.getElementById('mic-btn');
  const chatInput = document.getElementById('chat-input');
  if (!micBtn || !chatInput) return;

  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    micBtn.addEventListener('click', () => alert("Voice input isn't supported in this browser. Try Chrome or Edge."));
    return;
  }

  const recognition = new SR();
  recognition.lang = 'en-US';
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  recognition.continuous = false;

  let isListening = false;
  let micUsed = false;

  micBtn.addEventListener('click', () => {
    // If speaking AI reply, stop it when user clicks mic
    if (window.speechSynthesis && window.speechSynthesis.speaking) {
      try { window.speechSynthesis.cancel(); } catch(e) {}
    }
    if (isListening) {
      try { recognition.stop(); } catch(e) {}
    } else {
      try { recognition.start(); } catch(e) {}
    }
  });

  recognition.onstart = () => { isListening = true; micBtn.classList.add('recording'); };
  recognition.onend   = () => { isListening = false; micBtn.classList.remove('recording'); };

  recognition.onresult = (event) => {
    const transcript = event.results[0][0].transcript;
    chatInput.value = transcript;
    chatInput.dispatchEvent(new Event('input', { bubbles: true }));
    chatInput.focus();
    micUsed = true;
  };

  recognition.onerror = (event) => {
    isListening = false;
    micBtn.classList.remove('recording');
    if (event.error === 'not-allowed') alert('Microphone access denied. Please allow mic permission.');
    else if (event.error !== 'aborted') console.warn('Speech error:', event.error);
  };

  // If user clears the input manually, reset micUsed
  chatInput.addEventListener('input', () => {
    if (!chatInput.value.trim()) {
      micUsed = false;
    }
  });

  function speakText(text) {
    if (!window.speechSynthesis) return;
    try { window.speechSynthesis.cancel(); } catch(e) {}
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = 'en-US'; utter.rate = 1; utter.pitch = 1; utter.volume = 1;
    window.speechSynthesis.speak(utter);
  }

  // AI voice reply — speaks ONLY the AI's reply, and only when voice input was used
  window.COOKED_SPEAK_AI_REPLY = function(replyText) {
    if (!micUsed) return;
    micUsed = false;
    if (isListening) {
      try { recognition.abort(); } catch(e) {}
    }
    speakText(replyText);
  };

  window.COOKED_RESET_VOICE = function() {
    micUsed = false;
  };
}

// ── ROUTER ─────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  const path = window.location.pathname;
  if (path === '/moods' || path.includes('index')) initMoods();
  if (path.includes('chat')) { initChat(); initMic(); }
});

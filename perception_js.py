"""Page scripts for perception.py: stamp the elements, hash the DOM, read page states and a summary.
Every script walks open shadow roots. perception.py runs them once per frame."""
import re

METHODS = ("getAttribute|setAttribute|hasAttribute|removeAttribute|getAttributeNames|matches|closest|querySelectorAll|querySelector|"
           "getElementById|getBoundingClientRect|checkVisibility|getRootNode|elementFromPoint")


def _safe(script: str) -> str:
    """A form's control named "matches" hides the form's own matches(), and a form named "querySelector" the document's:
    every such call goes through the prototype, which a page's names cannot reach."""
    return re.sub(rf"(?<![\w.])(\w+)\.({METHODS})\(", r"$own(\1).\2.call(\1, ", script)


# Shared helpers: parents that cross shadow boundaries, a walk over every element, "can a person see it".
_LIB = r"""
  const $own = n => n instanceof Document ? Document.prototype : n instanceof Element ? Element.prototype : ShadowRoot.prototype;
  const up = n => n.assignedSlot || n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
  const closestUp = (n, sel) => { for (; n; n = up(n)) if (n.matches(sel)) return n; return null; };
  const within = (outer, n) => { for (; n; n = up(n)) if (n === outer) return true; return false; };
  const all = (root, out = []) => {
    for (const el of root.querySelectorAll('*')) { out.push(el); if (el.shadowRoot) all(el.shadowRoot, out); }
    return out;
  };
  const seen = el => el.checkVisibility({opacityProperty: true, visibilityProperty: true}) && !closestUp(el, '[inert],[aria-hidden="true"]');
  const shown = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && seen(el); };
  const secretField = el => el.getAttribute('data-agent-secret') === '1' || (el.tagName === 'INPUT' && String(el.type || '').toLowerCase() === 'password');
"""

# Part of STAMP_JS, after its loop: what a style sheet shows only under the mouse ("A:hover B", "A:hover + B"). When A
# holds a listed control that control is marked hover; else A is listed itself, as hover_only (never a safe click).
_HOVER = r"""
  const PICTURE = 'img, svg, picture';
  const rules = [];  // [what to point at, what that shows, is it a sibling]
  const read = list => {
    for (const rule of list) {
      if (rule.media && !matchMedia(rule.media.mediaText).matches) continue;
      if (!rule.selectorText) { if (rule.cssRules) read(rule.cssRules); continue; }
      const s = rule.style;
      if (!(s.display || s.visibility || s.opacity)) continue;
      for (const one of rule.selectorText.split(/,(?![^()]*\))/)) {
        const m = one.match(/^(.+?):hover(\s*[>+~]\s*|\s+)(.+)$/);
        if (m) rules.push([m[1].trim(), m[1] + m[2] + m[3], /[+~]/.test(m[2])]);
      }
    }
  };
  for (const sheet of document.styleSheets) { try { read(sheet.cssRules); } catch (e) {} }  // a cross-origin sheet throws
  const done = new Set();
  let extra = 0;
  for (const [trigger, target, sibling] of rules) {
    let targets;
    try { targets = document.querySelectorAll(target); document.querySelector(trigger); } catch (e) { continue; }
    for (const b of targets) {
      if (b.checkVisibility({opacityProperty: true, visibilityProperty: true})) continue;
      if (!(b.textContent.trim() || b.matches(PICTURE) || b.querySelector(PICTURE))) continue;
      let a = null;
      for (let n = b; n && !a; n = n.parentElement) {
        if (!sibling) { if (n !== b && n.matches(trigger)) a = n; continue; }
        for (let p = n.previousElementSibling; p && !a; p = p.previousElementSibling) if (p.matches(trigger)) a = p;
      }
      if (!a || a === document.body || a === document.documentElement || done.has(a) || !usable(a)) continue;
      done.add(a);
      const held = closestUp(a, '[data-agent-id]') || a.querySelector('[data-agent-id]');
      if (held) { const item = out.find(o => String(o.id) === held.getAttribute('data-agent-id')); if (item) item.hover = true; continue; }
      if (extra >= 40) continue;
      const r = a.getBoundingClientRect();
      const x = r.x + opts.dx, y = r.y + opts.dy;
      const inView = r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight && x < opts.vw && y < opts.vh;
      const hit = inView ? hitAt(r.x + r.width / 2, r.y + r.height / 2) : null;
      const img = a.matches('img') ? a : a.querySelector('img');
      const name = a.getAttribute('title') || (img ? img.alt || img.title : a.innerText) || 'picture';
      for (const [key, v] of [['id', id], ['x', x], ['y', y], ['w', r.width], ['h', r.height]]) a.setAttribute('data-agent-' + key, String(Math.round(v)));
      out.push({id, tag: a.tagName.toLowerCase(), text: String(name).replace(/\s+/g, ' ').trim().slice(0, 80),
        x: Math.round(x), y: Math.round(y), w: Math.round(r.width), h: Math.round(r.height), masked: false, submit: false,
        search: false, label: '', context: '', form_action: '', in_form: !!closestUp(a, 'form'), requires_approval: flagged(a),
        role: '', blocked: !!hit && !within(a, hit) && !within(hit, a), in_view: inView, disabled: false,
        hover: true, hover_only: true});
      id += 1;
      extra += 1;
    }
  }
"""

# What a form would do if this control submitted it: the facts search_rule.py judges. A form's own properties can be
# shadowed by a control named "method" or "elements", so every read goes through the prototypes.
_FORM = r"""
  const attrOf = (n, name) => Element.prototype.getAttribute.call(n, name);
  const sends = c => c.tagName === 'BUTTON' ? c.type === 'submit' : c.tagName === 'INPUT' && (c.type === 'submit' || c.type === 'image');
  const editable = c => Element.prototype.matches.call(c, '[contenteditable]:not([contenteditable="false"])');
  const textField = c => editable(c) || c.tagName === 'TEXTAREA'
    || (c.tagName === 'INPUT' && !['checkbox', 'radio', 'submit', 'button', 'hidden', 'reset', 'image', 'file', 'range', 'color'].includes(c.type));
  const facts = (form, el) => {
    const inside = [...Element.prototype.querySelectorAll.call(form, '*')].flatMap(n => n.shadowRoot ? [n, ...all(n.shadowRoot)] : [n]);
    const native = Object.getOwnPropertyDescriptor(HTMLFormElement.prototype, 'elements').get.call(form);  // also form="id" ones
    const owned = [...new Set([...native, ...inside])].sort((a, b) => a.compareDocumentPosition(b) & 4 ? -1 : 1);
    const senders = owned.filter(c => sends(c) && (c.form === form || (c.form === null && !c.hasAttribute('form'))));
    const by = sends(el) ? el : senders[0] || null;  // Enter in a field presses the form's first submit button
    const over = name => by && by.hasAttribute(name) ? attrOf(by, name) : null;
    const method = over('formmethod') ?? attrOf(form, 'method');
    const get = method === null || method.trim().toLowerCase() === 'get';
    let to = '', path = '';
    try {
      const url = new URL(over('formaction') || attrOf(form, 'action') || location.href, document.baseURI);
      to = url.hostname; path = url.pathname;
    } catch (e) {}
    const fields = owned.filter(textField), sole = fields.length === 1 ? fields[0] : null;
    const bar = !!sole && (attrOf(sole, 'type') === 'search' || attrOf(sole, 'role') === 'searchbox'
      || !!closestUp(form, '[role="search"], search') || /^(q|s|query|search|keywords?)$/i.test(attrOf(sole, 'name') || ''));
    const odd = owned.some(c => secretField(c) || editable(c) || c.tagName === 'TEXTAREA' || (c.tagName === 'INPUT' && (c.type === 'file'
        || (c.type === 'hidden' && /_method|csrf|xsrf|authenticity|nonce/i.test(attrOf(c, 'name') || '')))))
      || editable(form) || flagged(form) || (!!by && flagged(by)) || (el.hasAttribute('form') && el.form !== form);
    const img = by ? by.querySelector('img[alt]') : null;
    const go = by ? [by.innerText, by.value, attrOf(by, 'aria-label'), attrOf(by, 'title'), img && img.alt]
      .map(t => String(t || '').trim()).find(Boolean) || '' : '';
    const field = sole ? [attrOf(sole, 'aria-label'), attrOf(sole, 'placeholder'), sole.labels && sole.labels[0] && sole.labels[0].innerText]
      .filter(Boolean).join(' ').slice(0, 80) : '';  // the box's own name: a button beside "Comment" posts a comment
    return {get, fields: fields.length, odd, bar, to, path, go: go.slice(0, 80), field, own: sends(el),
      search: get && (attrOf(form, 'method') || '').toLowerCase() === 'get'};  // search: an explicit GET form, for this control
  };
"""

# opts: {start_id, dx, dy (this frame's offset in the main viewport), vw, vh (main viewport)}
STAMP_JS = "(opts) => {" + _LIB + _FORM + r"""
  const ROLES = ['button', 'link', 'tab', 'checkbox', 'radio', 'switch', 'combobox', 'option', 'menuitem', 'menuitemcheckbox',
    'menuitemradio', 'textbox', 'searchbox', 'slider', 'spinbutton', 'treeitem'];
  const NATIVE = 'a, button, input:not([type="hidden"]), select, textarea, summary, [contenteditable]:not([contenteditable="false"]), '
    + ROLES.map(r => '[role="' + r + '"]').join(', ');
  // a column head that sorts its table: often only a script knows, and no hand cursor says so
  const sorts = el => el.tagName === 'TH' && !el.querySelector(NATIVE) && /\S/.test(el.innerText || '')
    && (el.hasAttribute('aria-sort') || /sort/i.test([el.className, el.title, ...Object.keys(el.dataset)].join(' ')) || /sort/i.test((el.closest('table') || el).className));
  const interactive = el => sorts(el) || el.matches(NATIVE) || el.matches('[onclick]') || (el.hasAttribute('tabindex') && el.tabIndex >= 0);
  const usable = el => {
    const r = el.getBoundingClientRect();  // "off page" is measured in document coordinates: sr-only skip links
    return r.width >= 2 && r.height >= 2 && r.right + scrollX > 0 && r.bottom + scrollY > 0 && seen(el);
  };
  // a file field: sites lay it invisibly over a button, or hide it and show only its label
  const fileField = el => el.tagName === 'INPUT' && String(el.type || '').toLowerCase() === 'file';
  const overlaid = el => { if (!fileField(el)) return false; const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2 && r.right + scrollX > 0 && r.bottom + scrollY > 0
      && el.checkVisibility({visibilityProperty: true}) && !closestUp(el, '[inert]'); };
  const fileLabel = el => el.tagName === 'LABEL' && !!el.control && fileField(el.control) && !usable(el.control) && !overlaid(el.control);
  const tick = c => !!c && c.tagName === 'INPUT' && ['checkbox', 'radio'].includes(c.type);
  const tickLabel = el => el.tagName === 'LABEL' && tick(el.control) && !el.control.disabled && !usable(el.control);
  const pointer = el => getComputedStyle(el).cursor === 'pointer';
  const clickableByLook = el => pointer(el) && !(up(el) && (pointer(up(el)) || closestUp(up(el), 'a, button, summary, [onclick], [tabindex]:not([tabindex^="-"]), ' + NATIVE)))
    && !all(el.shadowRoot || el).concat(el.shadowRoot ? all(el) : []).some(interactive)
    && !(el.tagName === 'LABEL' && el.control && usable(el.control));
  const hitAt = (x, y) => {
    let hit = document.elementFromPoint(x, y);
    while (hit && hit.shadowRoot) {
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    return hit;
  };
  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const implicit = el => {
    const tag = el.tagName.toLowerCase(), type = String(el.getAttribute('type') || '').toLowerCase();
    if (tag === 'a') return el.hasAttribute('href') ? 'link' : '';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return el.multiple ? 'listbox' : 'combobox';
    if (tag === 'textarea' || el.isContentEditable) return 'textbox';
    if (tag !== 'input') return '';
    return {checkbox: 'checkbox', radio: 'radio', range: 'slider', number: 'spinbutton', search: 'searchbox',
      button: 'button', submit: 'button', reset: 'button', image: 'button', file: 'button'}[type] || 'textbox';
  };
  const flagged = el => {  // the element itself, or the web component that holds it
    for (let n = el; n; n = n.getRootNode().host) if (n.getAttribute('data-requires-approval') === 'true') return true;
    return false;
  };
  const out = [];
  let id = opts.start_id;
  const forms = all(document).filter(n => n.tagName === 'FORM');
  for (const el of all(document)) {
    if (['HTML', 'BODY', 'IFRAME'].includes(el.tagName)) continue;
    if (!(interactive(el) || clickableByLook(el) || fileLabel(el) || tickLabel(el)) || !(usable(el) || overlaid(el))) continue;
    const r = el.getBoundingClientRect();
    const x = r.x + opts.dx, y = r.y + opts.dy;
    const inView = r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight
      && x + r.width > 0 && y + r.height > 0 && x < opts.vw && y < opts.vh;
    let blocked = false;
    if (inView) {
      const cx = clamp(r.x + r.width / 2, Math.max(0, -opts.dx), Math.min(innerWidth, opts.vw - opts.dx) - 1);
      const cy = clamp(r.y + r.height / 2, Math.max(0, -opts.dy), Math.min(innerHeight, opts.vh - opts.dy) - 1);
      const hit = hitAt(cx, cy);
      const viaLabel = hit && hit.closest('label') && hit.closest('label').control === el;
      blocked = !!hit && !viaLabel && !within(el, hit) && !within(hit, el);
      // a clickable wrapper whose centre is another control: a click on it would press that control, so only list that one
      if (hit && hit !== el && !el.matches(NATIVE) && within(el, hit)) {
        let n = hit;
        while (n && n !== el && !interactive(n)) n = up(n);
        if (n && n !== el) continue;
      }
    }
    el.setAttribute('data-agent-id', String(id));
    el.setAttribute('data-agent-x', String(Math.round(x)));
    el.setAttribute('data-agent-y', String(Math.round(y)));
    el.setAttribute('data-agent-w', String(Math.round(r.width)));
    el.setAttribute('data-agent-h', String(Math.round(r.height)));
    const root = el.getRootNode();
    const tag = el.tagName.toLowerCase();
    const attr = name => el.getAttribute(name) || '';
    const masked = secretField(el);
    const by = attr('aria-labelledby').split(/\s+/).map(ref => ref && root.getElementById(ref))
      .filter(n => n && !(masked && n === el)).map(n => n.innerText || n.textContent || '').join(' ').trim();
    let labelText = '';
    if (el.id) {
      const lab = root.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (lab) labelText = lab.innerText || '';
    }
    const wrap = el.closest('label');
    if (!labelText && wrap) labelText = wrap.innerText || '';
    const takes = fileField(el) ? el : tag === 'label' && el.control && fileField(el.control) ? el.control : null;
    const typed = fileField(el) ? '' : el.value || '';  // a file field's value is a made-up path
    const bits = masked
      ? [by, labelText, attr('placeholder'), attr('name'), attr('aria-label')]
      : [by, labelText, el.innerText || '', typed, attr('aria-label'), attr('placeholder'), attr('name')];
    const join = list => list.map(t => String(t).trim()).filter(Boolean).join(' ').replace(/\s+/g, ' ');
    let text = join(bits);
    if (!/[\p{L}\p{N}]{2}/u.test(text)) {  // icon only: title, image alt, svg title
      const img = el.querySelector('img[alt]'), svg = el.querySelector('svg title');
      text = join([text, attr('title'), img ? img.alt : '', svg ? svg.textContent : '']);
    }
    // dialog, form and site flag are looked up across shadow roots: the approver reads them
    const dialog = closestUp(el, '[role="dialog"],[role="alertdialog"],dialog,[data-modal]');
    const head = dialog ? dialog.querySelector('h1,h2,h3') : null;
    const form = (tag !== 'form' && el.form) || closestUp(el, 'form');  // el.form: a control outside its form that names it (form="id")
    const typ = attr('type').toLowerCase();
    const {search = false, ...finder} = form ? facts(form, el) : {};
    const submit = !search && (typ === 'submit' || (tag === 'label' && !!el.control && sends(el.control)) || (!!form && ((tag === 'button' && typ !== 'button') || typ === 'image')));
    const role = (attr('role').trim().split(/\s+/)[0]) || implicit(el);
    const item = {id, tag, text: text.slice(0, 140), x: Math.round(x), y: Math.round(y),
      w: Math.round(r.width), h: Math.round(r.height), masked, submit, search,
      label: String(labelText || attr('aria-label') || attr('placeholder') || by).trim().slice(0, 80),
      context: head ? (head.innerText || '') : '',
      form_action: form ? (attrOf(form, 'action') || '') : '', in_form: !!form, finder: form ? finder : null,
      form_no: form ? forms.indexOf(form) + 1 : 0,  // which form: only fields of one form may be filled in one turn
      in_dialog: !!dialog, dialog_name: dialog ? (dialog.getAttribute('aria-label')
        || (root.getElementById(dialog.getAttribute('aria-labelledby')) || {}).textContent || '') : '',
      requires_approval: flagged(el),
      role, blocked, in_view: inView, disabled: el.matches(':disabled') || attr('aria-disabled') === 'true'};
    if (!masked && (tag === 'textarea' || (tag === 'input' && !['checkbox', 'radio', 'submit', 'button', 'hidden', 'file'].includes(typ)) || el.isContentEditable))
      item.value = String(el.isContentEditable && tag !== 'input' && tag !== 'textarea' ? el.innerText || '' : el.value || '').slice(0, 2000);  // what a commit would publish (mandate.py)
    // what the page holds: a field the agent changed but did not save or apply shows its saved value (done_gate.py)
    if (item.value !== undefined && tag !== 'select' && !el.isContentEditable && el.value !== el.defaultValue) item.saved = String(el.defaultValue || '').slice(0, 200);
    // for the approver: a script that sends the form, a link that runs a script, and where a link leads
    if (/submit\s*\(/i.test(['onclick', 'onchange', 'oninput', 'href'].map(attr).join(' ') + (form ? attrOf(form, 'onchange') || '' : ''))) item.sends = true;
    if (tag === 'a') { const to = attr('href').trim(); if (!to || to === '#' || /^javascript:/i.test(to)) item.scripted = true;
      else try { const u = new URL(to, document.baseURI); item.path = (u.pathname + u.search).slice(0, 200); } catch (e) {} }
    if (typ === 'password') item.empty = !el.value && !el.matches(':autofill');
    // "Edit" or a name alone says little: the cell its table row starts with ("Architect", "Order 1012")
    const line = el.closest('tr'), cell = line && [...line.cells].find(c => (c.innerText || '').trim());
    if (cell && !cell.contains(el)) item.row = cell.innerText.replace(/\s+/g, ' ').trim().slice(0, 40);
    if (takes) item.file = {accept: (takes.getAttribute('accept') || '').slice(0, 300), multiple: !!takes.multiple,
      has: [...(takes.files || [])].map(f => f.name)};
    if (tag === 'select' && !masked) {
      const now = el.options[el.selectedIndex], was = [...el.options].find(o => o.defaultSelected) || el.options[0];
      item.chosen = now ? now.text.trim().slice(0, 80) : '';
      if (was && was !== now) item.saved = was.text.trim().slice(0, 80);
    }
    if (tag === 'input' && (typ === 'checkbox' || typ === 'radio')) item.checked = !!el.checked;
    else if (['checkbox', 'radio', 'switch', 'menuitemcheckbox'].includes(role)) item.checked = attr('aria-checked') === 'true';
    else if (tag === 'label' && tick(el.control)) item.checked = el.control.checked;
    out.push(item);
    id += 1;
  }
""" + _HOVER + r"""
  return out;
}
"""

# ids are per snapshot: drop old stamps in every frame, or a since-hidden element keeps a colliding id
CLEAR_JS = "() => {" + _LIB + r"""
  for (const old of all(document)) {
    if (old.hasAttribute('data-agent-id')) for (const n of ['id', 'x', 'y', 'w', 'h']) old.removeAttribute('data-agent-' + n);
  }
}
"""

# Every secret field's box, listed or not: the screenshot must cover all of them.
SECRETS_JS = "(opts) => {" + _LIB + r"""
  return all(document).filter(secretField).map(el => el.getBoundingClientRect()).filter(r => r.width > 0 && r.height > 0)
    .map(r => ({masked: true, x: Math.round(r.x + opts.dx), y: Math.round(r.y + opts.dy), w: Math.round(r.width), h: Math.round(r.height)}));
}
"""

HASH_JS = "() => {" + _LIB + r"""
  const root = document.documentElement.cloneNode(true);
  root.querySelectorAll('*').forEach(el => {
    for (const name of el.getAttributeNames()) if (name.startsWith('data-agent-')) el.removeAttribute(name);
  });
  const els = all(document);
  const shadows = els.filter(el => el.shadowRoot).map(el => el.shadowRoot.innerHTML.replace(/ data-agent-[a-z]+="[^"]*"/g, ''));
  const vals = els.filter(el => el.matches('input, textarea, select')).map(el => {
    const shownValue = secretField(el) ? (el.value ? '*' : '') : (el.value || '');
    return (el.id || el.name || '') + '=' + shownValue + (el.checked ? ':1' : ':0');
  });
  return [root.innerHTML, ...shadows, vals.join('|'), window.scrollY].join('\n');
}
"""

STATE_JS = "() => {" + _LIB + r"""
  const els = all(document);
  const bodyText = document.body ? document.body.innerText : '';
  const any = test => els.some(el => test(el) && shown(el));
  const attr = (el, name) => el.getAttribute(name) || '';
  const cls = el => attr(el, 'class');
  const box = el => el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && /^(text|email|tel|search|url|)$/.test(String(el.getAttribute('type') || '').toLowerCase()));
  const button = n => n.matches('button, [role="button"], input[type="button"], input[type="submit"], a[href], [onclick]')
    || getComputedStyle(n).cursor === 'pointer';
  return {
    cookie_banner: any(el => ['fixed', 'sticky'].includes(getComputedStyle(el).position)
      && /cookie|consent|privacy/i.test(el.innerText || '') && (el.innerText || '').length < 1500 && all(el).some(button)),
    modal: any(el => el.matches('[role="dialog"][aria-modal="true"], dialog[open], [role="alertdialog"]')),
    // a "new password" or "confirm password" box is a sign-up or change form, not a login wall
    login: any(el => el.matches('input[type="password"]') && attr(el, 'autocomplete') !== 'new-password'
      && !/new|confirm|repeat/i.test([attr(el, 'name'), attr(el, 'placeholder'), attr(el, 'aria-label')].join(' ')))
      // the first of two pages (Google): the user name alone, on a page that is about signing in
      || (/\b(sign|log) ?-?in\b|\u09b2\u0997 ?\u0987\u09a8|\u09b8\u09be\u0987\u09a8 ?\u0987\u09a8/i.test(document.title + ' ' + els.filter(el => el.tagName === 'H1').map(el => el.innerText).join(' '))
        && els.filter(el => box(el) && shown(el)).length === 1
        && any(el => box(el) && /username|email|identifier|login|phone/i.test([attr(el, 'autocomplete'), attr(el, 'type'), attr(el, 'name')].join(' ')))),
    captcha: any(el => (el.tagName === 'IFRAME' && /captcha|turnstile/i.test(attr(el, 'src') + ' ' + attr(el, 'title')))
      || /captcha/i.test(el.id + ' ' + cls(el))) || /i.?m not a robot|verify(ing)? (that )?you are (not a robot|human)|performing security verification|checking (if the site connection is secure|your browser)/i.test(bodyText),
    // a bot wall: the whole page is a refusal (WAF, CDN). Short pages only, so an article that mentions "access denied" is not one
    denied: bodyText.length < 2500 && /access denied|you have been blocked|requested url was rejected|you don.t have permission to access|error 1020|request is automated|(automated|unusual) (traffic|requests|queries)|\b429\b[^\n]{0,20}too many requests|too many requests[^\n]{0,20}\b429\b|403 forbidden/i.test(bodyText),
    loading: any(el => el.matches('[aria-busy="true"], [role="progressbar"]') || /(^|[\s_-])(spinner|loader|loading)([\s_-]|$)/i.test(cls(el))
      || el.id === 'loading' || (!el.firstElementChild && /^\s*loading\s*(\.+|\u2026)\s*$/i.test(el.textContent))),
    toast: any(el => (el.matches('[role="status"], [role="alert"], [aria-live]:not([aria-live="off"])') || /toast|snackbar/i.test(cls(el)))
      && !!(el.innerText || '').trim()),
  };
}
"""

# Headings, then the main content (else the body without its chrome); table rows as "cell | cell".
SUMMARY_JS = "() => {" + _LIB + r"""
  if (!document.body) return '';
  const CHROME = 'nav, header, footer, aside, [role="navigation"], [role="banner"], [role="contentinfo"]';
  const SKIP = 'script, style, noscript, template, textarea, select, [data-agent-secret="1"]';
  const clean = t => String(t || '').replace(/\s+/g, ' ').trim();
  const heads = all(document).filter(el => el.matches('h1, h2, h3') && shown(el) && !closestUp(el, 'nav, footer, aside'))
    .map(el => clean(el.innerText));
  const main = document.querySelector('main, [role="main"]') || document.querySelector('article');
  const parts = [];
  let size = 0;
  const walk = node => {
    if (size > 4000) return;
    if (node.nodeType === 3) { const t = clean(node.textContent); if (t) { parts.push(t); size += t.length; } return; }
    if (node.nodeType !== 1 || node.matches(SKIP) || (!main && node.matches(CHROME)) || node.matches('h1, h2, h3')) return;
    if (getComputedStyle(node).display !== 'contents' && !seen(node)) return;
    if (node.tagName === 'TR') {
      const row = [...node.cells].filter(seen).map(c => clean(c.innerText)).join(' | ');
      parts.push(row); size += row.length; return;
    }
    for (const child of (node.shadowRoot || node).childNodes) walk(child);
    if (node.tagName === 'SLOT') for (const child of node.assignedNodes()) walk(child);
  };
  walk(main || document.body);
  return clean(heads.concat(parts).join(' ')).slice(0, 4000);
}
"""

# Run on an iframe element: is it something a person can see, and where does its content start inside its box?
FRAME_JS = "(f) => {" + _LIB + r"""
  const s = getComputedStyle(f);
  return {seen: seen(f), left: f.clientLeft + parseFloat(s.paddingLeft), top: f.clientTop + parseFloat(s.paddingTop)};
}
"""

# Run on a top-level iframe element with points in the main viewport: is something of the main page over each one?
COVERED_JS = r"""
(f, points) => points.map(([x, y]) => { const hit = f.ownerDocument.elementFromPoint(x, y); return !!hit && hit !== f; })
"""

# The file field an element stands for: itself, a label's, one inside it, or the only one in the box around it.
FILE_FIELD_JS = r"""(el, near) => {
  const isFile = n => n && n.tagName === 'INPUT' && n.type === 'file';
  if (isFile(el)) return el;
  const label = el.closest('label');
  if (label && isFile(label.control)) return label.control;
  const inside = el.querySelector('input[type="file"]');
  if (inside || !near) return inside;
  for (let n = el.parentElement; n; n = n.parentElement) {
    const found = n.querySelectorAll('input[type="file"]');
    if (found.length) return found.length === 1 ? found[0] : null;
  }
  return null;
}"""

STAMP_JS, CLEAR_JS, SECRETS_JS, HASH_JS, STATE_JS, SUMMARY_JS, FRAME_JS = map(
    _safe, (STAMP_JS, CLEAR_JS, SECRETS_JS, HASH_JS, STATE_JS, SUMMARY_JS, FRAME_JS))

# [the page's words, how far down the screen stands (0 to 1), its messages]. Of a very long page: the start, and the part around the screen.
TEXT_JS = """() => {
  const t = document.body ? document.body.innerText : '', page = document.scrollingElement || document.documentElement;
  const room = page.scrollHeight - innerHeight, at = room > 0 ? Math.min(1, scrollY / room) : 0;
  // what the page says about the last step ("You logged in"): the next page no longer shows it
  const said = [...Document.prototype.querySelectorAll.call(document, '[role="alert"], [role="status"], [aria-live]:not([aria-live="off"]), [class]')].filter(el =>
      (el.matches('[role], [aria-live]') || /(^|[\\s_-])(alert|flash|toast|snackbar|notice)([\\s_-]|$)/i.test(String(el.className.baseVal ?? el.className)))
      && el.checkVisibility({visibilityProperty: true, opacityProperty: true}) && !el.matches('button, a, input, body'))
    .map(el => (el.innerText || '').replace(/\\s+/g, ' ').replace(/\\s*[\u00d7\u2715]$/, '').trim()).filter(s => s.length > 2 && s.length <= 200);
  const says = said.filter((s, i) => said.indexOf(s) === i && !said.some(o => o !== s && o.includes(s))).slice(0, 3);
  if (t.length <= 20000) return [t, at, says];
  const from = Math.max(5000, Math.min(t.length - 15000, Math.round(at * t.length - 7500)));
  const end = from + 15000;
  return [t.slice(0, 5000) + (from > 5000 ? '\\n[... left out ...]\\n' : '') + t.slice(from, end), at, says];
}"""

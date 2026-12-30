"""Page scripts for the approval card (runner.Translator): what the held step would send, its label, and to which site."""

FIELDS_JS = """
(el) => {
  let form = (el.tagName !== 'FORM' && el.form) || el.closest('form');  // el.form: a button outside its form (form="id")
  for (let root = el.getRootNode(); !form && root.host; root = root.host.getRootNode()) form = root.host.closest('form');
  const EDIT = '[contenteditable]:not([contenteditable="false"])';
  const all = 'input, select, textarea, ' + EDIT;
  // no form: a chat box and its Send button share a box somewhere above them. The nearest one that holds text counts.
  const filled = n => [...Element.prototype.querySelectorAll.call(n, all)].some(f => !['hidden', 'submit', 'button'].includes(f.type) && String(f.value ?? f.innerText ?? '').trim());
  if (!form) { for (let n = el.parentElement; n && !form; n = n.parentElement) if (filled(n)) form = n; }
  if (!form) return {};
  const doc = form.getRootNode();
  const out = {};
  const put = (label, value) => {  // two fields named "To" are two rows; a long text says that it was cut
    let key = label, n = 1;
    while (key in out) key = label + ' (' + (++n) + ')';
    const text = String(value);
    out[key] = text.length > 2000 ? text.slice(0, 2000) + ' … (' + (text.length - 2000) + ' more characters)' : text;
  };
  // also the fields outside the form that name it; read through the prototypes, which a control's name cannot shadow
  const native = form instanceof HTMLFormElement ? Object.getOwnPropertyDescriptor(HTMLFormElement.prototype, 'elements').get.call(form) : [];
  const inside = Element.prototype.querySelectorAll.call(form, all);
  for (const f of new Set([...inside, ...[...native].filter(n => n.matches('input, select, textarea'))])) {
    const typ = String(f.type || '').toLowerCase();
    if (typ === 'hidden' && /amount|total|price|recipient|payee/i.test(f.name) && f.value) put(f.name + ' (not shown on the page)', f.value);
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(typ)) continue;
    let label = '';
    if (f.id) { const l = doc.querySelector('label[for="' + CSS.escape(f.id) + '"]'); if (l) label = l.innerText.trim(); }
    label = label || f.getAttribute('aria-label') || f.name || f.placeholder || 'Field';
    const secret = typ === 'password' || f.getAttribute('data-agent-secret') === '1';
    if (f.matches(EDIT) && f.value === undefined) { if (f.innerText.trim()) put(label, f.innerText.trim()); continue; }
    let value = f.tagName === 'SELECT' ? (f.selectedOptions[0] ? f.selectedOptions[0].text : '')
      : (typ === 'checkbox' || typ === 'radio') ? (f.checked ? 'yes' : 'no')
      : typ === 'file' ? [...f.files].map(x => x.name).join(', ') : f.value;
    if (typ === 'file' && !value) continue;  // nothing chosen: nothing to show
    put(label, secret ? (value ? '••••••' : '') : value);
  }
  return out;
}
"""

FIELD_NAME_JS = """
(el) => {
  const l = el.id && el.getRootNode().querySelector('label[for="' + CSS.escape(el.id) + '"]');
  return [(l ? l.innerText.trim() : '') || el.getAttribute('aria-label') || el.name || el.placeholder || 'Field',
          el.type === 'password' || el.getAttribute('data-agent-secret') === '1'];
}
"""

GOES_TO_JS = """
(el) => {
  const form = el.form || el.closest('form');
  const action = form ? (el.hasAttribute('formaction') ? el.getAttribute('formaction') : Element.prototype.getAttribute.call(form, 'action')) : '';
  return new URL(action || location.href, document.baseURI).hostname;
}
"""

LABEL_JS = """
(el) => {
  return (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder')
    || el.alt || (el.querySelector('img[alt]') || {}).alt || el.title || '').trim().slice(0, 60);
}
"""

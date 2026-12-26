// Read [{tex, display, macros}] as JSON on stdin; print [{ok, error}] as JSON. Rendering only, nothing is run.
const katex = require('katex');
let input = '';
process.stdin.setEncoding('utf8');  // whole characters, not bytes split across chunks
process.stdin.on('data', d => { input += d; });
process.stdin.on('end', () => {
  const out = JSON.parse(input).map(s => {
    try {
      katex.renderToString(s.tex, {displayMode: !!s.display, throwOnError: true, strict: 'ignore', trust: false,
                                   maxExpand: 1000, macros: Object.assign({}, s.macros || {})});
      return {ok: true, error: ''};
    } catch (e) {
      return {ok: false, error: String(e.message || e).replace(/^KaTeX parse error: /, '')};
    }
  });
  process.stdout.write(JSON.stringify(out));
});

// The script of the sign-in window with a made-up browser, whose timers and events never run.  node tests/test_script.js
const { execFileSync } = require('child_process'), vm = require('vm'), path = require('path');
const src = path.join(__dirname, '..', 'src');
const script = execFileSync('py', ['-X', 'utf8', '-B', '-c', "import sys; sys.path[:0]=[sys.argv[1], sys.argv[1]+'/modules']\nimport finish_server as f\ns=f.FinishServer(); s.url='http://127.0.0.1:5/battlenet-done'; print(list(s.scripts.values())[0][0])", src]).toString();
let bad = 0;
for (const [url, jumps, framed] of [['https://account.battle.net/', 1], ['https://account.battle.net/overview', 1], ['https://account.battle.net/login-history', 1], ['https://account.battle.net/callback/oauth2/code/account-settings?code=x', 0],
  ['https://account.battle.net/login?error', 0], ['https://us.account.battle.net/login/en/?ref=https://account.battle.net/', 0], ['https://account.battle.net.evil.example/', 0], ['https://account.battle.net/overview', 0, true]]) {
  const went = [], said = [], u = new URL(url), w = { addEventListener() {}, setInterval() {} }; w.top = framed ? {} : w;
  const run = () => vm.runInNewContext(script, { window: w, document: { readyState: 'loading' }, console: { warn: t => said.push(t) }, location: { hostname: u.hostname, pathname: u.pathname, replace: t => went.push(t) } });
  run(); run();
  const ok = went.length === jumps && went.every(t => t === 'http://127.0.0.1:5/battlenet-done') && !said.join().includes('code=');
  if (!ok) bad++; console.log(ok ? 'ok  ' : 'FAIL', url, went);
}
process.exit(bad ? 1 : 0);
